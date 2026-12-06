# Guide 02 · Beat Sync & Timing

A motion piece feels 10× more expensive when visual energy locks onto the exact millisecond of the music.

## 1. Extract the Real Grid First
Never guess BPM from a song's filename or website listing (many tracks have intro silence or slight tempo drift). Always run:
```bash
python3 scripts/beat_grid.py song.mp3 --out work/beat_grid.json --click-out work/click_check.wav
```
Inspect `beat_grid.json`:
- `bpm`: Detected tempo.
- `offset_s`: Timestamp of the first detected beat.
- `beats`: Exact timestamps (seconds) of every beat.
- `bars`: Exact timestamps of every downbeat (beat 1 of each bar).

## 2. Frame-Quantized Timing
Convert beat timestamps to exact integer frames at your target FPS (`30` or `60`):
```js
const hitFrame = Math.round(beatTimeSec * FPS);
const hitTimeExact = hitFrame / FPS;
```
Quantizing to integer frames prevents half-frame blur and ensures `hit_strip.py` sees the impact squarely on frame `0f`.

## 3. Anatomy of a Visual Hit
A hit that *starts* moving on the beat looks **late** to the human eye. Instead, align the **arrival / peak contrast** to the beat:
- **Anticipation (`hitFrame - 4` to `hitFrame - 2`):** Brief wind-up, subtle contraction, or rapid whip movement.
- **Impact (`hitFrame`, `0f`):** Peak scale, brightest flash/accent swap, hard cut, or typography lock-in.
- **Settle (`hitFrame + 1` to `hitFrame + 10`):** Exponential deceleration (`expo.out`) or tiny damped overshoot (`1.04 → 1.00`).

## 4. Cutting Cadence by Energy
- **Calm / Brand / Logo (80–110 BPM):** Cut every **2 bars (8 beats)**; let subtle secondary accents pulse on half-bars.
- **Product Promo (115–135 BPM):** Cut every **1 bar (4 beats)**; escalate to **half-bar (2 beats)** during the final climax.
- **High-Energy / Drop (140–160 BPM):** Rapid **1-beat** staccato cuts for 1 bar, followed by a **full stop (freeze/breather)** on the final downbeat for maximum contrast.

## 5. Verification Rule
Every major drop or scene transition listed in `shot_list.json` must be inspected with:
```bash
python3 scripts/hit_strip.py work/draft.mp4 --beat-grid work/beat_grid.json --bars 1,3,5 --out-dir work/hits
```
If the impact arrives at `+2f` or `-2f` instead of `0f`, adjust the animation lead-in offset and re-render.
