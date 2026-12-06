# Guide 05 · Objective Self-Review Protocol

Never declare a render "done" based on reading code alone. Every draft must pass this 4-tool inspection protocol before mastering.

## 1. Visual Pacing Audit (`sheet.py`)
Generate a labelled contact sheet at 0.25 s intervals:
```bash
python3 scripts/sheet.py work/draft.mp4 --interval 0.25 --out work/sheet.png
```
Open `work/sheet.png` and inspect every tile for:
- **Dead opens / dead tails:** Frame `0.00s` should never be accidentally blank unless intentionally dark for a beat-1 reveal.
- **Clutter & overlap:** No colliding labels, clipped text at edges, or orphaned artifacts left over from the previous shot.
- **Visual rhythm:** You should *see* the pacing escalate and breathe across the grid — not 40 nearly identical frames.
- **Contrast & hierarchy:** Every headline must remain clearly readable even at small contact-sheet thumbnail size.

## 2. Hit-Frame Verification (`hit_strip.py`)
Inspect frames around every hero drop or scene cut:
```bash
python3 scripts/hit_strip.py work/draft.mp4 --beat-grid work/beat_grid.json --bars 1,3,5 --out-dir work/hits
```
Open each PNG strip (`-3f`, `-2f`, `-1f`, **`0f`**, `+1f`, `+2f`, `+3f`):
- **PASS:** Visual impact / new scene lock lands squarely on `0f` (or within `±1f` for soft eases).
- **FAIL:** Impact lands at `+2f` or later (feels sluggish) or `-3f` (feels rushed). Fix the animation lead-in and re-render.

## 3. Audio Balance Check (`loudness.py`)
```bash
python3 scripts/loudness.py work/draft.mp4 --json
```
Check thresholds:
- **Final mastered integrated loudness:** `-14.0 ± 1.0 LUFS`.
- **True peak:** `<= -1.0 dBTP` (zero clipping).
- **Voice over bed (when narration exists):** `+6.0 LU` to `+12.0 LU` delta.

## 4. Song Sync Drift Check (`align_check.py`)
```bash
python3 scripts/align_check.py song.mp3 work/draft.mp4 --json
```
Check thresholds:
- **`|drift_ms| <= 15`:** `PASS` — Tight to the ear and eye.
- **`15 < |drift_ms| <= 40`:** `WARN` — Noticeable on tight percussive cuts; check AAC/MP3 encoder padding.
- **`|drift_ms| > 40`:** `FAIL` — Re-mux using uncompressed 48 kHz WAV input and explicit `-ss`/`-itsoffset` correction.

## 5. Honest Critique Loop
If a draft fails *any* check above, write a concrete 3-bullet diagnosis (exact timestamp, root cause, exact code change), apply the fix, and re-run only the affected checks until all pass.
