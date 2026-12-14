import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import scattered from '../assets/evidence-thread/scattered.svg?raw'
import gathering from '../assets/evidence-thread/gathering.svg?raw'
import perspective from '../assets/evidence-thread/perspective.svg?raw'
import support from '../assets/evidence-thread/support.svg?raw'
import continuity from '../assets/evidence-thread/continuity.svg?raw'
import { interpolatePath, parseArtwork, poseAt } from './evidenceMotion'
import './evidence-thread.css'

const artwork = [scattered, gathering, perspective, support, continuity]
const geometry = artwork.map(parseArtwork)
const names = ['Scattered', 'Gathering', 'Perspective', 'Support', 'Continuity']
const scenes = [
  {
    eyebrow: 'Student success, in perspective',
    title: 'A clearer picture.\nA more thoughtful\nnext step.',
    copy: 'EduPulse is a student-success analytics project exploring how academic evidence can support informed educator review.',
    note: 'Discover the approach ↓',
  },
  {
    eyebrow: '01 / Gather the signals',
    title: 'Academic information\nrarely arrives as\na complete picture.',
    copy: 'Grades and attendance tell parts of a story. Seeing their context together can help educators ask better questions.',
    note: 'Fragmented evidence → a shared perspective',
  },
  {
    eyebrow: '02 / Look with context',
    title: 'A forecast should\nopen a question.\nNot close a case.',
    copy: 'Performance forecasts estimate an outcome. Interpretable evidence can make their limits easier to discuss. Neither is causal proof or a guarantee.',
    note: 'Research direction / explanations & cohort views',
  },
  {
    eyebrow: '03 / Keep people central',
    title: 'Understanding matters\nwhen it informs\na human response.',
    copy: 'The long-term direction is appropriate academic follow-up: review the evidence, speak with the learner and agree a next step. Educators retain the decision.',
    note: 'Product direction / support workflows',
  },
  {
    eyebrow: 'Enter EduPulse',
    title: 'Begin with evidence.\nKeep room for people.',
    copy: 'Explore the current research prototype. Institutional use requires further validation, governance and development.',
    note: 'Public registration creates a student account. Staff privileges are provisioned separately.',
  },
]

function Actions({ closing = false, explore }) {
  return <div className="ep-actions">
    {closing
      ? <Link className="ep-button ep-button--primary" to="/register">Create an account</Link>
      : <a className="ep-button ep-button--primary" href="#gather-the-signals" onClick={explore}>Explore the approach</a>}
    <Link className="ep-button ep-button--secondary" to="/login">Sign in</Link>
  </div>
}

export default function EvidenceThread() {
  const root = useRef(null)
  const cancelAnchor = useRef(() => {})
  const [paused, setPaused] = useState(false)
  const [reduced, setReduced] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches)

  useEffect(() => {
    const preference = window.matchMedia('(prefers-reduced-motion: reduce)')
    const update = () => { cancelAnchor.current(); setReduced(preference.matches) }
    preference.addEventListener('change', update)
    const previousTitle = document.title
    const previousScroll = document.documentElement.style.scrollBehavior
    document.title = 'EduPulse — Evidence before confidence'
    document.documentElement.style.scrollBehavior = 'auto'
    return () => {
      preference.removeEventListener('change', update)
      cancelAnchor.current()
      document.title = previousTitle
      document.documentElement.style.scrollBehavior = previousScroll
    }
  }, [])

  useEffect(() => {
    const page = root.current
    const sections = [...page.querySelectorAll('.ep-scene')]
    const arts = [...page.querySelectorAll('.ep-art')]
    const paths = arts.map(art => [...art.querySelectorAll('path')])
    if (!geometry[0][0].samples) {
      geometry.forEach(state => state.forEach((path, index) => {
        const probe = document.createElementNS('http://www.w3.org/2000/svg', 'path')
        probe.setAttribute('d', path.d)
        const length = probe.getTotalLength()
        const count = index % 4 === 0 ? 70 : 24
        path.samples = Array.from({ length: count + 1 }, (_, i) => probe.getPointAtLength(length * i / count))
      }))
    }
    const visible = new Set()
    const animations = []
    let raf = 0, settle = 0, start = 0, distance = 1
    let disposed = false
    const draw = () => {
      raf = 0
      if (document.hidden || (paused && !reduced)) return
      const pose = reduced ? { from: 2, to: 2, mix: 0 } : poseAt((window.scrollY - start) / distance)
      page.dataset.pose = reduced ? 'Perspective' : names[pose.from]
      page.dataset.progress = ((window.scrollY - start) / distance).toFixed(4)
      visible.forEach(index => {
        paths[index].forEach((path, i) => path.setAttribute('d', interpolatePath(geometry[pose.from][i], geometry[pose.to][i], pose.mix)))
      })
    }
    const requestDraw = () => { if (!raf && !disposed && !document.hidden) raf = requestAnimationFrame(draw) }
    const measure = () => {
      start = sections[0].getBoundingClientRect().top + window.scrollY
      distance = sections[4].getBoundingClientRect().top + window.scrollY - start
      arts.forEach(art => art.style.setProperty('--ep-art-scale', art.clientWidth / 620))
      requestDraw()
    }
    const onScroll = () => {
      page.dataset.scrolling = 'true'
      clearTimeout(settle)
      settle = setTimeout(() => { page.dataset.scrolling = 'false' }, 300)
      requestDraw()
    }
    const onVisibility = () => {
      page.dataset.hidden = String(document.hidden)
      if (document.hidden) { cancelAnimationFrame(raf); raf = 0; clearTimeout(settle) }
      else { page.dataset.scrolling = 'false'; measure() }
    }
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        const index = arts.indexOf(entry.target)
        if (entry.isIntersecting) visible.add(index)
        else visible.delete(index)
      })
      page.dataset.heroVisible = String(visible.has(0))
      requestDraw()
    })
    arts.forEach(art => observer.observe(art))
    const resize = new ResizeObserver(measure)
    resize.observe(page)
    const entrance = new IntersectionObserver(entries => {
      entries.forEach(entry => {
        if (!entry.isIntersecting) return
        if (!reduced && !paused && !entry.target.dataset.entered) {
          animations.push(entry.target.animate([{ opacity: .4, transform: 'translateY(8px)' }, { opacity: 1, transform: 'translateY(0)' }], { duration: 180, easing: 'cubic-bezier(.2,0,0,1)' }))
        }
        entry.target.dataset.entered = 'true'
        entrance.unobserve(entry.target)
      })
    }, { threshold: .15 })
    page.querySelectorAll('.ep-copy').forEach(copy => entrance.observe(copy))
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', measure)
    document.addEventListener('visibilitychange', onVisibility)
    measure()
    document.fonts.ready.then(() => { if (!disposed) measure() })
    return () => {
      disposed = true
      cancelAnimationFrame(raf)
      clearTimeout(settle)
      observer.disconnect(); resize.disconnect(); entrance.disconnect()
      animations.forEach(animation => animation.cancel())
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', measure)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [paused, reduced])

  const explore = event => {
    event.preventDefault()
    cancelAnchor.current()
    const target = document.getElementById('gather-the-signals')
    const from = window.scrollY
    const top = target.getBoundingClientRect().top + from
    target.focus({ preventScroll: true })
    let raf = 0
    const cancel = () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('wheel', cancel)
      window.removeEventListener('touchstart', cancel)
      window.removeEventListener('keydown', cancel)
    }
    cancelAnchor.current = cancel
    if (reduced || paused) { window.scrollTo({ top, behavior: 'instant' }); return }
    const began = performance.now()
    const tick = now => {
      const t = Math.min(1, (now - began) / 350)
      window.scrollTo({ top: from + (top - from) * (1 - (1 - t) ** 3), behavior: 'instant' })
      if (t < 1) raf = requestAnimationFrame(tick)
      else cancel()
    }
    window.addEventListener('wheel', cancel, { passive: true })
    window.addEventListener('touchstart', cancel, { passive: true })
    window.addEventListener('keydown', cancel)
    raf = requestAnimationFrame(tick)
  }

  return <div ref={root} className="ep-public" data-paused={paused} data-reduced={reduced}>
    <a className="ep-skip" href="#ep-story">Skip to content</a>
    <header className="ep-header">
      <Link to="/" className="ep-brand" aria-label="EduPulse home"><span className="ep-brand-icon"><img src="/assets/evidence-thread/pulse.svg" alt="" /></span>EduPulse</Link>
      <nav aria-label="Public navigation">
        <a className="ep-explore" href="#gather-the-signals" onClick={explore}>Explore the approach</a>
        <Link className="ep-button ep-button--secondary" to="/login">Sign in</Link>
      </nav>
    </header>
    <main id="ep-story">
      {scenes.map((scene, index) => <section className={`ep-scene ep-scene--${index}`} key={names[index]} aria-labelledby={index === 1 ? 'gather-the-signals' : `ep-heading-${index}`}>
        <div className="ep-scene-inner">
          <div className="ep-narrative">
          <div className="ep-copy">
            <p className="ep-eyebrow">{scene.eyebrow}</p>
            {index === 0 ? <h1 id="ep-heading-0">{scene.title}</h1> : <h2 id={index === 1 ? 'gather-the-signals' : `ep-heading-${index}`} tabIndex={index === 1 ? -1 : undefined}>{scene.title}</h2>}
            <p className="ep-description">{scene.copy}</p>
          </div>
          <div className="ep-scene-end">
            {(index === 0 || index === 4) && <Actions closing={index === 4} explore={explore} />}
            <p className="ep-note">{scene.note}</p>
            {index === 0 && <button className="ep-motion-control" type="button" aria-pressed={paused} disabled={reduced} onClick={() => { cancelAnchor.current(); setPaused(value => !value) }}>{reduced ? 'Reduced motion enabled' : paused ? 'Resume motion' : 'Pause motion'}</button>}
          </div>
          </div>
          <div className="ep-art" aria-hidden="true" data-state={names[index]}>
            {/* Trusted local exports only. Original path identities are retained for morphing. */}
            <div className="ep-art-drawing"><div className="ep-art-idle" dangerouslySetInnerHTML={{ __html: reduced ? perspective : artwork[index] }} /></div>
          </div>
        </div>
      </section>)}
    </main>
    <footer className="ep-footer">
      <h2>A research prototype, built with care.</h2>
      <p>The public benchmark uses UCI Mathematics records from Portuguese secondary schools. It does not validate university, Bahrain or institutional performance. No customer or outcome claims are made.</p>
      <p className="ep-footer-signature">EduPulse / Evidence before confidence.</p>
      <nav aria-label="Public footer"><Link className="ep-button ep-button--secondary" to="/contact">Contact</Link></nav>
    </footer>
  </div>
}
