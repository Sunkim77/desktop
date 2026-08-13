/*
 * generate-art.js
 * ---------------------------------------------------------------------------
 * Original generative artwork engine for the ATELIER NOCTURNE showplace.
 *
 * Produces a cohesive series of seeded SVG compositions. Everything is drawn
 * from scratch (flow fields, gradient meshes, orbital geometry, strata) so the
 * portfolio ships with zero external or copyrighted imagery. Deterministic:
 * the same seed always yields the same piece, so the gallery is reproducible.
 *
 *   node js/generate-art.js
 * ---------------------------------------------------------------------------
 */

'use strict'

const fs = require('fs')
const path = require('path')

const OUT = path.join(__dirname, '..', 'assets', 'works')

// -- deterministic PRNG (mulberry32) ---------------------------------------
function rng(seed) {
  let a = seed >>> 0
  return function () {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const lerp = (a, b, t) => a + (b - a) * t
const rnd = (r, a, b) => lerp(a, b, r())
const pick = (r, arr) => arr[Math.floor(r() * arr.length)]

// A restrained, gallery-grade palette. Muted pigments over deep grounds so
// each canvas reads as fine art rather than a UI gradient.
const GROUNDS = ['#0b0b0d', '#101014', '#0d0f12', '#121017', '#0c0e0d']
const PIGMENTS = [
  '#e8d9c3', // bone
  '#c8a26b', // ochre / gold
  '#8f5b4d', // terracotta
  '#6d7c6a', // sage
  '#4a6a7a', // slate blue
  '#a2657a', // dusty rose
  '#3f4a5c', // ink blue
  '#d98d5a', // amber
  '#7a6d8f', // muted violet
]

function header(w, h, extra = '') {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="xMidYMid slice" role="img">${extra}`
}

// Fine tooth-of-paper grain, applied as a soft overlay on every piece.
function grain(id, opacity) {
  return `
  <filter id="${id}">
    <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7" stitchTiles="stitch"/>
    <feColorMatrix type="saturate" values="0"/>
    <feComponentTransfer><feFuncA type="linear" slope="${opacity}"/></feComponentTransfer>
    <feComposite operator="over" in2="SourceGraphic"/>
  </filter>`
}

// ---------------------------------------------------------------------------
// 1. FLOW FIELD — thousands of ink hairs steered by layered noise.
// ---------------------------------------------------------------------------
function flowField(seed, w, h) {
  const r = rng(seed)
  const ground = pick(r, GROUNDS)
  const pal = shuffle(r, PIGMENTS).slice(0, 3)
  const paths = []
  const lines = 420
  const steps = 60
  const scale = rnd(r, 0.0016, 0.0032)
  const swirl = rnd(r, 1.4, 2.8)

  const noise = fieldNoise(r)

  for (let i = 0; i < lines; i++) {
    let x = rnd(r, -40, w + 40)
    let y = rnd(r, -40, h + 40)
    let d = `M${x.toFixed(0)} ${y.toFixed(0)}`
    for (let s = 0; s < steps; s++) {
      const ang = noise(x * scale, y * scale) * Math.PI * swirl
      x += Math.cos(ang) * 8
      y += Math.sin(ang) * 8
      if (x < -60 || x > w + 60 || y < -60 || y > h + 60) break
      d += ` L${x.toFixed(0)} ${y.toFixed(0)}`
    }
    const col = pick(r, pal)
    const op = rnd(r, 0.05, 0.4).toFixed(2)
    const sw = rnd(r, 0.4, 1.6).toFixed(2)
    paths.push(`<path d="${d}" fill="none" stroke="${col}" stroke-width="${sw}" stroke-opacity="${op}" stroke-linecap="round"/>`)
  }

  return (
    header(w, h, `<defs>${grain('g', 0.5)}</defs>`) +
    `<rect width="${w}" height="${h}" fill="${ground}"/>` +
    `<g filter="url(#g)">${paths.join('')}</g>` +
    vignette(w, h) +
    '</svg>'
  )
}

// ---------------------------------------------------------------------------
// 2. GRADIENT MESH — soft chromatic fog, blurred pigment clouds.
// ---------------------------------------------------------------------------
function gradientMesh(seed, w, h) {
  const r = rng(seed)
  const ground = pick(r, GROUNDS)
  const pal = shuffle(r, PIGMENTS).slice(0, 4)
  const defs = [grain('g', 0.35)]
  const blobs = []
  const n = Math.floor(rnd(r, 5, 8))
  for (let i = 0; i < n; i++) {
    const cx = rnd(r, 0, w)
    const cy = rnd(r, 0, h)
    const rad = rnd(r, w * 0.18, w * 0.5)
    const col = pal[i % pal.length]
    const id = `rg${i}`
    defs.push(
      `<radialGradient id="${id}"><stop offset="0%" stop-color="${col}" stop-opacity="${rnd(r, 0.55, 0.9).toFixed(2)}"/><stop offset="100%" stop-color="${col}" stop-opacity="0"/></radialGradient>`
    )
    blobs.push(`<circle cx="${cx.toFixed(0)}" cy="${cy.toFixed(0)}" r="${rad.toFixed(0)}" fill="url(#${id})"/>`)
  }
  defs.push('<filter id="soft"><feGaussianBlur stdDeviation="30"/></filter>')

  return (
    header(w, h, `<defs>${defs.join('')}</defs>`) +
    `<rect width="${w}" height="${h}" fill="${ground}"/>` +
    `<g filter="url(#soft)">${blobs.join('')}</g>` +
    `<rect width="${w}" height="${h}" fill="transparent" filter="url(#g)"/>` +
    vignette(w, h) +
    '</svg>'
  )
}

// ---------------------------------------------------------------------------
// 3. ORBITAL — concentric arcs and points, celestial notation.
// ---------------------------------------------------------------------------
function orbital(seed, w, h) {
  const r = rng(seed)
  const ground = pick(r, GROUNDS)
  const pal = shuffle(r, PIGMENTS).slice(0, 3)
  const cx = w / 2 + rnd(r, -w * 0.12, w * 0.12)
  const cy = h / 2 + rnd(r, -h * 0.12, h * 0.12)
  const rings = []
  const n = Math.floor(rnd(r, 9, 16))
  const maxR = Math.min(w, h) * 0.46
  for (let i = 0; i < n; i++) {
    const rad = (maxR / n) * (i + 1)
    const col = pick(r, pal)
    const a0 = rnd(r, 0, Math.PI * 2)
    const a1 = a0 + rnd(r, Math.PI * 0.4, Math.PI * 2)
    rings.push(arc(cx, cy, rad, a0, a1, col, rnd(r, 0.5, 2).toFixed(2), rnd(r, 0.25, 0.85).toFixed(2)))
    // orbiting bodies
    const bodies = Math.floor(rnd(r, 0, 4))
    for (let b = 0; b < bodies; b++) {
      const a = rnd(r, 0, Math.PI * 2)
      const bx = cx + Math.cos(a) * rad
      const by = cy + Math.sin(a) * rad
      rings.push(`<circle cx="${bx.toFixed(1)}" cy="${by.toFixed(1)}" r="${rnd(r, 1.5, 5).toFixed(1)}" fill="${pick(r, pal)}" fill-opacity="0.9"/>`)
    }
  }
  // central luminous point
  const cId = 'core'
  const core = pick(r, pal)
  const defs = `${grain('g', 0.3)}<radialGradient id="${cId}"><stop offset="0%" stop-color="${core}" stop-opacity="0.9"/><stop offset="100%" stop-color="${core}" stop-opacity="0"/></radialGradient>`

  return (
    header(w, h, `<defs>${defs}</defs>`) +
    `<rect width="${w}" height="${h}" fill="${ground}"/>` +
    `<circle cx="${cx}" cy="${cy}" r="${(maxR * 0.5).toFixed(0)}" fill="url(#${cId})"/>` +
    `<g filter="url(#g)">${rings.join('')}</g>` +
    vignette(w, h) +
    '</svg>'
  )
}

// ---------------------------------------------------------------------------
// 4. STRATA — sedimentary horizontal bands, geological calm.
// ---------------------------------------------------------------------------
function strata(seed, w, h) {
  const r = rng(seed)
  const ground = pick(r, GROUNDS)
  const pal = shuffle(r, PIGMENTS).slice(0, 4)
  const bands = []
  let y = 0
  while (y < h) {
    const bh = rnd(r, h * 0.04, h * 0.16)
    const col = pick(r, pal)
    const op = rnd(r, 0.3, 0.9).toFixed(2)
    // wavy top edge
    const seg = 8
    let d = `M0 ${y.toFixed(1)}`
    for (let i = 1; i <= seg; i++) {
      const px = (w / seg) * i
      const py = y + rnd(r, -bh * 0.4, bh * 0.4)
      d += ` L${px.toFixed(1)} ${py.toFixed(1)}`
    }
    d += ` L${w} ${(y + bh).toFixed(1)} L0 ${(y + bh).toFixed(1)} Z`
    bands.push(`<path d="${d}" fill="${col}" fill-opacity="${op}"/>`)
    y += bh * rnd(r, 0.7, 1.05)
  }
  return (
    header(w, h, `<defs>${grain('g', 0.4)}</defs>`) +
    `<rect width="${w}" height="${h}" fill="${ground}"/>` +
    `<g filter="url(#g)">${bands.join('')}</g>` +
    vignette(w, h) +
    '</svg>'
  )
}

// ---------------------------------------------------------------------------
// 5. FRACTURE — angular shards, tectonic composition.
// ---------------------------------------------------------------------------
function fracture(seed, w, h) {
  const r = rng(seed)
  const ground = pick(r, GROUNDS)
  const pal = shuffle(r, PIGMENTS).slice(0, 3)
  const pts = []
  const n = Math.floor(rnd(r, 14, 22))
  for (let i = 0; i < n; i++) pts.push([rnd(r, 0, w), rnd(r, 0, h)])
  pts.push([0, 0], [w, 0], [0, h], [w, h])
  // rough Delaunay-ish: connect each point to nearest neighbours as triangles
  const tris = []
  for (let i = 0; i < pts.length; i++) {
    const [ax, ay] = pts[i]
    const near = pts
      .map((p, j) => ({ j, d: (p[0] - ax) ** 2 + (p[1] - ay) ** 2 }))
      .filter(o => o.j !== i)
      .sort((a, b) => a.d - b.d)
      .slice(0, 2)
    if (near.length === 2) {
      const [b, c] = near
      const col = pick(r, pal)
      const op = rnd(r, 0.15, 0.7).toFixed(2)
      tris.push(
        `<polygon points="${ax.toFixed(0)},${ay.toFixed(0)} ${pts[b.j][0].toFixed(0)},${pts[b.j][1].toFixed(0)} ${pts[c.j][0].toFixed(0)},${pts[c.j][1].toFixed(0)}" fill="${col}" fill-opacity="${op}" stroke="${ground}" stroke-width="0.6"/>`
      )
    }
  }
  return (
    header(w, h, `<defs>${grain('g', 0.35)}</defs>`) +
    `<rect width="${w}" height="${h}" fill="${ground}"/>` +
    `<g filter="url(#g)">${tris.join('')}</g>` +
    vignette(w, h) +
    '</svg>'
  )
}

// -- helpers ---------------------------------------------------------------
function arc(cx, cy, rad, a0, a1, col, sw, op) {
  const x0 = cx + Math.cos(a0) * rad
  const y0 = cy + Math.sin(a0) * rad
  const x1 = cx + Math.cos(a1) * rad
  const y1 = cy + Math.sin(a1) * rad
  const large = a1 - a0 > Math.PI ? 1 : 0
  return `<path d="M${x0.toFixed(1)} ${y0.toFixed(1)} A${rad.toFixed(1)} ${rad.toFixed(1)} 0 ${large} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}" fill="none" stroke="${col}" stroke-width="${sw}" stroke-opacity="${op}"/>`
}

function vignette(w, h) {
  return `<defs><radialGradient id="vig" cx="50%" cy="50%" r="75%"><stop offset="55%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.55"/></radialGradient></defs><rect width="${w}" height="${h}" fill="url(#vig)"/>`
}

function shuffle(r, arr) {
  const a = arr.slice()
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(r() * (i + 1))
    ;[a[i], a[j]] = [a[j], a[i]]
  }
  return a
}

// Cheap value-noise built from a seeded lattice + bilinear/cosine blend.
function fieldNoise(r) {
  const size = 256
  const grid = new Float32Array(size * size)
  for (let i = 0; i < grid.length; i++) grid[i] = r()
  const at = (x, y) => grid[((y & (size - 1)) * size + (x & (size - 1))) >>> 0]
  const fade = t => t * t * (3 - 2 * t)
  return (x, y) => {
    const xi = Math.floor(x)
    const yi = Math.floor(y)
    const xf = x - xi
    const yf = y - yi
    const tl = at(xi, yi)
    const tr = at(xi + 1, yi)
    const bl = at(xi, yi + 1)
    const br = at(xi + 1, yi + 1)
    const u = fade(xf)
    const v = fade(yf)
    return lerp(lerp(tl, tr, u), lerp(bl, br, u), v)
  }
}

// ---------------------------------------------------------------------------
// Series manifest — title, medium, year, generator, seed.
// ---------------------------------------------------------------------------
const SERIES = [
  { file: 'i-liminal-tide', kind: flowField, seed: 10247, title: 'Liminal Tide', medium: 'Generative ink on rag', year: '2025' },
  { file: 'ii-nocturne-fog', kind: gradientMesh, seed: 33412, title: 'Nocturne, No. 3', medium: 'Chromatic pigment field', year: '2025' },
  { file: 'iii-orrery', kind: orbital, seed: 58120, title: 'Orrery', medium: 'Silverpoint & light', year: '2024' },
  { file: 'iv-sediment', kind: strata, seed: 77219, title: 'Sediment', medium: 'Mineral wash on panel', year: '2025' },
  { file: 'v-faultline', kind: fracture, seed: 90833, title: 'Faultline', medium: 'Fractured composition', year: '2024' },
  { file: 'vi-undertow', kind: flowField, seed: 14411, title: 'Undertow', medium: 'Generative ink on rag', year: '2026' },
  { file: 'vii-aurora-veil', kind: gradientMesh, seed: 26654, title: 'Aurora Veil', medium: 'Chromatic pigment field', year: '2025' },
  { file: 'viii-ephemeris', kind: orbital, seed: 41288, title: 'Ephemeris', medium: 'Silverpoint & light', year: '2026' },
  { file: 'ix-tessera', kind: fracture, seed: 63901, title: 'Tessera', medium: 'Fractured composition', year: '2025' },
]

const W = 1200
const H = 1500

let manifest = []
for (const s of SERIES) {
  const svg = s.kind(s.seed, W, H)
  fs.writeFileSync(path.join(OUT, `${s.file}.svg`), svg)
  manifest.push({ src: `assets/works/${s.file}.svg`, title: s.title, medium: s.medium, year: s.year })
  console.log('wrote', s.file, `(${(svg.length / 1024).toFixed(1)} kb)`)
}

// A wide hero piece.
fs.writeFileSync(path.join(OUT, 'hero.svg'), flowField(20260813, 2200, 1400))
console.log('wrote hero')

// An abstract "portrait" plate for the About section.
fs.writeFileSync(path.join(OUT, 'portrait.svg'), gradientMesh(555001, 1200, 1500))
console.log('wrote portrait')

fs.writeFileSync(path.join(OUT, 'manifest.json'), JSON.stringify(manifest, null, 2))
console.log('\nSeries complete:', manifest.length, 'works +1 hero')
