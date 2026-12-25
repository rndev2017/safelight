"""One NegPy renderer serves the open frame and its comparison tools."""

from collections.abc import Callable
from concurrent.futures import CancelledError
from dataclasses import dataclass
from functools import cache, partial

import numpy as np
from PyQt6.QtCore import QThreadPool
from PyQt6.QtGui import QImage

from negpy.domain.models import ColorSpace
from negpy.infrastructure.display.color_mgmt import icc_bytes_for_space
from negpy.services.export.encoders import encode_jpeg
from safelight_engine import print_base

from . import crop
from .live_render import LiveRenderer, _needs_export
from .previews import PreviewQueue, preview_key


@cache
def render_pool():
    # Keep creation, texture readback and cleanup on the same worker across frame changes.
    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    pool.setExpiryTimeout(-1)
    return pool


@dataclass
class _Print:
    key: tuple
    work: Callable
    ready: Callable
    failed: Callable


class LivePreview:
    def __init__(self, parent):
        self.pool = render_pool()
        self.renderer = LiveRenderer()
        self.queue = PreviewQueue(parent, pool=self.pool)
        self.busy = False
        self.pending = None
        self.generation = 0
        self.closed = False
        parent.destroyed.connect(self.close)

    def prepare(self, row, saved):
        # A failed warm-up must not hide the cached proof. An edit retries with error reporting.
        self._submit(_Print(preview_key(row, saved, 0), partial(self.renderer.prepare, row, saved), lambda *_: None, lambda _: None))

    def request(self, row, saved, edge, ready, failed):
        key = preview_key(row, saved, edge)
        self._submit(_Print(key, partial(self.renderer.render, row, saved, edge), ready, failed))

    def _submit(self, request):
        if self.closed:
            return
        if self.busy:
            self.pending = request
            return
        generation = self.generation
        self.busy = True

        def finish(data, error=None):
            self.busy = False
            pending, self.pending = self.pending, None
            if generation == self.generation:
                current = request
                if pending and pending.key == request.key:
                    current, pending = pending, None
                # Long gestures need intermediate frames even when the next value is already waiting.
                if error is None:
                    current.ready(data, pending is None)
                elif pending is None:
                    current.failed(error)
            if pending:
                self._submit(pending)

        self.queue.request("print", request.key, request.work, finish, partial(finish, None))

    def reset(self):
        self.pending = None
        self.generation += 1

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.reset()
        self.queue.cancel()
        self.pool.start(self.renderer.close)

    def proof(self, row, saved):
        # Proof files stay in scan orientation. A quarter turn only changes the viewer.
        baseline = dict(crop.proof_settings(row, saved), q=0, m=False)
        if _needs_export(print_base(row, baseline)):
            return crop.render_proof(row, saved)
        return encode_preview(self.renderer.render(row, baseline))

    def comparisons(self, row, choices, edge, *, cancelled):
        images = []
        for choice in choices:
            if cancelled():
                raise CancelledError
            images.append(self.renderer.render(row, choice, edge))
        return images


def encode_preview(image: QImage) -> bytes:
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    if image.isNull():
        raise ValueError("Empty Straight Proof")
    data = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), dtype=np.uint8)
    pixels = data.reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3].reshape(image.height(), image.width(), 3)
    return encode_jpeg(pixels, icc=icc_bytes_for_space(ColorSpace.SRGB.value), quality=96)
