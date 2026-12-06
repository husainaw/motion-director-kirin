# Motion Director Kirin

Edisi **Huawei Kirin / Maleoon GPU & Android/Termux** dari **Motion Director** — skill produksi *programmatic motion graphics* untuk **Google Antigravity** (tetap kompatibel lintas platform dengan macOS/Windows/Linux).

Rencanakan *shot list* di atas *beat grid*, bangun animasi deterministik berbasis kode, render langsung dengan akselerasi **Vulkan GPU (`Maleoon 920A` + `libplacebo` GLSL 450 + `overlay_vulkan`)** dan **MediaCodec Hardware VPU (`h264_mediacodec -ndk_async 1 -g <fps>`)**, lalu verifikasi setiap hasil secara objektif menggunakan tool inspeksi Python + FFmpeg.

---

## Apa yang Baru di `motion-director-kirin`

- **Smart Kirin Hardware Prober & Pipe Builder (`scripts/hw_encode.py`)**
  - Prioritas auto-deteksi khusus Kirin/Android/HarmonyOS dengan live probe: **`h264_mediacodec`** (`-ndk_async 1 -g <fps>`) → `h264_videotoolbox` → `h264_nvenc` → `h264_mf` (Hardware MFT) → fallback CPU `libx264`.
  - Otomatis menyertakan flag **`-ndk_async 1 -g <fps>`** agar MediaCodec VPU Huawei Kirin selalu meletakkan keyframe IDR di frame 0 dan tidak memotong ~1 detik pembuka.
  - Deteksi live GPU **Vulkan + `libplacebo`** (`probe_vulkan_gpu()` — memverifikasi GPU fisik seperti **Maleoon 920A** dan menolak renderer software `llvmpipe`/`swiftshader`) serta enumerasi filter Vulkan (`libplacebo`, `overlay_vulkan`, `scale_vulkan`, `blend_vulkan`, `xfade_vulkan`, `gblur_vulkan`, `chromaber_vulkan`, `color_vulkan`).
  - Auto-resolver font sistem HarmonyOS/Android/Termux (`HarmonyOS_Sans.ttf`, `NotoSerif-Bold.ttf`, `DroidSansMono.ttf`, `DejaVuSans-Bold.ttf`) dan cek kesiapan auto-export `/storage/emulated/0/Download/`.
- **Maleoon Vulkan GPU Motion Compositor (`scripts/vulkan_canvas.py`)**
  - **`VulkanShotRenderer` (Pure Maleoon Vulkan GPU — tercepat):** Merender tipografi/artwork vektor sekali lewat Pillow, lalu menjalankan gerak kamera 2.5D subpixel (`zoom_in`, `zoom_out`, `pan_right`, `pan_left`, `beat_punch`), shader GLSL 450 `libplacebo` (glow radial sinkron beat, vignette sinematik, film grain anti-banding per-frame, beat chromatic aberration), dan `overlay_vulkan` HUD langsung di GPU Maleoon → `h264_mediacodec`.
  - **`KirinCompositor` + `VulkanFramePipe` (Hybrid Frame-by-Frame):** Animasi multi-layer deterministik (`t = f / fps`) dengan konversi **BT.709 RGB → NV12** tervektorisasi (hemat 50% bandwidth pipe dibanding RGB24) yang langsung masuk ke post-FX GLSL Vulkan Maleoon + `h264_mediacodec`.
- **Multi-Engine Voice-Over & Single-Copy Android Auto-Export**
  - Mendukung `edge_vo.py` (gratis + exact `WordBoundary` timings), `gemini_tts.py`, dan `eleven.py`.
  - `master.py` memastering audio 2-pass ke **-14.0 LUFS** (`<= -1.0 dBTP`, `-c:v copy`) dan menyalin tepat 1 file bersih ke `/storage/emulated/0/Download/` tanpa duplikat galeri.
- **Template Aturan Global Kirin (`examples/global-GEMINI.md`)**
  - Siap disalin ke `~/.gemini/config/GEMINI.md` agar semua workspace di perangkat Huawei Kirin Anda otomatis memakai default Vulkan Maleoon + MediaCodec VPU.

---

## Benchmark Terverifikasi (Huawei Kirin · Maleoon 920A · Termux)

Diuji langsung pada **Maleoon 920A (Vulkan 1.3.275, `libplacebo v7.387.0`, heap 11G)** + **`h264_mediacodec`**:

| Mode (`vulkan_canvas.py --selftest`) | Resolusi & FPS | GPU / Encoder | Waktu Total | Render FPS |
| :--- | :--- | :--- | :--- | :--- |
| **`VulkanShotRenderer`** (Pure Vulkan + GLSL 450 + `overlay_vulkan`) | `1920x1080` @ 60 fps (120f) | Maleoon 920A + `h264_mediacodec` | **3,75 dtk** | **32,0 fps** |
| **`KirinCompositor` + `VulkanFramePipe`** (NV12 pipe + Vulkan FX) | `1920x1080` @ 30 fps (60f) | Maleoon 920A + `h264_mediacodec` | **9,70 dtk** | **6,2 fps** |

---

## Prasyarat & Instalasi (Termux · Huawei Kirin)

1. Pasang paket Termux yang dibutuhkan (`vulkan-loader-android` menghubungkan driver Vulkan Maleoon bawaan perangkat):
   ```bash
   pkg install -y ffmpeg python python-numpy vulkan-loader-android
   python -m pip install pillow edge-tts
   ```
2. Clone ke folder skill global Antigravity:
   ```bash
   git clone https://github.com/husainaw/motion-director-kirin.git ~/.gemini/config/skills/motion-director-kirin
   ```
3. *(Opsional)* Aktifkan aturan GPU Kirin secara global untuk semua proyek:
   ```bash
   cp ~/.gemini/config/skills/motion-director-kirin/examples/global-GEMINI.md ~/.gemini/config/GEMINI.md
   ```
4. Panggil langsung di Antigravity dengan `/motion-director-kirin`.

---

## Verifikasi Cepat

```bash
# 1. Cek GPU Maleoon Vulkan, filter libplacebo/overlay_vulkan, h264_mediacodec, dan font HarmonyOS/Android
python3 scripts/hw_encode.py --gpu-info

# 2. Jalankan benchmark live 1080p Vulkan GPU + MediaCodec VPU
python3 scripts/vulkan_canvas.py --selftest

# 3. Jalankan seluruh suite pengujian otomatis (struktur skill + GPU + audio/video review tools)
python3 tests/test_tools.py
```

---

## Alur Produksi 6 Fase

1. **Phase 0 · Brief & Voice-Over Intake** — Kunci rasio (`16:9` / `9:16`), CFR (`30`/`60` fps), sistem visual, sumber audio, dan engine VO.
2. **Phase 1 · Sound First & Beat Grid** — `beat_grid.py` + `edge_vo.py` / `gemini_tts.py` / `eleven.py`.
3. **Phase 2 · Shot List on the Beat Grid** — `work/shot_list.json` deterministik mengikuti beat/kata.
4. **Phase 3 · Build & Kirin Maleoon GPU Render** — `vulkan_canvas.py` (`VulkanShotRenderer` / `KirinCompositor` + `VulkanFramePipe`) & `hw_encode.py` (`h264_mediacodec -ndk_async 1 -g <fps>`).
5. **Phase 4 · Objective Self-Review** — `sheet.py` (contact sheet 0,25 dtk), `hit_strip.py` (strip frame hit/beat), `loudness.py` (EBU R128), `align_check.py` (drift dalam milidetik).
6. **Phase 5 · Master & Ship** — `master.py` (`-14.0 LUFS`, `<= -1.0 dBTP`, `-c:v copy` + auto-export 1 salinan ke `/storage/emulated/0/Download/`).
