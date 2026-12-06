# Guide 07 · Typography & Fonts (Kirin / HarmonyOS / Android / Termux)

Typography carries half the perceived quality of a motion graphics piece. Treat font loading and sizing as hard engineering constraints.

## 1. Zero-Fallback Font Loading
- **Python / Pillow on Huawei Kirin & Termux:** Never rely on `ImageFont.load_default()` (tiny pixelated bitmap). Always resolve verified system TrueType fonts via `scripts/vulkan_canvas.py` (`resolve_font(role, size)`) or `scripts/hw_encode.py` (`resolve_system_font(role)`):
  - **Display / Sans Bold (`sans_bold`):** `/system/fonts/HarmonyOS_Sans.ttf` → `/system/fonts/DroidSans-Bold.ttf` → `$PREFIX/share/fonts/TTF/DejaVuSans-Bold.ttf`
  - **Body / Sans Regular (`sans_regular`):** `/system/fonts/HarmonyOS_Sans.ttf` → `/system/fonts/Roboto-Regular.ttf` → `$PREFIX/share/fonts/TTF/DejaVuSans.ttf`
  - **Condensed (`sans_condensed`):** `/system/fonts/HarmonyOS_Sans_Condensed.ttf` → `$PREFIX/share/fonts/TTF/DejaVuSansCondensed-Bold.ttf`
  - **Editorial Serif (`serif_bold` / `serif_regular`):** `/system/fonts/NotoSerif-Bold.ttf` / `/system/fonts/NotoSerif-Regular.ttf` → `$PREFIX/share/fonts/TTF/DejaVuSerif-Bold.ttf`
  - **Mono / HUD (`mono`):** `/system/fonts/DroidSansMono.ttf` → `$PREFIX/share/fonts/TTF/DejaVuSansMono-Bold.ttf`
- **Web / Headless Renderers:** Self-host `.woff2`/`.ttf` fonts inside `assets/fonts/`, declare `@font-face` with `font-display: block`, and always `await document.fonts.ready` before frame 0.

## 2. Pairing Rules
- **Maximum 2 font families per video:**
  - **Display / Headline:** Clean neo-grotesque sans (*HarmonyOS Sans*, *Inter*, *Plus Jakarta Sans*, *Syne*) or editorial serif (*Noto Serif*, *Instrument Serif*, *Playfair Display*).
  - **Mono / Metadata (optional):** Clean monospace (*DroidSansMono*, *DejaVuSansMono*, *JetBrains Mono*) for timers, BPM badges, HUD counters, specs, or code accents.
- Tighten display letter-spacing (`-0.03em` to `-0.05em`) and line-height (`0.95–1.08`) so large headlines feel sculptural rather than loose web paragraphs.

## 3. Minimum Sizes for Mobile Readability
Assume at least 70% of viewers watch on a phone screen:
- **`1920x1080` (16:9):** Hero display `96–180px`, subhead `40–56px`, micro-label `24–30px` (never smaller than `22px`).
- **`1080x1920` (9:16):** Hero display `88–140px`, subhead `42–56px`, micro-label `26–32px`.

## 4. Kinetic Type Animation Rules
- **Mask-reveal (`overflow: hidden` + `translateY(110%) → 0%`)** looks far cleaner than generic opacity fades.
- Animate **words or lines**, not individual characters, whenever a phrase exceeds 3 words (per-character stagger becomes noisy fast).
- Never warp aspect ratio (`scaleX`/`scaleY` unevenly) unless executing a deliberate rubber-hose/squash-and-stretch beat hit.
- Keep `text-rendering: geometricPrecision` and `-webkit-font-smoothing: antialiased` on dark backgrounds.
