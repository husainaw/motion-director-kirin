# Curated Open-Source Ecosystem & License Map (`REPOS.md`)

`motion-director` pairs our deterministic review tools with the strongest open-source programmatic video engines and community agent skill packs. Install these directly from their official GitHub repositories — never from untrusted re-uploads.

---

## 1. Core Engines & Skill Packs

| Project | Role | Official Source / Install | License & Watch-Outs |
| :--- | :--- | :--- | :--- |
| **HyperFrames** | Deterministic web-to-video renderer (HTML, CSS, SVG, Canvas, GSAP → MP4) | `github.com/heygen-com/hyperframes`<br>Claude Code: `claude plugin marketplace add heygen-com/hyperframes` | Open-source (check repo `LICENSE` before redistributing bundled binaries). Ideal default for 2D motion graphics. |
| **GSAP** | Industry-standard timeline & easing engine (`gsap.timeline`, `expo.out`, scrub via `tl.time(t)`) | `npm install gsap` / `github.com/greensock/GSAP` | **GSAP Standard License** (free for most commercial projects including client videos; review GSAP licensing for paid multi-user SaaS video builders). |
| **Three.js** | Deterministic 3D WebGL scene, lighting, shaders, and camera rendering | `npm install three` / `github.com/mrdoob/three.js` | **MIT License** — fully permissive for commercial & client work. |
| **Remotion** | React + TypeScript programmatic video framework (`useCurrentFrame`, `spring`, Studio) | `npx create-video@latest` / `github.com/remotion-dev/remotion` | **Remotion License** — free for individuals and companies with **<= 3 employees**; larger companies require a paid Company License. |
| **FFmpeg** | Frame stitching, contact sheets, hit strips, EBU R128 loudness & H.264/AAC encoding | Official packages (`winget`, `brew`, `apt`, `pkg`) | **LGPL 2.1+ / GPL 2+** depending on build flags (using FFmpeg as an external CLI tool to render client videos is standard and safe). |

---

## 2. Community Agent Skill Packs (Optional)

You can pull community motion-design skill packs from GitHub to extend the agent's engine knowledge:
- **HyperFrames Skill:** `heygen-com/hyperframes` — Teaches agents deterministic HTML/GSAP video compositions and CLI rendering.
- **Motion Graphics Skills:** Community repositories such as `motion-graphics-skills` (GSAP atomic motion principles, multi-phase scene blueprints, kinetic typography patterns).
- **Remotion Best Practices Skill:** `remotion-dev/skills` (or official Remotion docs skill) — Best practices for deterministic `<Sequence>`, `<Audio>`, and asset preloading in React.

---

## 3. When to Pick Which Stack

1. **Fastest 2D / Kinetic Type / Logo Sting / Promo:** `HyperFrames + HTML/SVG + GSAP`
2. **Complex SaaS UI / Data-Driven Batch Renders / Multi-Scene Explainers:** `Remotion (React + TS)`
3. **Real 3D Hardware, Spatial Geometry, Custom Shaders:** `Three.js + GSAP` (captured via HyperFrames, Playwright, or Remotion)
4. **Optional Voice / SFX / Music Stems:** `ElevenLabs API` via `scripts/eleven.py` (commercial rights follow your ElevenLabs plan tier)
5. **No-Browser / Low-Resource / Termux Environments:** `Python (Pillow/SVG) + FFmpeg` for crisp vector/typographic videos without Chromium overhead.
