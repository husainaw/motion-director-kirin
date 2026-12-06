#!/usr/bin/env python3
"""sheet.py — Render a timestamped contact sheet of a video at fixed intervals (default 0.25 s).

Zero external Python dependencies (Python 3 stdlib + FFmpeg/FFprobe only).
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path


def require_bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required binary '{name}' not found in PATH.")
    return path


def probe_video(video_path: Path) -> dict:
    ffprobe = require_bin("ffprobe")
    cmd = [
        ffprobe,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_frames:format=duration",
        "-of", "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    data = json.loads(proc.stdout.decode("utf-8"))
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    duration = float(fmt.get("duration") or 0.0)
    if duration <= 0:
        raise RuntimeError("Could not determine positive video duration.")
    rate_str = stream.get("r_frame_rate") or "30/1"
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        fps = float(num) / float(den) if float(den) != 0 else 30.0
    else:
        fps = float(rate_str)
    return {
        "width": int(stream.get("width") or 1920),
        "height": int(stream.get("height") or 1080),
        "fps": round(fps, 4),
        "duration_s": round(duration, 4),
    }


def has_drawtext(ffmpeg: str) -> bool:
    proc = subprocess.run([ffmpeg, "-hide_banner", "-filters"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return b" drawtext " in proc.stdout


def build_contact_sheet(
    video_path: Path,
    out_path: Path,
    interval_s: float,
    cols: int,
    tile_width: int,
    max_tiles: int,
    use_labels: bool,
) -> dict:
    ffmpeg = require_bin("ffmpeg")
    info = probe_video(video_path)
    duration = info["duration_s"]
    sample_fps = 1.0 / interval_s
    est_tiles = max(1, min(max_tiles, int(math.ceil(duration * sample_fps))))
    rows = max(1, int(math.ceil(est_tiles / float(cols))))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    drawtext_ok = use_labels and has_drawtext(ffmpeg)

    def run_filter(with_text: bool) -> subprocess.CompletedProcess:
        # Select frames nearest to exact multiples of interval_s (zero cumulative drift at 30/60fps)
        half_frame = 0.5 / max(1.0, info["fps"])
        select_expr = f"select='gte(t,selected_n*{interval_s:.6f}-{half_frame:.6f})'"
        filters = [select_expr, f"scale={tile_width}:-2"]
        if with_text:
            filters.append(
                "drawtext=text='%{pts\\:hms}':x=6:y=6:fontsize=16:"
                "fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=4"
            )
        filters.append(f"tile={cols}x{rows}:padding=4:margin=4:color=0x111111")
        cmd = [
            ffmpeg,
            "-y",
            "-v", "error",
            "-i", str(video_path),
            "-fps_mode", "passthrough",
            "-frames:v", "1",
            "-vf", ",".join(filters),
            str(out_path),
        ]
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    labeled = False
    if drawtext_ok:
        proc = run_filter(with_text=True)
        if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            labeled = True
        else:
            # Fallback if freetype/fontconfig lacks a default font on minimal environments
            proc = run_filter(with_text=False)
    else:
        proc = run_filter(with_text=False)

    if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg sheet generation failed: {proc.stderr.decode('utf-8', 'replace').strip()}")

    tiles = []
    for idx in range(est_tiles):
        t = round(idx * interval_s, 4)
        if t > duration + 1e-3:
            break
        tiles.append({
            "index": idx,
            "row": idx // cols,
            "col": idx % cols,
            "time_s": t,
            "approx_frame": int(round(t * info["fps"])),
        })

    return {
        "source": str(video_path),
        "output": str(out_path),
        "video": info,
        "interval_s": interval_s,
        "cols": cols,
        "rows": rows,
        "tile_width": tile_width,
        "labeled": labeled,
        "tile_count": len(tiles),
        "tiles": tiles,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate a contact sheet sampling a video every 0.25s (configurable)."
    )
    parser.add_argument("input", type=Path, help="Input video file")
    parser.add_argument("--out", type=Path, default=Path("sheet.png"), help="Output contact sheet image (default: sheet.png)")
    parser.add_argument("--interval", type=float, default=0.25, help="Seconds between sampled frames (default: 0.25)")
    parser.add_argument("--cols", type=int, default=6, help="Number of columns in the contact sheet grid (default: 6)")
    parser.add_argument("--width", type=int, default=320, help="Width of each thumbnail tile in pixels (default: 320)")
    parser.add_argument("--max-tiles", type=int, default=120, help="Maximum number of tiles on one sheet (default: 120)")
    parser.add_argument("--no-labels", action="store_true", help="Disable timestamp text overlay")
    parser.add_argument("--meta-out", type=Path, help="Optional path to save tile timestamp map JSON")
    parser.add_argument("--json", action="store_true", help="Print JSON summary to stdout")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"Error: file not found: {args.input}", file=sys.stderr)
        return 1
    if args.interval <= 0:
        print("Error: --interval must be > 0", file=sys.stderr)
        return 1

    try:
        res = build_contact_sheet(
            video_path=args.input,
            out_path=args.out,
            interval_s=args.interval,
            cols=args.cols,
            tile_width=args.width,
            max_tiles=args.max_tiles,
            use_labels=not args.no_labels,
        )
        if args.meta_out:
            args.meta_out.parent.mkdir(parents=True, exist_ok=True)
            args.meta_out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")

        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(
                f"Sheet saved: {res['output']} ({res['tile_count']} tiles, {res['cols']}x{res['rows']}, "
                f"every {res['interval_s']}s, labeled={res['labeled']})"
            )
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
