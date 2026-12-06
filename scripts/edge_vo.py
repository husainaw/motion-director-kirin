#!/usr/bin/env python3
"""edge_vo.py — Free neural voice-over generator via edge-tts with exact WordBoundary timings.

Zero API key required (requires `pip install edge-tts` + FFmpeg in PATH).
Supports single narration (`voice`), voice presets (`voices`), and zero-overlap
auto-paced multi-segment scripts (`script`).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path


PRESETS: list[dict] = [
    {
        "preset": "id_female_reflective",
        "voice": "id-ID-GadisNeural",
        "gender": "Female",
        "rate": "-4%",
        "pitch": "-1Hz",
        "character": "Reflektif, lembut, puitis / storytelling",
    },
    {
        "preset": "id_female_youthful",
        "voice": "id-ID-GadisNeural",
        "gender": "Female",
        "rate": "+2%",
        "pitch": "+1Hz",
        "character": "Muda, akrab, segar (POV / reels)",
    },
    {
        "preset": "id_female_energetic",
        "voice": "id-ID-GadisNeural",
        "gender": "Female",
        "rate": "+10%",
        "pitch": "+2Hz",
        "character": "Ceria, cepat, energik (promo / explainer)",
    },
    {
        "preset": "id_male_warm",
        "voice": "id-ID-ArdiNeural",
        "gender": "Male",
        "rate": "+0%",
        "pitch": "+0Hz",
        "character": "Hangat, netral, informatif / narator",
    },
    {
        "preset": "id_male_father",
        "voice": "id-ID-ArdiNeural",
        "gender": "Male",
        "rate": "-14%",
        "pitch": "-12Hz",
        "character": "Berwibawa, dalam, hangat (Suara Ayah / dewasa)",
    },
    {
        "preset": "id_male_energetic",
        "voice": "id-ID-ArdiNeural",
        "gender": "Male",
        "rate": "+10%",
        "pitch": "+2Hz",
        "character": "Energik, lugas, cepat (promo)",
    },
    {
        "preset": "en_female_warm",
        "voice": "en-US-AriaNeural",
        "gender": "Female",
        "rate": "+0%",
        "pitch": "+0Hz",
        "character": "Warm, expressive English narrator",
    },
    {
        "preset": "en_male_deep",
        "voice": "en-US-AndrewNeural",
        "gender": "Male",
        "rate": "-4%",
        "pitch": "-4Hz",
        "character": "Grounded, calm English narrator",
    },
]

PRESET_MAP = {p["preset"]: p for p in PRESETS}


def probe_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if proc.returncode == 0:
            try:
                return round(float(proc.stdout.decode().strip()), 4)
            except ValueError:
                pass
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as wf:
            return round(wf.getnframes() / float(wf.getframerate()), 4)
    return 0.0


async def synth_one(
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    out_path: Path,
    sample_rate: int = 48000,
    channels: int = 1,
    eq_profile: str = "narrator",
) -> tuple[float, list[dict]]:
    import edge_tts

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw_mp3 = out_path.with_suffix(".raw.mp3")
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch, boundary="WordBoundary")

    words: list[dict] = []
    audio_chunks = bytearray()
    async for chunk in comm.stream():
        if chunk["type"] == "audio":
            audio_chunks.extend(chunk["data"])
        elif chunk["type"] == "WordBoundary":
            s0 = chunk["offset"] / 1e7
            sd = chunk["duration"] / 1e7
            words.append(
                {
                    "word": chunk["text"],
                    "start_s": round(s0, 4),
                    "end_s": round(s0 + sd, 4),
                    "duration_s": round(sd, 4),
                }
            )
    raw_mp3.write_bytes(audio_chunks)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        if out_path.suffix.lower() == ".mp3":
            raw_mp3.replace(out_path)
            return probe_duration(out_path), words
        raise RuntimeError("FFmpeg is required to convert edge-tts output to WAV.")

    if eq_profile == "father":
        af = (
            "highpass=f=75,lowshelf=f=180:g=3.5:t=q:w=0.8,"
            "equalizer=f=2600:t=q:w=1.2:g=1.5,"
            "aecho=0.8:0.85:38|64:0.18|0.10,alimiter=limit=0.88"
        )
    else:
        af = (
            "highpass=f=90,equalizer=f=280:t=q:w=1.2:g=-1.5,"
            "equalizer=f=3200:t=q:w=1.4:g=2.0,alimiter=limit=0.88"
        )

    cmd = [ffmpeg, "-y", "-v", "error", "-i", str(raw_mp3), "-ar", str(sample_rate), "-ac", str(channels), "-af", af]
    if out_path.suffix.lower() == ".wav":
        cmd += ["-c:a", "pcm_s16le"]
    else:
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    cmd.append(str(out_path))
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    raw_mp3.unlink(missing_ok=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg convert failed: {proc.stderr.decode('utf-8', 'replace').strip()}")

    return probe_duration(out_path), words


async def run_voice(args: argparse.Namespace) -> dict:
    text = args.text
    if args.text_file:
        text = args.text_file.read_text(encoding="utf-8").strip()
    if not text:
        raise RuntimeError("Provide narration text via --text or --text-file.")

    voice, rate, pitch = args.voice, args.rate, args.pitch
    if args.preset:
        p = PRESET_MAP.get(args.preset)
        if not p:
            raise RuntimeError(f"Unknown preset: {args.preset}. Run `edge_vo.py voices` to list presets.")
        voice = args.voice or p["voice"]
        rate = args.rate or p["rate"]
        pitch = args.pitch or p["pitch"]
    voice = voice or "id-ID-GadisNeural"
    rate = rate or "+0%"
    pitch = pitch or "+0Hz"

    if args.dry_run:
        return {
            "dry_run": True,
            "provider": "edge-tts",
            "voice": voice,
            "rate": rate,
            "pitch": pitch,
            "out": str(args.out),
            "text": text,
        }

    dur_s, words = await synth_one(
        text=text,
        voice=voice,
        rate=rate,
        pitch=pitch,
        out_path=args.out,
        sample_rate=args.sample_rate,
        channels=args.channels,
        eq_profile="father" if (args.preset == "id_male_father") else "narrator",
    )

    if args.timings_out:
        args.timings_out.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "provider": "edge-tts",
            "voice": voice,
            "rate": rate,
            "pitch": pitch,
            "audio": str(args.out),
            "duration_s": dur_s,
            "text": text,
            "timing_mode": "exact_word_boundary",
            "words": words,
        }
        args.timings_out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "provider": "edge-tts",
        "voice": voice,
        "out": str(args.out),
        "duration_s": dur_s,
        "word_count": len(words),
        "timings_out": str(args.timings_out) if args.timings_out else None,
    }


async def run_script(args: argparse.Namespace) -> dict:
    spec = json.loads(args.script_json.read_text(encoding="utf-8"))
    segments_in = spec["segments"] if (isinstance(spec, dict) and "segments" in spec) else spec
    if not isinstance(segments_in, list):
        raise RuntimeError("Script JSON must be a list of segment objects or {'segments': [...]}.")

    if args.dry_run:
        return {
            "dry_run": True,
            "provider": "edge-tts",
            "segment_count": len(segments_in),
            "out": str(args.out),
            "segments": segments_in,
        }

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg is required in PATH to stitch multi-segment script audio.")

    seg_dir = args.out.parent / f"{args.out.stem}_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    cursor_s = max(0.0, float(args.lead_in))
    timeline: list[dict] = []
    filter_inputs: list[str] = []
    adelay_chains: list[str] = []

    for idx, seg in enumerate(segments_in):
        seg_id = seg.get("id") or f"seg_{idx+1:02d}"
        preset_key = seg.get("preset")
        p = PRESET_MAP.get(preset_key, {}) if preset_key else {}
        voice = seg.get("voice") or p.get("voice") or "id-ID-GadisNeural"
        rate = seg.get("rate") or p.get("rate") or "+0%"
        pitch = seg.get("pitch") or p.get("pitch") or "+0Hz"
        eq_prof = seg.get("eq") or ("father" if preset_key == "id_male_father" else "narrator")
        text = seg["text"].strip()

        explicit_start = seg.get("start_s")
        start_s = max(cursor_s, float(explicit_start)) if explicit_start is not None else cursor_s

        seg_wav = seg_dir / f"{seg_id}.wav"
        dur_s, local_words = await synth_one(
            text=text,
            voice=voice,
            rate=rate,
            pitch=pitch,
            out_path=seg_wav,
            sample_rate=args.sample_rate,
            channels=args.channels,
            eq_profile=eq_prof,
        )
        words = [
            {
                "word": w["word"],
                "local_start_s": w["start_s"],
                "local_end_s": w["end_s"],
                "start_s": round(start_s + w["start_s"], 4),
                "end_s": round(start_s + w["end_s"], 4),
            }
            for w in local_words
        ]
        timeline.append(
            {
                "id": seg_id,
                "voice": voice,
                "rate": rate,
                "pitch": pitch,
                "text": text,
                "start_s": round(start_s, 4),
                "end_s": round(start_s + dur_s, 4),
                "duration_s": round(dur_s, 4),
                "wav_path": str(seg_wav),
                "words": words,
            }
        )

        delay_ms = int(round(start_s * 1000.0))
        filter_inputs += ["-i", str(seg_wav)]
        adelay_chains.append(f"[{idx}:a]adelay={delay_ms}:all=1[a{idx}]")

        pause_after = float(seg.get("pause_after_s", args.default_pause))
        cursor_s = start_s + dur_s + max(0.0, pause_after)

    total_dur = max(cursor_s, float(args.total_duration or 0.0))
    mix_labels = "".join(f"[a{i}]" for i in range(len(timeline)))
    fc = (
        ";".join(adelay_chains)
        + f";{mix_labels}amix=inputs={len(timeline)}:normalize=0:dropout_transition=0,"
        + f"apad=whole_dur={total_dur:.4f},atrim=0:{total_dur:.4f}[out]"
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-y", "-v", "error", *filter_inputs, "-filter_complex", fc, "-map", "[out]", "-ar", str(args.sample_rate), "-ac", str(args.channels)]
    if args.out.suffix.lower() == ".wav":
        cmd += ["-c:a", "pcm_s16le"]
    else:
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    cmd.append(str(args.out))
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg stitch failed: {proc.stderr.decode('utf-8', 'replace').strip()}")

    if args.timings_out:
        args.timings_out.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "provider": "edge-tts",
            "audio": str(args.out),
            "sample_rate": args.sample_rate,
            "duration_s": round(total_dur, 4),
            "timing_mode": "exact_word_boundary",
            "segments": timeline,
        }
        args.timings_out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "provider": "edge-tts",
        "out": str(args.out),
        "duration_s": round(total_dur, 4),
        "segment_count": len(timeline),
        "timings_out": str(args.timings_out) if args.timings_out else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Free Edge TTS voice-over generator with exact word timings.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("voices", help="List built-in character presets for Edge TTS")
    p_list.add_argument("--json", action="store_true")

    p_voice = sub.add_parser("voice", help="Generate single narration clip")
    p_voice.add_argument("--text", type=str)
    p_voice.add_argument("--text-file", type=Path)
    p_voice.add_argument("--preset", type=str, choices=list(PRESET_MAP.keys()))
    p_voice.add_argument("--voice", type=str)
    p_voice.add_argument("--rate", type=str)
    p_voice.add_argument("--pitch", type=str)
    p_voice.add_argument("--out", type=Path, required=True)
    p_voice.add_argument("--timings-out", type=Path)
    p_voice.add_argument("--sample-rate", type=int, default=48000)
    p_voice.add_argument("--channels", type=int, default=1, choices=[1, 2])
    p_voice.add_argument("--dry-run", action="store_true")
    p_voice.add_argument("--json", action="store_true")

    p_script = sub.add_parser("script", help="Generate zero-overlap multi-segment narration stem")
    p_script.add_argument("--script-json", type=Path, required=True)
    p_script.add_argument("--lead-in", type=float, default=0.8)
    p_script.add_argument("--default-pause", type=float, default=1.0)
    p_script.add_argument("--total-duration", type=float)
    p_script.add_argument("--out", type=Path, required=True)
    p_script.add_argument("--timings-out", type=Path)
    p_script.add_argument("--sample-rate", type=int, default=48000)
    p_script.add_argument("--channels", type=int, default=1, choices=[1, 2])
    p_script.add_argument("--dry-run", action="store_true")
    p_script.add_argument("--json", action="store_true")

    args = parser.parse_args()
    try:
        if args.command == "voices":
            res = {"provider": "edge-tts", "presets": PRESETS}
        elif args.command == "voice":
            res = asyncio.run(run_voice(args))
        elif args.command == "script":
            res = asyncio.run(run_script(args))
        else:
            raise RuntimeError(f"Unknown command: {args.command}")
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(res, indent=2, ensure_ascii=False))
    elif args.command == "voices":
        print("Edge TTS character presets (free, no API key):")
        for p in PRESETS:
            print(f"  - {p['preset']:<22} [{p['gender']:<6}] {p['voice']:<20} ({p['rate']}, {p['pitch']}) — {p['character']}")
    elif res.get("dry_run"):
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Saved Edge TTS audio -> {res['out']} ({res['duration_s']}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
