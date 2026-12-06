# Guide 03 · Sound First & Audio Design

Picture supports sound just as much as sound supports picture. Lock your audio timeline before animating.

## 1. Sample-Zero Alignment Rule
- Always start the audio track at **sample 0 (`0.000s`)** in the final mux unless the user explicitly asks for an offset (e.g., `--start 12.4`).
- Avoid MP3 encoder padding drift by converting working music stems to uncompressed **48 kHz, 16-bit PCM WAV** before mixing and muxing into MP4:
  ```bash
  ffmpeg -y -i song.mp3 -ar 48000 -ac 2 work/song_48k.wav
  ```

## 2. Three-Layer Audio Architecture
Treat audio as three distinct stems with clear roles:
1. **Voice / Narration (Top priority):** Centered mono/dual-mono, crisp intelligibility.
2. **SFX / Punctuation (Mid priority):** Short, dry impacts, clicks, paper snaps, glass ticks, and subtle risers tied directly to visual motion.
3. **Music Bed (Foundation):** Sets groove and emotional tone; never fights the voice.

## 3. SFX Restraint Rules
- **Less is cleaner:** Place SFX only on **hero transitions, logo locks, and major text hits** — not on every single floating letter.
- **Riser → Silence → Impact:** A 0.4s–0.8s subtle riser followed by 1–2 frames of micro-silence right before a downbeat impact makes the cut feel cinema-grade.
- **Avoid harsh high-frequency clipping:** Trim SFX levels `-6 dB` to `-12 dB` below the main impact peaks so the limiter in `master.py` never pumps.

## 4. Clean Fades & Endings
- Never end a video with a raw digital click. Apply a **5–15ms micro-fade** at `0.000s` (if trimmed mid-song) and a clean **0.3s–1.0s exponential tail/fade** or full rhythmic stop at the end.
- Always check final alignment after muxing:
  ```bash
  python3 scripts/align_check.py song.mp3 work/draft.mp4 --json
  ```
