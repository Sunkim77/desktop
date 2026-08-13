/* =========================================================================
   ATELIER NOCTURNE — interaction layer
   Vanilla JS, no dependencies. Everything degrades gracefully and respects
   prefers-reduced-motion.
   ========================================================================= */
(() => {
  'use strict'

  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const fine = window.matchMedia('(hover: hover) and (pointer: fine)').matches
  const $ = (s, c = document) => c.querySelector(s)
  const $$ = (s, c = document) => [...c.querySelectorAll(s)]

  /* ---------------------------------------------------------- theme toggle */
  const root = document.documentElement
  const saved = localStorage.getItem('an-theme')
  if (saved) root.setAttribute('data-theme', saved)
  const toggle = $('#themeToggle')
  toggle?.addEventListener('click', () => {
    const isLight = root.getAttribute('data-theme') === 'light'
    const next = isLight ? 'dark' : 'light'
    root.setAttribute('data-theme', next)
    localStorage.setItem('an-theme', next)
  })

  /* ------------------------------------------------------------ preloader */
  const pre = $('.preloader')
  const count = $('.preloader__count')
  function startSite() {
    const hero = $('.hero')
    requestAnimationFrame(() => hero?.classList.add('ready'))
    revealObserver()
  }
  if (pre && count && !reduce) {
    let n = 0
    const tick = () => {
      n += Math.floor(Math.random() * 8) + 3
      if (n >= 100) n = 100
      count.textContent = String(n).padStart(3, '0')
      if (n < 100) {
        setTimeout(tick, 90 + Math.random() * 120)
      } else {
        setTimeout(() => {
          pre.classList.add('done')
          document.body.classList.remove('is-locked')
          startSite()
        }, 350)
      }
    }
    document.body.classList.add('is-locked')
    setTimeout(tick, 200)
  } else {
    pre?.classList.add('done')
    document.body.classList.remove('is-locked')
    startSite()
  }

  /* --------------------------------------------------------- custom cursor */
  if (fine) {
    const ring = document.createElement('div')
    ring.className = 'cursor'
    const dot = document.createElement('div')
    dot.className = 'cursor-dot'
    document.body.append(ring, dot)
    let rx = window.innerWidth / 2, ry = window.innerHeight / 2
    let x = rx, y = ry
    window.addEventListener('mousemove', e => {
      x = e.clientX; y = e.clientY
      dot.style.transform = `translate(${x}px, ${y}px) translate(-50%,-50%)`
    })
    const loop = () => {
      rx += (x - rx) * 0.16
      ry += (y - ry) * 0.16
      ring.style.transform = `translate(${rx}px, ${ry}px) translate(-50%,-50%)`
      requestAnimationFrame(loop)
    }
    loop()
    $$('a, button, .work, .exhibit a').forEach(el => {
      const view = el.classList.contains('work')
      el.addEventListener('mouseenter', () => ring.classList.add(view ? 'is-view' : 'is-hover'))
      el.addEventListener('mouseleave', () => ring.classList.remove('is-view', 'is-hover'))
    })
    document.addEventListener('mouseleave', () => { ring.style.opacity = 0; dot.style.opacity = 0 })
    document.addEventListener('mouseenter', () => { ring.style.opacity = 1; dot.style.opacity = 1 })
  }

  /* --------------------------------------------------- magnetic elements */
  if (fine && !reduce) {
    $$('[data-magnetic]').forEach(el => {
      const strength = parseFloat(el.dataset.magnetic) || 0.3
      el.addEventListener('mousemove', e => {
        const r = el.getBoundingClientRect()
        const mx = e.clientX - (r.left + r.width / 2)
        const my = e.clientY - (r.top + r.height / 2)
        el.style.transform = `translate(${mx * strength}px, ${my * strength}px)`
      })
      el.addEventListener('mouseleave', () => { el.style.transform = '' })
    })
  }

  /* -------------------------------------------------------- scroll reveal */
  let io
  function revealObserver() {
    io = new IntersectionObserver((entries) => {
      entries.forEach(en => {
        if (en.isIntersecting) { en.target.classList.add('in'); io.unobserve(en.target) }
      })
    }, { threshold: 0.12, rootMargin: '0px 0px -8% 0px' })
    $$('[data-reveal]').forEach((el, i) => {
      const d = el.dataset.revealDelay
      if (d) el.style.setProperty('--d', d)
      io.observe(el)
    })
  }

  /* ------------------------------------------- nav: hide-on-scroll + state */
  const nav = $('.nav')
  const progress = $('.progress')
  let lastY = 0
  const onScroll = () => {
    const y = window.scrollY
    nav.classList.toggle('scrolled', y > 40)
    if (y > lastY && y > 400) nav.classList.add('hidden')
    else nav.classList.remove('hidden')
    lastY = y
    const h = document.documentElement.scrollHeight - window.innerHeight
    if (progress) progress.style.width = `${(y / h) * 100}%`
    // hero parallax
    if (heroArt && !reduce) heroArt.style.transform = `translateY(${y * 0.28}px) scale(1.06)`
  }
  const heroArt = $('.hero__art')
  window.addEventListener('scroll', onScroll, { passive: true })

  /* ---------------------------------------------- smooth anchor scrolling */
  $$('a[href^="#"]').forEach(a => {
    a.addEventListener('click', e => {
      const id = a.getAttribute('href')
      if (id.length < 2) return
      const t = $(id)
      if (!t) return
      e.preventDefault()
      t.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
    })
  })

  /* -------------------------------------------- exhibition hover previews */
  const preview = $('.exhibit__preview')
  if (preview && fine) {
    const previmg = $('img', preview)
    $$('.exhibit a').forEach(a => {
      const src = a.dataset.preview
      a.addEventListener('mouseenter', () => {
        if (src) previmg.src = src
        preview.classList.add('show')
      })
      a.addEventListener('mouseleave', () => preview.classList.remove('show'))
    })
    window.addEventListener('mousemove', e => {
      if (!preview.classList.contains('show')) return
      preview.style.left = e.clientX + 'px'
      preview.style.top = e.clientY + 'px'
    })
  }

  /* ------------------------------------------------------------- lightbox */
  const lb = $('.lightbox')
  if (lb) {
    const img = $('.lightbox__img', lb)
    const titleEl = $('.lightbox__info h3', lb)
    const metaEl = $('.lightbox__info p', lb)
    const counter = $('.lightbox__counter', lb)
    const works = $$('.work')
    let idx = 0

    const data = works.map(w => ({
      src: w.dataset.full || $('img', w)?.src,
      title: w.dataset.title,
      medium: w.dataset.medium,
      year: w.dataset.year,
    }))

    function render() {
      const d = data[idx]
      img.style.opacity = 0
      const pre = new Image()
      pre.onload = () => { img.src = d.src; img.style.opacity = 1 }
      pre.src = d.src
      titleEl.textContent = d.title
      metaEl.textContent = `${d.medium} — ${d.year}`
      counter.textContent = `${String(idx + 1).padStart(2, '0')} / ${String(data.length).padStart(2, '0')}`
    }
    function open(i) {
      idx = i
      render()
      lb.classList.add('open')
      document.body.classList.add('is-locked')
      lb.setAttribute('aria-hidden', 'false')
    }
    function close() {
      lb.classList.remove('open')
      document.body.classList.remove('is-locked')
      lb.setAttribute('aria-hidden', 'true')
    }
    const go = dir => { idx = (idx + dir + data.length) % data.length; render() }

    works.forEach((w, i) => {
      w.addEventListener('click', () => open(i))
      w.setAttribute('tabindex', '0')
      w.setAttribute('role', 'button')
      w.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(i) } })
    })
    $('.lightbox__close', lb).addEventListener('click', close)
    $('.lb-prev', lb).addEventListener('click', () => go(-1))
    $('.lb-next', lb).addEventListener('click', () => go(1))
    lb.addEventListener('click', e => { if (e.target === lb || e.target.classList.contains('lightbox__stage')) close() })
    window.addEventListener('keydown', e => {
      if (!lb.classList.contains('open')) return
      if (e.key === 'Escape') close()
      if (e.key === 'ArrowRight') go(1)
      if (e.key === 'ArrowLeft') go(-1)
    })
  }

  /* ----------------------------------------------------- current year */
  const yr = $('#year')
  if (yr) yr.textContent = new Date().getFullYear()
})()
