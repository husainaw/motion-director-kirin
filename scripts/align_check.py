#!/usr/bin/env python3
"""align_check.py — Verify in milliseconds whether the music track drifted in the final rendered video.

Uses coarse-to-fine normalized cross-correlation over mono 8 kHz PCM decoded via FFmpeg.
Zero external Python dependencies (Python 3 stdlib + FFmpeg only).
Exit codes: 0 = PASS/WARN, 2 = FAIL (when --check is passed), 1 = ERROR.
"""

from __future__ import annotations

import argparse
import array
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path


SAMPLE_RATE = 8000  # 8 samples per millisecond -> 0.125 ms theoretical resolution


def require_bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required binary '{name}' not found in PATH.")
    return path


def decode_mono_pcm(media_path: Path, max_seconds: float) -> list[float]:
    ffmpeg = require_bin("ffmpeg")
    cmd = [
        ffmpeg,
        "-v", "error",
        "-i", str(media_path),
        "-vn",
        "-t", f"{max_seconds:.3f}",
        "-ac", "1",
        "-ar", str(SAMPLE_RATE),
        "-f", "s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg decode failed for {media_path}: {proc.stderr.decode('utf-8', 'replace').strip()}")
    raw = array.array("h")
    raw.frombytes(proc.stdout)
    if sys.byteorder != "little":
        raw.byteswap()
    if not raw:
        raise RuntimeError(f"No audio samples decoded from {media_path}.")
    return [s / 32768.0 for s in raw]


def normalized_corr(ref: list[float], target: list[float], ref_start: int, win_len: int, lag: int) -> float:
    """Compute normalized cross-correlation between ref[ref_start:ref_start+win_len]
    and target[ref_start+lag : ref_start+lag+win_len].
    Positive lag means target is DELAYED relative to ref.
    """
    t_start = ref_start + lag
    if t_start < 0:
        trim = -t_start
        r0 = ref_start + trim
        t0 = 0
        length = min(win_len - trim, len(ref) - r0, len(target))
    else:
        r0 = ref_start
        t0 = t_start
        length = min(win_len, len(ref) - r0, len(target) - t0)

    if length < int(0.25 * SAMPLE_RATE):
        return -1.0

    dot = 0.0
    e_ref = 0.0
    e_tgt = 0.0
    for i in range(length):
        a = ref[r0 + i]
        b = target[t0 + i]
        dot += a * b
        e_ref += a * a
        e_tgt += b * b

    denom = math.sqrt(e_ref * e_tgt)
    if denom <= 1e-12:
        return -1.0
    return dot / denom


def measure_alignment(
    ref_path: Path,
    video_path: Path,
    expected_offset_ms: float,
    max_search_ms: float,
    window_s: float,
) -> dict:
    # Decode enough audio to cover expected offset + search window + comparison window
    decode_sec = max(4.0, (abs(expected_offset_ms) + max_search_ms) / 1000.0 + window_s + 2.0)
    ref = decode_mono_pcm(ref_path, decode_sec)
    tgt = decode_mono_pcm(video_path, decode_sec)

    # Pick an active analysis window inside ref (skip leading near-silence if present)
    win_len = min(int(window_s * SAMPLE_RATE), len(ref), len(tgt))
    ref_start = 0
    for idx in range(0, max(1, len(ref) - win_len), int(0.1 * SAMPLE_RATE)):
        if abs(ref[idx]) > 0.02:
            ref_start = idx
            break
    # Ensure we leave headroom for negative lag search if possible
    expected_lag = int(round((expected_offset_ms / 1000.0) * SAMPLE_RATE))
    max_lag_delta = int(round((max_search_ms / 1000.0) * SAMPLE_RATE))
    if ref_start < max_lag_delta and len(ref) > win_len + max_lag_delta:
        ref_start = min(max_lag_delta, len(ref) - win_len)

    # Stage 1: Coarse search using 4x decimated envelope/signal (step = 8 samples = 1 ms on decimated or 4 samples)
    # Using decimation factor 4 (2 kHz effective) for fast coarse sweep over +/- max_search_ms
    dec = 4
    ref_c = ref[::dec]
    tgt_c = tgt[::dec]
    sr_c = SAMPLE_RATE // dec
    rs_c = ref_start // dec
    wl_c = max(int(0.5 * sr_c), min(win_len // dec, len(ref_c) - rs_c))
    exp_c = expected_lag // dec
    delta_c = max(1, max_lag_delta // dec)

    best_c_lag = exp_c
    best_c_corr = -2.0
    step_c = 2  # 1.0 ms coarse step at 2 kHz
    for lag_c in range(exp_c - delta_c, exp_c + delta_c + 1, step_c):
        c = normalized_corr(ref_c, tgt_c, rs_c, wl_c, lag_c)
        if c > best_c_corr:
            best_c_corr = c
            best_c_lag = lag_c

    # Stage 2: Fine 1-sample (0.125 ms) search at full 8 kHz around coarse peak (+/- 12 ms)
    center_lag = best_c_lag * dec
    fine_radius = int(0.012 * SAMPLE_RATE)  # 96 samples = 12 ms
    best_lag = center_lag
    best_corr = -2.0
    fine_win = min(win_len, int(4.0 * SAMPLE_RATE))
    for lag in range(center_lag - fine_radius, center_lag + fine_radius + 1):
        c = normalized_corr(ref, tgt, ref_start, fine_win, lag)
        if c > best_corr:
            best_corr = c
            best_lag = lag

    measured_offset_ms = (best_lag / float(SAMPLE_RATE)) * 1000.0
    drift_ms = measured_offset_ms - expected_offset_ms

    abs_drift = abs(drift_ms)
    if best_corr < 0.25:
        status = "FAIL"
        reason = f"Low audio correlation ({best_corr:.3f}); tracks may not match or audio is heavily altered."
    elif abs_drift <= 15.0:
        status = "PASS"
        reason = "Audio alignment is tight within ±15 ms."
    elif abs_drift <= 40.0:
        status = "WARN"
        reason = "Noticeable sync offset (15–40 ms); check encoder padding or mux offset."
    else:
        status = "FAIL"
        reason = f"Audio drifted by {drift_ms:+.2f} ms (exceeds 40 ms threshold)."

    return {
        "reference": str(ref_path),
        "target": str(video_path),
        "expected_offset_ms": round(expected_offset_ms, 2),
        "measured_offset_ms": round(measured_offset_ms, 2),
        "drift_ms": round(drift_ms, 2),
        "correlation": round(best_corr, 4),
        "status": status,
        "reason": reason,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Measure in milliseconds whether the song moved in the final rendered video."
    )
    parser.add_argument("reference", type=Path, help="Original reference song/audio file")
    parser.add_argument("target", type=Path, help="Final rendered video (or audio) file")
    parser.add_argument("--expected-offset-ms", type=float, default=0.0, help="Expected offset in ms (default: 0.0)")
    parser.add_argument("--max-search-ms", type=float, default=1500.0, help="Max drift search range in ms (default: 1500)")
    parser.add_argument("--window", type=float, default=5.0, help="Comparison window length in seconds (default: 5.0)")
    parser.add_argument("--check", action="store_true", help="Exit with code 2 when status is FAIL")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    if not args.reference.exists():
        print(f"Error: reference file not found: {args.reference}", file=sys.stderr)
        return 1
    if not args.target.exists():
        print(f"Error: target file not found: {args.target}", file=sys.stderr)
        return 1

    try:
        res = measure_alignment(
            ref_path=args.reference,
            video_path=args.target,
            expected_offset_ms=args.expected_offset_ms,
            max_search_ms=args.max_search_ms,
            window_s=args.window,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(
                f"[{res['status']}] drift={res['drift_ms']:+.2f} ms "
                f"(measured={res['measured_offset_ms']:+.2f} ms, corr={res['correlation']}) — {res['reason']}"
            )
        if args.check and res["status"] == "FAIL":
            return 2
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
