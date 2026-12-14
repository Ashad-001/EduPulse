import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, useSearchParams } from 'react-router-dom'
import { DateValue, InstitutionState } from '../components/institutions/InstitutionUI'
import useInstitutions from '../context/InstitutionContext'
import api from '../services/api'
import '../components/institutions/teacher-notifications.css'

const groups = { '': 'All activity', review: 'Evidence review', attention: 'Academic attention', support: 'Interventions' }
const reviewKinds = new Set(['evidence', 'rejected', 'reconcile'])

function eventGroup(kind) {
  if (reviewKinds.has(kind)) return 'review'
  return kind === 'attention' ? 'attention' : 'support'
}

export function InboxLink({ root, category, offering, compact = false, onClick }) {
  const [summary, setSummary] = useState(null)
  useEffect(() => {
    if (compact) return undefined
    let request
    const load = () => {
      if (document.hidden) return
      request?.abort()
      request = new AbortController()
      const signal = request.signal
      api.get(`${root}/teacher-notifications/`, { signal, params: { page_size: 1 } })
        .then(({ data }) => { if (!signal.aborted) setSummary(data.available ? data.unread : null) })
        .catch(() => { if (!signal.aborted) setSummary(null) })
    }
    load()
    window.addEventListener('focus', load)
    window.addEventListener('edupulse:inbox-updated', load)
    const timer = setInterval(load, 60000)
    return () => {
      request?.abort()
      clearInterval(timer)
      window.removeEventListener('focus', load)
      window.removeEventListener('edupulse:inbox-updated', load)
    }
  }, [root, compact])
  const query = new URLSearchParams()
  if (category) query.set('category', category)
  if (offering) query.set('offering', offering)
  return <NavLink end className={({ isActive }) => compact ? 'ed-text-button' : `ed-nav-link tn-nav${isActive ? ' ed-nav-active' : ''}`}
    to={`${root}/notifications${query.size ? '?' + query : ''}`} onClick={onClick}>
    <span>Notifications</span>
    {summary !== null && summary > 0 && <span aria-label={`${summary} unread notifications`} className="tn-count">{summary}</span>}
  </NavLink>
}

export function NotificationCenter({ root }) {
  const [params, setParams] = useSearchParams()
  const category = Object.hasOwn(groups, params.get('category')) ? params.get('category') : ''
  const unread = params.get('unread') === '1'
  const offering = params.get('offering')
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [state, setState] = useState({ loading: true })
  const [action, setAction] = useState(null)
  const [message, setMessage] = useState('')
  const busy = useRef(false)
  const endpoint = `${root}/teacher-notifications/`
  useEffect(() => {
    const controller = new AbortController()
    api.get(endpoint, { signal: controller.signal, params: { category, offering, unread: unread ? '1' : '', page } })
      .then(({ data }) => { if (!controller.signal.aborted) setState({ data }) })
      .catch(() => { if (!controller.signal.aborted) setState({ error: true }) })
    return () => controller.abort()
  }, [endpoint, category, offering, unread, page, revision])

  function filter(field, value) {
    const next = new URLSearchParams(params)
    if (value) next.set(field, value)
    else next.delete(field)
    setPage(1)
    setState({ loading: true })
    setParams(next)
  }

  function navigatePage(next) {
    setState({ loading: true })
    setPage(next)
  }

  async function change(kind, id) {
    if (busy.current) return
    busy.current = true
    setAction(kind)
    setMessage('')
    try {
      const { data } = await api.post(id ? `${endpoint}${id}/read/` : endpoint, id ? {} : { action: kind })
      if (!id && kind === 'sync') setMessage(data.created ? `${data.created} new notifications.` : 'Inbox is up to date.')
      else setMessage(id ? 'Marked as read.' : 'All available notifications marked as read.')
      setPage(1)
      setRevision(value => value + 1)
      window.dispatchEvent(new Event('edupulse:inbox-updated'))
    } catch {
      setMessage('This action could not be completed. Refresh the inbox and try again.')
      setPage(1)
      setRevision(value => value + 1)
    } finally {
      busy.current = false
      setAction(null)
    }
  }

  const data = state.data
  return <section className="tc-workspace tn-workspace">
    <Link className="ed-text-button" to={root}>Back to command center</Link>
    <header className="iw-heading tc-hero tn-hero">
      <h1 tabIndex={-1}>Notifications</h1>
      {data?.available && <p>{data.unread} unread</p>}
    </header>
    {state.loading ? <InstitutionState title="Loading notifications" loading />
      : state.error ? <InstitutionState title="Notifications unavailable" onRetry={() => setRevision(value => value + 1)} />
        : !data.available ? <section className="ed-card tc-section"><h2>Read-only showcase</h2>
          <p>In-app notifications are unavailable in this environment.</p></section>
          : <section className="ed-card tc-section tn-inbox" aria-label="Teacher notification inbox">
            <div className="tn-toolbar">
              <label>Category<select value={category} onChange={event => filter('category', event.target.value)}>
                {Object.entries(groups).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select></label>
              <label className="tn-unread"><input type="checkbox" checked={unread} onChange={event => filter('unread', event.target.checked ? '1' : '')} />Unread only</label>
              {offering && <button type="button" className="ed-text-button" onClick={() => filter('offering', '')}>Show all courses</button>}
              <button type="button" className="ed-button" disabled={Boolean(action)} onClick={() => change('sync')}>Refresh inbox</button>
              <button type="button" className="ed-text-button" disabled={Boolean(action) || data.unread === 0} onClick={() => change('read_all')}>Mark all as read</button>
            </div>
            <p className="tn-feedback" role="status">{message}</p>
            {data.results.length ? <ul className="tn-rows">{data.results.map(item => <li key={item.id} data-unread={!item.read}>
              <span className="tn-indicator" aria-hidden="true" />
              <div><span className="tn-category" data-category={eventGroup(item.kind)}>{groups[eventGroup(item.kind)]}</span>
                <h2><Link to={item.path}>{item.title}</Link></h2>
                <small>{item.offering} · <DateValue value={item.occurred_at} /></small></div>
              <div className="tn-row-action">{item.read ? <span>Read</span> : <button type="button" className="ed-text-button"
                disabled={Boolean(action)} onClick={() => change('read', item.id)} aria-label={`Mark ${item.title} as read`}>Mark as read</button>}</div>
            </li>)}</ul> : <p className="tc-empty">No notifications match this view.</p>}
            {(data.previous || data.next) && <nav className="tn-toolbar" aria-label="Notification pages">
              <button type="button" className="ed-button" disabled={!data.previous} onClick={() => navigatePage(page - 1)}>Previous</button>
              <span>Page {page}</span>
              <button type="button" className="ed-button" disabled={!data.next} onClick={() => navigatePage(page + 1)}>Next</button>
            </nav>}
          </section>}
  </section>
}

export default function TeacherNotifications() {
  const { selected, overview, workspaceStatus, owner } = useInstitutions()
  if (workspaceStatus !== 'ready' || selected?.institutional_role !== 'teacher') return null
  return <NotificationCenter key={`${owner}:${selected.membership_id}`} root={`/institutions/${overview.id}`} />
}
