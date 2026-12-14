import { Link } from 'react-router-dom'
import { useEffect, useRef, useState } from 'react'
import './intro.css'

const Intro = () => {
  const containerRef = useRef(null)
  const [imageAttempt, setImageAttempt] = useState('png') // 'png' | 'svg' | 'none'

  // Reset image attempt when component mounts
  useEffect(() => {
    setImageAttempt('png')
    
    // Override body background for intro page
    const originalBg = document.body.style.background
    document.body.style.background = 'transparent'
    document.body.style.margin = '0'
    document.body.style.padding = '0'
    
    return () => {
      document.body.style.background = originalBg
    }
  }, [])

  useEffect(() => {
    const root = null
    const options = { root, rootMargin: '0px', threshold: 0 }
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        const el = entry.target
        if (entry.isIntersecting) {
          el.classList.add('visible')
        } else {
          el.classList.remove('visible')
        }
      })
    }, options)

    // Observe all reveal-card elements in the entire page
    const allRevealCards = document.querySelectorAll('.reveal-card')
    allRevealCards.forEach((card) => observer.observe(card))

    return () => {
      observer.disconnect()
    }
  }, [])



  return (
    <div className="intro-page">
      <div className="intro-content">
        <div className="intro-hero">
        <header className="intro-header">
          <div className="intro-inner">
            <div className="intro-logo">GradePredictor</div>
            <nav className="intro-nav">
              <Link to="/about" className="intro-link">About Us</Link>
              <Link to="/contact" className="intro-link">Contact Us</Link>
              <Link to="/login" className="intro-link">Log in</Link>
              <Link to="/register" className="intro-cta">Sign up</Link>
            </nav>
          </div>
        </header>

        <main className="intro-main">
          {/* Hero Section */}
          <div className="intro-merged-wrapper" ref={containerRef}>
            <section className="intro-merged-card">
              <div className="hero-content">
                <p className="intro-eyebrow">Student Grade Predictor</p>
                <h1 className="intro-title">Predict student outcomes with confidence</h1>
                <p className="intro-blurb">GradePredictor uses attendance, assignments, quizzes and exam data to forecast results, highlight risks and recommend targeted interventions for better student outcomes.</p>
                <div className="intro-actions">
                  <Link to="/register" className="btn-primary">Start free trial</Link>
                  <Link to="/login" className="btn-ghost">Demo / Log in</Link>
                </div>
              </div>
              <div className="hero-visual">
                {imageAttempt === 'png' && (
                  <img
                    src="/assets/grad-character.png"
                    alt="Graduate illustration"
                    className="hero-image bg-remove"
                    onError={() => setImageAttempt('svg')}
                  />
                )}
                {imageAttempt === 'svg' && (
                  <img
                    src="/assets/grad-character.svg"
                    alt="Graduate illustration"
                    className="hero-image bg-remove"
                    onError={() => setImageAttempt('none')}
                  />
                )}
                {imageAttempt === 'none' && (
                  <div className="illustration-fallback" aria-hidden />
                )}
              </div>
            </section>
          </div>
        </main>
      </div>

      {/* Stats Section */}
      <section className="stats-section reveal-card">
          <div className="stats-container">
            <div className="stat-item">
              <div className="stat-number">98%</div>
              <div className="stat-label">Prediction Accuracy</div>
            </div>
            <div className="stat-item">
              <div className="stat-number">10K+</div>
              <div className="stat-label">Students Analyzed</div>
            </div>
            <div className="stat-item">
              <div className="stat-number">500+</div>
              <div className="stat-label">Educators Trust Us</div>
            </div>
            <div className="stat-item">
              <div className="stat-number">24/7</div>
              <div className="stat-label">Real-time Insights</div>
            </div>
          </div>
        </section>

        {/* Features Grid */}
        <section className="features-section">
          <div className="section-header reveal-card">
            <h2 className="section-title">Powerful Features for Educators</h2>
            <p className="section-subtitle">Everything you need to support student success</p>
          </div>
          
          <div className="features-grid">
            <div className="feature-card reveal-card">
              <div className="feature-icon">📊</div>
              <h3>Predictive Analytics</h3>
              <p>Forecast final grades and identify at-risk students early using interpretable models.</p>
            </div>
            <div className="feature-card reveal-card">
              <div className="feature-icon">📁</div>
              <h3>Batch GPA & Reports</h3>
              <p>Upload CSVs or integrate with your LMS to run class-wide GPA and predictions.</p>
            </div>
            <div className="feature-card reveal-card">
              <div className="feature-icon">💡</div>
              <h3>Actionable Insights</h3>
              <p>Receive suggested interventions and track improvement over time.</p>
            </div>
            <div className="feature-card reveal-card">
              <div className="feature-icon">🔒</div>
              <h3>Secure & Private</h3>
              <p>Student data stays secure; export reports for instructors only.</p>
            </div>
            <div className="feature-card reveal-card">
              <div className="feature-icon">⚙️</div>
              <h3>Customizable Rules</h3>
              <p>Set class-specific thresholds and alert rules for timely interventions.</p>
            </div>
            <div className="feature-card reveal-card">
              <div className="feature-icon">📈</div>
              <h3>Progress Tracking</h3>
              <p>Monitor student improvement trends and intervention effectiveness over semesters.</p>
            </div>
          </div>
        </section>

        {/* How It Works */}
        <section className="how-it-works">
          <div className="section-header reveal-card">
            <h2 className="section-title">How It Works</h2>
            <p className="section-subtitle">Get started in three simple steps</p>
          </div>
          
          <div className="steps-container">
            <div className="step-card reveal-card">
              <div className="step-number">1</div>
              <h3>Upload Data</h3>
              <p>Import student attendance, assignment scores, and exam results via CSV or LMS integration.</p>
            </div>
            <div className="step-card reveal-card">
              <div className="step-number">2</div>
              <h3>Get Predictions</h3>
              <p>Our AI analyzes patterns and generates accurate grade forecasts with confidence scores.</p>
            </div>
            <div className="step-card reveal-card">
              <div className="step-number">3</div>
              <h3>Take Action</h3>
              <p>Receive personalized intervention recommendations and track student progress in real-time.</p>
            </div>
          </div>
        </section>

        {/* CTA Section */}
        <section className="cta-section reveal-card">
          <div className="cta-content">
            <h2 className="cta-title">Ready to transform student outcomes?</h2>
            <p className="cta-text">Join hundreds of educators using GradePredictor to identify at-risk students early and improve academic success rates.</p>
            <div className="cta-buttons">
              <Link to="/register" className="btn-primary">Start Free Trial</Link>
              <Link to="/login" className="btn-ghost">View Demo</Link>
            </div>
          </div>
        </section>

        <footer className="intro-footer">
          <div className="intro-inner">
            <div className="footer-brand">GradePredictor — AI-powered academic insights</div>
            <div className="footer-links">Contact: support@gradepredictor.example</div>
          </div>
        </footer>
      </div>
    </div>
  )
}

export default Intro
