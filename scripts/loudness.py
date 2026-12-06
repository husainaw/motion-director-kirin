#!/usr/bin/env python3
"""loudness.py — Measure Integrated LUFS, True Peak (dBTP), LRA, and optional voice-over-bed separation.

Zero external Python dependencies (Python 3 stdlib + FFmpeg only).
Exit codes: 0 = PASS, 2 = CHECK_FAILED (out of target thresholds), 1 = ERROR.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def require_bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required binary '{name}' not found in PATH.")
    return path


def measure_file(media_path: Path, target_i: float = -14.0, target_tp: float = -1.0, target_lra: float = 11.0) -> dict:
    ffmpeg = require_bin("ffmpeg")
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
        raise RuntimeError(f"FFmpeg loudnorm measurement failed for {media_path}: {stderr.strip()}")

    # Extract the JSON block emitted by loudnorm at the end of stderr
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr, flags=re.DOTALL)
    if not matches:
        raise RuntimeError(f"Could not parse loudnorm JSON output for {media_path}. Does the file have an audio stream?")
    raw = json.loads(matches[-1])

    def to_float(val: str) -> float | None:
        try:
            f = float(val)
            return None if (f == float("-inf") or f == float("inf")) else round(f, 2)
        except (TypeError, ValueError):
            return None

    return {
        "file": str(media_path),
        "integrated_lufs": to_float(raw.get("input_i")),
        "true_peak_dbtp": to_float(raw.get("input_tp")),
        "lra_lu": to_float(raw.get("input_lra")),
        "threshold_lufs": to_float(raw.get("input_thresh")),
        "target_offset": to_float(raw.get("target_offset")),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Measure LUFS loudness, true peaks, and optional voice-to-music separation."
    )
    parser.add_argument("input", type=Path, help="Primary audio or video file to measure")
    parser.add_argument("--voice", type=Path, help="Optional isolated voice/narration stem to check voice-lead")
    parser.add_argument("--bed", type=Path, help="Optional music/SFX bed stem to compare against --voice")
    parser.add_argument("--target-lufs", type=float, default=-14.0, help="Target Integrated LUFS (default: -14.0)")
    parser.add_argument("--tolerance", type=float, default=1.5, help="Allowed LUFS deviation for PASS (default: 1.5)")
    parser.add_argument("--max-tp", type=float, default=-1.0, help="Maximum allowed True Peak dBTP (default: -1.0)")
    parser.add_argument("--check", action="store_true", help="Return exit code 2 if thresholds are not met")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"Error: file not found: {args.input}", file=sys.stderr)
        return 1

    try:
        main_m = measure_file(args.input, target_i=args.target_lufs, target_tp=args.max_tp)
        issues: list[str] = []

        lufs = main_m["integrated_lufs"]
        tp = main_m["true_peak_dbtp"]
        if lufs is None:
            issues.append("Audio appears completely silent (-inf LUFS).")
        elif abs(lufs - args.target_lufs) > args.tolerance:
            issues.append(
                f"Integrated loudness {lufs} LUFS is outside target {args.target_lufs} ± {args.tolerance} LUFS."
            )
        if tp is not None and tp > args.max_tp + 0.05:
            issues.append(f"True peak {tp} dBTP exceeds ceiling {args.max_tp} dBTP.")

        result: dict = {
            "primary": main_m,
            "targets": {
                "integrated_lufs": args.target_lufs,
                "tolerance_lu": args.tolerance,
                "max_true_peak_dbtp": args.max_tp,
            },
        }

        if args.voice and args.bed:
            if not args.voice.exists() or not args.bed.exists():
                raise RuntimeError("Both --voice and --bed files must exist when comparing mix separation.")
            vm = measure_file(args.voice)
            bm = measure_file(args.bed)
            delta = None
            if vm["integrated_lufs"] is not None and bm["integrated_lufs"] is not None:
                delta = round(vm["integrated_lufs"] - bm["integrated_lufs"], 2)
                if delta < 6.0:
                    issues.append(f"Voice lead is only +{delta} LU over bed (target: +6.0 to +12.0 LU).")
                elif delta > 16.0:
                    issues.append(f"Voice lead is +{delta} LU over bed (bed may be too quiet; target +6 to +12 LU).")
            result["mix_separation"] = {
                "voice": vm,
                "bed": bm,
                "voice_over_bed_lu": delta,
                "target_range_lu": [6.0, 12.0],
            }

        result["status"] = "PASS" if not issues else "FAIL"
        result["issues"] = issues

        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(
                f"[{result['status']}] {args.input.name}: "
                f"I={lufs} LUFS | TP={tp} dBTP | LRA={main_m['lra_lu']} LU"
            )
            if "mix_separation" in result:
                print(f"  Voice over bed: {result['mix_separation']['voice_over_bed_lu']} LU")
            for iss in issues:
                print(f"  - {iss}")

        if args.check and issues:
            return 2
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
