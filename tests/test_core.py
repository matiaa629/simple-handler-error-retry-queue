import logging
import unittest

from simple_handler_error_retry_queue import HandlerErrorRetryQueue, RetryQueueHandler


class RecordingHandler(logging.Handler):
    """A handler that records every record it is asked to emit."""

    def __init__(self, fail_times=0):
        super().__init__()
        self.records = []
        self.fail_times = fail_times
        self.attempts = 0

    def emit(self, record):
        self.attempts += 1
        if self.attempts <= self.fail_times:
            raise RuntimeError("boom")
        self.records.append(record)


class QueueTests(unittest.TestCase):
    def test_push_and_len(self):
        q = HandlerErrorRetryQueue(limit=3)
        self.assertEqual(len(q), 0)
        self.assertFalse(q)
        q.push(logging.LogRecord("n", logging.INFO, "p", 1, "m", (), None), "m")
        self.assertEqual(len(q), 1)
        self.assertTrue(q)

    def test_limit_must_be_positive(self):
        with self.assertRaises(ValueError):
            HandlerErrorRetryQueue(limit=0)
        with self.assertRaises(ValueError):
            HandlerErrorRetryQueue(limit=-1)

    def test_eviction_drops_oldest(self):
        q = HandlerErrorRetryQueue(limit=2)
        r1 = logging.LogRecord("n", logging.INFO, "p", 1, "one", (), None)
        r2 = logging.LogRecord("n", logging.INFO, "p", 1, "two", (), None)
        r3 = logging.LogRecord("n", logging.INFO, "p", 1, "three", (), None)
        q.push(r1, "one")
        q.push(r2, "two")
        q.push(r3, "three")
        self.assertEqual(len(q), 2)
        self.assertEqual(q.peek()[1], "two")
        self.assertEqual([m for _, m in q], ["two", "three"])

    def test_drain_empties_queue(self):
        q = HandlerErrorRetryQueue(limit=2)
        r1 = logging.LogRecord("n", logging.INFO, "p", 1, "one", (), None)
        q.push(r1, "one")
        items = q.drain()
        self.assertEqual(len(items), 1)
        self.assertEqual(len(q), 0)
        self.assertIsNone(q.peek())

    def test_peek_empty(self):
        q = HandlerErrorRetryQueue()
        self.assertIsNone(q.peek())


class RetryQueueHandlerTests(unittest.TestCase):
    def test_successful_emit_passes_through(self):
        inner = RecordingHandler()
        handler = RetryQueueHandler(inner, limit=4)
        record = logging.LogRecord("n", logging.INFO, "p", 1, "hello", (), None)
        handler.emit(record)
        self.assertEqual(inner.records, [record])
        self.assertEqual(len(handler.queue), 0)

    def test_failed_emit_is_queued_and_not_raised(self):
        inner = RecordingHandler(fail_times=1)
        handler = RetryQueueHandler(inner, limit=4)
        record = logging.LogRecord("n", logging.INFO, "p", 1, "hello", (), None)
        handler.emit(record)
        self.assertEqual(len(handler.queue), 1)
        self.assertEqual(inner.records, [])

    def test_next_success_replays_pending(self):
        inner = RecordingHandler(fail_times=1)
        handler = RetryQueueHandler(inner, limit=4)
        first = logging.LogRecord("n", logging.INFO, "p", 1, "first", (), None)
        second = logging.LogRecord("n", logging.INFO, "p", 1, "second", (), None)
        handler.emit(first)
        handler.emit(second)
        self.assertEqual(len(handler.queue), 0)
        self.assertEqual([r.getMessage() for r in inner.records], ["first", "second"])

    def test_replay_failure_requeues_and_does_not_loop(self):
        inner = RecordingHandler(fail_times=2)
        handler = RetryQueueHandler(inner, limit=4)
        first = logging.LogRecord("n", logging.INFO, "p", 1, "first", (), None)
        second = logging.LogRecord("n", logging.INFO, "p", 1, "second", (), None)
        handler.emit(first)
        self.assertEqual(len(handler.queue), 1)
        # second emit succeeds for the current record, then replays first,
        # which fails again and is re-queued.
        handler.emit(second)
        self.assertEqual(inner.records, [second])
        self.assertEqual(len(handler.queue), 1)
        self.assertEqual(handler.queue.peek()[1], "first")

    def test_queue_limit_evicts_oldest_failed_record(self):
        inner = RecordingHandler(fail_times=10)
        handler = RetryQueueHandler(inner, limit=2)
        for name in ("a", "b", "c"):
            handler.emit(logging.LogRecord("n", logging.INFO, "p", 1, name, (), None))
        self.assertEqual(len(handler.queue), 2)
        self.assertEqual(handler.queue.peek()[1], "b")

    def test_mismatched_queue_limit_rejected(self):
        inner = RecordingHandler()
        q = HandlerErrorRetryQueue(limit=2)
        with self.assertRaises(ValueError):
            RetryQueueHandler(inner, limit=3, queue=q)

    def test_provided_queue_is_used(self):
        inner = RecordingHandler(fail_times=1)
        q = HandlerErrorRetryQueue(limit=2)
        handler = RetryQueueHandler(inner, limit=2, queue=q)
        handler.emit(logging.LogRecord("n", logging.INFO, "p", 1, "x", (), None))
        self.assertEqual(len(q), 1)
        self.assertIs(handler.queue, q)

    def test_format_failure_does_not_break_queueing(self):
        class BadFormat(logging.Handler):
            def emit(self, record):
                raise RuntimeError("boom")

            def format(self, record):
                raise RuntimeError("cannot format")

        handler = RetryQueueHandler(BadFormat(), limit=2)
        handler.emit(logging.LogRecord("n", logging.INFO, "p", 1, "raw", (), None))
        self.assertEqual(len(handler.queue), 1)
        self.assertEqual(handler.queue.peek()[1], "raw")

    def test_close_closes_inner(self):
        class Closable(logging.Handler):
            def __init__(self):
                super().__init__()
                self.closed = False

            def emit(self, record):
                pass

            def close(self):
                self.closed = True
                super().close()

        inner = Closable()
        handler = RetryQueueHandler(inner, limit=2)
        handler.close()
        self.assertTrue(inner.closed)


if __name__ == "__main__":
    unittest.main()
