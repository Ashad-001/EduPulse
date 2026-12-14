import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import useInstitutions from '../context/InstitutionContext'
import { rolePresentation } from '../services/institutionData'
import { InstitutionBrand, InstitutionState } from '../components/institutions/InstitutionUI'
import AccountNavigation from '../components/layout/AccountNavigation'
import '../components/layout/edupulse-shell.css'
import '../components/institutions/institutional.css'

export default function Institutions() {

  const { page, discoveryStatus, discoveryError, notice, loadPage, clearSelection } = useInstitutions()
  const navigate = useNavigate()
  const heading = useRef(null)
  const loading = discoveryStatus === 'idle' || discoveryStatus === 'loading'
  useEffect(() => { heading.current?.focus() }, [])
  return <div className="ed-shell iw-selector">
    <a href="#institution-selection" className="ed-skip">Skip to institutions</a>
    <header className="iw-selector-header"><InstitutionBrand /><p>INSTITUTIONAL WORKSPACE</p><AccountNavigation /></header>
    <main id="institution-selection" className="iw-content">
      <header className="iw-heading"><p className="iw-eyebrow">YOUR INSTITUTIONS</p><h1 ref={heading} tabIndex={-1}>Choose your workspace.</h1><p>Your current memberships determine what you can see and do.</p></header>
      {notice && <p className="iw-notice" role="status">{notice}</p>}
      <p className="ed-sr-only" role="status">{loading ? 'Loading your institutions' : discoveryStatus === 'error' ? 'Institution discovery failed' : `${page?.count ?? 0} institutions available`}</p>
      {loading ? <InstitutionState title="Loading your institutions" loading>Only your current active memberships are requested.</InstitutionState>
        : discoveryStatus === 'error' ? <InstitutionState title="Institutions could not be loaded" onRetry={() => loadPage(1)}>{discoveryError}</InstitutionState>
          : page?.count === 0 ? <InstitutionState title="Your account is ready. Institutional access comes next.">Creating an EduPulse account does not create university membership. Ask your institution's authorized administrator to add your existing account. You cannot join an institution or choose an institutional role yourself.</InstitutionState>
            : <>
              <ul className="iw-institutions" aria-label="Your institutions">{page?.results.map(institution => <li key={institution.membership_id} className="iw-institution">
                <div><h2>{institution.name}</h2><p className="iw-code">{institution.code}</p><span className="iw-role">{rolePresentation(institution.institutional_role).label}</span><p>{rolePresentation(institution.institutional_role).description}</p></div>
                <button className="ed-button ed-primary" aria-label={`Open ${institution.name} workspace`} onClick={() => { clearSelection(); navigate(`/institutions/${institution.id}`) }}>Open workspace</button>
              </li>)}</ul>
              <nav className="iw-pagination" aria-label="Institution pagination"><p>Page {page?.page} · {page?.count} institutions</p><div>
                <button className="ed-button" disabled={page?.previous === null} onClick={() => loadPage(page.previous)}>Previous</button>
                <button className="ed-button" disabled={page?.next === null} onClick={() => loadPage(page.next)}>Next</button>
              </div></nav>
            </>}
      <footer className="iw-selector-footer"><p>Institution access is assigned by your institution administrator. Public registration does not grant institutional access.</p><button className="ed-text-button" onClick={() => loadPage(page?.page ?? 1)} disabled={loading}>Refresh memberships</button></footer>
    </main>
  </div>
}
