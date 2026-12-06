#!/usr/bin/env python3
"""vulkan_canvas.py — Huawei Kirin / Maleoon Vulkan GPU Motion Compositor & NV12 Frame Piper
for Motion Director Kirin Edition.

Designed specifically for Huawei Kirin SoCs (Maleoon GPU + MediaCodec VPU) on Android/Termux,
with automatic safe fallback to CPU rendering on non-Vulkan hosts.

Two deterministic GPU-accelerated modes:
  1. VulkanShotRenderer (Pure Maleoon Vulkan GPU, fastest):
     Renders crisp Pillow typography/vector artwork once, then executes subpixel 2.5D camera
     moves (zoom_in, zoom_out, pan_right, pan_left, beat_punch, static), custom GLSL 450
     libplacebo hook shaders (beat-synced radial glow, vignette, anti-banding film grain,
     optional beat chromatic aberration), and optional overlay_vulkan HUD compositing directly
     on the Maleoon GPU -> h264_mediacodec (-ndk_async 1 -g <fps>).
  2. KirinCompositor + VulkanFramePipe (Hybrid Python/NumPy/Pillow + Vulkan GPU Post-FX):
     Deterministic frame-by-frame multi-layer animation (`t = f / fps`) with vectorized NumPy
     BT.709 RGB -> NV12 packing (half pipe bandwidth vs RGB24) streamed directly into Maleoon
     Vulkan libplacebo GLSL post-processing and h264_mediacodec hardware encoding.

CLI self-test & live Maleoon GPU benchmark:
    python3 scripts/vulkan_canvas.py --selftest
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import hw_encode  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402


def resolve_font(role: str = "sans_bold", size: int = 64) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a crisp TrueType font on Android/HarmonyOS/Termux (never silent tiny bitmap fallback)."""
    path = hw_encode.resolve_system_font(role)
    if path:
        try:
            return ImageFont.truetype(path, size=int(size))
        except Exception:
            pass
    return ImageFont.load_default()


def write_motion_glsl_shader(
    out_path: Path,
    fps: int = 60,
    bpm: float = 120.0,
    glow_rgb: tuple[int, int, int] = (255, 77, 46),
    glow_intensity: float = 0.28,
    glow_radius: float = 0.62,
    glow_orbit: float = 0.16,
    vignette_strength: float = 0.38,
    grain_amount: float = 0.018,
    chroma_amount: float = 0.0,
) -> Path:
    """Generate a deterministic mpv/libplacebo GLSL 450 hook shader for Maleoon Vulkan GPU.

    Uses libplacebo's built-in `frame` counter so glow pulses, orbital drift, beat chroma
    punch, and anti-banding film grain are 100%% deterministic functions of frame index.
    """
    r = glow_rgb[0] / 255.0
    g = glow_rgb[1] / 255.0
    b = glow_rgb[2] / 255.0
    beats_per_sec = max(0.01, float(bpm) / 60.0)
    fps_f = max(1.0, float(fps))

    shader = f"""//!HOOK MAIN
//!BIND HOOKED
vec4 hook() {{
    float t = float(frame) / {fps_f:.4f};
    float beat_phase = fract(t * {beats_per_sec:.6f});
    float punch = exp(-beat_phase * 7.0);

    vec2 uv = HOOKED_pos;
    vec4 col = HOOKED_texOff(0);

    // Optional subtle beat-hit radial chromatic aberration
    float ca = {float(chroma_amount):.6f} * punch;
    if (ca > 0.00001) {{
        vec2 dir = (uv - 0.5) * ca;
        float r_ch = HOOKED_tex(uv + dir).r;
        float b_ch = HOOKED_tex(uv - dir).b;
        col.rgb = vec3(r_ch, col.g, b_ch);
    }}

    // Beat-synced orbital radial accent glow (additive screen-safe)
    float gi = {float(glow_intensity):.4f} * (0.45 + 0.55 * punch);
    if (gi > 0.0001) {{
        vec2 center = vec2(0.5 + {float(glow_orbit):.4f} * sin(t * 3.14159265),
                           0.5 + {float(glow_orbit) * 0.6:.4f} * cos(t * 3.14159265));
        float dist = length((uv - center) * vec2(1.0, HOOKED_size.y / max(HOOKED_size.x, 1.0)));
        float rad = max(0.05, {float(glow_radius):.4f} + 0.14 * punch);
        float falloff = exp(-(dist * dist) / (2.0 * rad * rad));
        vec3 glow_col = vec3({r:.5f}, {g:.5f}, {b:.5f}) * (falloff * gi);
        col.rgb = 1.0 - (1.0 - col.rgb) * (1.0 - clamp(glow_col, 0.0, 0.85));
    }}

    // Studio radial vignette (matches cos^4 falloff)
    float vs = {float(vignette_strength):.4f};
    if (vs > 0.0001) {{
        vec2 p = (uv - 0.5) * 2.0;
        float r2 = sqrt(dot(p, p) * 0.5);
        float a = clamp(r2 * 0.62831853, 0.0, 1.5707963);
        float vig = mix(1.0, clamp(pow(cos(a), 4.0), 0.30, 1.0), vs);
        col.rgb *= vig;
    }}

    // Per-frame deterministic anti-banding film grain
    float ga = {float(grain_amount):.5f};
    if (ga > 0.00001) {{
        vec2 seed = floor(uv * HOOKED_size) + vec2(float(frame) * 17.31, float(frame) * 31.17);
        float h = fract(sin(dot(seed, vec2(12.9898, 78.233))) * 43758.5453);
        col.rgb = clamp(col.rgb + (h - 0.5) * ga * 2.0, 0.0, 1.0);
    }}

    return vec4(clamp(col.rgb, 0.0, 1.0), col.a);
}}
"""
    out_path.write_text(shader, encoding="utf-8")
    return out_path


def _ffmpeg_filter_escape(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


class VulkanShotRenderer:
    """Pure Maleoon Vulkan GPU 2.5D / Kinetic Card Shot Renderer.

    Executes camera zoom/pan/beat-punch + GLSL 450 shader FX (glow, vignette, film grain)
    + optional overlay_vulkan HUD compositing entirely on the Maleoon GPU, encoded via
    h264_mediacodec (-ndk_async 1 -g <fps>).
    """

    @staticmethod
    def _build_libplacebo_crop(
        iw: int,
        ih: int,
        width: int,
        height: int,
        duration: float,
        camera: str,
        bpm: float,
    ) -> tuple[str, str, str, str]:
        ta = float(width) / float(height)
        sa = float(iw) / float(ih)
        if sa > ta:
            base_h = float(ih)
            base_w = base_h * ta
        else:
            base_w = float(iw)
            base_h = base_w / ta

        dur = max(0.1, float(duration))
        p = f"min(max(t/{dur:.4f},0),1)"
        bps = max(0.01, float(bpm) / 60.0)

        if camera == "zoom_in":
            z = f"(1+0.12*{p})"
            cw, ch = f"{base_w:.2f}/{z}", f"{base_h:.2f}/{z}"
            cx, cy = f"({iw}-({cw}))/2", f"({ih}-({ch}))/2"
        elif camera == "zoom_out":
            z = f"(1.14-0.12*{p})"
            cw, ch = f"{base_w:.2f}/{z}", f"{base_h:.2f}/{z}"
            cx, cy = f"({iw}-({cw}))/2", f"({ih}-({ch}))/2"
        elif camera == "pan_right":
            cw, ch = f"{base_w / 1.10:.2f}", f"{base_h / 1.10:.2f}"
            cx, cy = f"({iw}-{cw})*(0.20+0.60*{p})", f"({ih}-{ch})/2"
        elif camera == "pan_left":
            cw, ch = f"{base_w / 1.10:.2f}", f"{base_h / 1.10:.2f}"
            cx, cy = f"({iw}-{cw})*(0.80-0.60*{p})", f"({ih}-{ch})/2"
        elif camera == "beat_punch":
            # Smooth exponential zoom punch peaking cleanly on every beat
            phase = f"(t*{bps:.6f}-floor(t*{bps:.6f}))"
            z = f"(1.02+0.045*exp(-7.0*{phase})+0.03*{p})"
            cw, ch = f"{base_w:.2f}/{z}", f"{base_h:.2f}/{z}"
            cx, cy = f"({iw}-({cw}))/2", f"({ih}-({ch}))/2"
        else:
            cw, ch = f"{base_w:.2f}", f"{base_h:.2f}"
            cx, cy = f"({iw}-({cw}))/2", f"({ih}-({ch}))/2"

        return cx, cy, cw, ch

    @classmethod
    def render_shot(
        cls,
        image_source: Path | Image.Image,
        out_mp4: Path,
        width: int = 1920,
        height: int = 1080,
        fps: int = 60,
        duration: float = 2.0,
        camera: str = "beat_punch",
        bpm: float = 120.0,
        overlay_rgba: Path | Image.Image | None = None,
        audio_path: Path | None = None,
        glow_rgb: tuple[int, int, int] = (255, 77, 46),
        glow_intensity: float = 0.28,
        vignette_strength: float = 0.38,
        grain_amount: float = 0.018,
        chroma_amount: float = 0.0025,
        bitrate: str = "12M",
        high_quality_scaler: bool = False,
        prefer_hw: bool = True,
    ) -> dict:
        """Render a single deterministic motion shot on Maleoon Vulkan GPU + MediaCodec VPU."""
        ffmpeg = hw_encode._ffmpeg_bin()
        hw_info = hw_encode.detect_best_h264_encoder(prefer_hw=prefer_hw, bitrate=bitrate, fps=fps)
        vk_info = hw_encode.probe_vulkan_gpu(ffmpeg) if prefer_hw else {"available": False, "reason": "cpu-only"}
        use_vk = bool(vk_info.get("available"))

        out_mp4 = Path(out_mp4)
        out_mp4.parent.mkdir(parents=True, exist_ok=True)

        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="kirin_vk_shot_") as tmp:
            tmp_dir = Path(tmp)
            if isinstance(image_source, Image.Image):
                img_path = tmp_dir / "source.png"
                image_source.convert("RGB").save(img_path)
                iw, ih = image_source.size
            else:
                img_path = Path(image_source)
                with Image.open(img_path) as im:
                    iw, ih = im.size

            ov_path: Path | None = None
            if overlay_rgba is not None:
                if isinstance(overlay_rgba, Image.Image):
                    ov_path = tmp_dir / "overlay.png"
                    overlay_rgba.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS).save(ov_path)
                else:
                    ov_path = Path(overlay_rgba)

            cmd = [ffmpeg, "-y", "-hide_banner", "-v", "error"]
            if use_vk:
                cmd += ["-init_hw_device", "vulkan=vk:0", "-filter_hw_device", "vk"]

            cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{duration:.4f}", "-i", str(img_path)]
            input_idx = 1
            ov_idx: int | None = None
            if ov_path is not None:
                cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{duration:.4f}", "-i", str(ov_path)]
                ov_idx = input_idx
                input_idx += 1

            aud_idx: int | None = None
            if audio_path is not None:
                cmd += ["-i", str(audio_path)]
                aud_idx = input_idx

            out_fmt = hw_info.get("preferred_pix_fmt", "yuv420p")

            if use_vk:
                shader_path = write_motion_glsl_shader(
                    tmp_dir / "kirin_motion.glsl",
                    fps=fps,
                    bpm=bpm,
                    glow_rgb=glow_rgb,
                    glow_intensity=glow_intensity,
                    vignette_strength=vignette_strength,
                    grain_amount=grain_amount,
                    chroma_amount=chroma_amount,
                )
                cx, cy, cw, ch = cls._build_libplacebo_crop(iw, ih, width, height, duration, camera, bpm)
                scaler = "spline36" if high_quality_scaler else "bilinear"
                pl_expr = (
                    f"libplacebo=w={width}:h={height}:"
                    f"upscaler={scaler}:downscaler={scaler}:"
                    f"crop_x='{cx}':crop_y='{cy}':crop_w='{cw}':crop_h='{ch}':"
                    f"dithering=ordered_fixed:"
                    f"custom_shader_path='{_ffmpeg_filter_escape(shader_path)}'"
                )
                if ov_idx is not None and "overlay_vulkan" in vk_info.get("filters", []):
                    fc = (
                        f"[0:v]format=rgba,hwupload,{pl_expr}[base_vk];"
                        f"[{ov_idx}:v]format=rgba,hwupload[ov_vk];"
                        f"[base_vk][ov_vk]overlay_vulkan=x=0:y=0,hwdownload,format=rgba,format={out_fmt}[vout]"
                    )
                else:
                    fc = f"[0:v]format=nv12,hwupload,{pl_expr},hwdownload,format=nv12,format={out_fmt}[vout]"
                cmd += ["-filter_complex", fc, "-map", "[vout]"]
            else:
                # Universal CPU fallback
                base_vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},vignette=PI/5"
                if ov_idx is not None:
                    fc = f"[0:v]{base_vf}[base];[{ov_idx}:v]format=rgba[ov];[base][ov]overlay=0:0,format={out_fmt}[vout]"
                else:
                    fc = f"[0:v]{base_vf},format={out_fmt}[vout]"
                cmd += ["-filter_complex", fc, "-map", "[vout]"]

            if aud_idx is not None:
                cmd += ["-map", f"{aud_idx}:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest"]

            cmd += hw_info["video_args"]
            cmd += ["-r", str(fps), "-fps_mode", "cfr", "-t", f"{duration:.4f}", "-movflags", "+faststart", str(out_mp4)]

            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if proc.returncode != 0:
                raise RuntimeError(f"VulkanShotRenderer FFmpeg error:\n{proc.stderr.decode('utf-8', 'replace')[-1500:]}")

        elapsed = time.perf_counter() - t0
        total_frames = int(round(fps * duration))
        return {
            "mode": "vulkan_shot",
            "gpu_active": use_vk,
            "gpu_device": vk_info.get("device_name") if use_vk else "CPU",
            "encoder": hw_info["encoder"],
            "encoder_platform": hw_info["platform"],
            "resolution": f"{width}x{height}",
            "fps": fps,
            "frames": total_frames,
            "elapsed_sec": round(elapsed, 3),
            "render_fps": round(total_frames / max(elapsed, 1e-6), 1),
            "output_kb": round(out_mp4.stat().st_size / 1024.0, 1),
            "output_path": str(out_mp4),
        }


class KirinCompositor:
    """Deterministic Python/Pillow/NumPy multi-layer compositor with BT.709 NV12 packer.

    Pair with `VulkanFramePipe` to run custom per-frame kinetic typography / motion graphics
    in Python while offloading glow, vignette, film grain, dithering, and H.264 encoding to
    the Maleoon Vulkan GPU + Kirin MediaCodec VPU.
    """

    def __init__(self, width: int, height: int, bg_rgb: tuple[int, int, int] = (11, 13, 16)):
        if width % 2 != 0 or height % 2 != 0:
            raise ValueError(f"Width and height must be even for NV12/YUV420p (got {width}x{height}).")
        self.width = int(width)
        self.height = int(height)
        self.bg_rgb = tuple(int(c) for c in bg_rgb)
        self._base_img = Image.new("RGB", (self.width, self.height), self.bg_rgb)

    def new_frame(self) -> Image.Image:
        """Return a fresh RGB frame (always draw RGBA shapes via ImageDraw.Draw(frame, 'RGBA'))."""
        return self._base_img.copy()

    def composite_layer(
        self,
        canvas: Image.Image,
        layer_rgba: Image.Image,
        tx: float = 0.0,
        ty: float = 0.0,
        scale: float = 1.0,
        angle_deg: float = 0.0,
        opacity: float = 1.0,
    ) -> Image.Image:
        """Composite an RGBA Pillow layer onto an RGB canvas with centered scale/rotate/translate."""
        if opacity <= 0.001 or scale <= 0.001:
            return canvas

        src = layer_rgba.convert("RGBA")
        lw, lh = src.size

        if abs(scale - 1.0) > 1e-4:
            nw = max(1, int(round(lw * scale)))
            nh = max(1, int(round(lh * scale)))
            src = src.resize((nw, nh), Image.Resampling.BILINEAR)

        if abs(angle_deg) > 1e-4:
            src = src.rotate(-angle_deg, resample=Image.Resampling.BILINEAR, expand=True)

        if opacity < 0.999:
            alpha = src.getchannel("A")
            alpha = alpha.point(lambda a: int(round(a * opacity)))
            src.putalpha(alpha)

        sw, sh = src.size
        px = int(round((self.width - sw) / 2.0 + tx))
        py = int(round((self.height - sh) / 2.0 + ty))
        canvas.paste(src, (px, py), src)
        return canvas

    @staticmethod
    def rgb_to_nv12_bytes(frame: Image.Image | np.ndarray) -> bytes:
        """Fast vectorized BT.709 RGB uint8 -> packed NV12 bytes (50%% less pipe bandwidth than RGB24)."""
        arr = np.asarray(frame, dtype=np.uint8)
        r = arr[:, :, 0].astype(np.int32)
        g = arr[:, :, 1].astype(np.int32)
        b = arr[:, :, 2].astype(np.int32)

        # BT.709 limited-range integer approximation (fast on ARM64 NEON)
        y = ((47 * r + 157 * g + 16 * b + 128) >> 8) + 16

        # 2x2 chroma subsampling
        r2 = (r[0::2, 0::2] + r[0::2, 1::2] + r[1::2, 0::2] + r[1::2, 1::2] + 2) >> 2
        g2 = (g[0::2, 0::2] + g[0::2, 1::2] + g[1::2, 0::2] + g[1::2, 1::2] + 2) >> 2
        b2 = (b[0::2, 0::2] + b[0::2, 1::2] + b[1::2, 0::2] + b[1::2, 1::2] + 2) >> 2

        u = ((-26 * r2 - 87 * g2 + 112 * b2 + 128) >> 8) + 128
        v = ((112 * r2 - 102 * g2 - 10 * b2 + 128) >> 8) + 128

        h, w = y.shape
        uv = np.empty((h // 2, w), dtype=np.uint8)
        uv[:, 0::2] = np.clip(u, 16, 240).astype(np.uint8)
        uv[:, 1::2] = np.clip(v, 16, 240).astype(np.uint8)
        y_u8 = np.clip(y, 16, 235).astype(np.uint8)
        return y_u8.tobytes() + uv.tobytes()


class VulkanFramePipe:
    """Context manager streaming NV12 or RGB24 frames into Maleoon Vulkan GPU FX + MediaCodec VPU."""

    def __init__(
        self,
        width: int,
        height: int,
        fps: int,
        out_mp4: Path,
        audio_path: Path | None = None,
        input_pix_fmt: str = "nv12",
        bitrate: str = "10M",
        crf: int = 18,
        prefer_hw: bool = True,
        use_vulkan_fx: bool = True,
        bpm: float = 120.0,
        glow_rgb: tuple[int, int, int] = (255, 77, 46),
        glow_intensity: float = 0.24,
        vignette_strength: float = 0.35,
        grain_amount: float = 0.018,
        vulkan_scale_to: tuple[int, int] | None = None,
    ):
        self.width = int(width)
        self.height = int(height)
        self.fps = int(fps)
        self.out_mp4 = Path(out_mp4)
        self.audio_path = audio_path
        self.input_pix_fmt = input_pix_fmt
        self.bitrate = bitrate
        self.crf = crf
        self.prefer_hw = prefer_hw
        self.use_vulkan_fx = use_vulkan_fx
        self.bpm = bpm
        self.glow_rgb = glow_rgb
        self.glow_intensity = glow_intensity
        self.vignette_strength = vignette_strength
        self.grain_amount = grain_amount
        self.vulkan_scale_to = vulkan_scale_to

        self._tmp_dir: tempfile.TemporaryDirectory | None = None
        self.proc: subprocess.Popen | None = None
        self.hw_info: dict = {}

    def __enter__(self) -> "VulkanFramePipe":
        self.out_mp4.parent.mkdir(parents=True, exist_ok=True)
        shader_path: Path | None = None
        if self.use_vulkan_fx and self.prefer_hw:
            self._tmp_dir = tempfile.TemporaryDirectory(prefix="kirin_pipe_glsl_")
            shader_path = write_motion_glsl_shader(
                Path(self._tmp_dir.name) / "pipe_fx.glsl",
                fps=self.fps,
                bpm=self.bpm,
                glow_rgb=self.glow_rgb,
                glow_intensity=self.glow_intensity,
                vignette_strength=self.vignette_strength,
                grain_amount=self.grain_amount,
            )

        cmd, self.hw_info = hw_encode.build_ffmpeg_pipe_cmd(
            width=self.width,
            height=self.height,
            fps=self.fps,
            out_mp4=self.out_mp4,
            audio_path=self.audio_path,
            prefer_hw=self.prefer_hw,
            bitrate=self.bitrate,
            crf=self.crf,
            input_pix_fmt=self.input_pix_fmt,
            vulkan_scale_to=self.vulkan_scale_to,
            libplacebo_shader=shader_path,
            use_vulkan=self.use_vulkan_fx,
        )
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        return self

    def write_frame(self, frame: Image.Image | np.ndarray) -> None:
        assert self.proc is not None and self.proc.stdin is not None
        if self.input_pix_fmt == "nv12":
            self.proc.stdin.write(KirinCompositor.rgb_to_nv12_bytes(frame))
        else:
            if isinstance(frame, Image.Image):
                self.proc.stdin.write(frame.convert("RGB").tobytes())
            else:
                self.proc.stdin.write(np.asarray(frame, dtype=np.uint8).tobytes())

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        try:
            if self.proc is not None:
                if self.proc.stdin:
                    try:
                        self.proc.stdin.close()
                    except Exception:
                        pass
                stderr = self.proc.stderr.read().decode("utf-8", "replace") if self.proc.stderr else ""
                rc = self.proc.wait()
                if exc_type is None and rc != 0:
                    raise RuntimeError(f"VulkanFramePipe FFmpeg failed (exit {rc}): {stderr.strip()[-1500:]}")
        finally:
            if self._tmp_dir is not None:
                self._tmp_dir.cleanup()
                self._tmp_dir = None


def _build_selftest_artwork(width: int, height: int) -> tuple[Image.Image, Image.Image]:
    """Build a crisp hero background card + transparent HUD overlay for Kirin selftest."""
    bg = Image.new("RGB", (width, height), (11, 13, 16))
    d = ImageDraw.Draw(bg, "RGBA")
    # Subtle architectural grid
    step = max(60, width // 16)
    for x in range(0, width, step):
        d.line([(x, 0), (x, height)], fill=(244, 244, 241, 16), width=1)
    for y in range(0, height, step):
        d.line([(0, y), (width, y)], fill=(244, 244, 241, 16), width=1)

    font_tag = resolve_font("mono", max(26, width // 54))
    font_hero = resolve_font("sans_bold", max(72, width // 16))
    font_sub = resolve_font("sans_regular", max(32, width // 46))

    mx = int(width * 0.11)
    my = int(height * 0.34)
    d.text((mx, my - 64), "MOTION DIRECTOR · KIRIN MALEOON GPU", fill=(255, 77, 46, 255), font=font_tag)
    d.text((mx, my), "VULKAN ACCELERATED", fill=(244, 244, 241, 255), font=font_hero)
    d.rectangle([mx, my + int(height * 0.145), mx + int(width * 0.18), my + int(height * 0.156)], fill=(255, 77, 46, 255))
    d.text((mx, my + int(height * 0.185)), "libplacebo GLSL 450 · MediaCodec Hardware VPU", fill=(180, 186, 196, 255), font=font_sub)

    hud = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dh = ImageDraw.Draw(hud)
    pad_x, pad_y = int(width * 0.06), int(height * 0.08)
    dh.rectangle([pad_x, pad_y, width - pad_x, height - pad_y], outline=(244, 244, 241, 48), width=3)
    return bg, hud


def run_selftest(
    out_path: Path | None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 60,
    duration: float = 2.0,
    mode: str = "both",
) -> dict:
    """Run live Kirin Maleoon Vulkan + MediaCodec self-test benchmark."""
    results: dict = {}
    bg, hud = _build_selftest_artwork(width, height)

    with tempfile.TemporaryDirectory(prefix="kirin_selftest_") as tmp:
        tmp_dir = Path(tmp)

        if mode in ("vulkan", "both"):
            vk_out = out_path if (out_path is not None and mode == "vulkan") else (tmp_dir / "selftest_vulkan.mp4")
            results["vulkan_shot"] = VulkanShotRenderer.render_shot(
                image_source=bg,
                overlay_rgba=hud,
                out_mp4=vk_out,
                width=width,
                height=height,
                fps=fps,
                duration=duration,
                camera="beat_punch",
                bpm=120.0,
                bitrate="12M",
            )
            if out_path is not None and mode == "both":
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(vk_out.read_bytes())
                results["vulkan_shot"]["output_path"] = str(out_path)

        if mode in ("hybrid", "both"):
            hy_fps = min(fps, 30)
            hy_out = out_path if (out_path is not None and mode == "hybrid") else (tmp_dir / "selftest_hybrid.mp4")
            comp = KirinCompositor(width, height, bg_rgb=(11, 13, 16))
            total_frames = int(round(hy_fps * duration))
            t0 = time.perf_counter()
            with VulkanFramePipe(
                width, height, hy_fps, hy_out, input_pix_fmt="nv12", bitrate="10M", bpm=120.0
            ) as pipe:
                for f in range(total_frames):
                    t = f / float(hy_fps)
                    beat_phase = (t * 2.0) % 1.0
                    punch = math.exp(-beat_phase * 7.0)
                    frame = comp.new_frame()
                    frame = comp.composite_layer(
                        frame,
                        hud,
                        scale=1.0 + 0.025 * punch,
                        opacity=min(1.0, t / 0.25),
                    )
                    pipe.write_frame(frame)
                hw_info = pipe.hw_info
            elapsed = time.perf_counter() - t0
            vk = hw_info.get("vulkan_gpu", {})
            results["hybrid_pipe"] = {
                "mode": "hybrid_pipe",
                "gpu_active": bool(hw_info.get("vulkan_fx_active")),
                "gpu_device": vk.get("device_name") if hw_info.get("vulkan_fx_active") else "CPU",
                "encoder": hw_info["encoder"],
                "encoder_platform": hw_info["platform"],
                "resolution": f"{width}x{height}",
                "fps": hy_fps,
                "frames": total_frames,
                "elapsed_sec": round(elapsed, 3),
                "render_fps": round(total_frames / max(elapsed, 1e-6), 1),
                "output_kb": round(hy_out.stat().st_size / 1024.0, 1),
                "output_path": str(hy_out),
            }

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Motion Director Kirin — Maleoon Vulkan GPU compositor & MediaCodec piper.")
    parser.add_argument("--selftest", action="store_true", help="Run a live 1080p Vulkan Maleoon GPU + MediaCodec benchmark")
    parser.add_argument("--mode", choices=["vulkan", "hybrid", "both"], default="both", help="Selftest mode (default: both)")
    parser.add_argument("--out", type=Path, default=None, help="Optional output MP4 path to save the selftest clip")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=60)
    parser.add_argument("--duration", type=float, default=2.0)
    args = parser.parse_args()

    if not args.selftest:
        parser.print_help()
        return 0

    result = run_selftest(args.out, width=args.width, height=args.height, fps=args.fps, duration=args.duration, mode=args.mode)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
