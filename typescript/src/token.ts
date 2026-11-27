/** Cancellation token for pipeline operations.
 *
 * TypeScript analogue of CancellationToken: cooperative cancellation via
 * AbortSignal, plus a child() for linked tokens (timeout layer).
 */

// ---------------------------------------------------------------------------
// CancellationToken — wraps AbortSignal with child/parent linking
// ---------------------------------------------------------------------------

export class CancellationToken {
  private readonly _controller: AbortController;
  private readonly _parent?: CancellationToken;
  private _onParentAbort?: () => void;

  constructor(parent?: CancellationToken) {
    this._controller = new AbortController();
    this._parent = parent;

    if (parent !== undefined && parent.isCancelled) {
      this._controller.abort();
    } else if (parent !== undefined) {
      this._onParentAbort = () => this._controller.abort();
      parent.signal.addEventListener("abort", this._onParentAbort, { once: true });
    }
  }

  /** The underlying AbortSignal. */
  get signal(): AbortSignal {
    return this._controller.signal;
  }

  /** Whether this token or any parent has been cancelled. */
  get isCancelled(): boolean {
    return this._controller.signal.aborted;
  }

  /** Cancel this token. */
  cancel(): void {
    this._controller.abort();
  }

  /** Throw AbortError if cancelled. */
  throwIfCancelled(): void {
    if (this.isCancelled) {
      throw new DOMException("The operation was aborted.", "AbortError");
    }
  }

  /** Create a linked child token: cancelled when either parent or child is. */
  child(): CancellationToken {
    return new CancellationToken(this);
  }

  /** Clean up parent listener. */
  dispose(): void {
    if (this._onParentAbort !== undefined && this._parent !== undefined) {
      this._parent.signal.removeEventListener("abort", this._onParentAbort);
      this._onParentAbort = undefined;
    }
  }
}

// ---------------------------------------------------------------------------
// CancellationTokenSource — owns a token and can cancel it
// ---------------------------------------------------------------------------

export class CancellationTokenSource {
  readonly token: CancellationToken;
  private _timer?: ReturnType<typeof setTimeout>;

  constructor() {
    this.token = new CancellationToken();
  }

  /** Cancel the token after the given delay (ms). */
  cancelAfter(delayMs: number): void {
    this._timer = setTimeout(() => this.token.cancel(), delayMs);
  }

  /** Cancel immediately. */
  cancel(): void {
    if (this._timer !== undefined) {
      clearTimeout(this._timer);
      this._timer = undefined;
    }
    this.token.cancel();
  }

  /** Dispose resources. */
  dispose(): void {
    if (this._timer !== undefined) {
      clearTimeout(this._timer);
      this._timer = undefined;
    }
    this.token.dispose();
  }
}
