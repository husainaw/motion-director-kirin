# Guide 01 · Taste & Visual System

Good programmatic motion graphics feel designed by one mind, not assembled from random widgets. Follow these concrete checks on every frame.

## 1. Color Discipline
- **Maximum 3 active colors per film:**
  1. **Canvas / Background** (e.g., `#0B0D10` deep charcoal or `#F7F7F5` warm paper — avoid harsh `#000000` or pure `#FFFFFF` unless intentional brutalism).
  2. **Primary Ink** (high contrast against canvas, WCAG AAA `>= 7:1` for headlines).
  3. **Single Accent Color** (reserved strictly for emphasis, hero objects, and hit-frame cues — max 15% of frame area).
- Use subtle tonal variations (opacity 8%–20%) for grids, hairline rules, and secondary cards instead of introducing new hues.

## 2. One System, Not a Slideshow
- Define **one recurring spatial anchor** (a shared grid, a persistent camera axis, a morphing geometric container, or a repeating hairline frame) that carries across cuts.
- **No PowerPoint transitions:** Never use generic fade-out-to-black + fade-in between unrelated scenes unless the audio has a genuine silence/breath. Prefer:
  - **Match cuts** (object A's exit trajectory becomes object B's entrance).
  - **Hard cuts on downbeats** with contrasting scale (wide → tight macro).
  - **Wipe/mask reveals** driven by a shape already on screen.

## 3. Text Discipline
- **Rare & readable:** Aim for **3–7 words per screen** in promos/reels; max **12 words** in explainers.
- **Minimum dwell time:** Keep any readable headline on screen for at least `max(1.2s, word_count * 0.32s)` after its entrance animation settles.
- **Safe margins:** Keep all text and logos inside a **10% margin** on `16:9` and **12% top / 18% bottom / 8% sides** on `9:16` (to avoid TikTok/Reels/Shorts UI overlays).

## 4. Motion Curves & Physics
- **Never use `linear` easing** for UI/typography entrances or exits (linear is only valid for continuous camera tracking, constant rotation, or ticker scrolls).
- **Default snappy motion:** `power4.out` / `expo.out` (`cubic-bezier(0.16, 1, 0.3, 1)`) for crisp entrances; `power3.in` for short exits; `power3.inOut` for camera moves.
- **Stagger with restraint:** `0.04s–0.08s` between characters/words/cards. Anything above `0.15s` feels sluggish unless synced directly to individual beats.
- **Micro-life during holds:** Nothing sits completely dead during a 2-second hold — add subtle 1–2% slow scale drift (`1.00 → 1.03`), gentle camera push, or light sweep.

## 5. Composition Checklist
- [ ] Does every frame have a clear **single focal point**?
- [ ] Is at least **35–50% of the canvas negative space**?
- [ ] Are stroke widths, corner radii, and spacing consistent across every scene?
- [ ] Would a single frozen frame from `sheet.py` look like a clean graphic design poster?
