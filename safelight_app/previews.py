"""Deduplicate previews and deliver only the latest result for each visible target."""

from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
import json
from threading import Event

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QImage

from .files import file_revision
from .roll import FrameData


def preview_key(row: FrameData, saved: dict, edge: int) -> tuple:
    asset = row["asset"]
    config = saved.get("negpy_v1", row["config"])
    profiles = tuple(file_revision(config[field]) if config.get(field) else None for field in ("icc_input_path", "icc_output_path"))
    content = json.dumps((asset, row["config"], saved), sort_keys=True).encode()
    return file_revision(asset["path"]), profiles, sha256(content).digest(), edge


@dataclass
class _Request:
    key: Hashable
    work: Callable
    ready: Callable
    failed: Callable


class _Result(QObject):
    finished = pyqtSignal(object, object, object)


class _Job(QRunnable):
    def __init__(self, request: _Request, cancelled: Event):
        super().__init__()
        self.key = request.key
        self.work = request.work
        self.result = _Result()
        self.cancelled = cancelled

    def run(self):
        if self.cancelled.is_set():
            self.result.finished.emit(self, None, None)
            return
        try:
            data = self.work()
        except Exception as exc:
            self.result.finished.emit(self, None, str(exc))
        else:
            self.result.finished.emit(self, data, None)


def _size(data) -> int:
    if isinstance(data, QImage):
        return data.sizeInBytes()
    return len(data) if isinstance(data, bytes) else sum(map(_size, data))


class PreviewQueue(QObject):
    def __init__(self, parent=None, *, budget=32 * 1024 * 1024, pool=None):
        super().__init__(parent)
        pool = pool or QThreadPool.globalInstance()
        assert pool is not None
        self._pool = pool
        self._cancelled = Event()
        self._budget = budget
        self._bytes = 0
        self._cache = OrderedDict()
        self._running: dict[Hashable, _Job] = {}
        self._wanted: dict[str, _Request] = {}
        if parent is not None:
            parent.destroyed.connect(self.cancel)

    @property
    def cancelled(self) -> Callable[[], bool]:
        """Capture this callback when scheduling a batch."""
        return self._cancelled.is_set

    def request_batch(self, key, work, ready, failed):
        """Reserve this queue for one full-resolution comparison at a time."""
        if self._running and key not in self._running:
            self._cancelled.set()
            self._cancelled = Event()
        self.request("batch", key, partial(work, cancelled=self.cancelled), ready, failed)

    def request(self, channel, key, work, ready, failed):
        self._wanted.pop(channel, None)
        if key in self._cache:
            self._cache.move_to_end(key)
            ready(self._cache[key])
            return
        self._wanted[channel] = _Request(key, work, ready, failed)
        self._schedule()

    def _schedule(self):
        if any(job.cancelled.is_set() for job in self._running.values()):
            return
        for request in self._wanted.values():
            if len(self._running) >= 2:
                break
            if request.key in self._running:
                continue
            job = _Job(request, self._cancelled)
            job.result.finished.connect(self._finish)
            self._running[job.key] = job
            self._pool.start(job)

    @pyqtSlot(object, object, object)
    def _finish(self, job, data, error):
        if self._running.get(job.key) is not job:
            return
        del self._running[job.key]
        if job.cancelled.is_set():
            self._schedule()
            return
        for channel, request in list(self._wanted.items()):
            if request.key != job.key or self._wanted.get(channel) is not request:
                continue
            del self._wanted[channel]
            if error is None:
                self._remember(job.key, data)
                request.ready(data)
            else:
                request.failed(error)
        self._schedule()

    def _remember(self, key, data):
        if not self._budget or data is None:
            return
        size = _size(data)
        if size > self._budget or key in self._cache:
            return
        while self._bytes + size > self._budget:
            self._bytes -= _size(self._cache.popitem(last=False)[1])
        self._cache[key] = data
        self._bytes += size

    def cancel(self):
        self._wanted.clear()
        self._cancelled.set()
        self._cancelled = Event()
        self._running.clear()
        self._cache.clear()
        self._bytes = 0
