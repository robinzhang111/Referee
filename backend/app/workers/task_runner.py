"""One process, a small thread pool and coalesced per-task progress broadcasts."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import logging
from queue import Empty, Full, Queue
from threading import RLock


logger = logging.getLogger(__name__)


class BackgroundTaskRunner:
    def __init__(self, max_workers: int = 1):
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="review-task")
        self._lock = RLock()
        self._closed = False
        self._latest: dict[str, dict] = {}
        self._subscribers: dict[str, set[Queue]] = {}

    def submit(self, task_id, function, *args):
        with self._lock:
            if self._closed:
                raise RuntimeError("Task runner is shutting down")
            self.publish(task_id, {"status": "queued", "progress": 0.0,
                                   "message": "Queued", "events_count": 0})
            return self._executor.submit(self._execute, task_id, function, args)

    def _execute(self, task_id, function, args):
        try:
            function(*args)
        except Exception as error:
            logger.exception("Background task %s failed", task_id)
            previous = self.snapshot(task_id) or {}
            self.publish(task_id, previous | {"status": "failed", "message": str(error)})

    def publish(self, task_id: str, event: dict):
        with self._lock:
            self._latest[task_id] = dict(event)
            for inbox in self._subscribers.get(task_id, ()):
                # Slow/disconnected clients retain only the latest progress, including terminal state.
                try:
                    inbox.put_nowait(dict(event))
                except Full:
                    try:
                        inbox.get_nowait()
                    except Empty:
                        pass
                    inbox.put_nowait(dict(event))

    def snapshot(self, task_id: str) -> dict | None:
        with self._lock:
            event = self._latest.get(task_id)
            return dict(event) if event is not None else None

    @contextmanager
    def subscribe(self, task_id: str):
        inbox = Queue(maxsize=1)
        with self._lock:
            self._subscribers.setdefault(task_id, set()).add(inbox)
            if task_id in self._latest:
                inbox.put_nowait(dict(self._latest[task_id]))
        try:
            yield inbox
        finally:
            with self._lock:
                self._subscribers[task_id].discard(inbox)
                if not self._subscribers[task_id]:
                    del self._subscribers[task_id]

    def shutdown(self):
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=True, cancel_futures=False)
