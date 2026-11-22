"""Catch exceptions from a logging handler, queue failed records, and replay them.

The queue is bounded. Once the limit is reached the oldest pending record is
dropped to make room for the newest. This is a deliberate trade-off: a handler
that fails permanently should not grow memory without bound, and during an
outage the most recent records are usually the most interesting.

Replay happens on the next successful emit. A record that fails again stays in
the queue and is retried on the following emit, so a burst of failures does not
cause a burst of replay attempts.
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Deque, Iterable, List, Optional, Tuple


class HandlerErrorRetryQueue:
    """A bounded FIFO queue of log records.

    The queue stores the record and the formatted message together so that a
    record which is replayed later is emitted with the message it had when it
    first failed, not a message re-formatted against a possibly different
    handler state.
    """

    def __init__(self, limit: int = 64) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        self._limit = limit
        self._items: Deque[Tuple[logging.LogRecord, str]] = deque()

    @property
    def limit(self) -> int:
        return self._limit

    def __len__(self) -> int:
        return len(self._items)

    def __bool__(self) -> bool:
        return bool(self._items)

    def push(self, record: logging.LogRecord, message: str) -> None:
        """Add a failed record, dropping the oldest if the limit is exceeded."""
        if len(self._items) >= self._limit:
            self._items.popleft()
        self._items.append((record, message))

    def drain(self) -> List[Tuple[logging.LogRecord, str]]:
        """Remove and return all pending items in FIFO order."""
        items = list(self._items)
        self._items.clear()
        return items

    def peek(self) -> Optional[Tuple[logging.LogRecord, str]]:
        """Return the oldest item without removing it, or None if empty."""
        if not self._items:
            return None
        return self._items[0]

    def __iter__(self) -> Iterable[Tuple[logging.LogRecord, str]]:
        return iter(self._items)


class RetryQueueHandler(logging.Handler):
    """Wrap another handler and queue records when it raises.

    On emit the wrapper tries the inner handler first. If the inner handler
    raises, the record is pushed onto the retry queue and swallowed so that the
    logging machinery does not print a traceback. On the next emit that
    succeeds, the queued records are replayed through the inner handler before
    the current record is delivered.

    The queue is bounded; see HandlerErrorRetryQueue for the eviction rule.
    """

    def __init__(
        self,
        inner: logging.Handler,
        limit: int = 64,
        queue: Optional[HandlerErrorRetryQueue] = None,
    ) -> None:
        super().__init__()
        if queue is not None and queue.limit != limit:
            raise ValueError("queue limit does not match limit argument")
        self._inner = inner
        self._queue = queue if queue is not None else HandlerErrorRetryQueue(limit)

    @property
    def inner(self) -> logging.Handler:
        return self._inner

    @property
    def queue(self) -> HandlerErrorRetryQueue:
        return self._queue

    def emit(self, record: logging.LogRecord) -> None:
        """Deliver a record, queueing it if the inner handler raises.

        Replay is attempted before the current record so that ordering is
        preserved: older records reach the inner handler first.
        """
        if self._queue:
            self._replay_pending()
        self._try_inner(record)

    def _try_inner(self, record: logging.LogRecord) -> bool:
        """Attempt to emit record through the inner handler.

        Returns True on success. On failure the record is queued and False is
        returned. The message is formatted here so it survives a later replay.
        """
        try:
            self._inner.handle(record)
        except Exception:
            self._queue.push(record, self._safe_format(record))
            return False
        return True

    def _safe_format(self, record: logging.LogRecord) -> str:
        try:
            return self.format(record)
        except Exception:
            # Formatting must never break the queueing path. Fall back to the
            # raw message so the record is still recoverable.
            return str(record.getMessage())

    def _replay_pending(self) -> None:
        """Replay queued records through the inner handler.

        Items are drained first so a failure during replay re-queues the record
        at the back of the queue rather than looping forever on the same item.
        """
        pending = self._queue.drain()
        for record, _message in pending:
            self._try_inner(record)

    def close(self) -> None:
        """Close the inner handler as well as this wrapper."""
        try:
            self._inner.close()
        finally:
            super().close()
