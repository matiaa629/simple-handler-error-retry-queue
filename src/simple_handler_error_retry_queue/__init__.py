"""Public API for simple-handler-error-retry-queue.

Exports the retry wrapper and the queue it uses. The queue is a plain list-like
object so callers can inspect pending records if they need to.
"""

from .core import RetryQueueHandler, HandlerErrorRetryQueue

__all__ = ["RetryQueueHandler", "HandlerErrorRetryQueue"]
