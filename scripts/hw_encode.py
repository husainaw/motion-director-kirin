#!/usr/bin/env python3
"""hw_encode.py — Motion Director Kirin Edition Hardware Prober & FFmpeg Pipe Builder.

Optimized for Huawei Kirin SoCs with Maleoon GPU (Vulkan libplacebo + GLSL shaders +
overlay_vulkan / scale_vulkan) and Android/HarmonyOS MediaCodec Hardware VPU
(`h264_mediacodec -ndk_async 1 -g <fps>`), while keeping full cross-platform fallback
(VideoToolbox, NVENC, Windows Hardware MFT, CPU libx264).

Zero external Python dependencies (Python 3 stdlib + FFmpeg only).
Can be invoked as a CLI (`python3 scripts/hw_encode.py --gpu-info --json`)
or imported directly by render scripts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


# Kirin / Android / HarmonyOS first priority order before desktop & CPU fallbacks.
CANDIDATE_ENCODERS: list[dict] = [
    {
        "name": "h264_mediacodec",
        "platform": "Android / HarmonyOS Kirin MediaCodec Hardware VPU",
        "is_hardware": True,
        "preferred_pix_fmt": "yuv420p",
    },
    {
        "name": "h264_videotoolbox",
        "platform": "macOS VideoToolbox Hardware Encoder",
        "is_hardware": True,
        "preferred_pix_fmt": "yuv420p",
    },
    {
        "name": "h264_nvenc",
        "platform": "NVIDIA NVENC Hardware GPU (Direct)",
        "is_hardware": True,
        "preferred_pix_fmt": "yuv420p",
    },
    {
        "name": "h264_mf",
        "platform": "Windows MediaFoundation Hardware GPU MFT",
        "is_hardware": True,
        "preferred_pix_fmt": "nv12",
    },
    {
        "name": "libx264",
        "platform": "CPU Software H.264 (Universal Fallback)",
        "is_hardware": False,
        "preferred_pix_fmt": "yuv420p",
    },
]

VULKAN_INTEREST_FILTERS: tuple[str, ...] = (
    "libplacebo",
    "overlay_vulkan",
    "scale_vulkan",
    "blend_vulkan",
    "xfade_vulkan",
    "gblur_vulkan",
    "chromaber_vulkan",
    "color_vulkan",
)

# Android / HarmonyOS / Termux / Linux / macOS / Windows font fallback candidates
FONT_ROLE_CANDIDATES: dict[str, list[str]] = {
    "sans_bold": [
        "/system/fonts/HarmonyOS_Sans.ttf",
        "/system/fonts/DroidSans-Bold.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/system/fonts/Roboto-Bold.ttf",
        "/system/fonts/Roboto-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ],
    "sans_regular": [
        "/system/fonts/HarmonyOS_Sans.ttf",
        "/system/fonts/Roboto-Regular.ttf",
        "/system/fonts/DroidSans.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ],
    "sans_condensed": [
        "/system/fonts/HarmonyOS_Sans_Condensed.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSansCondensed-Bold.ttf",
        "/system/fonts/HarmonyOS_Sans.ttf",
        "/system/fonts/Roboto-Regular.ttf",
    ],
    "serif_bold": [
        "/system/fonts/NotoSerif-Bold.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "C:/Windows/Fonts/georgiab.ttf",
    ],
    "serif_regular": [
        "/system/fonts/NotoSerif-Regular.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "C:/Windows/Fonts/georgia.ttf",
    ],
    "mono": [
        "/system/fonts/DroidSansMono.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSansMono-Bold.ttf",
        "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSansMono.ttf",
        "/system/fonts/CutiveMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "C:/Windows/Fonts/consolab.ttf",
    ],
}


def _ffmpeg_bin() -> str:
    env_bin = os.environ.get("MOTION_DIRECTOR_FFMPEG", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("Required binary 'ffmpeg' not found in PATH.")
    return path


def _available_encoder_names(ffmpeg: str) -> set[str]:
    proc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    names: set[str] = set()
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0].startswith("V"):
            names.add(parts[1])
    return names


def _available_filter_names(ffmpeg: str) -> set[str]:
    proc = subprocess.run([ffmpeg, "-hide_banner", "-filters"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    names: set[str] = set()
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and len(parts[0]) <= 3 and all(c in ".TSC" for c in parts[0]):
            names.add(parts[1])
    return names


def _mf_quality_from_crf(crf: int) -> int:
    return max(60, min(95, 118 - 2 * int(crf)))


def _probe_encoder_works(ffmpeg: str, encoder: str) -> tuple[bool, str]:
    """Run a tiny 0.2s live encode test to guarantee the driver/hardware actually works."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_mp4 = Path(tmpdir) / "probe.mp4"
        log_level = "info" if encoder == "h264_mf" else "error"
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-v", log_level,
            "-f", "lavfi",
            "-i", "color=c=0x0E1117:s=640x360:r=30:d=0.2",
        ]
        if encoder == "libx264":
            cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p"]
        elif encoder == "h264_mediacodec":
            # Critical Kirin MediaCodec flags: -ndk_async 1 + -g 30 guarantees IDR at frame 0
            cmd += ["-c:v", "h264_mediacodec", "-ndk_async", "1", "-g", "30", "-b:v", "4M", "-pix_fmt", "yuv420p"]
        elif encoder == "h264_mf":
            cmd += [
                "-pix_fmt", "nv12",
                "-c:v", "h264_mf",
                "-hw_encoding", "true",
                "-rate_control", "quality",
                "-quality", "80",
                "-b:v", "6M",
            ]
        else:
            cmd += ["-c:v", encoder, "-b:v", "4M", "-pix_fmt", "yuv420p"]

        cmd += ["-movflags", "+faststart", str(out_mp4)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        stderr = proc.stderr.decode("utf-8", "replace")
        ok = proc.returncode == 0 and out_mp4.exists() and out_mp4.stat().st_size > 100

        if encoder == "h264_mf":
            m = re.search(r"MFT name:\s*'([^']+)'", stderr)
            mft_name = m.group(1) if m else ""
            if not ok or "microsoft" in mft_name.lower() or not mft_name:
                return False, mft_name or "software MFT rejected"
            return True, mft_name

        return ok, ("ok" if ok else (stderr.strip().splitlines()[0] if stderr.strip() else "probe failed"))


def probe_vulkan_gpu(ffmpeg: str | None = None) -> dict:
    """Detect whether FFmpeg Vulkan + libplacebo runs on a real physical GPU
    (e.g. Huawei Maleoon 920A on Kirin SoCs). Rejects llvmpipe / lavapipe / swiftshader.
    """
    ff = ffmpeg or _ffmpeg_bin()
    avail_filters = _available_filter_names(ff)
    vulkan_filters = [name for name in VULKAN_INTEREST_FILTERS if name in avail_filters]

    if "libplacebo" not in avail_filters:
        return {
            "available": False,
            "device_name": None,
            "api_version": None,
            "libplacebo_version": None,
            "filters": vulkan_filters,
            "reason": "libplacebo filter not compiled into FFmpeg",
        }

    proc = subprocess.run(
        [
            ff,
            "-hide_banner",
            "-loglevel", "verbose",
            "-init_hw_device", "vulkan=vk:0",
            "-filter_hw_device", "vk",
            "-f", "lavfi",
            "-i", "color=c=black:s=256x256:d=0.1:r=30",
            "-vf", "format=nv12,hwupload,libplacebo=w=256:h=256:upscaler=bilinear:downscaler=bilinear,hwdownload,format=nv12",
            "-f", "null",
            "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stderr = proc.stderr.decode("utf-8", "replace")
    if proc.returncode != 0:
        first_err = next((ln.strip() for ln in stderr.splitlines() if "error" in ln.lower() or "failed" in ln.lower()), "vulkan probe failed")
        return {
            "available": False,
            "device_name": None,
            "api_version": None,
            "libplacebo_version": None,
            "filters": vulkan_filters,
            "reason": first_err,
        }

    m_dev = re.search(r"Using device:\s*(.+)", stderr)
    device_name = m_dev.group(1).strip() if m_dev else "Vulkan GPU"
    m_api = re.search(r"API version:\s*([0-9.]+)", stderr)
    api_version = m_api.group(1).strip() if m_api else None
    m_pl = re.search(r"Initialized libplacebo\s+(v[^\s(]+)", stderr)
    pl_version = m_pl.group(1).strip() if m_pl else None
    m_heap = re.search(r"0:\s*flags\s+0x[0-9a-fA-F]+\s+size\s+([0-9.]+[MGK])", stderr)
    heap_size = m_heap.group(1).strip() if m_heap else None

    lowered = (device_name + "\n" + stderr).lower()
    if any(sw in device_name.lower() for sw in ("llvmpipe", "lavapipe", "swiftshader", "software")) or re.search(
        r"device 0 selected:.*\(software\)", lowered
    ):
        return {
            "available": False,
            "device_name": device_name,
            "api_version": api_version,
            "libplacebo_version": pl_version,
            "heap_size": heap_size,
            "filters": vulkan_filters,
            "reason": f"software Vulkan renderer rejected ({device_name})",
        }

    return {
        "available": True,
        "device_name": device_name,
        "api_version": api_version,
        "libplacebo_version": pl_version,
        "heap_size": heap_size,
        "filters": vulkan_filters,
        "reason": "ok",
    }


def resolve_system_font(role: str = "sans_bold") -> str | None:
    """Return the best existing system font path for the given typographic role."""
    candidates = FONT_ROLE_CANDIDATES.get(role, FONT_ROLE_CANDIDATES["sans_bold"])
    for path_str in candidates:
        if Path(path_str).exists():
            return path_str
    return None


def detect_android_fonts() -> dict[str, str | None]:
    """Return resolved font paths for all standard Motion Director typographic roles."""
    return {role: resolve_system_font(role) for role in FONT_ROLE_CANDIDATES}


def video_encoder_args(encoder: str, bitrate: str = "10M", crf: int = 18, fps: int = 30) -> list[str]:
    """Return delivery-safe FFmpeg video encoding args for the selected H.264 encoder."""
    if encoder == "h264_mediacodec":
        return [
            "-c:v", "h264_mediacodec",
            "-ndk_async", "1",
            "-g", str(max(1, int(fps))),
            "-b:v", bitrate,
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_videotoolbox":
        return [
            "-c:v", "h264_videotoolbox",
            "-b:v", bitrate,
            "-profile:v", "high",
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_nvenc":
        return [
            "-c:v", "h264_nvenc",
            "-preset", "p5",
            "-cq", str(crf),
            "-b:v", "0",
            "-pix_fmt", "yuv420p",
        ]
    if encoder == "h264_mf":
        return [
            "-c:v", "h264_mf",
            "-hw_encoding", "true",
            "-rate_control", "quality",
            "-quality", str(_mf_quality_from_crf(crf)),
            "-b:v", bitrate,
            "-pix_fmt", "nv12",
        ]
    return [
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", str(crf),
        "-pix_fmt", "yuv420p",
    ]


def detect_best_h264_encoder(prefer_hw: bool = True, bitrate: str = "10M", crf: int = 18, fps: int = 30) -> dict:
    """Detect and verify the fastest working H.264 encoder on this device."""
    ffmpeg = _ffmpeg_bin()
    avail = _available_encoder_names(ffmpeg)
    tested: list[dict] = []

    candidates = CANDIDATE_ENCODERS if prefer_hw else [CANDIDATE_ENCODERS[-1]]
    for cand in candidates:
        name = cand["name"]
        if name not in avail:
            tested.append({"encoder": name, "available": False, "works": False, "detail": "not compiled"})
            continue
        ok, detail = _probe_encoder_works(ffmpeg, name)
        tested.append({"encoder": name, "available": True, "works": ok, "detail": detail})
        if ok:
            platform_label = cand["platform"]
            if name == "h264_mf" and detail:
                platform_label = f"{platform_label} ({detail})"
            return {
                "encoder": name,
                "is_hardware": cand["is_hardware"],
                "platform": platform_label,
                "preferred_pix_fmt": cand["preferred_pix_fmt"],
                "video_args": video_encoder_args(name, bitrate=bitrate, crf=crf, fps=fps),
                "ffmpeg_bin": ffmpeg,
                "tested": tested,
            }

    raise RuntimeError("No working H.264 encoder found in FFmpeg.")


def detect_gpu_capabilities(prefer_hw: bool = True, bitrate: str = "10M", crf: int = 18, fps: int = 30) -> dict:
    """Return full Kirin/Maleoon Vulkan GPU + MediaCodec VPU + Android/Termux profile."""
    enc = detect_best_h264_encoder(prefer_hw=prefer_hw, bitrate=bitrate, crf=crf, fps=fps)
    vulkan = probe_vulkan_gpu(enc["ffmpeg_bin"]) if prefer_hw else {"available": False, "reason": "skipped (--cpu-only)"}
    downloads_dir = Path.home() / "storage" / "downloads"
    return {
        **enc,
        "vulkan_gpu": vulkan,
        "fonts": detect_android_fonts(),
        "termux_downloads_ready": downloads_dir.exists() and downloads_dir.is_dir(),
        "termux_media_scan": shutil.which("termux-media-scan") is not None,
    }


def _ffmpeg_filter_escape(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


def build_ffmpeg_pipe_cmd(
    width: int,
    height: int,
    fps: int,
    out_mp4: Path,
    audio_path: Path | None = None,
    prefer_hw: bool = True,
    bitrate: str = "10M",
    crf: int = 18,
    audio_bitrate: str = "192k",
    input_pix_fmt: str = "rgb24",
    vulkan_scale_to: tuple[int, int] | None = None,
    libplacebo_shader: Path | None = None,
    use_vulkan: bool = True,
) -> tuple[list[str], dict]:
    """Build a delivery-grade rawvideo (rgb24 or nv12) -> CFR H.264 MP4 FFmpeg command.

    When `use_vulkan=True` and a physical Vulkan GPU (e.g. Huawei Maleoon 920A) is detected,
    optional `vulkan_scale_to` and/or `libplacebo_shader` (GLSL 450 vignette/glow/grain) run
    directly on the GPU inside the same FFmpeg pipe before `h264_mediacodec` encodes the stream.
    """
    ffmpeg = _ffmpeg_bin()
    hw_info = detect_best_h264_encoder(prefer_hw=prefer_hw, bitrate=bitrate, crf=crf, fps=fps)

    want_vulkan_fx = use_vulkan and prefer_hw and (vulkan_scale_to is not None or libplacebo_shader is not None)
    vulkan_info = probe_vulkan_gpu(ffmpeg) if want_vulkan_fx else {"available": False}
    vulkan_active = bool(want_vulkan_fx and vulkan_info.get("available"))

    cmd = [ffmpeg, "-y", "-hide_banner", "-v", "error"]
    if vulkan_active:
        cmd += ["-init_hw_device", "vulkan=vk:0", "-filter_hw_device", "vk"]

    cmd += [
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", input_pix_fmt,
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "-",
    ]
    if audio_path is not None:
        cmd += ["-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-map", "0:v:0"]

    out_fmt = hw_info.get("preferred_pix_fmt", "yuv420p")
    target_w, target_h = vulkan_scale_to if vulkan_scale_to is not None else (width, height)

    if vulkan_active:
        pl_opts = [
            f"w={target_w}",
            f"h={target_h}",
            "upscaler=bilinear",
            "downscaler=bilinear",
            "dithering=ordered_fixed",
        ]
        if libplacebo_shader is not None:
            pl_opts.append(f"custom_shader_path='{_ffmpeg_filter_escape(libplacebo_shader)}'")
        vf = f"format=nv12,hwupload,libplacebo={':'.join(pl_opts)},hwdownload,format=nv12,format={out_fmt}"
        cmd += ["-vf", vf]
    elif vulkan_scale_to is not None and (target_w != width or target_h != height):
        cmd += ["-vf", f"scale={target_w}:{target_h}:flags=lanczos,format={out_fmt}"]

    cmd += hw_info["video_args"]
    cmd += ["-r", str(fps), "-fps_mode", "cfr"]

    if audio_path is not None:
        cmd += ["-c:a", "aac", "-b:a", audio_bitrate, "-ar", "48000", "-shortest"]

    cmd += ["-movflags", "+faststart", str(out_mp4)]
    hw_info["vulkan_gpu"] = vulkan_info
    hw_info["vulkan_fx_active"] = vulkan_active
    return cmd, hw_info


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Detect Huawei Kirin / Maleoon Vulkan GPU, hardware H.264 MediaCodec encoder, and Android/Termux fonts."
    )
    parser.add_argument("--cpu-only", action="store_true", help="Skip hardware probes and use CPU libx264")
    parser.add_argument("--bitrate", type=str, default="10M", help="Target bitrate for hardware encoders (default: 10M)")
    parser.add_argument("--crf", type=int, default=18, help="CRF/quality target for fallback encoders (default: 18)")
    parser.add_argument("--fps", type=int, default=30, help="Target FPS for MediaCodec GOP keyframe interval (default: 30)")
    parser.add_argument("--gpu-info", action="store_true", help="Include Maleoon Vulkan GPU, libplacebo filters, Android fonts, and Termux export status")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    try:
        if args.gpu_info:
            info = detect_gpu_capabilities(prefer_hw=not args.cpu_only, bitrate=args.bitrate, crf=args.crf, fps=args.fps)
        else:
            info = detect_best_h264_encoder(prefer_hw=not args.cpu_only, bitrate=args.bitrate, crf=args.crf, fps=args.fps)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(info, indent=2))
    else:
        mode = "HARDWARE" if info["is_hardware"] else "CPU"
        print(f"Selected encoder : {info['encoder']} ({mode} — {info['platform']})")
        print(f"Preferred pix_fmt: {info['preferred_pix_fmt']}")
        print(f"FFmpeg args      : {' '.join(info['video_args'])}")
        if args.gpu_info:
            vk = info.get("vulkan_gpu", {})
            if vk.get("available"):
                print(
                    f"Vulkan GPU       : {vk.get('device_name')} "
                    f"(Vulkan {vk.get('api_version')}, libplacebo {vk.get('libplacebo_version')}, heap {vk.get('heap_size')})"
                )
                print(f"Vulkan filters   : {', '.join(vk.get('filters', []))}")
            else:
                print(f"Vulkan GPU       : Unavailable ({vk.get('reason')})")
            fonts = info.get("fonts", {})
            print(f"Sans Bold font   : {fonts.get('sans_bold')}")
            print(f"Serif Bold font  : {fonts.get('serif_bold')}")
            print(f"Mono font        : {fonts.get('mono')}")
            print(f"Termux Download  : {'Ready' if info.get('termux_downloads_ready') else 'Not linked'} (media-scan: {info.get('termux_media_scan')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
