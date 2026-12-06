# Global Hardware & Vulkan GPU Rendering Rules (Huawei Kirin · Maleoon 920A · Termux)

Apply these rules across **all workspaces, projects, and skills** whenever rendering videos, animations, motion graphics, or GPU-acceleratable FFmpeg workloads on this Huawei Kirin / Termux device.

## Device GPU & VPU Profile
- **GPU:** Huawei Maleoon 920A (integrated, Vulkan 1.3 via `vulkan-loader-android`, `libplacebo` + GLSL 450 SPIR-V compiler).
- **Hardware Video Encoder:** Android/HarmonyOS MediaCodec VPU (`h264_mediacodec`).

## 1. Hardware H.264 Video Encoding (Always Prefer MediaCodec VPU Over CPU `libx264`)
- Never default to CPU `libx264` for video rendering or transcoding unless explicitly requested (`--cpu-only`) or hardware probing fails.
- Use `~/.gemini/config/skills/motion-director-kirin/scripts/hw_encode.py` (`detect_gpu_capabilities()` / `build_ffmpeg_pipe_cmd()`) or pass Kirin-safe MediaCodec flags directly in FFmpeg:
  ```bash
  -c:v h264_mediacodec -ndk_async 1 -g 30 -b:v 10M -pix_fmt yuv420p -fps_mode cfr -movflags +faststart
  ```
  *(Always include `-ndk_async 1 -g <fps>` so Kirin's VPU places an IDR keyframe cleanly on frame 0 and never drops the opening 1 second.)*

## 2. Maleoon Vulkan GPU Filters (`libplacebo`, `overlay_vulkan`, `scale_vulkan`)
- Always verify physical Vulkan GPU activation (`Maleoon 920A`, rejecting `llvmpipe`/`swiftshader`) and offload scaling, 2.5D camera zoom/pan/beat-punch, glow, vignette, film grain, and dithering onto Maleoon GPU:
  ```bash
  -init_hw_device vulkan=vk:0 -filter_hw_device vk -vf "format=nv12,hwupload,libplacebo=w=1920:h=1080:upscaler=bilinear:downscaler=bilinear:dithering=ordered_fixed,hwdownload,format=nv12,format=yuv420p"
  ```
- When using `overlay_vulkan` with a transparent PNG HUD/texture, upload **both** streams as `format=rgba,hwupload` to avoid `Mismatching sw formats!`.

## 3. Kirin Motion Compositor (`vulkan_canvas.py`)
- Reuse `~/.gemini/config/skills/motion-director-kirin/scripts/vulkan_canvas.py`:
  - `VulkanShotRenderer` for pure Maleoon GPU 2.5D/kinetic shots with GLSL 450 shaders.
  - `KirinCompositor` + `VulkanFramePipe` for frame-by-frame Python/Pillow/NumPy animations piped as packed **BT.709 NV12** into Maleoon Vulkan GPU post-FX + `h264_mediacodec`.

## 4. Android / HarmonyOS System Fonts & Single-Copy Gallery Export
- Never fall back to Pillow's tiny default bitmap font. Always resolve fonts via `vulkan_canvas.resolve_font()` (`/system/fonts/HarmonyOS_Sans.ttf`, `/system/fonts/NotoSerif-Bold.ttf`, `/system/fonts/DroidSansMono.ttf`, `$PREFIX/share/fonts/TTF/DejaVuSans-Bold.ttf`).
- Master final deliverables with `scripts/master.py` (`-14.0 LUFS`, `<= -1.0 dBTP`, `-c:v copy`) so exactly 1 clean final copy is exported to `/storage/emulated/0/Download/`.
