import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import useAuth from '../../hooks/useAuth'
import { InstitutionBrand } from '../institutions/InstitutionUI'
import '../layout/edupulse-shell.css'
import './public-route.css'

export default function PublicRoute({ eyebrow, title, description, showContact = false, children }) {
  const heading = useRef(null)
  const { isAuthenticated } = useAuth()
  const accountPath = isAuthenticated ? '/institutions' : '/login'
  const accountLabel = isAuthenticated ? 'My institutions' : 'Sign in'

  useEffect(() => {
    const previous = document.title
    document.title = `EduPulse — ${title}`
    heading.current?.focus()
    return () => { document.title = previous }
  }, [title])

  return <div className="ed-shell ep-route">
    <a className="ed-skip" href="#public-route-content">Skip to content</a>
    <header className="ep-route-header">
      <InstitutionBrand />
      <nav aria-label="Public navigation">
        <Link className="ed-button" to={accountPath}>{accountLabel}</Link>
      </nav>
    </header>
    <main id="public-route-content" className="ep-route-main" tabIndex={-1}>
      <div className="ep-route-intro">
        <p className="ed-eyebrow">{eyebrow}</p>
        <h1 ref={heading} tabIndex={-1}>{title}</h1>
        <p className="ep-route-description">{description}</p>
        <Link className="ed-button ed-primary" to="/">Back to EduPulse home</Link>
      </div>
      {children}
    </main>
    <footer className="ep-route-footer">
      <p>EduPulse · Evidence before confidence.</p>
      {showContact && <Link className="ed-text-button" to="/contact">Contact</Link>}
    </footer>
  </div>
}
