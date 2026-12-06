#!/usr/bin/env python3
"""gemini_tts.py — Generate expressive single-speaker, multi-speaker, and multi-segment
voice-over via Google Gemini TTS REST API (gemini-2.5-flash-preview-tts / pro).

Requires GEMINI_API_KEY (or GOOGLE_API_KEY) in environment or .env (except --dry-run / voices).
Zero external Python dependencies (Python 3 stdlib + FFmpeg only).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import wave
from pathlib import Path


API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODEL = "gemini-2.5-flash-preview-tts"
DEFAULT_VOICE = "Kore"
DEFAULT_OUT_SR = 48000

# Official 30 Gemini prebuilt voices: name -> (gender, official trait, usage note)
VOICES: dict[str, tuple[str, str, str]] = {
    "Zephyr": ("Female", "Bright", "Cerah, ringan, modern"),
    "Puck": ("Male", "Upbeat", "Ceria, energik, cocok untuk promo cepat"),
    "Charon": ("Male", "Informative", "Informatif, berat, berwibawa (cocok untuk narator/ayah)"),
    "Kore": ("Female", "Firm", "Tegas, jernih, mantap (default narator)"),
    "Fenrir": ("Male", "Excitable", "Antusias, berani, ekspresif"),
    "Leda": ("Female", "Youthful", "Muda, segar, akrab"),
    "Orus": ("Male", "Firm", "Tegas, stabil, profesional"),
    "Aoede": ("Female", "Breezy", "Santai, mengalir, luwes"),
    "Callirrhoe": ("Female", "Easy-going", "Ramah, rileks, bergaya obrolan"),
    "Autonoe": ("Female", "Bright", "Cerah, artikulasi tajam"),
    "Enceladus": ("Male", "Breathy", "Lirih/bernapas, intim, reflektif"),
    "Iapetus": ("Male", "Clear", "Jernih, netral, mudah dipahami"),
    "Umbriel": ("Male", "Easy-going", "Tenang, santai, natural"),
    "Algieba": ("Male", "Smooth", "Halus, hangat, storytelling"),
    "Despina": ("Female", "Smooth", "Halus, lembut, reflektif"),
    "Erinome": ("Female", "Clear", "Jernih, rapi, editorial"),
    "Algenib": ("Male", "Gravelly", "Serak berkarakter, dewasa, dramatis"),
    "Rasalgethi": ("Male", "Informative", "Informatif, gaya dokumenter/explainer"),
    "Laomedeia": ("Female", "Upbeat", "Ceria, hidup, dinamis"),
    "Achernar": ("Female", "Soft", "Lembut, tenang, menyentuh"),
    "Alnilam": ("Male", "Firm", "Tegas, percaya diri"),
    "Schedar": ("Male", "Even", "Datar stabil, terukur, kalem"),
    "Gacrux": ("Female", "Mature", "Dewasa, bijak, hangat"),
    "Pulcherrima": ("Female", "Forward", "Lugas, langsung, menonjol"),
    "Achird": ("Male", "Friendly", "Ramah, hangat, bersahabat"),
    "Zubenelgenubi": ("Male", "Casual", "Kasual, santai sehari-hari"),
    "Vindemiatrix": ("Female", "Gentle", "Halus, menenangkan, puitis"),
    "Sadachbia": ("Male", "Lively", "Hidup, ekspresif, bersemangat"),
    "Sadaltager": ("Male", "Knowledgeable", "Berwawasan, tenang, edukatif"),
    "Sulafat": ("Female", "Warm", "Hangat, akrab, menenteramkan"),
}


def load_api_key(env_file: Path | None = None) -> str:
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    candidates = [env_file] if env_file else [Path(".env"), Path.home() / ".env"]
    for p in candidates:
        if p and p.exists():
            for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k in ("GEMINI_API_KEY", "GOOGLE_API_KEY") and v:
                    return v
    raise RuntimeError(
        "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set. "
        "Export it with: export GEMINI_API_KEY='your_key_here'"
    )


def build_prompt_text(text: str, style: str | None = None) -> str:
    clean = text.strip()
    if style and style.strip():
        return f"{style.strip()}:\n{clean}"
    return clean


def build_single_payload(text: str, voice: str, style: str | None = None) -> dict:
    return {
        "contents": [
            {
                "parts": [
                    {"text": build_prompt_text(text, style)},
                ]
            }
        ],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {
                        "voiceName": voice,
                    }
                }
            },
        },
    }


def build_dialogue_payload(
    text: str,
    speaker1: tuple[str, str],
    speaker2: tuple[str, str],
    style: str | None = None,
) -> dict:
    return {
        "contents": [
            {
                "parts": [
                    {"text": build_prompt_text(text, style)},
                ]
            }
        ],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "multiSpeakerVoiceConfig": {
                    "speakerVoiceConfigs": [
                        {
                            "speaker": speaker1[0],
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {"voiceName": speaker1[1]}
                            },
                        },
                        {
                            "speaker": speaker2[0],
                            "voiceConfig": {
                                "prebuiltVoiceConfig": {"voiceName": speaker2[1]}
                            },
                        },
                    ]
                }
            },
        },
    }


def call_gemini_tts(model: str, payload: dict, api_key: str, timeout: int = 120) -> tuple[bytes, str]:
    url = f"{API_BASE}/{model}:generateContent"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")
        raise RuntimeError(f"Gemini TTS HTTP {err.code}: {detail}") from err
    except urllib.error.URLError as err:
        raise RuntimeError(f"Network error calling Gemini TTS: {err.reason}") from err

    data = json.loads(raw.decode("utf-8"))
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini TTS returned no candidates: {json.dumps(data)[:400]}")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    pcm_chunks: list[bytes] = []
    mime_type = "audio/L16;codec=pcm;rate=24000"
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data")
        if inline and inline.get("data"):
            mime_type = inline.get("mimeType") or inline.get("mime_type") or mime_type
            pcm_chunks.append(base64.b64decode(inline["data"]))

    if not pcm_chunks:
        raise RuntimeError("Gemini TTS response did not contain audio inlineData.")
    return b"".join(pcm_chunks), mime_type


def parse_pcm_rate(mime_type: str, default_rate: int = 24000) -> int:
    m = re.search(r"rate=(\d+)", mime_type, flags=re.IGNORECASE)
    return int(m.group(1)) if m else default_rate


def write_raw_pcm_to_wav(pcm_bytes: bytes, wav_path: Path, sample_rate: int = 24000, channels: int = 1) -> float:
    """Wrap raw 16-bit signed little-endian PCM bytes into a standard WAV container."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    # Trim any stray odd byte so 16-bit frame alignment is guaranteed
    usable = len(pcm_bytes) - (len(pcm_bytes) % (2 * channels))
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes[:usable])
    return (usable / (2 * channels)) / float(sample_rate)


def transcode_audio(
    src_bytes: bytes,
    mime_type: str,
    out_path: Path,
    target_sr: int = DEFAULT_OUT_SR,
    channels: int = 1,
) -> float:
    """Save Gemini audio payload to WAV/MP3/M4A at target sample rate, returning exact duration_s."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    is_pcm = ("pcm" in mime_type.lower()) or ("audio/l16" in mime_type.lower())

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        if is_pcm:
            src_sr = parse_pcm_rate(mime_type, default_rate=24000)
            raw_wav = tmp / "raw.wav"
            raw_dur = write_raw_pcm_to_wav(src_bytes, raw_wav, sample_rate=src_sr, channels=1)
            src_file = raw_wav
            if not ffmpeg and out_path.suffix.lower() == ".wav" and target_sr == src_sr and channels == 1:
                shutil.copyfile(raw_wav, out_path)
                return round(raw_dur, 4)
        else:
            ext = ".wav" if "wav" in mime_type.lower() else ".mp3"
            src_file = tmp / f"raw{ext}"
            src_file.write_bytes(src_bytes)

        if not ffmpeg:
            raise RuntimeError("FFmpeg is required in PATH to convert/resample audio.")

        ext_out = out_path.suffix.lower()
        cmd = [ffmpeg, "-y", "-v", "error", "-i", str(src_file), "-ar", str(target_sr), "-ac", str(channels)]
        if ext_out == ".wav":
            cmd += ["-c:a", "pcm_s16le"]
        elif ext_out == ".mp3":
            cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
        else:
            cmd += ["-c:a", "aac", "-b:a", "192k"]
        cmd.append(str(out_path))
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg audio conversion failed: {proc.stderr.decode('utf-8', 'replace').strip()}")

    return probe_audio_duration(out_path)


def probe_audio_duration(audio_path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        cmd = [
            ffprobe, "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if proc.returncode == 0:
            try:
                return round(float(proc.stdout.decode().strip()), 4)
            except ValueError:
                pass
    if audio_path.suffix.lower() == ".wav":
        with wave.open(str(audio_path), "rb") as wf:
            return round(wf.getnframes() / float(wf.getframerate()), 4)
    return 0.0


def estimate_word_timings(text: str, start_s: float, duration_s: float) -> list[dict]:
    """Generate clean proportional word timings (character+punctuation weighted)
    so downstream kinetic typography stays compatible with words.json schema.
    """
    tokens = [tok for tok in re.split(r"\s+", text.strip()) if tok]
    if not tokens or duration_s <= 0:
        return []

    weights: list[float] = []
    for tok in tokens:
        clean = re.sub(r"[^\w]", "", tok)
        w = max(2.0, float(len(clean)))
        if tok.endswith((".", "!", "?")):
            w += 3.5
        elif tok.endswith((",", ";", ":")):
            w += 1.8
        weights.append(w)

    total_w = sum(weights)
    # Trim tiny natural head/tail breath (~0.08s each when clip is long enough)
    pad = min(0.08, duration_s * 0.08)
    usable = max(0.05, duration_s - 2.0 * pad)
    cur = start_s + pad
    words: list[dict] = []
    for tok, w in zip(tokens, weights):
        wdur = usable * (w / total_w)
        words.append(
            {
                "word": tok,
                "start_s": round(cur, 4),
                "end_s": round(cur + wdur, 4),
                "duration_s": round(wdur, 4),
                "estimated": True,
            }
        )
        cur += wdur
    return words


def parse_speaker_pair(spec: str) -> tuple[str, str]:
    if "=" not in spec:
        raise RuntimeError(f"Speaker spec must be 'Name=VoiceName' (got: {spec!r})")
    name, voice = spec.split("=", 1)
    name, voice = name.strip(), voice.strip()
    if not name or not voice:
        raise RuntimeError(f"Invalid speaker spec: {spec!r}")
    return name, voice


def cmd_voices(_args: argparse.Namespace) -> dict:
    return {
        "default_model": DEFAULT_MODEL,
        "default_voice": DEFAULT_VOICE,
        "count": len(VOICES),
        "voices": [
            {"name": k, "gender": v[0], "trait": v[1], "description": v[2]}
            for k, v in VOICES.items()
        ],
    }


def cmd_voice(args: argparse.Namespace) -> dict:
    text = args.text
    if args.text_file:
        text = args.text_file.read_text(encoding="utf-8").strip()
    if not text:
        raise RuntimeError("Provide narration text via --text or --text-file.")

    payload = build_single_payload(text=text, voice=args.voice, style=args.style)
    endpoint = f"{API_BASE}/{args.model}:generateContent"
    if args.dry_run:
        return {
            "dry_run": True,
            "endpoint": endpoint,
            "model": args.model,
            "voice": args.voice,
            "out": str(args.out),
            "payload": payload,
        }

    api_key = load_api_key(args.env_file)
    audio_bytes, mime_type = call_gemini_tts(args.model, payload, api_key)
    dur_s = transcode_audio(audio_bytes, mime_type, args.out, target_sr=args.sample_rate, channels=args.channels)
    words = estimate_word_timings(text, start_s=0.0, duration_s=dur_s)

    if args.timings_out:
        args.timings_out.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "provider": "gemini-tts",
            "model": args.model,
            "voice": args.voice,
            "audio": str(args.out),
            "duration_s": dur_s,
            "text": text,
            "timing_mode": "segment_proportional_estimate",
            "words": words,
        }
        args.timings_out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "provider": "gemini-tts",
        "model": args.model,
        "voice": args.voice,
        "mime_type": mime_type,
        "out": str(args.out),
        "duration_s": dur_s,
        "word_count": len(words),
        "timings_out": str(args.timings_out) if args.timings_out else None,
    }


def cmd_dialogue(args: argparse.Namespace) -> dict:
    text = args.text
    if args.text_file:
        text = args.text_file.read_text(encoding="utf-8").strip()
    if not text:
        raise RuntimeError("Provide dialogue transcript via --text or --text-file.")

    sp1 = parse_speaker_pair(args.speaker1)
    sp2 = parse_speaker_pair(args.speaker2)
    payload = build_dialogue_payload(text=text, speaker1=sp1, speaker2=sp2, style=args.style)
    endpoint = f"{API_BASE}/{args.model}:generateContent"
    if args.dry_run:
        return {
            "dry_run": True,
            "endpoint": endpoint,
            "model": args.model,
            "speakers": [sp1, sp2],
            "out": str(args.out),
            "payload": payload,
        }

    api_key = load_api_key(args.env_file)
    audio_bytes, mime_type = call_gemini_tts(args.model, payload, api_key)
    dur_s = transcode_audio(audio_bytes, mime_type, args.out, target_sr=args.sample_rate, channels=args.channels)

    if args.timings_out:
        args.timings_out.parent.mkdir(parents=True, exist_ok=True)
        doc = {
            "provider": "gemini-tts",
            "model": args.model,
            "speakers": [{"speaker": sp1[0], "voice": sp1[1]}, {"speaker": sp2[0], "voice": sp2[1]}],
            "audio": str(args.out),
            "duration_s": dur_s,
            "text": text,
            "timing_mode": "segment_proportional_estimate",
            "words": estimate_word_timings(text, 0.0, dur_s),
        }
        args.timings_out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "provider": "gemini-tts",
        "model": args.model,
        "speakers": [{"speaker": sp1[0], "voice": sp1[1]}, {"speaker": sp2[0], "voice": sp2[1]}],
        "mime_type": mime_type,
        "out": str(args.out),
        "duration_s": dur_s,
        "timings_out": str(args.timings_out) if args.timings_out else None,
    }


def cmd_script(args: argparse.Namespace) -> dict:
    """Generate a multi-segment narration stem with automatic zero-overlap spacing and exact segment timings.

    Input JSON format:
    [
      {"id": "s1", "voice": "Kore", "style": "Calm intimate narration", "text": "...", "pause_after_s": 1.2},
      {"id": "s2", "voice": "Charon", "style": "Warm deep father voice", "text": "...", "pause_after_s": 1.5}
    ]
    """
    spec = json.loads(args.script_json.read_text(encoding="utf-8"))
    if isinstance(spec, dict) and "segments" in spec:
        segments_in = spec["segments"]
    elif isinstance(spec, list):
        segments_in = spec
    else:
        raise RuntimeError("Script JSON must be a list of segment objects or {'segments': [...]}.")

    if args.dry_run:
        previews = []
        for idx, seg in enumerate(segments_in):
            voice = seg.get("voice") or args.voice
            previews.append({
                "id": seg.get("id") or f"seg_{idx+1:02d}",
                "voice": voice,
                "style": seg.get("style"),
                "text": seg["text"],
                "pause_after_s": float(seg.get("pause_after_s", args.default_pause)),
            })
        return {
            "dry_run": True,
            "model": args.model,
            "segment_count": len(previews),
            "out": str(args.out),
            "segments": previews,
        }

    api_key = load_api_key(args.env_file)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg is required in PATH to stitch multi-segment script audio.")

    seg_dir = args.out.parent / f"{args.out.stem}_segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    sr = args.sample_rate
    ch = args.channels
    cursor_s = max(0.0, float(args.lead_in))
    timeline: list[dict] = []
    filter_inputs: list[str] = []
    adelay_chains: list[str] = []

    for idx, seg in enumerate(segments_in):
        seg_id = seg.get("id") or f"seg_{idx+1:02d}"
        voice = seg.get("voice") or args.voice
        style = seg.get("style")
        text = seg["text"].strip()
        explicit_start = seg.get("start_s")
        start_s = max(cursor_s, float(explicit_start)) if explicit_start is not None else cursor_s

        payload = build_single_payload(text=text, voice=voice, style=style)
        audio_bytes, mime_type = call_gemini_tts(args.model, payload, api_key)
        seg_wav = seg_dir / f"{seg_id}.wav"
        dur_s = transcode_audio(audio_bytes, mime_type, seg_wav, target_sr=sr, channels=ch)

        words = estimate_word_timings(text, start_s=start_s, duration_s=dur_s)
        timeline.append(
            {
                "id": seg_id,
                "voice": voice,
                "style": style,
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
    cmd = [ffmpeg, "-y", "-v", "error", *filter_inputs, "-filter_complex", fc, "-map", "[out]", "-ar", str(sr), "-ac", str(ch)]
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
            "provider": "gemini-tts",
            "model": args.model,
            "audio": str(args.out),
            "sample_rate": sr,
            "duration_s": round(total_dur, 4),
            "timing_mode": "exact_segment_plus_proportional_words",
            "segments": timeline,
        }
        args.timings_out.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "provider": "gemini-tts",
        "model": args.model,
        "out": str(args.out),
        "duration_s": round(total_dur, 4),
        "segment_count": len(timeline),
        "timings_out": str(args.timings_out) if args.timings_out else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Gemini TTS generator for Motion Director (voice, dialogue, multi-segment script)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # voices
    p_list = sub.add_parser("voices", help="List all 30 built-in Gemini TTS prebuilt voices")
    p_list.add_argument("--json", action="store_true")

    # Shared helper to attach common args
    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--model", type=str, default=DEFAULT_MODEL, help=f"Gemini TTS model (default: {DEFAULT_MODEL})")
        p.add_argument("--style", type=str, help="Natural language direction for tone, emotion, or pacing")
        p.add_argument("--out", type=Path, required=True, help="Output audio path (.wav recommended, or .mp3)")
        p.add_argument("--timings-out", type=Path, help="Optional JSON output for segment/word timings")
        p.add_argument("--sample-rate", type=int, default=DEFAULT_OUT_SR, help=f"Output sample rate Hz (default: {DEFAULT_OUT_SR})")
        p.add_argument("--channels", type=int, default=1, choices=[1, 2], help="Output channels (1=mono, 2=stereo)")
        p.add_argument("--env-file", type=Path, help="Optional .env file containing GEMINI_API_KEY")
        p.add_argument("--dry-run", action="store_true", help="Validate payload locally without calling API")
        p.add_argument("--json", action="store_true")

    # voice (single-speaker)
    p_voice = sub.add_parser("voice", help="Generate single-speaker narration via Gemini TTS")
    p_voice.add_argument("--text", type=str, help="Narration text")
    p_voice.add_argument("--text-file", type=Path, help="Path to text file")
    p_voice.add_argument("--voice", type=str, default=DEFAULT_VOICE, help=f"Prebuilt voice name (default: {DEFAULT_VOICE})")
    add_common(p_voice)

    # dialogue (2-speaker)
    p_dial = sub.add_parser("dialogue", help="Generate 2-speaker dialogue in a single Gemini TTS request")
    p_dial.add_argument("--text", type=str, help="Dialogue transcript with speaker labels")
    p_dial.add_argument("--text-file", type=Path, help="Path to dialogue text file")
    p_dial.add_argument("--speaker1", type=str, required=True, help="First speaker mapping, e.g. 'Narrator=Kore'")
    p_dial.add_argument("--speaker2", type=str, required=True, help="Second speaker mapping, e.g. 'Ayah=Charon'")
    add_common(p_dial)

    # script (multi-segment auto-paced stem)
    p_script = sub.add_parser("script", help="Generate multi-segment voice stem with automatic zero-overlap timing")
    p_script.add_argument("--script-json", type=Path, required=True, help="Path to JSON array of segments")
    p_script.add_argument("--voice", type=str, default=DEFAULT_VOICE, help=f"Fallback voice name (default: {DEFAULT_VOICE})")
    p_script.add_argument("--lead-in", type=float, default=0.8, help="Initial silence before segment 1 in seconds (default: 0.8)")
    p_script.add_argument("--default-pause", type=float, default=1.0, help="Default pause between segments in seconds (default: 1.0)")
    p_script.add_argument("--total-duration", type=float, help="Optional fixed total output duration (pads/trims cleanly)")
    add_common(p_script)

    args = parser.parse_args()
    try:
        if args.command == "voices":
            res = cmd_voices(args)
        elif args.command == "voice":
            res = cmd_voice(args)
        elif args.command == "dialogue":
            res = cmd_dialogue(args)
        elif args.command == "script":
            res = cmd_script(args)
        else:
            raise RuntimeError(f"Unknown command: {args.command}")
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if getattr(args, "json", False):
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        if args.command == "voices":
            print(f"Gemini TTS voices ({res['count']}, default model: {res['default_model']}):")
            for v in res["voices"]:
                print(f"  - {v['name']:<14} [{v['gender']:<6}] {v['trait']:<14} — {v['description']}")
        elif res.get("dry_run"):
            print(f"DRY RUN OK ({args.command}) -> {res.get('out')}")
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(f"Saved Gemini TTS audio -> {res['out']} ({res['duration_s']}s)")
            if res.get("timings_out"):
                print(f"Saved timings -> {res['timings_out']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
