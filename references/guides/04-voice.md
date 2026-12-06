# Guide 04 · Voice, Narration & Word Timings

When a video has narration, **the voice is the director of pacing and the leader of the mix**.

## 1. Script Pacing Targets
- **Normal explainer pace:** `2.2–2.5 words/second` (~135–150 WPM).
  - 15-second video → **30–35 words max**.
  - 30-second video → **65–75 words max**.
  - 60-second video → **130–150 words max**.
- Write short, concrete sentences (6–12 words each) with natural pauses between ideas so visuals have room to breathe.

## 2. Choose Engine & Voice Character First (Phase 0 Intake)

Always ask the user to pick:
1. **Voice-Over Engine:** `Edge TTS` (gratis, tanpa API key) vs `Gemini TTS` (`GEMINI_API_KEY`, 30 suara + kontrol emosi/aksen) vs `ElevenLabs API` (`ELEVENLABS_API_KEY`, studio + SFX).
2. **Voice Character Type** (single or multi-character for stories with >1 speaker):

| Jenis Karakter | Edge TTS (`edge_vo.py`) | Gemini TTS (`gemini_tts.py`) | ElevenLabs (`eleven.py`) |
| :--- | :--- | :--- | :--- |
| **Reflektif / Lembut / Puitis** | `id_female_reflective` (`id-ID-GadisNeural`) | Female: `Despina`, `Achernar`, `Vindemiatrix` · Male: `Enceladus`, `Algieba` | Rachel / Bella / soft multilingual voice ID |
| **Hangat / Storytelling / Akrab** | `id_male_warm` (`id-ID-ArdiNeural`) / `id_female_reflective` | Female: `Sulafat`, `Kore`, `Callirrhoe` · Male: `Achird`, `Umbriel` | George (`JBFqnCBsd6RMkjVDRZzb`) / Sarah |
| **Berwibawa / Dewasa / Suara Ayah** | `id_male_father` (`id-ID-ArdiNeural`, `-14%`, `-12Hz`) | Male: `Charon`, `Algenib`, `Orus` · Female: `Gacrux` | Adam / Bill / deep mature voice ID |
| **Muda / Kasual / POV** | `id_female_youthful` / `id_male_warm` | Female: `Leda`, `Aoede` · Male: `Zubenelgenubi`, `Puck` | Liam / Jessica / youthful voice ID |
| **Ceria / Energik / Promo** | `id_female_energetic` / `id_male_energetic` | Female: `Laomedeia`, `Zephyr`, `Pulcherrima` · Male: `Puck`, `Fenrir`, `Sadachbia` | Charlie / upbeat promo voice ID |
| **Informatif / Dokumenter / Explainer** | `id_male_warm` / `en_male_deep` | Male: `Rasalgethi`, `Sadaltager`, `Iapetus`, `Schedar`, `Alnilam` · Female: `Erinome`, `Autonoe` | George (`JBFqnCBsd6RMkjVDRZzb`) / Brian |

Run `python3 scripts/edge_vo.py voices` or `python3 scripts/gemini_tts.py voices` anytime to display the full list with gender and traits.

## 3. Generate Voice + Word Timings First

### Option A · Edge TTS (`scripts/edge_vo.py`) — Free, No API Key
Returns exact `WordBoundary` per-word timestamps and supports zero-overlap multi-segment scripts:
```bash
python3 scripts/edge_vo.py voice \
  --preset id_female_reflective \
  --text "Cerita singkat dengan narasi lembut." \
  --out work/voice.wav \
  --timings-out work/words.json
```
Or multi-segment script (zero overlap automatically):
```bash
python3 scripts/edge_vo.py script \
  --script-json work/script.json \
  --lead-in 1.0 --default-pause 1.2 --total-duration 60.0 \
  --out work/voice_stem.wav --timings-out work/words.json
```

### Option B · Gemini TTS (`scripts/gemini_tts.py`) — Expressive + Indonesian Accents
Requires `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) in environment or `.env`. Uses `gemini-2.5-flash-preview-tts` (or `gemini-2.5-pro-preview-tts`) with natural-language tone/emotion/accent direction (`id-ID` fully supported across all 30 voices):

- **Single-speaker narration (48 kHz WAV + timings):**
  ```bash
  python3 scripts/gemini_tts.py voice \
    --voice Kore \
    --style "Bacakan dalam bahasa Indonesia hangat, pelan, dan reflektif" \
    --text "Your script here." \
    --out work/voice.wav \
    --timings-out work/words.json
  ```
- **2-speaker dialogue in one call:**
  ```bash
  python3 scripts/gemini_tts.py dialogue \
    --speaker1 "Narrator=Leda" \
    --speaker2 "Ayah=Charon" \
    --style "Intimate Indonesian storytelling" \
    --text "Narrator: Aku teringat suara Ayah.\nAyah: Lidah dan jarimu itu amanah." \
    --out work/voice.wav
  ```
- **Multi-segment auto-paced script (recommended for 30s–60s films — zero overlap + exact segment timings):**
  ```bash
  python3 scripts/gemini_tts.py script \
    --script-json work/script.json \
    --lead-in 1.0 \
    --default-pause 1.2 \
    --total-duration 60.0 \
    --out work/voice_stem.wav \
    --timings-out work/words.json
  ```

### Option C · ElevenLabs (`scripts/eleven.py`) — Studio + SFX/Music
Requires `ELEVENLABS_API_KEY` and returns exact character-aligned per-word timestamps:
```bash
python3 scripts/eleven.py voice \
  --text "Describe the video. Every frame is written in code." \
  --out work/voice.mp3 \
  --timings-out work/words.json
```
Drive kinetic typography and visual reveals directly from `words.json` (`start_s`, `end_s`) so key words land on screen the exact frame they are spoken (or 1–2 frames early for crisp anticipation).

## 4. Voice Leads the Mix (Loudness Targets)
- Measure voice stem vs music bed separately with `loudness.py`:
  ```bash
  python3 scripts/loudness.py work/draft.mp4 --voice work/voice.wav --bed work/music.wav --json
  ```
- **Target separation:** Voice integrated loudness should sit **+6 LU to +12 LU above the music bed** during spoken segments.
- **Ducking:** Apply smooth sidechain ducking (attack `20–40ms`, release `250–400ms`, reduction `-8 dB` to `-12 dB`) or carve `1.5–4 kHz` gently (`-3 dB` EQ dip) in the music bed so speech stays effortless to understand on phone speakers.

## 5. Caption & Kinetic Type Sync
- Never dump full paragraphs on screen while a narrator speaks. Display only **2–5 punchy anchor words** per phrase, synced to the spoken beat.
- For lyric videos, show the active line centered with high contrast and highlight each word on its exact `start_s` frame.
