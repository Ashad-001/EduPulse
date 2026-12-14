import { useLayoutEffect, useRef } from 'react'
import { gsap } from 'gsap'
import { useNavigate } from 'react-router-dom'
import InsightsIcon from '@mui/icons-material/Insights'
import BoltIcon from '@mui/icons-material/Bolt'
import EmojiEventsIcon from '@mui/icons-material/EmojiEvents'

const AnimatedHero = () => {
  const rootRef = useRef(null)
  const navigate = useNavigate()

  useLayoutEffect(() => {
    const ctx = gsap.context(() => {
      gsap.from('[data-hero-title]', {
        opacity: 0,
        y: 40,
        duration: 1.1,
        ease: 'power3.out'
      })

      gsap.from('[data-hero-subtitle]', {
        opacity: 0,
        y: 30,
        duration: 1,
        delay: 0.2,
        ease: 'power3.out'
      })

      gsap.from('[data-hero-buttons] > *', {
        opacity: 0,
        y: 25,
        duration: 0.7,
        delay: 0.3,
        stagger: 0.12,
        ease: 'power3.out'
      })

      gsap.from('[data-hero-metrics] > *', {
        opacity: 0,
        y: 30,
        duration: 0.8,
        delay: 0.4,
        stagger: 0.1,
        ease: 'power2.out'
      })
    }, rootRef)

    return () => ctx.revert()
  }, [])

  const handleNavigateDashboard = () => {
    navigate('/dashboard')
  }

  return (
    <section ref={rootRef} className="hero glass-surface">
      <div className="hero__content">
        <span className="hero__tag" data-hero-title>
          Smarter Student Insights
        </span>
        <h1 className="hero__headline" data-hero-title>
          Predict outcomes, personalize support, and celebrate progress.
        </h1>
        <p className="hero__subtitle" data-hero-subtitle>
          Use the Student Grade Predictor to surface at-risk learners early, uncover hidden strengths, and tailor interventions with confidence.
        </p>
        <div className="hero__actions" data-hero-buttons>
          <button type="button" className="glass-button glass-button--primary" onClick={handleNavigateDashboard}>
            Go to Dashboard
          </button>
          <a className="glass-button glass-button--secondary" href="#recent-insights">
            View Recent Insights
          </a>
        </div>
      </div>
      <div className="hero__metrics" data-hero-metrics>
        <div className="hero__metric">
          <span className="hero__metric-icon" aria-hidden="true">
            <InsightsIcon fontSize="small" />
          </span>
          <div className="hero__metric-copy">
            <span className="hero__metric-value">92%</span>
            <span className="hero__metric-label">Prediction accuracy</span>
          </div>
        </div>
        <div className="hero__metric">
          <span className="hero__metric-icon" aria-hidden="true">
            <BoltIcon fontSize="small" />
          </span>
          <div className="hero__metric-copy">
            <span className="hero__metric-value">1.8×</span>
            <span className="hero__metric-label">Faster interventions</span>
          </div>
        </div>
        <div className="hero__metric">
          <span className="hero__metric-icon" aria-hidden="true">
            <EmojiEventsIcon fontSize="small" />
          </span>
          <div className="hero__metric-copy">
            <span className="hero__metric-value">+35%</span>
            <span className="hero__metric-label">Student engagement</span>
          </div>
        </div>
      </div>
    </section>
  )
}

export default AnimatedHero
