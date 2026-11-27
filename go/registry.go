package resilience

import (
	"fmt"
	"strings"
)

// ResiliencePolicyRegistry resolves PolicyDefinitions by name
// (case-insensitive). Port of ResiliencePolicyRegistry.
//
// Unknown names resolve to a clone of DefaultPolicy with Name overridden.
// Validation warnings fire once per policy name on first resolve.
type ResiliencePolicyRegistry struct {
	options        *ResilienceOptions
	warn           func(string)
	validated      map[string]bool
	reservedWarned map[string]bool
}

var reservedPrefixes = []string{"resilience.", "portfolio.", "_internal."}

// NewResiliencePolicyRegistry creates a registry. A nil options becomes
// DefaultResilienceOptions; a nil warn disables warnings.
func NewResiliencePolicyRegistry(options *ResilienceOptions, warn func(string)) *ResiliencePolicyRegistry {
	if options == nil {
		options = DefaultResilienceOptions()
	}
	return &ResiliencePolicyRegistry{
		options:        options,
		warn:           warn,
		validated:      map[string]bool{},
		reservedWarned: map[string]bool{},
	}
}

// Resolve returns the PolicyDefinition for policyName.
func (r *ResiliencePolicyRegistry) Resolve(policyName string) (*PolicyDefinition, error) {
	if strings.TrimSpace(policyName) == "" {
		return nil, fmt.Errorf("policy_name must not be null or whitespace")
	}
	if len(policyName) > 200 {
		return nil, fmt.Errorf("policy_name must not exceed 200 characters")
	}

	r.warnReservedOnce(policyName)

	defined := r.findPolicy(policyName)
	var definition *PolicyDefinition
	if defined != nil {
		definition = defined.Clone()
	} else {
		definition = r.options.DefaultPolicy.Clone()
		definition.Name = policyName
	}

	r.validateOnce(policyName, definition)
	return definition, nil
}

// KnownPolicies returns the configured policy names.
func (r *ResiliencePolicyRegistry) KnownPolicies() []string {
	out := make([]string, 0, len(r.options.Policies))
	for k := range r.options.Policies {
		out = append(out, k)
	}
	return out
}

func (r *ResiliencePolicyRegistry) findPolicy(policyName string) *PolicyDefinition {
	for key, value := range r.options.Policies {
		if strings.EqualFold(key, policyName) {
			return value
		}
	}
	return nil
}

func (r *ResiliencePolicyRegistry) warnReservedOnce(policyName string) {
	if r.warn == nil {
		return
	}
	lowered := strings.ToLower(policyName)
	reserved := false
	for _, p := range reservedPrefixes {
		if strings.HasPrefix(lowered, p) {
			reserved = true
			break
		}
	}
	if !reserved || r.reservedWarned[lowered] {
		return
	}
	r.reservedWarned[lowered] = true
	r.warn(fmt.Sprintf("Policy name '%s' uses a reserved prefix (%s).", policyName, strings.Join(reservedPrefixes, ", ")))
}

func (r *ResiliencePolicyRegistry) validateOnce(policyName string, definition *PolicyDefinition) {
	key := strings.ToLower(policyName)
	if r.validated[key] || r.warn == nil {
		return
	}
	r.validated[key] = true
	for _, w := range definition.Retry.Validate(policyName) {
		r.warn(w)
	}
	for _, w := range definition.Circuit.Validate(policyName) {
		r.warn(w)
	}
	for _, w := range definition.Timeout.Validate(policyName) {
		r.warn(w)
	}
	for _, w := range definition.RateLimiter.Validate(policyName) {
		r.warn(w)
	}
	for _, w := range definition.Bulkhead.Validate(policyName) {
		r.warn(w)
	}
	for _, w := range definition.Hedging.Validate(policyName) {
		r.warn(w)
	}
}
