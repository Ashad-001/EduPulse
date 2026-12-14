import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import academics from '../services/academics'
import courses from '../services/courses'
import memberships from '../services/memberships'
import { createInstitutionDashboardService, dashboardFailure, dashboardPresentation, needsDashboardAccessCheck } from '../services/institutionDashboardData'
import { DateValue, InstitutionState, StatusBadge } from '../components/institutions/InstitutionUI'
import '../components/institutions/dashboard.css'

const loadDashboard = createInstitutionDashboardService({ academics, courses, memberships })
const failureCopy = {
  session: 'Your session ended. Sign in again to continue.',
  timeout: 'The dashboard request timed out. Try again to reload the records.',
  network: 'The connection was interrupted. Check your connection and try again.',
}
const operations = [
  { name: 'Members', field: 'members', path: 'members' },
  { name: 'Academic terms', field: 'terms', path: 'terms', policy: 'academic_terms' },
  { name: 'Course offerings', field: 'offerings', path: 'offerings', policy: 'course_offerings' },
]

function Operations({ data, root }) {
  return <div className="id-operations">{operations.map(({ name, field, path, policy }) => {
    const ownership = data.ownership?.[policy]
    const locallyManaged = ownership?.local_creation_allowed
    const guidance = !policy
      ? (data.members === 0 ? 'Add an existing account to set up institutional access.' : 'Membership records, including deactivated memberships.')
      : !ownership ? 'Ownership information unavailable. Local creation is unavailable.'
        : ownership.ownership === 'external' ? 'Managed by your designated external system.'
        : ownership.ownership === 'unconfigured' ? 'Ask an authorized operator to configure resource ownership.'
          : locallyManaged ? (data[field] === 0 ? 'Create your first record to set up this resource.' : 'Local creation is available under your current permissions.')
            : 'Local creation is currently unavailable.'
    return <article className="ed-card id-operation" key={field}>
      <span className="id-count" aria-label={data[field] === null ? 'Count unavailable' : undefined}>{data[field] ?? '—'}</span>
      <div><h3>{name}</h3>{ownership && <StatusBadge value={ownership.ownership} />}{data[field] === null && <p>Count unavailable.</p>}<p>{guidance}</p></div>
      <Link className="ed-button" to={`${root}/${path}`}>{policy && !locallyManaged ? 'View' : 'Open'} {name.toLowerCase()}</Link>
    </article>
  })}</div>
}

function Courses({ data, root, presentation }) {
  if (!data.count) return <InstitutionState title={presentation.empty}>{presentation.guidance}</InstitutionState>
  return <>
    <p className="id-muted">Showing {data.cards.length} of {data.count} current course offerings.</p>
    <ul className="id-courses">{data.cards.map(({ offering, term, rosterCount }) => <li className="ed-card id-course" key={offering.id}>
      <div className="id-course-label"><span>{offering.course_code} · Section {offering.section}</span><StatusBadge value={offering.status} /></div>
      <h3>{offering.title}</h3>
      {term ? <>
        <p>{term.name}</p>
        <p className="id-muted"><DateValue value={term.start_date} dateOnly /> to <DateValue value={term.end_date} dateOnly /></p>
      </> : <p className="id-muted">Academic term information unavailable.</p>}
      {rosterCount !== undefined && <p className="id-roster">{rosterCount} active {rosterCount === 1 ? 'enrollment' : 'enrollments'}</p>}
      {data.errors?.[`roster:${offering.id}`] && <p className="id-muted">Active enrollment count unavailable.</p>}
      <Link className="ed-button" to={`${root}/offerings/${offering.id}`} aria-label={`Open course workspace for ${offering.title}, section ${offering.section}`}>Open course workspace <span aria-hidden="true">↗</span></Link>
    </li>)}</ul>
  </>
}

export default function InstitutionDashboard({ institution, membership, heading, recheckAccess }) {
  const role = membership.institutional_role
  const presentation = dashboardPresentation(role)
  const admin = role === 'institution_admin'
  const institutionId = institution.id, membershipId = membership.membership_id
  const root = `/institutions/${institutionId}`
  const [state, setState] = useState({ status: 'loading' })
  const refreshRef = useRef(null)
  const retry = () => refreshRef.current?.()
  useEffect(() => {
    let activeRequest
    async function refresh() {
      if (activeRequest) return
      const controller = new AbortController()
      activeRequest = controller
      const checkCurrentAccess = () => recheckAccess(institutionId, { background: true, expectedMembership: membershipId })
      setState(current => ({ ...current, refreshing: true }))
      try {
        const data = await loadDashboard({ institution: institutionId, membership: membershipId, role }, controller.signal)
        if (controller.signal.aborted) return
        if (needsDashboardAccessCheck(Object.values(data.errors ?? {}))) {
          await checkCurrentAccess()
        }
        if (!controller.signal.aborted) setState({ status: 'ready', data })
      } catch (error) {
        if (controller.signal.aborted) return
        const failure = dashboardFailure(error)
        setState({ status: 'error', failure, refreshing: true })
        if (needsDashboardAccessCheck([failure])) await checkCurrentAccess()
      } finally {
        if (!controller.signal.aborted) setState(current => ({ ...current, refreshing: false }))
        controller.abort()
        activeRequest = null
      }
    }
    refreshRef.current = refresh
    refresh()
    const timer = setInterval(() => { if (!document.hidden) refresh() }, 30000)
    return () => {
      clearInterval(timer)
      activeRequest?.abort()
      refreshRef.current = null
    }
  }, [institutionId, membershipId, role, recheckAccess])

  return <div className={`id-dashboard id-${role}`}>
    <header className="iw-heading id-hero">
      <p className="iw-eyebrow">{institution.name} · {institution.code}</p>
      <h1 ref={heading} tabIndex={-1}>{presentation.title}</h1>
      <p>{admin ? 'Review institutional records and find the next setup step.' : role === 'teacher' ? 'Find your current classes, their terms and active roster totals.' : 'See your current courses and open a workspace to review your enrollment.'}</p>
    </header>
    <section className="id-section" aria-labelledby="institution-dashboard-section" aria-busy={state.refreshing || state.status === 'loading'}>
      <div className="id-section-heading"><h2 id="institution-dashboard-section">{presentation.section}</h2>
        {!admin && <Link className="ed-button" to={`${root}/offerings`}>{presentation.directory}</Link>}
      </div>
      <p className="ed-sr-only" role="status">{state.refreshing ? 'Refreshing dashboard records' : state.status === 'ready' ? 'Dashboard records loaded' : 'Dashboard records unavailable'}</p>
      {state.status === 'loading' ? <InstitutionState title="Loading dashboard" loading>Retrieving records for your current institutional membership.</InstitutionState>
        : state.status === 'error' ? <InstitutionState title="Dashboard unavailable" onRetry={state.refreshing || state.failure === 'session' ? undefined : retry}>
          {failureCopy[state.failure] ?? 'We couldn’t retrieve the current records. Try again to reload the dashboard.'}
        </InstitutionState>
          : admin ? <Operations data={state.data} root={root} /> : <Courses data={state.data} root={root} presentation={presentation} />}
      {state.data?.errors && <div className="iw-notice">
        <p role="status">Some dashboard details are unavailable.</p>
        <button className="ed-button" disabled={state.refreshing} onClick={retry}>{state.refreshing ? 'Retrying…' : 'Retry unavailable details'}</button>
      </div>}
    </section>
  </div>
}
