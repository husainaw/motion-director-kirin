#!/usr/bin/env python3
"""master.py — Two-pass EBU R128 audio mastering to -14.0 LUFS / <= -1.0 dBTP with untouched video (-c:v copy).

Zero external Python dependencies (Python 3 stdlib + FFmpeg/FFprobe only).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def require_bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required binary '{name}' not found in PATH.")
    return path


def has_video_stream(media_path: Path) -> bool:
    ffprobe = require_bin("ffprobe")
    cmd = [
        ffprobe,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_type",
        "-of", "csv=p=0",
        str(media_path),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return b"video" in proc.stdout


def measure_loudnorm(ffmpeg: str, media_path: Path, target_i: float, target_tp: float, target_lra: float) -> dict:
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-nostats",
        "-i", str(media_path),
        "-vn",
        "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:print_format=json",
        "-f", "null",
        "-",
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stderr = proc.stderr.decode("utf-8", "replace")
    if proc.returncode != 0:
        raise RuntimeError(f"Pass-1 measurement failed: {stderr.strip()}")
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, flags=re.DOTALL)
    if not matches:
        raise RuntimeError("Could not extract loudnorm JSON stats. Does the file contain an audio track?")
    return json.loads(matches[-1])


def export_to_device_storage(output_path: Path, export_name: str | None = None) -> list[str]:
    """Auto-copy final mastered video to Android/Termux Download folder (1 copy, no duplicates)."""
    resolved = output_path.resolve()
    tmp_root = Path(tempfile.gettempdir()).resolve()
    # Avoid polluting device Download/Gallery during temporary test runs
    if str(resolved).startswith(str(tmp_root) + "/") or str(resolved).startswith("/tmp/"):
        return []

    filename = export_name or output_path.name
    folder = Path.home() / "storage" / "downloads"
    if not folder.exists() or not folder.is_dir():
        return []

    dest = folder / filename
    exported: list[str] = []
    try:
        if dest.resolve() == resolved:
            exported.append(str(dest))
        else:
            shutil.copy2(output_path, dest)
            exported.append(str(dest))
    except Exception:
        return []

    scanner = shutil.which("termux-media-scan")
    if scanner:
        subprocess.run([scanner, *exported], stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    return exported


def master_media(
    input_path: Path,
    output_path: Path,
    target_i: float,
    target_tp: float,
    target_lra: float,
    audio_bitrate: str,
    export_device: bool = True,
    export_name: str | None = None,
) -> dict:
    ffmpeg = require_bin("ffmpeg")
    if input_path.resolve() == output_path.resolve():
        raise RuntimeError("Output path must differ from input path.")

    before = measure_loudnorm(ffmpeg, input_path, target_i, target_tp, target_lra)
    if str(before.get("input_i")) in ("-inf", "inf", "nan"):
        raise RuntimeError("Input audio is completely silent; cannot master.")

    # Choose linear mode only when pure linear gain fits beneath the true-peak ceiling;
    # otherwise apply transparent gain staging + lookahead alimiter before final loudnorm
    # so even short high-crest percussive tracks hit -14 LUFS cleanly with TP <= -1.0 dBTP.
    measured_i = float(before["input_i"])
    measured_tp = float(before["input_tp"])
    gain_needed_db = target_i - measured_i
    projected_tp = measured_tp + gain_needed_db
    use_linear = projected_tp <= (target_tp - 0.15)
    mode = "linear" if use_linear else "limited"

    # Slightly tighter internal ceiling (-0.15 dB margin) accounts for AAC inter-sample true-peak overshoot
    ceiling_db = target_tp - 0.15
    ceiling_lin = round(10.0 ** (ceiling_db / 20.0), 4)

    if use_linear:
        af = (
            f"loudnorm=I={target_i}:TP={ceiling_db:.2f}:LRA={target_lra}:"
            f"measured_I={before['input_i']}:measured_LRA={before['input_lra']}:"
            f"measured_TP={before['input_tp']}:measured_thresh={before['input_thresh']}:"
            f"offset={before['target_offset']}:linear=true:print_format=summary"
        )
    else:
        # Stage 1: lift into lookahead true-peak limiter to tame spiky transients, then re-measure and apply exact gain
        pre_chain = f"volume={gain_needed_db:.2f}dB,alimiter=limit={ceiling_lin}:attack=3:release=50:level=false"
        probe_cmd = [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i", str(input_path),
            "-vn",
            "-af", f"{pre_chain},loudnorm=I={target_i}:TP={ceiling_db:.2f}:LRA={target_lra}:print_format=json",
            "-f", "null",
            "-",
        ]
        p_probe = subprocess.run(probe_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p_err = p_probe.stderr.decode("utf-8", "replace")
        p_matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", p_err, flags=re.DOTALL)
        if p_probe.returncode == 0 and p_matches:
            mid = json.loads(p_matches[-1])
            trim_db = target_i - float(mid["input_i"])
            af = (
                f"{pre_chain},volume={trim_db:.2f}dB,"
                f"alimiter=limit={ceiling_lin}:attack=2:release=40:level=false"
            )
        else:
            af = pre_chain

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with_video = has_video_stream(input_path)

    cmd = [ffmpeg, "-y", "-v", "error", "-i", str(input_path)]
    if with_video:
        cmd.extend(["-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy"])
    else:
        cmd.extend(["-map", "0:a:0"])

    ext = output_path.suffix.lower()
    if ext == ".wav":
        cmd.extend(["-af", af, "-ar", "48000", "-c:a", "pcm_s16le"])
    else:
        cmd.extend(["-af", af, "-ar", "48000", "-c:a", "aac", "-b:a", audio_bitrate])
        if with_video and ext in (".mp4", ".mov", ".m4v"):
            cmd.extend(["-movflags", "+faststart"])

    cmd.append(str(output_path))
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0 or not output_path.exists():
        raise RuntimeError(f"Pass-2 mastering failed: {proc.stderr.decode('utf-8', 'replace').strip()}")

    after = measure_loudnorm(ffmpeg, output_path, target_i, target_tp, target_lra)
    exported_to: list[str] = []
    if with_video and export_device and ext in (".mp4", ".mov", ".m4v"):
        exported_to = export_to_device_storage(output_path, export_name=export_name)

    return {
        "input": str(input_path),
        "output": str(output_path),
        "mode": mode,
        "video_stream_copied": with_video,
        "exported_to": exported_to,
        "targets": {"integrated_lufs": target_i, "true_peak_dbtp": target_tp, "lra_lu": target_lra},
        "before": {
            "integrated_lufs": round(float(before["input_i"]), 2),
            "true_peak_dbtp": round(float(before["input_tp"]), 2),
            "lra_lu": round(float(before["input_lra"]), 2),
        },
        "after": {
            "integrated_lufs": round(float(after["input_i"]), 2),
            "true_peak_dbtp": round(float(after["input_tp"]), 2),
            "lra_lu": round(float(after["input_lra"]), 2),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Two-pass master audio to -14 LUFS and <= -1 dBTP while keeping video stream untouched."
    )
    parser.add_argument("input", type=Path, help="Input video or audio file")
    parser.add_argument("--out", type=Path, required=True, help="Output mastered file path")
    parser.add_argument("--lufs", type=float, default=-14.0, help="Target Integrated LUFS (default: -14.0)")
    parser.add_argument("--tp", type=float, default=-1.0, help="Maximum True Peak dBTP (default: -1.0)")
    parser.add_argument("--lra", type=float, default=11.0, help="Target Loudness Range LU (default: 11.0)")
    parser.add_argument("--bitrate", type=str, default="192k", help="Output AAC audio bitrate (default: 192k)")
    parser.add_argument("--export-name", type=str, help="Optional filename when exporting to device Download folder")
    parser.add_argument("--no-device-export", action="store_true", help="Skip auto-copying final MP4 to device Download folder")
    parser.add_argument("--json", action="store_true", help="Print JSON summary to stdout")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"Error: file not found: {args.input}", file=sys.stderr)
        return 1

    try:
        res = master_media(
            input_path=args.input,
            output_path=args.out,
            target_i=args.lufs,
            target_tp=args.tp,
            target_lra=args.lra,
            audio_bitrate=args.bitrate,
            export_device=not args.no_device_export,
            export_name=args.export_name,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            b, a = res["before"], res["after"]
            print(
                f"Mastered: {res['output']} (video copied={res['video_stream_copied']})\n"
                f"  Before: {b['integrated_lufs']} LUFS, TP {b['true_peak_dbtp']} dBTP\n"
                f"  After:  {a['integrated_lufs']} LUFS, TP {a['true_peak_dbtp']} dBTP"
            )
            if res.get("exported_to"):
                print("  Exported to device gallery/downloads:")
                for p in res["exported_to"]:
                    print(f"    - {p}")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
