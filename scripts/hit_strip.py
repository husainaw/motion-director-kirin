#!/usr/bin/env python3
"""hit_strip.py — Extract horizontal frame strips around key hit/beat moments to verify frame accuracy.

Highlights the exact center target frame (0f) with a crisp colored border so visual hits can be audited immediately.
Zero external Python dependencies (Python 3 stdlib + FFmpeg/FFprobe only).
"""

from __future__ import annotations

import argparse
import json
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


def probe_video(video_path: Path) -> tuple[float, float]:
    ffprobe = require_bin("ffprobe")
    cmd = [
        ffprobe,
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=r_frame_rate:format=duration",
        "-of", "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    data = json.loads(proc.stdout.decode("utf-8"))
    stream = (data.get("streams") or [{}])[0]
    duration = float((data.get("format") or {}).get("duration") or 0.0)
    rate_str = stream.get("r_frame_rate") or "30/1"
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        fps = float(num) / float(den) if float(den) != 0 else 30.0
    else:
        fps = float(rate_str)
    return fps, duration


def has_drawtext(ffmpeg: str) -> bool:
    proc = subprocess.run([ffmpeg, "-hide_banner", "-filters"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return b" drawtext " in proc.stdout


def extract_hit_strip(
    ffmpeg: str,
    video_path: Path,
    hit_time: float,
    fps: float,
    duration: float,
    radius: int,
    tile_width: int,
    out_path: Path,
    drawtext_available: bool,
) -> dict:
    target_frame = int(round(hit_time * fps))
    total_frames = max(1, int(round(duration * fps)))
    frame_offsets = list(range(-radius, radius + 1))

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        frame_files: list[Path] = []
        frame_meta: list[dict] = []

        for idx, offset in enumerate(frame_offsets):
            fnum = max(0, min(total_frames - 1, target_frame + offset))
            t_sec = fnum / fps
            f_out = tmp / f"f_{idx:02d}.png"
            is_center = offset == 0
            label = "0f HIT" if is_center else f"{offset:+d}f"

            base_filters = [f"scale={tile_width}:-2"]
            if is_center:
                # Bright green border on the target hit frame (always supported via drawbox)
                base_filters.append("drawbox=x=0:y=0:w=iw:h=ih:color=0x00FF66@0.95:t=6")
            else:
                base_filters.append("drawbox=x=0:y=0:w=iw:h=ih:color=0x333333@0.9:t=2")

            def grab(with_text: bool) -> subprocess.CompletedProcess:
                vf = list(base_filters)
                if with_text:
                    col = "0x00FF66" if is_center else "white"
                    vf.append(
                        f"drawtext=text='{label} (f{fnum})':x=10:y=10:fontsize=16:"
                        f"fontcolor={col}:box=1:boxcolor=black@0.7:boxborderw=4"
                    )
                cmd = [
                    ffmpeg,
                    "-y",
                    "-v", "error",
                    "-ss", f"{t_sec:.6f}",
                    "-i", str(video_path),
                    "-frames:v", "1",
                    "-vf", ",".join(vf),
                    str(f_out),
                ]
                return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            proc = grab(drawtext_available)
            if proc.returncode != 0 or not f_out.exists():
                proc = grab(False)
            if proc.returncode != 0 or not f_out.exists():
                raise RuntimeError(f"Failed extracting frame {fnum} ({t_sec:.3f}s): {proc.stderr.decode('utf-8', 'replace')}")

            frame_files.append(f_out)
            frame_meta.append({"offset": offset, "frame": fnum, "time_s": round(t_sec, 4), "label": label})

        # Stitch frames horizontally using hstack
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = [ffmpeg, "-y", "-v", "error"]
        for fp in frame_files:
            cmd.extend(["-i", str(fp)])
        cmd.extend(["-filter_complex", f"hstack=inputs={len(frame_files)}", str(out_path)])
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0 or not out_path.exists():
            raise RuntimeError(f"Failed stitching hit strip: {proc.stderr.decode('utf-8', 'replace')}")

    return {
        "hit_time_s": round(hit_time, 4),
        "target_frame": target_frame,
        "output": str(out_path),
        "frames": frame_meta,
    }


def resolve_hits(args: argparse.Namespace) -> list[float]:
    hits: list[float] = []
    if args.hits:
        for tok in args.hits.split(","):
            tok = tok.strip()
            if tok:
                hits.append(float(tok))

    if args.beat_grid:
        grid = json.loads(args.beat_grid.read_text(encoding="utf-8"))
        if args.bars:
            bars = grid.get("bars") or []
            for tok in args.bars.split(","):
                b_idx = int(tok.strip()) - 1  # 1-indexed bar number
                if 0 <= b_idx < len(bars):
                    hits.append(float(bars[b_idx]))
        if args.beats:
            beats = grid.get("beats") or []
            for tok in args.beats.split(","):
                b_idx = int(tok.strip()) - 1  # 1-indexed beat number
                if 0 <= b_idx < len(beats):
                    hits.append(float(beats[b_idx]))

    # Deduplicate while preserving order
    seen: set[float] = set()
    unique: list[float] = []
    for h in hits:
        key = round(h, 4)
        if key not in seen:
            seen.add(key)
            unique.append(key)
    return unique


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate horizontal frame strips around key hit/beat timestamps."
    )
    parser.add_argument("input", type=Path, help="Input video file")
    parser.add_argument("--hits", type=str, help="Comma-separated hit timestamps in seconds (e.g. '1.5,4.0,8.25')")
    parser.add_argument("--beat-grid", type=Path, help="Path to beat_grid.json from beat_grid.py")
    parser.add_argument("--bars", type=str, help="1-indexed bar numbers from beat_grid.json (e.g. '1,3,5')")
    parser.add_argument("--beats", type=str, help="1-indexed beat numbers from beat_grid.json (e.g. '1,5,9')")
    parser.add_argument("--radius", type=int, default=3, help="Frames before & after target frame (default: 3 -> 7 frames)")
    parser.add_argument("--width", type=int, default=280, help="Width of each frame tile in pixels (default: 280)")
    parser.add_argument("--out-dir", type=Path, default=Path("hits"), help="Output directory for PNG strips (default: ./hits)")
    parser.add_argument("--json", action="store_true", help="Print JSON summary to stdout")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"Error: file not found: {args.input}", file=sys.stderr)
        return 1

    hits = resolve_hits(args)
    if not hits:
        print("Error: specify at least one timestamp via --hits or --beat-grid with --bars/--beats.", file=sys.stderr)
        return 1

    try:
        ffmpeg = require_bin("ffmpeg")
        fps, duration = probe_video(args.input)
        dt_ok = has_drawtext(ffmpeg)
        strips = []
        for idx, h in enumerate(hits, start=1):
            out_file = args.out_dir / f"hit_{idx:02d}_{h:.3f}s.png"
            strip = extract_hit_strip(
                ffmpeg=ffmpeg,
                video_path=args.input,
                hit_time=h,
                fps=fps,
                duration=duration,
                radius=args.radius,
                tile_width=args.width,
                out_path=out_file,
                drawtext_available=dt_ok,
            )
            strips.append(strip)

        result = {
            "source": str(args.input),
            "fps": round(fps, 4),
            "duration_s": round(duration, 4),
            "radius": args.radius,
            "strip_count": len(strips),
            "strips": strips,
        }
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            for s in strips:
                print(f"Hit @ {s['hit_time_s']}s (frame {s['target_frame']}) -> {s['output']}")
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
