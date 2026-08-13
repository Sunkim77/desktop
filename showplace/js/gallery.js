/* =========================================================================
   ATELIER NOCTURNE — gallery data + card rendering
   The works series is embedded inline (mirrors assets/works/manifest.json)
   so the portfolio renders even when opened directly from disk — no fetch,
   no server, no CORS.
   ========================================================================= */
(() => {
  'use strict'

  const WORKS = [
    { src: 'assets/works/i-liminal-tide.svg',  title: 'Liminal Tide',    medium: 'Generative ink on rag',     year: '2025' },
    { src: 'assets/works/ii-nocturne-fog.svg', title: 'Nocturne, No. 3', medium: 'Chromatic pigment field',   year: '2025' },
    { src: 'assets/works/iii-orrery.svg',      title: 'Orrery',          medium: 'Silverpoint & light',       year: '2024' },
    { src: 'assets/works/iv-sediment.svg',     title: 'Sediment',        medium: 'Mineral wash on panel',     year: '2025' },
    { src: 'assets/works/v-faultline.svg',     title: 'Faultline',       medium: 'Fractured composition',     year: '2024' },
    { src: 'assets/works/vi-undertow.svg',     title: 'Undertow',        medium: 'Generative ink on rag',     year: '2026' },
    { src: 'assets/works/vii-aurora-veil.svg', title: 'Aurora Veil',     medium: 'Chromatic pigment field',   year: '2025' },
    { src: 'assets/works/viii-ephemeris.svg',  title: 'Ephemeris',       medium: 'Silverpoint & light',       year: '2026' },
    { src: 'assets/works/ix-tessera.svg',      title: 'Tessera',         medium: 'Fractured composition',     year: '2025' },
  ]

  const grid = document.getElementById('grid')
  if (!grid) return

  const frag = document.createDocumentFragment()
  WORKS.forEach((w, i) => {
    const num = String(i + 1).padStart(2, '0')
    const fig = document.createElement('figure')
    fig.className = 'work'
    fig.dataset.full = w.src
    fig.dataset.title = w.title
    fig.dataset.medium = w.medium
    fig.dataset.year = w.year
    fig.setAttribute('data-reveal', '')
    fig.style.setProperty('--d', `${(i % 3) * 90}ms`)
    fig.setAttribute('data-reveal-delay', '')
    fig.setAttribute('aria-label', `${w.title}, ${w.year}. ${w.medium}. Open in viewer.`)
    fig.innerHTML = `
      <span class="work__num">(${num})</span>
      <div class="work__frame">
        <img src="${w.src}" alt="${w.title} — ${w.medium}, ${w.year}" loading="lazy" decoding="async" />
      </div>
      <figcaption class="work__cap">
        <div>
          <h3>${w.title}</h3>
          <div class="work__medium">${w.medium}</div>
        </div>
        <span class="yr">${w.year}</span>
      </figcaption>`
    frag.appendChild(fig)
  })
  grid.appendChild(frag)
})()
