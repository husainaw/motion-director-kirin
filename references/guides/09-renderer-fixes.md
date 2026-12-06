# Guide 09 · Renderer Fixes & Troubleshooting (Kirin / Maleoon / Termux)

Known failure modes on Huawei Kirin / Maleoon GPU / Android Termux and web renderers, with exact fixes.

## 1. Kirin `h264_mediacodec` Drops First ~1 Second or Missing Frame 0 IDR
- **Symptom:** Video exported with plain `-c:v h264_mediacodec` freezes or clips the opening ~0.5–1.0s on Huawei Kirin VPU.
- **Fix:** Always pass **`-ndk_async 1 -g <fps>`** (e.g. `-g 30` for 30 fps, `-g 60` for 60 fps) so MediaCodec uses asynchronous NDK buffer draining and places an IDR keyframe cleanly at frame 0. `scripts/hw_encode.py` enforces this automatically.

## 2. `overlay_vulkan` Fails with `Mismatching sw formats!`
- **Symptom:** FFmpeg exits with `Invalid argument` / `Mismatching sw formats!` when combining a `libplacebo` NV12 base stream with an RGBA overlay on Maleoon Vulkan.
- **Fix:** Both streams entering `overlay_vulkan` must share the **same Vulkan sw format (`rgba`)**:
  ```bash
  [0:v]format=rgba,hwupload,libplacebo=...[base_vk];
  [1:v]format=rgba,hwupload[ov_vk];
  [base_vk][ov_vk]overlay_vulkan=x=0:y=0,hwdownload,format=rgba,format=yuv420p[vout]
  ```
  When no RGBA overlay is needed, keep the faster `nv12` path (`format=nv12,hwupload,libplacebo=...,hwdownload,format=nv12,format=yuv420p`).

## 3. Maleoon Vulkan GPU Not Detected on Termux (Falls Back to CPU / `llvmpipe`)
- **Symptom:** `hw_encode.py --gpu-info` reports Vulkan unavailable or `llvmpipe (software rejected)`.
- **Fix:** Install Termux's Android Vulkan bridge so FFmpeg loads Huawei's native driver (`/vendor/lib64/hw/vulkan.hvgr_v300.so`):
  ```bash
  pkg install -y vulkan-loader-android ffmpeg python python-numpy
  ```
  Then verify with `python3 scripts/hw_encode.py --gpu-info` — it should report `Maleoon 920A` (or your physical SoC GPU).

## 4. Audio Drift (`align_check.py` > 15 ms)
- **Symptom:** Music cuts feel slightly late or early in the final MP4 even though timestamps in code match `beat_grid.json`.
- **Root Causes & Fixes:**
  1. **MP3/AAC priming delay (~21–47ms):** Always convert source audio to **48 kHz WAV** before editing/muxing.
  2. **Variable Frame Rate (VFR) capture:** Never screen-record in real time. Encode with `-r 30` (or `-r 60`) and `-fps_mode cfr` (avoid deprecated `-vsync cfr` on FFmpeg 7+).
  3. **Wrong `-ss` placement:** Put `-ss` *after* `-i` (or decode to WAV first) for sample-accurate trimming.

## 5. Black Video or Odd-Dimension Errors on Mobile / Social Platforms
- **Symptom:** Encoder fails or video shows black in Gallery/Instagram/QuickTime.
- **Fix:** Ensure even width and height (`1920x1080`, `1080x1920`) and always output `-pix_fmt yuv420p -movflags +faststart`.

## 6. Banding in Dark Gradients on `h264_mediacodec`
- **Symptom:** Concentric rings appear in dark background vignettes after H.264 compression.
- **Fix:** Use `vulkan_canvas.py`'s GLSL 450 `libplacebo` hook shader with `grain_amount=0.018` + `dithering=ordered_fixed`, and encode at `-b:v 10M`–`14M`.

## 7. Pillow Alpha Blending & Termux Performance Rules
- **Pillow Alpha Blending Rule:** Keep the frame canvas in `RGB` mode when calling `ImageDraw.Draw(img, "RGBA")` so translucent polygons/shadows/glows alpha-blend properly (calling `ImageDraw.Draw` on an `RGBA` image overwrites alpha instead of compositing).
- **Pipe NV12 Instead of RGB24:** `KirinCompositor.rgb_to_nv12_bytes()` cuts raw pipe bandwidth in half (`1.5 B/px` vs `3.0 B/px`) on Termux pipes.
- **Direct FFmpeg Pipe Over `multiprocessing.Pool`:** Avoid large IPC pickling bottlenecks on Android `/dev/shm` by streaming directly to FFmpeg `stdin` or offloading full shots to `VulkanShotRenderer`.
- **Gallery Duplicate Prevention:** Keep working renders inside the project folder and let `master.py` copy exactly 1 final mastered MP4 into `~/storage/downloads` (`/storage/emulated/0/Download/`).
