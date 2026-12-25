import sys
from typing import Any, Optional, Tuple

import wgpu  # type: ignore
from PyQt6.QtCore import QEvent, QTimer
from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QVBoxLayout, QWidget
from negpy.desktop.view.styles.theme import THEME
from rendercanvas.pyqt6 import RenderCanvas

from negpy.infrastructure.display.color_mgmt import get_display_lut
from negpy.infrastructure.display.color_spaces import WORKING_COLOR_SPACE
from negpy.infrastructure.display.gpu_display import DisplayPass
from negpy.kernel.system.logging import get_logger

logger = get_logger(__name__)


class GPUCanvasWidget(QWidget):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setLayout(QVBoxLayout())
        self.layout().setContentsMargins(0, 0, 0, 0)

        self.canvas = RenderCanvas(parent=self)
        self.canvas.setStyleSheet(f"background-color: {THEME.canvas_bg_black};")
        self.layout().addWidget(self.canvas)

        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(THEME.canvas_bg_black))
        self.setPalette(pal)
        self.setAutoFillBackground(True)

        self.device: Optional[Any] = None
        self.context: Optional[Any] = None
        self.display: Optional[DisplayPass] = None
        self.current_texture_view: Optional[Any] = None
        self.image_size: Tuple[int, int] = (1, 1)
        self.format: str = ""

        self._monitor_icc_bytes: Optional[bytes] = None
        self._working_color_space: str = WORKING_COLOR_SPACE
        self._proof: Optional[tuple] = None
        # Identity of the LUT currently uploaded, so a settled frame re-uploads nothing.
        self._lut_key: Optional[tuple] = None
        self.zoom: float = 1.0
        self.pan_x: float = 0.0
        self.pan_y: float = 0.0
        self._bg: Tuple[float, float, float] = (0.02, 0.02, 0.02)
        # Logical px kept clear on every side of the fit area.
        self.fit_margin: float = 0.0

        # Debounce resize to prevent context thrashing
        self.resize_timer = QTimer()
        self.resize_timer.setSingleShot(True)
        self.resize_timer.setInterval(50)
        self.resize_timer.timeout.connect(self._perform_resize)
        self._force_drawing = False

    def _configure_context(self) -> None:
        """
        Helper to configure the WebGPU context, trying available alpha modes
        to handle platform-specific constraints (e.g. 'opaque' vs 'premultiplied').
        """
        if not self.context or not self.device:
            return

        modes = ["premultiplied", "opaque"]
        last_error = None

        for mode in modes:
            try:
                self.context.configure(device=self.device, format=self.format, alpha_mode=mode)
                return
            except Exception as e:
                last_error = e

        if last_error:
            raise last_error

    def initialize_gpu(self, device: Any, adapter: Any) -> None:
        self.device = device
        self.context = self.canvas.get_context("wgpu")

        self.format = self.context.get_preferred_format(adapter).replace("-srgb", "")
        self._configure_context()

        self.display = DisplayPass(self.device, self.format)
        self._upload_display_lut()

        # Initial clear
        self.canvas.request_draw(self._draw_frame)

    def set_monitor_profile(self, monitor_icc_bytes: Optional[bytes]) -> None:
        """Update the display profile and re-upload the working→display LUT.

        Called when the monitor profile is first detected or changes (screen move).
        No-op until the GPU device exists; `initialize_gpu` builds the first LUT.
        """
        if monitor_icc_bytes == self._monitor_icc_bytes:
            return
        self._monitor_icc_bytes = monitor_icc_bytes
        if self.device is not None:
            self._upload_display_lut()
            self._lut_key = (self._working_color_space, monitor_icc_bytes, self._proof)
            self.canvas.request_draw(self._draw_frame)

    def set_display_transform(self, working_color_space: str, monitor_icc_bytes: Optional[bytes], proof: Optional[tuple]) -> None:
        """Point the shader at the LUT for the current display state.

        ``proof`` folds the preview soft proof into the same LUT, so a rendered
        texture reaches the screen without ever coming back to the host.
        """
        key = (working_color_space, monitor_icc_bytes, proof)
        if key == self._lut_key:
            return
        self._lut_key = key
        self._working_color_space = working_color_space
        self._monitor_icc_bytes = monitor_icc_bytes
        self._proof = proof
        if self.device is not None:
            self._upload_display_lut()

    def _upload_display_lut(self) -> None:
        if self.display is None:
            return
        try:
            lut = get_display_lut(self._working_color_space, self._monitor_icc_bytes, self._proof)
        except Exception as e:
            logger.warning("Display LUT build failed, using identity: %s", e)
            lut = None

        self.display.upload_lut(lut)

    def presents_to_screen(self) -> bool:
        """True when the frame goes to a native surface of its own, which the overlay
        must punch an alpha hole to reveal.

        rendercanvas picks a *bitmap* present on Qt: the frame is blitted into the
        shared backing store by the widget's own paintEvent, and a hole punched over
        it erases the frame instead of revealing anything.
        """
        sub = getattr(self.canvas, "_subwidget", self.canvas)
        return bool(getattr(sub, "_present_to_screen", False))

    def set_transform(self, zoom: float, px: float, py: float) -> None:
        self.zoom = zoom
        self.pan_x = px
        self.pan_y = py
        self.canvas.request_draw(self._draw_frame)

    def update_texture(self, tex_wrapper: Any) -> None:
        self.current_texture_view = tex_wrapper.view
        self.image_size = (tex_wrapper.width, tex_wrapper.height)
        self.canvas.request_draw(self._draw_frame)

    def set_background_color(self, r: float, g: float, b: float) -> None:
        self._bg = (r, g, b)
        hex_color = "#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255))
        self.canvas.setStyleSheet(f"background-color: {hex_color};")
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(hex_color))
        self.setPalette(pal)
        self.canvas.request_draw(self._draw_frame)

    def clear(self) -> None:
        self.current_texture_view = None
        self.canvas.request_draw(self._draw_frame)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Bitmap present paints the last frame stretched to the new size until a new one lands.
        if self.current_texture_view is not None and not self._force_drawing:
            self._force_drawing = True
            try:
                self._draw_now()
            finally:
                self._force_drawing = False
        self.resize_timer.start()

    def _draw_now(self) -> None:
        """Draw and present synchronously. On macOS a bitmap present skips force_draw, which pumps
        the event loop there: a resize mid-click then hands the window to a native drag."""
        sub = getattr(self.canvas, "_subwidget", None)
        if sub is None or sys.platform != "darwin" or self.presents_to_screen():
            self.canvas.force_draw()
            return
        sub._draw_and_present(force_sync=True)

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            # A move to a screen with another scale factor delivers no resize, and only the render
            # widget's resizeEvent (which ignores its argument) recomputes its physical size.
            subwidget = getattr(self.canvas, "_subwidget", None)
            if subwidget is not None:
                subwidget.resizeEvent(None)
            self.resize_timer.start()
        return super().event(event)

    def _perform_resize(self) -> None:
        if self.device and self.context:
            try:
                self._configure_context()

                if self.current_texture_view:
                    self.canvas.request_draw(self._draw_frame)
            except Exception as e:
                logger.error(f"Failed to reconfigure WebGPU context on resize: {e}")

    def _draw_frame(self) -> None:
        if not self.display or not self.context:
            return

        try:
            current_tex = self.context.get_current_texture()
        except (RuntimeError, wgpu.GPUError) as exc:
            # Swapchain unavailable during resize, so skip the frame
            logger.debug("swapchain unavailable during resize: %s", exc)
            return

        if current_tex is None:
            return

        enc = self.device.create_command_encoder()
        self.display.encode(
            enc,
            current_tex,
            self.current_texture_view,
            self.image_size,
            zoom=self.zoom,
            pan_x=self.pan_x,
            pan_y=self.pan_y,
            margin=self.fit_margin * self.devicePixelRatioF(),
            background=self._bg,
            skip_stale=True,
        )
        self.device.queue.submit([enc.finish()])
