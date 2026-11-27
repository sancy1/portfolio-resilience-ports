package resilience

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"strings"
)

// F17 HTTP integration — resilient HTTP client built on net/http.
//
// Wraps an *http.Client (or any RoundTripper) and routes every request
// through the resilience pipeline.
//
// - Propagates X-Correlation-Id and Idempotency-Key headers on every
//   attempt (primary and each retry) with stable values.
// - Transient HTTP statuses (408, 425, 429, 5xx) produce HttpStatusError so
//   the ErrorClassifier treats them as retryable failures.
// - Non-transient statuses are returned as normal responses.

const (
	// DefaultPolicy is the default policy name for HTTP calls.
	DefaultPolicy = StandardPolicyName
	// DefaultCorrelationHeader is the correlation propagation header.
	DefaultCorrelationHeader = "X-Correlation-Id"
	// DefaultIdempotencyHeader is the idempotency propagation header.
	DefaultIdempotencyHeader = "Idempotency-Key"
)

// DefaultTransientStatuses are retried / counted by the circuit.
var DefaultTransientStatuses = map[int]bool{
	408: true, 425: true, 429: true,
	500: true, 501: true, 502: true, 503: true, 504: true, 505: true,
	506: true, 507: true, 508: true, 510: true, 511: true,
}

// HttpStatusError is raised for transient HTTP statuses so the classifier
// can retry them.
type HttpStatusError struct {
	StatusCode int
	Message    string
}

func (e *HttpStatusError) Error() string {
	if e.Message != "" {
		return e.Message
	}
	return fmt.Sprintf("HTTP %d", e.StatusCode)
}

// HTTPStatusCode implements the classifier's status interface.
func (e *HttpStatusError) HTTPStatusCode() int { return e.StatusCode }

// ResilientHTTPClient is a resilience-decorated HTTP client.
type ResilientHTTPClient struct {
	executor          *ResilienceExecutor
	client            *http.Client
	correlationHeader string
	idempotencyHeader string
	transientStatuses map[int]bool
}

// ResilientHTTPClientOptions configures the client.
type ResilientHTTPClientOptions struct {
	Executor          *ResilienceExecutor
	Client            *http.Client // nil -> http.DefaultClient
	CorrelationHeader string
	IdempotencyHeader string
	TransientStatuses map[int]bool
}

// NewResilientHTTPClient creates a client.
func NewResilientHTTPClient(opts ResilientHTTPClientOptions) *ResilientHTTPClient {
	c := &ResilientHTTPClient{
		executor:          opts.Executor,
		client:            opts.Client,
		correlationHeader: DefaultCorrelationHeader,
		idempotencyHeader: DefaultIdempotencyHeader,
		transientStatuses: DefaultTransientStatuses,
	}
	if c.executor == nil {
		c.executor = NewResilienceExecutor(ExecutorOptions{
			Registry: NewResiliencePolicyRegistry(StandardOptions(), nil),
		})
	}
	if c.client == nil {
		c.client = http.DefaultClient
	}
	if opts.CorrelationHeader != "" {
		c.correlationHeader = opts.CorrelationHeader
	}
	if opts.IdempotencyHeader != "" {
		c.idempotencyHeader = opts.IdempotencyHeader
	}
	if opts.TransientStatuses != nil {
		c.transientStatuses = opts.TransientStatuses
	}
	return c
}

// Standard returns a client wired to an executor configured with StandardOptions.
func Standard() *ResilientHTTPClient {
	return NewResilientHTTPClient(ResilientHTTPClientOptions{
		Executor: NewResilienceExecutor(ExecutorOptions{
			Registry: NewResiliencePolicyRegistry(StandardOptions(), nil),
		}),
	})
}

// Do sends one HTTP request through the resilience pipeline.
// policyName selects the policy; "" uses the default.
func (c *ResilientHTTPClient) Do(ctx context.Context, req *http.Request, policyName string) (*http.Response, error) {
	if policyName == "" {
		policyName = DefaultPolicy
	}
	if c.executor == nil {
		return nil, fmt.Errorf("resilient http client has no executor")
	}

	op := func(ctx context.Context) (any, error) {
		// Clone the request per attempt so headers/body are stable.
		attemptReq := req.Clone(ctx)
		if attemptReq.Body != nil && attemptReq.GetBody != nil {
			body, err := attemptReq.GetBody()
			if err != nil {
				return nil, err
			}
			attemptReq.Body = body
		}
		corrID := CorrelationID(ctx)
		if corrID == "" {
			corrID = newUUID()
		}
		if attemptReq.Header.Get(c.correlationHeader) == "" {
			attemptReq.Header.Set(c.correlationHeader, corrID)
		}
		if idem := IdempotencyKey(ctx); idem != "" {
			if attemptReq.Header.Get(c.idempotencyHeader) == "" {
				attemptReq.Header.Set(c.idempotencyHeader, idem)
			}
		}

		resp, err := c.client.Do(attemptReq)
		if err != nil {
			return nil, err
		}
		if c.transientStatuses[resp.StatusCode] {
			// Drain and close so the connection can be reused.
			_, _ = io.Copy(io.Discard, resp.Body)
			resp.Body.Close()
			return nil, &HttpStatusError{StatusCode: resp.StatusCode}
		}
		return resp, nil
	}

	result, err := c.executor.Execute(ctx, policyName, op, ExecuteOptions{})
	if err != nil {
		return nil, err
	}
	return result.(*http.Response), nil
}

// ResilientRoundTripper adapts the resilience pipeline to http.RoundTripper,
// so any *http.Client{Transport: rt} routes requests through the pipeline.
type ResilientRoundTripper struct {
	executor  *ResilienceExecutor
	policy    string
	base      http.RoundTripper
	corrHead  string
	idemHead  string
	transient map[int]bool
}

// ResilientRoundTripperOptions configures the transport.
type ResilientRoundTripperOptions struct {
	Executor          *ResilienceExecutor
	PolicyName        string            // "" -> DefaultPolicy
	Base              http.RoundTripper // nil -> http.DefaultTransport
	CorrelationHeader string
	IdempotencyHeader string
	TransientStatuses map[int]bool
}

// NewResilientRoundTripper creates a RoundTripper.
func NewResilientRoundTripper(opts ResilientRoundTripperOptions) *ResilientRoundTripper {
	rt := &ResilientRoundTripper{
		executor:  opts.Executor,
		policy:    opts.PolicyName,
		base:      opts.Base,
		corrHead:  DefaultCorrelationHeader,
		idemHead:  DefaultIdempotencyHeader,
		transient: DefaultTransientStatuses,
	}
	if rt.executor == nil {
		rt.executor = NewResilienceExecutor(ExecutorOptions{
			Registry: NewResiliencePolicyRegistry(StandardOptions(), nil),
		})
	}
	if rt.policy == "" {
		rt.policy = DefaultPolicy
	}
	if rt.base == nil {
		rt.base = http.DefaultTransport
	}
	if opts.CorrelationHeader != "" {
		rt.corrHead = opts.CorrelationHeader
	}
	if opts.IdempotencyHeader != "" {
		rt.idemHead = opts.IdempotencyHeader
	}
	if opts.TransientStatuses != nil {
		rt.transient = opts.TransientStatuses
	}
	return rt
}

// RoundTrip implements http.RoundTripper.
func (rt *ResilientRoundTripper) RoundTrip(req *http.Request) (*http.Response, error) {
	op := func(ctx context.Context) (any, error) {
		attemptReq := req.Clone(ctx)
		if attemptReq.Body != nil && attemptReq.GetBody != nil {
			body, err := attemptReq.GetBody()
			if err != nil {
				return nil, err
			}
			attemptReq.Body = body
		}
		corrID := CorrelationID(ctx)
		if corrID == "" {
			corrID = newUUID()
		}
		if attemptReq.Header.Get(rt.corrHead) == "" {
			attemptReq.Header.Set(rt.corrHead, corrID)
		}
		if idem := IdempotencyKey(ctx); idem != "" {
			if attemptReq.Header.Get(rt.idemHead) == "" {
				attemptReq.Header.Set(rt.idemHead, idem)
			}
		}
		resp, err := rt.base.RoundTrip(attemptReq)
		if err != nil {
			return nil, err
		}
		if rt.transient[resp.StatusCode] {
			_, _ = io.Copy(io.Discard, resp.Body)
			resp.Body.Close()
			return nil, &HttpStatusError{StatusCode: resp.StatusCode}
		}
		return resp, nil
	}
	result, err := rt.executor.Execute(req.Context(), rt.policy, op, ExecuteOptions{})
	if err != nil {
		return nil, err
	}
	return result.(*http.Response), nil
}

// Get is a convenience wrapper for GET requests.
func (c *ResilientHTTPClient) Get(ctx context.Context, url, policyName string) (*http.Response, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	return c.Do(ctx, req, policyName)
}

// Post is a convenience wrapper for POST requests with a string body.
func (c *ResilientHTTPClient) Post(ctx context.Context, url, contentType, body, policyName string) (*http.Response, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, url, strings.NewReader(body))
	if err != nil {
		return nil, err
	}
	if contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}
	return c.Do(ctx, req, policyName)
}
