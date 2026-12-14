import { Link } from 'react-router-dom'
import './landing.css'

const Landing = () => {
  return (
    <div className="landing-hero">
      <nav className="landing-nav">
        <div className="nav-inner">
          <div className="logo">GradePredictor</div>
          <ul className="nav-links">
            <li><a href="#">Home</a></li>
            <li><a href="#features">Features</a></li>
            <li><a href="#how">How it works</a></li>
            <li><a href="#contact">Contact</a></li>
          </ul>
          <button className="nav-menu" aria-label="menu">☰</button>
        </div>
      </nav>

      <div className="landing-inner">
        <div className="landing-card-wrapper">
          <div className="landing-card glass-card-stack">
            <div className="landing-text">
          <p className="eyebrow">Student Grade Predictor</p>
          <h1 className="headline">Predict student grades with confidence</h1>
          <p className="sub">GradePredictor uses attendance, assignments, quizzes and exams to forecast student outcomes, highlight risks, and suggest interventions.</p>

          <div className="landing-actions">
            <Link className="btn-primary" to="/register">Try it free</Link>
            <button className="btn-play" type="button">
              <span className="play-dot">▶</span>
              <span className="play-label">Watch demo</span>
            </button>
          </div>
            </div>
          </div>
        </div>

        <div className="landing-visual" aria-hidden>
          {/* Inline simplified illustration inspired by the provided hero */}
          <svg className="hero-illustration" viewBox="0 0 600 520" xmlns="http://www.w3.org/2000/svg" role="img">
            <defs>
              <linearGradient id="bgGrad" x1="0" x2="1">
                <stop offset="0%" stopColor="#fbe9ff" />
                <stop offset="100%" stopColor="#eef7ff" />
              </linearGradient>
            </defs>
            <rect x="0" y="0" width="100%" height="100%" rx="24" fill="url(#bgGrad)" />

            {/* Chair */}
            <g transform="translate(70,160)">
              <ellipse cx="230" cy="210" rx="200" ry="40" fill="#efd9ff" opacity="0.6" />
              <rect x="80" y="40" width="300" height="140" rx="40" fill="#6e2be8" />
              <rect x="120" y="140" width="220" height="80" rx="28" fill="#392066" />
            </g>

            {/* Character body */}
            <g transform="translate(120,40)">
              <circle cx="260" cy="90" r="48" fill="#8a5cf6" />
              <rect x="220" y="120" width="80" height="110" rx="36" fill="#b99bff" />
              <rect x="240" y="140" width="40" height="80" rx="18" fill="#6e2be8" />
            </g>

            {/* Laptop */}
            <g transform="translate(170,170)">
              <rect x="60" y="0" width="180" height="110" rx="10" fill="#c1a7ff" />
              <rect x="70" y="10" width="160" height="80" rx="6" fill="#fff" />
            </g>
          </svg>
        </div>
      </div>
      <section id="features" className="features-section">
        <div className="features-inner">
          <h2 className="features-title">Why GradePredictor?</h2>
          <p className="features-sub">AI-powered academic insights that help educators and students understand performance, predict outcomes, and plan interventions.</p>

          <div className="features-grid">
            <div className="feature-card">
              <h3>Predictive Analytics</h3>
              <p>Use historical marks, attendance and engagement to forecast final grades and flag at-risk students early.</p>
            </div>
            <div className="feature-card">
              <h3>Intervention Recommendations</h3>
              <p>Receive suggested actions tailored per student to improve outcomes before finals.</p>
            </div>
            <div className="feature-card">
              <h3>Seamless Imports</h3>
              <p>Upload CSVs or integrate with your LMS to run batch GPA and prediction workflows.</p>
            </div>
          </div>
        </div>
      </section>

      <section id="how" className="about-section">
        <div className="about-inner">
          <div className="about-text">
            <h2>How GradePredictor works</h2>
            <p>GradePredictor ingests student grades, attendance, and engagement metrics, runs efficient predictive models, and surfaces clear, actionable reports with confidence scores and suggested interventions.</p>
            <ul>
              <li>Upload grade CSVs or integrate with your LMS</li>
              <li>Run batch GPA and prediction analyses per student or class</li>
              <li>Download reports and export recommendations for instructors</li>
            </ul>
          </div>
          <div className="about-cta">
            <Link className="btn-primary" to="/register">Start your free trial</Link>
          </div>
        </div>
      </section>

      <footer id="contact" className="landing-footer">
        <div className="footer-inner">
          <div className="footer-brand">GradePredictor</div>
          <div className="footer-contact">Contact: support@gradepredictor.example</div>
        </div>
      </footer>
    </div>
  )
}

export default Landing
