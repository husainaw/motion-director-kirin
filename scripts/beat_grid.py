#!/usr/bin/env python3
"""beat_grid.py — Extract real BPM, beat timestamps, bar downbeats, and an optional click track.

Zero external Python dependencies (Python 3 stdlib + FFmpeg/FFprobe only).
"""

from __future__ import annotations

import argparse
import array
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path


SAMPLE_RATE = 22050
HOP_SAMPLES = 220  # ~9.977 ms per frame
WIN_SAMPLES = 441  # ~20 ms analysis window


def require_bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required binary '{name}' not found in PATH.")
    return path


def decode_audio_pcm(audio_path: Path) -> tuple[array.array, float]:
    """Decode any audio/video file to mono 16-bit signed PCM at SAMPLE_RATE."""
    ffmpeg = require_bin("ffmpeg")
    cmd = [
        ffmpeg,
        "-v", "error",
        "-i", str(audio_path),
        "-vn",
        "-ac", "1",
        "-ar", str(SAMPLE_RATE),
        "-f", "s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg decode failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    samples = array.array("h")
    samples.frombytes(proc.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    duration_s = len(samples) / float(SAMPLE_RATE)
    return samples, duration_s


def compute_onset_envelope(samples: array.array) -> list[float]:
    """Compute a half-wave rectified log-energy onset strength envelope."""
    n = len(samples)
    if n < WIN_SAMPLES:
        return []
    energies: list[float] = []
    for start in range(0, n - WIN_SAMPLES + 1, HOP_SAMPLES):
        acc = 0.0
        for idx in range(start, start + WIN_SAMPLES):
            v = samples[idx] / 32768.0
            acc += v * v
        energies.append(math.log1p(1000.0 * (acc / WIN_SAMPLES)))

    # First-order difference (half-wave rectified)
    raw_onset = [0.0]
    for i in range(1, len(energies)):
        diff = energies[i] - energies[i - 1]
        raw_onset.append(diff if diff > 0.0 else 0.0)

    # Subtract local moving average (~0.4s window) to emphasize crisp transients
    radius = 20
    onset: list[float] = [0.0] * len(raw_onset)
    prefix = [0.0] * (len(raw_onset) + 1)
    for i, val in enumerate(raw_onset):
        prefix[i + 1] = prefix[i] + val
    for i, val in enumerate(raw_onset):
        lo = max(0, i - radius)
        hi = min(len(raw_onset), i + radius + 1)
        mean = (prefix[hi] - prefix[lo]) / float(hi - lo)
        v = val - mean
        onset[i] = v if v > 0.0 else 0.0
    return onset


def estimate_tempo_and_offset(
    onset: list[float],
    min_bpm: float,
    max_bpm: float,
    bpm_hint: float | None,
) -> tuple[float, float, float]:
    """Estimate BPM, first beat offset (seconds), and normalized confidence."""
    hop_s = HOP_SAMPLES / float(SAMPLE_RATE)
    n = len(onset)
    if n < 20:
        raise RuntimeError("Audio is too short for beat detection.")

    # Auto-correlation over candidate beat lags
    min_lag = max(1, int(round((60.0 / max_bpm) / hop_s)))
    max_lag = min(n // 2, int(round((60.0 / min_bpm) / hop_s)))
    if min_lag >= max_lag:
        raise RuntimeError("Audio duration is too short for the requested BPM range.")

    total_energy = sum(v * v for v in onset)
    if total_energy <= 1e-12:
        raise RuntimeError("Audio appears silent; no rhythmic transients detected.")

    if bpm_hint is not None:
        best_bpm = float(bpm_hint)
        best_lag_f = (60.0 / best_bpm) / hop_s
        confidence = 1.0
    else:
        scores: dict[int, float] = {}
        raw_corr: dict[int, float] = {}
        for lag in range(min_lag, max_lag + 1):
            # Combine lag + 2*lag harmonic support so beat periodicity wins cleanly
            c1 = 0.0
            limit = n - lag
            for i in range(limit):
                c1 += onset[i] * onset[i + lag]
            c1 /= float(limit)

            c2 = 0.0
            if 2 * lag < n:
                limit2 = n - 2 * lag
                for i in range(limit2):
                    c2 += onset[i] * onset[i + 2 * lag]
                c2 /= float(limit2)

            bpm_cand = 60.0 / (lag * hop_s)
            # Gentle Gaussian prior centered around 120 BPM (sigma=45) to resolve octave ambiguity
            prior = math.exp(-0.5 * ((bpm_cand - 120.0) / 45.0) ** 2)
            raw_corr[lag] = c1
            scores[lag] = (c1 + 0.5 * c2) * (0.75 + 0.25 * prior)

        best_lag = max(scores, key=lambda k: scores[k])
        # Parabolic interpolation around best_lag for sub-frame BPM accuracy
        if min_lag < best_lag < max_lag:
            y0, y1, y2 = scores[best_lag - 1], scores[best_lag], scores[best_lag + 1]
            denom = (y0 - 2.0 * y1 + y2)
            delta = 0.5 * (y0 - y2) / denom if abs(denom) > 1e-12 else 0.0
            delta = max(-0.5, min(0.5, delta))
            best_lag_f = best_lag + delta
        else:
            best_lag_f = float(best_lag)

        best_bpm = 60.0 / (best_lag_f * hop_s)
        mean_energy = total_energy / float(n)
        confidence = min(1.0, max(0.0, raw_corr[best_lag] / (mean_energy + 1e-12)))

    # Find optimal phase offset in [0, best_lag_f)
    period_frames = best_lag_f
    steps = max(1, int(round(period_frames)))
    best_phase = 0.0
    best_phase_score = -1.0
    for p in range(steps):
        score = 0.0
        pos = float(p)
        count = 0
        while pos < n:
            idx = int(round(pos))
            if 0 <= idx < n:
                # 3-frame local kernel so slight micro-timing still scores cleanly
                lo = max(0, idx - 1)
                hi = min(n, idx + 2)
                score += max(onset[lo:hi])
                count += 1
            pos += period_frames
        if count > 0 and (score / count) > best_phase_score:
            best_phase_score = score / count
            best_phase = float(p)

    # Fine-tune phase around best_phase to exact onset peak
    lo = max(0, int(round(best_phase)) - 2)
    hi = min(n, int(round(best_phase)) + 3)
    if hi > lo:
        peak_idx = max(range(lo, hi), key=lambda i: onset[i])
        if onset[peak_idx] > 0:
            best_phase = float(peak_idx)

    offset_s = best_phase * hop_s
    return best_bpm, offset_s, confidence


def build_grid(
    bpm: float,
    offset_s: float,
    duration_s: float,
    onset: list[float],
    beats_per_bar: int,
) -> tuple[list[float], list[float], int]:
    """Generate beat timestamps, pick strongest downbeat phase, and return bar timestamps."""
    hop_s = HOP_SAMPLES / float(SAMPLE_RATE)
    beat_dur = 60.0 / bpm
    beats: list[float] = []
    t = offset_s
    while t < duration_s - 0.01:
        beats.append(round(t, 4))
        t += beat_dur

    # Pick which beat index mod beats_per_bar has highest average onset accent (bar downbeat)
    best_bar_phase = 0
    best_bar_score = -1.0
    for phase in range(beats_per_bar):
        vals = []
        for idx in range(phase, len(beats), beats_per_bar):
            f_idx = int(round(beats[idx] / hop_s))
            if 0 <= f_idx < len(onset):
                lo = max(0, f_idx - 1)
                hi = min(len(onset), f_idx + 2)
                vals.append(max(onset[lo:hi]))
        avg = (sum(vals) / len(vals)) if vals else 0.0
        if avg > best_bar_score:
            best_bar_score = avg
            best_bar_phase = phase

    bars = [beats[i] for i in range(best_bar_phase, len(beats), beats_per_bar)]
    return beats, bars, best_bar_phase


def synthesize_click_track(
    audio_path: Path,
    click_out: Path,
    beats: list[float],
    bars_set: set[float],
    duration_s: float,
) -> None:
    """Synthesize a click track WAV and mix it with the original audio via FFmpeg."""
    ffmpeg = require_bin("ffmpeg")
    sr = 48000
    total_samples = max(1, int(math.ceil(duration_s * sr)))
    buf = array.array("h", [0] * total_samples)

    click_len = int(0.025 * sr)  # 25 ms crisp woodblock-like ping
    for bt in beats:
        is_downbeat = bt in bars_set
        freq = 1500.0 if is_downbeat else 950.0
        amp = 22000.0 if is_downbeat else 14000.0
        start_idx = int(round(bt * sr))
        for i in range(click_len):
            pos = start_idx + i
            if pos >= total_samples:
                break
            env = math.exp(-6.0 * (i / float(click_len)))
            val = int(amp * env * math.sin(2.0 * math.pi * freq * (i / float(sr))))
            mixed = buf[pos] + val
            buf[pos] = max(-32767, min(32767, mixed))

    click_out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_wav = Path(tmp.name)

    try:
        with wave.open(str(tmp_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            if sys.byteorder != "little":
                buf.byteswap()
            wf.writeframes(buf.tobytes())

        cmd = [
            ffmpeg,
            "-y",
            "-v", "error",
            "-i", str(audio_path),
            "-i", str(tmp_wav),
            "-filter_complex", "[0:a]volume=0.75[a0];[1:a]volume=0.85[a1];[a0][a1]amix=inputs=2:duration=first:normalize=0[out]",
            "-map", "[out]",
            "-ar", str(sr),
            str(click_out),
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg click mix failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    finally:
        if tmp_wav.exists():
            tmp_wav.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Detect real BPM, beat timestamps, and bars of an audio track, with optional click track."
    )
    parser.add_argument("input", type=Path, help="Input audio or video file")
    parser.add_argument("--out", type=Path, help="Write beat grid JSON to this path")
    parser.add_argument("--click-out", type=Path, help="Write mixed click-track audio (e.g. click.wav or click.mp3)")
    parser.add_argument("--min-bpm", type=float, default=70.0, help="Minimum BPM to search (default: 70)")
    parser.add_argument("--max-bpm", type=float, default=180.0, help="Maximum BPM to search (default: 180)")
    parser.add_argument("--bpm", type=float, default=None, help="Optional known BPM hint to lock tempo")
    parser.add_argument("--beats-per-bar", type=int, default=4, help="Beats per bar / time signature numerator (default: 4)")
    parser.add_argument("--json", action="store_true", help="Print JSON result to stdout")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"Error: file not found: {args.input}", file=sys.stderr)
        return 1

    try:
        samples, duration_s = decode_audio_pcm(args.input)
        onset = compute_onset_envelope(samples)
        bpm, offset_s, confidence = estimate_tempo_and_offset(onset, args.min_bpm, args.max_bpm, args.bpm)
        beats, bars, downbeat_index = build_grid(bpm, offset_s, duration_s, onset, args.beats_per_bar)

        result = {
            "source": str(args.input),
            "duration_s": round(duration_s, 4),
            "bpm": round(bpm, 2),
            "beat_duration_s": round(60.0 / bpm, 5),
            "beats_per_bar": args.beats_per_bar,
            "offset_s": round(offset_s, 4),
            "downbeat_index": downbeat_index,
            "confidence": round(confidence, 3),
            "beat_count": len(beats),
            "bar_count": len(bars),
            "beats": beats,
            "bars": bars,
        }

        if args.click_out:
            synthesize_click_track(args.input, args.click_out, beats, set(bars), duration_s)
            result["click_track"] = str(args.click_out)

        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

        if args.json or not args.out:
            print(json.dumps(result, indent=2))
        else:
            print(
                f"BPM: {result['bpm']} | Beats: {result['beat_count']} | Bars: {result['bar_count']} "
                f"| Offset: {result['offset_s']}s | Confidence: {result['confidence']}"
            )
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
