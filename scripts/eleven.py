#!/usr/bin/env python3
"""eleven.py — Generate narration with word timings, sound effects, and music via ElevenLabs API.

Requires ELEVENLABS_API_KEY in environment (except in --dry-run mode).
Zero external Python dependencies (Python 3 stdlib only).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


API_BASE = "https://api.elevenlabs.io/v1"
DEFAULT_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"  # George (clear neutral narration voice)
DEFAULT_TTS_MODEL = "eleven_multilingual_v2"


def extract_word_timings(alignment: dict) -> list[dict]:
    """Convert ElevenLabs character-level alignment arrays into clean word-level timestamps."""
    chars = alignment.get("characters") or []
    starts = alignment.get("character_start_times_seconds") or []
    ends = alignment.get("character_end_times_seconds") or []
    n = min(len(chars), len(starts), len(ends))

    words: list[dict] = []
    cur_chars: list[str] = []
    cur_start: float | None = None
    cur_end: float | None = None

    def flush() -> None:
        nonlocal cur_chars, cur_start, cur_end
        if cur_chars and cur_start is not None and cur_end is not None:
            word_text = "".join(cur_chars).strip()
            if word_text:
                words.append({
                    "word": word_text,
                    "start_s": round(float(cur_start), 4),
                    "end_s": round(float(cur_end), 4),
                    "duration_s": round(float(cur_end) - float(cur_start), 4),
                })
        cur_chars = []
        cur_start = None
        cur_end = None

    for i in range(n):
        ch = chars[i]
        if ch.isspace():
            flush()
        else:
            if cur_start is None:
                cur_start = starts[i]
            cur_end = ends[i]
            cur_chars.append(ch)
    flush()
    return words


def api_post(url: str, payload: dict, api_key: str, accept: str = "application/json") -> bytes:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": accept,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            return resp.read()
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")
        raise RuntimeError(f"ElevenLabs API HTTP {err.code}: {detail}") from err
    except urllib.error.URLError as err:
        raise RuntimeError(f"Network error calling ElevenLabs: {err.reason}") from err


def cmd_voice(args: argparse.Namespace) -> dict:
    text = args.text
    if args.text_file:
        text = args.text_file.read_text(encoding="utf-8").strip()
    if not text:
        raise RuntimeError("Provide narration text via --text or --text-file.")

    url = f"{API_BASE}/text-to-speech/{args.voice_id}/with-timestamps"
    payload = {
        "text": text,
        "model_id": args.model,
        "voice_settings": {
            "stability": args.stability,
            "similarity_boost": args.similarity,
            "style": args.style,
            "use_speaker_boost": True,
        },
    }
    if args.dry_run:
        return {"dry_run": True, "endpoint": url, "payload": payload, "out": str(args.out)}

    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY environment variable is not set.")

    raw = api_post(url, payload, api_key, accept="application/json")
    data = json.loads(raw.decode("utf-8"))
    audio_b64 = data.get("audio_base64")
    if not audio_b64:
        raise RuntimeError("ElevenLabs response did not contain audio_base64.")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(base64.b64decode(audio_b64))

    alignment = data.get("normalized_alignment") or data.get("alignment") or {}
    words = extract_word_timings(alignment)
    timings_payload = {
        "text": text,
        "voice_id": args.voice_id,
        "model_id": args.model,
        "audio_file": str(args.out),
        "word_count": len(words),
        "duration_s": words[-1]["end_s"] if words else 0.0,
        "words": words,
    }
    if args.timings_out:
        args.timings_out.parent.mkdir(parents=True, exist_ok=True)
        args.timings_out.write_text(json.dumps(timings_payload, indent=2) + "\n", encoding="utf-8")

    return timings_payload


def cmd_sfx(args: argparse.Namespace) -> dict:
    url = f"{API_BASE}/sound-generation"
    payload: dict = {
        "text": args.prompt,
        "prompt_influence": args.influence,
    }
    if args.duration is not None:
        payload["duration_seconds"] = args.duration

    if args.dry_run:
        return {"dry_run": True, "endpoint": url, "payload": payload, "out": str(args.out)}

    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY environment variable is not set.")

    audio_bytes = api_post(url, payload, api_key, accept="audio/mpeg")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(audio_bytes)
    return {"output": str(args.out), "bytes": len(audio_bytes), "prompt": args.prompt, "duration_s": args.duration}


def cmd_music(args: argparse.Namespace) -> dict:
    url = f"{API_BASE}/music"
    payload = {
        "prompt": args.prompt,
        "music_length_ms": int(round(args.duration * 1000.0)),
    }
    if args.dry_run:
        return {"dry_run": True, "endpoint": url, "payload": payload, "out": str(args.out)}

    api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY environment variable is not set.")

    audio_bytes = api_post(url, payload, api_key, accept="audio/mpeg")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(audio_bytes)
    return {"output": str(args.out), "bytes": len(audio_bytes), "prompt": args.prompt, "duration_s": args.duration}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate ElevenLabs narration (+ word timings), SFX, and music."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_voice = sub.add_parser("voice", help="Generate narration MP3 with word-level timings JSON")
    p_voice.add_argument("--text", type=str, default="", help="Narration text")
    p_voice.add_argument("--text-file", type=Path, help="Read narration text from file")
    p_voice.add_argument("--voice-id", type=str, default=DEFAULT_VOICE_ID, help=f"ElevenLabs voice ID (default: {DEFAULT_VOICE_ID})")
    p_voice.add_argument("--model", type=str, default=DEFAULT_TTS_MODEL, help=f"TTS model ID (default: {DEFAULT_TTS_MODEL})")
    p_voice.add_argument("--stability", type=float, default=0.5, help="Voice stability 0..1 (default: 0.5)")
    p_voice.add_argument("--similarity", type=float, default=0.75, help="Similarity boost 0..1 (default: 0.75)")
    p_voice.add_argument("--style", type=float, default=0.0, help="Style exaggeration 0..1 (default: 0.0)")
    p_voice.add_argument("--out", type=Path, required=True, help="Output MP3 path")
    p_voice.add_argument("--timings-out", type=Path, help="Optional JSON path for word-level timings")
    p_voice.add_argument("--dry-run", action="store_true", help="Print payload without calling API")
    p_voice.set_defaults(func=cmd_voice)

    p_sfx = sub.add_parser("sfx", help="Generate a sound effect MP3")
    p_sfx.add_argument("--prompt", type=str, required=True, help="Sound effect description")
    p_sfx.add_argument("--duration", type=float, default=None, help="Optional duration in seconds (0.5..22)")
    p_sfx.add_argument("--influence", type=float, default=0.35, help="Prompt influence 0..1 (default: 0.35)")
    p_sfx.add_argument("--out", type=Path, required=True, help="Output MP3 path")
    p_sfx.add_argument("--dry-run", action="store_true", help="Print payload without calling API")
    p_sfx.set_defaults(func=cmd_sfx)

    p_music = sub.add_parser("music", help="Generate an instrumental or music cue MP3")
    p_music.add_argument("--prompt", type=str, required=True, help="Music style, tempo, and mood description")
    p_music.add_argument("--duration", type=float, default=15.0, help="Duration in seconds (default: 15.0)")
    p_music.add_argument("--out", type=Path, required=True, help="Output MP3 path")
    p_music.add_argument("--dry-run", action="store_true", help="Print payload without calling API")
    p_music.set_defaults(func=cmd_music)

    args = parser.parse_args()
    try:
        res = args.func(args)
        print(json.dumps(res, indent=2))
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
