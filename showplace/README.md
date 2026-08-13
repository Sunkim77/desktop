# Atelier Nocturne — an artist showplace

A dark-mode-first, gallery-grade portfolio site for the (fictional) artist
**Séraphine Voss**. Built as a self-contained, dependency-free static site that
leans into the 2025–2026 trends for artist portfolios: minimalism, generous
negative space, immersive single-page scroll, elegant typographic hierarchy,
and Awwwards-style micro-interactions.

![Atelier Nocturne — hero](assets/works/hero.svg)

## Art direction

| Principle | How it shows up |
|---|---|
| **Minimal & spacious** | Borderless, fluid layout; the artwork carries the page. |
| **Dark by default** | Deep near-black ground with a warm gold-leaf + dusty-rose accent; a light/dark toggle (persisted) for daylight viewing. |
| **High-impact gallery** | Asymmetric 12-column editorial grid, full-bleed frames, hover reveals, and an immersive lightbox with keyboard nav. |
| **Single-page narrative** | Hero → Statement → Works → About → Exhibitions → Contact, read as one scroll. |
| **Typographic elegance** | *Fraunces* (expressive optical serif) paired with *Space Grotesk* on a fluid `clamp()` type scale. |
| **Micro-interactions** | Numeric preloader, blend-mode custom cursor with a "VIEW" state, magnetic contact link, scroll-reveal, hero parallax, hover-preview exhibition index, reading-progress bar. |

Everything respects `prefers-reduced-motion` and degrades gracefully.

## Original artwork — no external images

The gallery ships with **zero stock or copyrighted imagery**. Every plate is an
original, seeded generative composition rendered to SVG by
[`js/generate-art.js`](js/generate-art.js) — five drawing systems:

- **Flow field** — noise-steered ink hairs (*Liminal Tide*, *Undertow*)
- **Gradient mesh** — soft chromatic pigment fog (*Nocturne*, *Aurora Veil*)
- **Orbital** — concentric arcs & orbiting bodies (*Orrery*, *Ephemeris*)
- **Strata** — sedimentary bands (*Sediment*)
- **Fracture** — tectonic shards (*Faultline*, *Tessera*)

The generator is deterministic — the same seed always yields the same piece.

```bash
# Regenerate the series (writes to assets/works/):
node js/generate-art.js
```

## Run it

No build step. Open `index.html` directly, or serve the folder:

```bash
python3 -m http.server 8099
# → http://localhost:8099
```

> The site loads *Fraunces* and *Space Grotesk* from Google Fonts when online,
> and falls back to system serif/grotesk stacks offline.

## Structure

```
showplace/
├── index.html            # markup: nav, hero, statement, works, about, exhibitions, contact, lightbox
├── css/styles.css        # design system, layout, components, motion, responsive
├── js/
│   ├── gallery.js        # embedded works manifest → renders the grid
│   ├── main.js           # preloader, cursor, reveals, theme, lightbox, parallax
│   └── generate-art.js   # generative SVG art engine (Node)
└── assets/works/         # generated SVG plates + manifest.json
```
