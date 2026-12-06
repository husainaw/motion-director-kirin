# Guide 08 · Engine Selection Matrix (Kirin / Maleoon GPU Edition)

Pick the simplest deterministic engine that fits the brief and leverages the **Huawei Kirin Maleoon GPU + MediaCodec VPU** natively on Termux.

## Decision Matrix

| Video Type | Recommended Primary Engine | Why |
| :--- | :--- | :--- |
| **Beat-synced kinetic cards, 2.5D parallax promos, title stings, lyric/storytelling reels on Kirin/Termux** | **`scripts/vulkan_canvas.py` (`VulkanShotRenderer`)** | Zero-browser pure **Maleoon Vulkan GPU** pipeline (`libplacebo` subpixel camera zoom/pan/beat-punch + GLSL 450 beat-glow/vignette/grain shader + `overlay_vulkan`) encoded directly on **`h264_mediacodec`**. |
| **Multi-layer frame-by-frame kinetic typography, progress bars, data charts, custom Python/NumPy animation on Kirin/Termux** | **`scripts/vulkan_canvas.py` (`KirinCompositor` + `VulkanFramePipe`)** | Deterministic Python/Pillow/NumPy frame loop packing **BT.709 NV12** (50% less pipe bandwidth than RGB24) into Maleoon Vulkan `libplacebo` GLSL post-FX + **`h264_mediacodec`**. |
| **Logo stings, SVG vector morphs, editorial web promos (when headless Chromium is available)** | **HyperFrames + HTML/SVG + GSAP** | Razor-sharp vector/CSS control, instant GSAP timeline scrubbing (`tl.time(t)`), offline-safe deterministic capture. |
| **SaaS UI walkthroughs, parameterized / batch data videos, multi-scene React explainers** | **Remotion (React + TypeScript)** | Component reuse, typed props, built-in `<Sequence>`, `spring()`, `interpolate()`, and studio preview. |
| **Real 3D camera moves, product hardware, spatial geometry, WebGL shaders** | **Three.js + GSAP** | True PBR lighting, reflections, custom GLSL shaders, smooth 3D camera paths driven by `seekTo(t)`. |

## Mandatory Determinism & Hardware Contract (Every Engine)
Regardless of engine, your composition must satisfy three rules:
1. **Pure function of time:** Frame `f` at `fps` produces the exact same visual output on any machine (`t = f / fps`, and in `libplacebo` GLSL shaders `float t = float(frame) / FPS;`).
2. **Explicit readiness hook:** Fonts (`vulkan_canvas.resolve_font()` or `document.fonts.ready`), images, and assets finish loading before frame 0 captures.
3. **Kirin Hardware Delivery Codec:** Render final video as **H.264 (`yuv420p`, CFR `30` or `60` fps, `-fps_mode cfr`, `-movflags +faststart`)** using `scripts/hw_encode.py` (`detect_gpu_capabilities()` / `build_ffmpeg_pipe_cmd()`), which activates **`h264_mediacodec -ndk_async 1 -g <fps>`** on Huawei Kirin / Android / HarmonyOS and falls back cleanly to VideoToolbox, NVENC, Windows Hardware MFT, or `libx264` on desktop hosts.
