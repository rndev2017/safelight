"""The same working-to-display transform for canvas and offscreen draws."""

import struct
from typing import Any

import numpy as np
import wgpu

from negpy.infrastructure.display.icc_lut import DEFAULT_LUT_SIZE
from negpy.kernel.system.logging import get_logger

logger = get_logger(__name__)


class DisplayPass:
    def __init__(self, device: Any, target_format: str):
        self.device = device
        self.uniform_buffer = device.create_buffer(size=48, usage=wgpu.BufferUsage.UNIFORM | wgpu.BufferUsage.COPY_DST)
        self._create_render_pipeline(target_format)

    def upload_lut(self, lut: np.ndarray | None) -> None:
        if lut is None:
            # Identity ramp: texel value == its normalized coordinate.
            n = DEFAULT_LUT_SIZE
            axis = np.linspace(0.0, 1.0, n, dtype=np.float32)
            r, g, b = np.meshgrid(axis, axis, axis, indexing="ij")
            lut = np.stack((r, g, b), axis=-1).astype(np.float32)
        n = lut.shape[0]
        self._lut_n = n

        # Reorder to (b, g, r, c) so the fastest data axis (r) maps to texture width.
        arr = np.ascontiguousarray(lut.transpose(2, 1, 0, 3))
        rgba = np.ones((n, n, n, 4), dtype=np.float16)
        rgba[..., :3] = arr.astype(np.float16)
        rgba = np.ascontiguousarray(rgba)

        lut_tex = self.device.create_texture(
            size=(n, n, n),
            dimension=wgpu.TextureDimension.d3,
            format=wgpu.TextureFormat.rgba16float,
            usage=wgpu.TextureUsage.TEXTURE_BINDING | wgpu.TextureUsage.COPY_DST,
        )
        self.device.queue.write_texture(
            {"texture": lut_tex},
            rgba,
            {"bytes_per_row": n * 8, "rows_per_image": n},
            (n, n, n),
        )
        self.lut_view = lut_tex.create_view(dimension=wgpu.TextureViewDimension.d3)
        self.lut_sampler = self.device.create_sampler(
            mag_filter=wgpu.FilterMode.linear,
            min_filter=wgpu.FilterMode.linear,
            address_mode_u=wgpu.AddressMode.clamp_to_edge,
            address_mode_v=wgpu.AddressMode.clamp_to_edge,
            address_mode_w=wgpu.AddressMode.clamp_to_edge,
        )

    def _create_render_pipeline(self, format: str) -> None:
        shader_source = """
        struct RenderUniforms {
            rect: vec4<f32>,
            transform: vec4<f32>, // x: zoom, y: pan_x, z: pan_y, w: LUT grid size
            filt: vec4<f32>       // x: image pixels per screen pixel
        };
        @group(0) @binding(1) var<uniform> params: RenderUniforms;

        struct VertexOutput {
            @builtin(position) pos: vec4<f32>,
            @location(0) uv: vec2<f32>,
        };

        @vertex
        fn vs_main(@builtin(vertex_index) in_vertex_index: u32) -> VertexOutput {
            var positions = array<vec2<f32>, 4>(
                vec2<f32>(-1.0, 1.0), vec2<f32>(1.0, 1.0),
                vec2<f32>(-1.0, -1.0), vec2<f32>(1.0, -1.0)
            );
            var uvs = array<vec2<f32>, 4>(
                vec2<f32>(0.0, 0.0), vec2<f32>(1.0, 0.0),
                vec2<f32>(0.0, 1.0), vec2<f32>(1.0, 1.0)
            );

            let ndc_pos = positions[in_vertex_index];
            let zoom = params.transform.x;
            let pan = params.transform.yz;

            // 1. Fit to baseline (Centered)
            let base_pos = vec2<f32>(
                (ndc_pos.x + 1.0) * 0.5 * params.rect.z + params.rect.x,
                (ndc_pos.y - 1.0) * 0.5 * params.rect.w + params.rect.y
            );

            // 2. Zoom and Pan relative to center of viewport
            let final_pos = base_pos * zoom + vec2<f32>(pan.x, -pan.y) * 2.0;

            var out: VertexOutput;
            out.pos = vec4<f32>(final_pos, 0.0, 1.0);
            out.uv = uvs[in_vertex_index];
            return out;
        }

        @group(0) @binding(0) var tex: texture_2d<f32>;
        @group(0) @binding(2) var lut_tex: texture_3d<f32>;
        @group(0) @binding(3) var lut_samp: sampler;

        // Working-space → display-profile LUT grid size, uploaded per LUT: the soft
        // proof uses a finer grid than the plain display transform.
        fn lut_coord(v: f32, n: f32) -> f32 {
            // Map a [0,1] value to the texture coord at the matching texel center.
            return (0.5 + clamp(v, 0.0, 1.0) * (n - 1.0)) / n;
        }

        fn cubic(v: f32) -> f32 {
            let a = 0.5;
            let x = abs(v);
            if (x < 1.0) {
                return 1.5 * x * x * x - 2.5 * x * x + 1.0;
            } else if (x < 2.0) {
                return -0.5 * x * x * x + 2.5 * x * x - 4.0 * x + 2.0;
            }
            return 0.0;
        }

        // Minification path. Bicubic reads a 4x4 window of a much denser grid, so it
        // is no more correct than bilinear there and costs four times the taps.
        fn textureSampleBilinear(uv: vec2<f32>) -> vec4<f32> {
            let dims = textureDimensions(tex);
            let fdims = vec2<f32>(f32(dims.x), f32(dims.y));
            let pixel = uv * fdims - 0.5;
            let ipos = floor(pixel);
            let fpos = fract(pixel);

            var col = vec4<f32>(0.0);
            for (var y = 0; y <= 1; y++) {
                for (var x = 0; x <= 1; x++) {
                    let coord = clamp(vec2<i32>(ipos + vec2<f32>(f32(x), f32(y))), vec2<i32>(0), vec2<i32>(dims) - 1);
                    let wx = select(1.0 - fpos.x, fpos.x, x == 1);
                    let wy = select(1.0 - fpos.y, fpos.y, y == 1);
                    col += textureLoad(tex, coord, 0) * (wx * wy);
                }
            }
            return col;
        }

        fn textureSampleBicubic(uv: vec2<f32>) -> vec4<f32> {
            let dims = textureDimensions(tex);
            let fdims = vec2<f32>(f32(dims.x), f32(dims.y));

            let pixel = uv * fdims - 0.5;
            let ipos = floor(pixel);
            let fpos = fract(pixel);

            var col = vec4<f32>(0.0);

            for (var y = -1; y <= 2; y++) {
                for (var x = -1; x <= 2; x++) {
                    let offset = vec2<f32>(f32(x), f32(y));
                    let coord = vec2<i32>(ipos + offset);

                    let c = clamp(coord, vec2<i32>(0), vec2<i32>(dims) - 1);

                    let weight = cubic(f32(x) - fpos.x) * cubic(f32(y) - fpos.y);
                    col += textureLoad(tex, c, 0) * weight;
                }
            }
            return col;
        }

        @fragment
        fn fs_main(in: VertexOutput) -> @location(0) vec4<f32> {
            // filt.x >= 1 = magnifying, the only regime the extra taps buy anything.
            // Must be if/else: assigning one then overwriting runs both.
            var col: vec4<f32>;
            if (params.filt.x >= 1.0) {
                col = textureSampleBicubic(in.uv);
            } else {
                col = textureSampleBilinear(in.uv);
            }
            let n = params.transform.w;
            let coord = vec3<f32>(lut_coord(col.r, n), lut_coord(col.g, n), lut_coord(col.b, n));
            let mapped = textureSampleLevel(lut_tex, lut_samp, coord, 0.0).rgb;
            return vec4<f32>(mapped, col.a);
        }
        """
        shader = self.device.create_shader_module(code=shader_source)
        self.bind_group_layout = self.device.create_bind_group_layout(
            entries=[
                {
                    "binding": 0,
                    "visibility": wgpu.ShaderStage.FRAGMENT,
                    "texture": {
                        "sample_type": wgpu.TextureSampleType.unfilterable_float,
                        "view_dimension": wgpu.TextureViewDimension.d2,
                    },
                },
                {
                    "binding": 1,
                    "visibility": wgpu.ShaderStage.VERTEX | wgpu.ShaderStage.FRAGMENT,
                    "buffer": {
                        "type": wgpu.BufferBindingType.uniform,
                        "min_binding_size": 48,
                    },
                },
                {
                    "binding": 2,
                    "visibility": wgpu.ShaderStage.FRAGMENT,
                    "texture": {
                        "sample_type": wgpu.TextureSampleType.float,
                        "view_dimension": wgpu.TextureViewDimension.d3,
                    },
                },
                {
                    "binding": 3,
                    "visibility": wgpu.ShaderStage.FRAGMENT,
                    "sampler": {"type": wgpu.SamplerBindingType.filtering},
                },
            ]
        )
        self.render_pipeline = self.device.create_render_pipeline(
            layout=self.device.create_pipeline_layout(bind_group_layouts=[self.bind_group_layout]),
            vertex={"module": shader, "entry_point": "vs_main"},
            primitive={
                "topology": wgpu.PrimitiveTopology.triangle_strip,
                "strip_index_format": wgpu.IndexFormat.uint32,
            },
            fragment={
                "module": shader,
                "entry_point": "fs_main",
                "targets": [{"format": format}],
            },
        )

    def encode(
        self,
        enc: Any,
        current_tex: Any,
        view: Any,
        image_size: tuple[int, int],
        *,
        zoom: float = 1.0,
        pan_x: float = 0.0,
        pan_y: float = 0.0,
        margin: float = 0.0,
        background: tuple[float, float, float] = (0.0, 0.0, 0.0),
        skip_stale: bool = False,
    ) -> None:
        pass_enc = enc.begin_render_pass(
            color_attachments=[
                {
                    "view": current_tex.create_view(),
                    "load_op": wgpu.LoadOp.clear,
                    "store_op": wgpu.StoreOp.store,
                    "clear_value": (*background, 1),
                }
            ]
        )

        if view:
            ww, wh = float(current_tex.width), float(current_tex.height)
            iw, ih = float(image_size[0]), float(image_size[1])

            margin_px = 2.0 * margin
            r = min(max(1.0, ww - margin_px) / iw, max(1.0, wh - margin_px) / ih)
            nw, nh = iw * r, ih * r

            nx = (ww - nw) / 2.0
            ny = (wh - nh) / 2.0

            self.device.queue.write_buffer(
                self.uniform_buffer,
                0,
                struct.pack(
                    "ffffffffffff",
                    (nx / ww) * 2.0 - 1.0,
                    1.0 - (ny / wh) * 2.0,
                    (nw / ww) * 2.0,
                    (nh / wh) * 2.0,
                    zoom,
                    pan_x,
                    pan_y,
                    float(self._lut_n),
                    # Screen pixels per image pixel: r fits the image, zoom scales it.
                    r * zoom,
                    0.0,
                    0.0,
                    0.0,
                ),
            )

            try:
                bind_group = self.device.create_bind_group(
                    layout=self.bind_group_layout,
                    entries=[
                        {"binding": 0, "resource": view},
                        {
                            "binding": 1,
                            "resource": {
                                "buffer": self.uniform_buffer,
                                "offset": 0,
                                "size": 48,
                            },
                        },
                        {"binding": 2, "resource": self.lut_view},
                        {"binding": 3, "resource": self.lut_sampler},
                    ],
                )
            except (RuntimeError, wgpu.GPUError) as exc:
                if not skip_stale:
                    raise
                # A resize can retire the view before the canvas receives its replacement.
                logger.debug("stale texture view during draw: %s", exc)
                bind_group = None

            if bind_group is not None:
                pass_enc.set_pipeline(self.render_pipeline)
                pass_enc.set_bind_group(0, bind_group)
                pass_enc.draw(4, 1, 0, 0)

        pass_enc.end()
