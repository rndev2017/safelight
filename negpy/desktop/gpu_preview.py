"""Read an sRGB display image from a NegPy render texture."""

import wgpu
from PyQt6.QtGui import QImage

from negpy.infrastructure.display.color_mgmt import get_display_lut
from negpy.infrastructure.display.color_spaces import WORKING_COLOR_SPACE
from negpy.infrastructure.display.gpu_display import DisplayPass
from negpy.infrastructure.gpu.device import GPUDevice
from negpy.infrastructure.gpu.resources import GPUTexture


class PreviewReadback:
    """The render worker owns the target and the mapped buffer."""

    def __init__(self):
        device = GPUDevice.get().device
        if device is None:
            raise RuntimeError("No GPU for preview readback")
        self.device = device
        self.display = DisplayPass(device, wgpu.TextureFormat.rgba8unorm)
        self.display.upload_lut(get_display_lut(WORKING_COLOR_SPACE))
        self.target: wgpu.GPUTexture | None = None
        self.staging: wgpu.GPUBuffer | None = None

    def read(self, texture: GPUTexture) -> QImage:
        width, height = texture.width, texture.height
        stride = (width * 4 + 255) & ~255
        if self.target is None or self.staging is None or (self.target.width, self.target.height) != (width, height):
            self.close()
            self.target = self.device.create_texture(
                size=(width, height, 1),
                format=wgpu.TextureFormat.rgba8unorm,
                usage=wgpu.TextureUsage.COPY_SRC | wgpu.TextureUsage.RENDER_ATTACHMENT,
            )
            self.staging = self.device.create_buffer(size=stride * height, usage=wgpu.BufferUsage.COPY_DST | wgpu.BufferUsage.MAP_READ)
        enc = self.device.create_command_encoder()
        self.display.encode(enc, self.target, texture.view, (width, height))
        enc.copy_texture_to_buffer({"texture": self.target}, {"buffer": self.staging, "bytes_per_row": stride}, (width, height, 1))
        self.device.queue.submit([enc.finish()])
        self.staging.map_sync(mode=wgpu.MapMode.READ)
        try:
            # Qt must own the pixels before unmap and the next render.
            data = self.staging.read_mapped(copy=False)
            return QImage(data, width, height, stride, QImage.Format.Format_RGBA8888).copy()
        finally:
            self.staging.unmap()

    def close(self) -> None:
        if self.staging is not None:
            self.staging.destroy()
            self.staging = None
        if self.target is not None:
            self.target.destroy()
            self.target = None
