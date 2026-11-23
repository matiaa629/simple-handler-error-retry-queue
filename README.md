# simple-handler-error-retry-queue

A `logging.Handler` wrapper that catches exceptions from an inner handler, queues the failed records, and replays them on the next successful emit.

```python
import logging

from simple_handler_error_retry_queue import RetryQueueHandler

inner = logging.StreamHandler()
handler = RetryQueueHandler(inner, limit=128)

logger = logging.getLogger("app")
logger.addHandler(handler)
logger.setLevel(logging.INFO)

logger.info("this is delivered normally")
```

## Why

A logging handler that talks to the network can fail while the application keeps running. The default behaviour of `logging.Handler.handleError` is to print a traceback to stderr and drop the record. That loses the record entirely and mixes logging failures into the application output.

`RetryQueueHandler` keeps the record instead. The next time the inner handler accepts a record, the queued ones are replayed first, so a short outage does not lose messages. The trade-off is memory: the queue is bounded, and when it fills up the oldest pending record is dropped. A handler that is down for a long time will lose its oldest records rather than grow without limit, and the most recent records are the ones kept.

## Edge you will hit

Replay is attempted only when a later emit succeeds. If the inner handler is down for every emit, nothing is replayed and the queue simply fills and evicts. There is no background thread and no timer; the library does not try to recover on its own. Also, a record that fails during replay is put back at the back of the queue, so it is retried on the following successful emit, not immediately.

## API

- `RetryQueueHandler(inner, limit=64, queue=None)` — wraps `inner`. `limit` bounds the retry queue. If `queue` is given, its `limit` must equal `limit`.
- `HandlerErrorRetryQueue(limit=64)` — the queue itself. `push(record, message)` appends and evicts the oldest when full. `drain()` removes and returns all items. `peek()` returns the oldest item or `None`. `len(queue)` is the number of pending items.
