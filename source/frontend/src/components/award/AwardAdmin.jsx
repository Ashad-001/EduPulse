import ManagedMoodle from './ManagedMoodle'
import { AccountAction, InstitutionSettings, PersonForm, PublicationAuthority } from './InstitutionOnboarding'
import AwardHistoryPolicy from './AwardHistoryPolicy'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import api from '../../services/api'
import { InstitutionState } from '../institutions/InstitutionUI'
import { WorkspaceMetrics } from './AwardWorkspaceV2'
import { AwardSyncControl } from './AwardSync'
import { academicCheckpointTime, checkpointName } from './awardCheckpoint.mjs'
import { accountLabel, auditTime, csvTemplate, errorMessage, matchesPerson, moodleStatus, roles } from './awardAdmin.mjs'
import './award-admin.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const date = value => value ? new Date(value.length === 10 ? value + 'T00:00:00Z' : value).toLocaleDateString('en-GB', { dateStyle: 'medium', timeZone: 'UTC' }) : 'Not recorded'
const badge = (value, tone) => <span className={tone && visualFreeze ? 'aa-badge aa-badge--' + tone : 'aa-badge'}>{value}</span>
const ownershipBadge = value => visualFreeze
  ? badge(({ local: 'Local ownership', external: 'External ownership', unconfigured: 'Unconfigured' })[value] ?? value,
      value === 'local' ? 'ready' : value === 'external' ? 'available' : 'neutral')
  : badge(value)
const integrationBadge = (value, tone) => visualFreeze ? badge(value, tone) : value
const personId = person => person.identifier
  ? <>{person.identifier}{person.cohort_identifier && <small>Fictional cohort ID</small>}</>
  : 'Not recorded'
const action = 'ed-button ed-primary'
const fields = {
  terms: [['name', 'Term name'], ['code', 'Term code'], ['start_date', 'Start date', 'date'], ['end_date', 'End date', 'date']],
  departments: [['name', 'Department name'], ['code', 'Department code']],
  offerings: [['title', 'Course title'], ['course_code', 'Course code'], ['section', 'Section'], ['academic_term', 'Academic term'], ['department', 'Department']],
}
const forms = { terms: 'academic term', departments: 'department', offerings: 'course offering' }

function useResource(url) {
  const [version, setVersion] = useState(0)
  const [state, setState] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    api.get(url, { signal: controller.signal }).then(({ data }) => setState({ url, data })).catch(error => {
      if (!controller.signal.aborted) setState({ url, error: errorMessage(error) })
    })
    return () => controller.abort()
  }, [url, version])
  return [state?.url === url ? state : null, () => setVersion(n => n + 1)]
}

function Panel({ title, detail, children, button }) {
  return <section className="aa-panel"><div className="aa-panel-head"><div><h2>{title}</h2>{detail && <p>{detail}</p>}</div>{button}</div>{children}</section>
}

function SimulatedSis({ institution }) {
  const endpoint = '/institutions/' + institution + '/integrations/simulated-sis/'
  const [data, setData] = useState(null)
  const [member, setMember] = useState('')
  const [preview, setPreview] = useState(null)
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    api.get(endpoint, { signal: controller.signal }).then(response => setData(response.data)).catch(error => {
      if (!controller.signal.aborted && error.response?.status !== 404) setNotice(errorMessage(error))
    })
    return () => controller.abort()
  }, [endpoint])
  async function command(name, values) {
    setBusy(true)
    setNotice('')
    if (name !== 'confirm') setPreview(null)
    try {
      const { data: result } = await api.post(endpoint, { action: name, ...values })
      if (name === 'preview') setPreview(result)
      if (name === 'test') setNotice('Source identity verified for ' + result.identifier + '.')
      if (name === 'confirm') setNotice('Synchronization receipt ' + result.id + ' verified.')
      if (name === 'configure' || name === 'confirm') {
        setPreview(null)
        const response = await api.get(endpoint)
        setData(response.data)
      }
    } catch (error) {
      setNotice(errorMessage(error))
    } finally {
      setBusy(false)
    }
  }
  if (!data) return notice ? <Panel title="Fictional simulated SIS"><p role="alert">{notice}</p></Panel> : null
  return <Panel title="Fictional simulated SIS"
    detail="Local demonstration provider for institutional academic history and registrations."
    button={badge(data.enabled ? 'Configured' : 'Disconnected', 'neutral')}>
    <p>Last successful synchronization <strong>{data.last_success ? auditTime(data.last_success) : 'Unknown'}</strong></p>
    <details><summary>Available source capabilities</summary><ul>{data.capabilities.map(item => <li key={item}>{item}</li>)}</ul>
      <p>The isolated fixture uses a fixed loopback endpoint and has no credential to rotate.</p></details>
    <div className="aa-actions">
      <button type="button" disabled={busy} className="ed-button"
        onClick={() => command('configure', { enabled: !data.enabled })}>{data.enabled ? 'Disconnect fictional source' : 'Configure fictional source'}</button>
      {data.enabled && <>
        <label>Institutional student identifier <select value={member} disabled={busy}
          onChange={event => { setMember(event.target.value); setPreview(null) }}>
          <option value="">Select a learner</option>{data.learners.map(row =>
            <option key={row.id} value={row.id}>{row.student_identifier}</option>)}</select></label>
        <button type="button" className="ed-button" disabled={busy || !member}
          onClick={() => command('test', { membership: Number(member) })}>Test SIS connection</button>
        <button type="button" className="ed-button" disabled={busy || !member}
          onClick={() => command('preview', { membership: Number(member) })}>Preview SIS synchronization</button>
      </>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {preview && <section aria-label="SIS synchronization preview">
      <h3>{preview.identifier} · source revision {preview.source_revision}</h3>
      <p>{preview.completed_count} completed courses · {preview.state}</p>
      <Grid headings={['Source term', 'Course', 'Section', 'Matched offering', 'Credits']}
        rows={preview.registrations.map(row => [row.enrollment_id, row.term_code, row.course, row.section, row.offering_id, row.credits])}
        empty="No current registrations supplied." />
      {preview.completed_courses && preview.reported_gpa && <details><summary>Review completed grades and reported GPA</summary>
        <Grid headings={['Term', 'Completed course', 'Grade', 'Credits']}
          rows={preview.completed_courses.map(row => [row.term + ':' + row.course,
            preview.terms.find(term => term.id === row.term)?.label ?? row.term,
            row.title ?? row.course, row.letter, row.credits])} empty="No completed courses supplied." />
        <p>Semester GPA {preview.reported_gpa.semester_gpa ?? 'Unavailable'} · Cumulative GPA {preview.reported_gpa.cumulative_gpa ?? 'Unavailable'}</p>
        <p>GPA credits {preview.reported_gpa.gpa_credits ?? 'Unavailable'} · Quality points {preview.reported_gpa.quality_points ?? 'Unavailable'}</p>
      </details>}
      <button type="button" className={action} disabled={busy}
        onClick={() => command('confirm', { ticket: preview.ticket })}>Confirm exact SIS preview</button>
    </section>}
    <details><summary>Synchronization history</summary>
      <Grid headings={['Receipt', 'Source revision', 'Previous receipt', 'Confirmed']}
        rows={data.history.map(row => [row.id, row.id, row.source_revision, row.predecessor ?? 'Initial', auditTime(row.confirmed_at)])} />
    </details>
  </Panel>
}

function Grid({ headings, rows, empty = 'No records yet.' }) {
  if (!rows.length) return <p className="aa-empty">{empty}</p>
  return <table className="aa-table" role="table"><thead role="rowgroup"><tr role="row">{headings.map(label => <th key={label} role="columnheader" scope="col">{label}</th>)}</tr></thead>
    <tbody role="rowgroup">{rows.map(([key, ...values]) => <tr key={key} role="row">{values.map((value, index) =>
      <td role="cell" data-label={headings[index]} key={headings[index]}><div className="aa-cell">{value}</div></td>)}</tr>)}</tbody></table>
}

function Modal({ title, close, busy, children }) {
  const dialog = useRef(null)
  const trigger = useRef(null)
  useEffect(() => {
    const element = dialog.current
    if (visualFreeze) trigger.current = document.activeElement
    element.showModal()
    return () => element.close()
  }, [])

  function dismiss() {
    if (visualFreeze) {
      dialog.current.close()
      trigger.current?.focus({ preventScroll: true })
    }
    close()
  }
  return <dialog ref={dialog} className="aa-modal" aria-labelledby="aa-dialog-title" onCancel={event => { event.preventDefault(); if (!busy) dismiss() }}>
    <div className="aa-panel-head"><h2 id="aa-dialog-title">{title}</h2><button type="button" className="ed-button" onClick={dismiss} disabled={busy}>Close</button></div>
    {children}
  </dialog>
}

function SetupForm({ kind, base, structure, ownership, close, saved, onboarding }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const choices = { academic_term: structure.terms.filter(term => ['planned', 'open'].includes(term.status)), department: structure.departments }
  const permitted = kind === 'departments' || ownership[kind === 'terms' ? 'academic_terms' : 'course_offerings'] === 'local'
  const missingOfferingSetup = kind === 'offerings' && (!choices.academic_term.length || !choices.department.length)
  async function submit(event) {
    event.preventDefault()
    if (busy || !permitted || missingOfferingSetup) return
    const data = Object.fromEntries(new FormData(event.currentTarget))
    setBusy(true)
    setError('')
    try {
      await api.post(base + kind + '/', data)
      saved('Created ' + forms[kind] + '.')
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }
  return <Modal title={'New ' + forms[kind]} close={close} busy={busy}>
    {!permitted && <p className="aa-error" role="status">Local creation is unavailable under this institution’s ownership policy.</p>}
    {permitted && missingOfferingSetup && <p className="aa-notice" role="status">Create a department and a planned or open academic term before creating an offering.</p>}
    <form className="aa-form" onSubmit={submit}>
      {fields[kind].map(([key, label, type]) => <label key={key}>{label}{choices[key]
        ? <select name={key} aria-label={label} required defaultValue=""><option value="">Select {label.toLowerCase()}</option>{choices[key].map(row => <option key={row.id} value={row.id}>{row.name} · {row.code}</option>)}</select>
        : <input name={key} type={type ?? 'text'} maxLength={key.includes('code') || key === 'section' ? 32 : 200} required />}</label>)}
      {onboarding && kind !== 'departments' && <label>Academic status<select name="status" defaultValue="open">
        <option value="open">Open</option><option value="planned">Planned</option>
      </select></label>}
      {error && <p className="aa-error" role="alert">{error}</p>}
      <button className={action} disabled={busy || !permitted || missingOfferingSetup}>{busy ? 'Saving…' : 'Create ' + forms[kind]}</button>
    </form>
  </Modal>
}

function IntegrationSources({ data }) {
  if (!data.synthetic) return <div className="aa-columns">
    <Panel title="eMada" detail="Institutional academic records" button={badge('Awaiting API contract', 'neutral')}>
      <p>Requires an authorized API specification, tenant access, stable record identifiers, and agreed synchronization rules.</p>
    </Panel>
    <Panel title="Local AI" detail="Grounded narratives and study guidance"
      button={badge(data.integrations.ai_model ? 'Configured' : 'Not configured', 'neutral')}>
      <p>{data.integrations.ai_model ? data.integrations.ai_model + ' · Live inference availability is not checked here.'
        : 'This environment has no pinned local model configured.'}</p>
    </Panel>
  </div>
  const configured = list => list.length ? list.map(source => source.display_name + ' · ' + source.status + ' configuration').join(', ') : 'Not configured'
  return <>
    <Panel title="Academic data sources">
      <dl className="aa-status-list">
        <div><dt>Synthetic semester</dt><dd>{integrationBadge(data.integrations.synthetic || 'Not configured', data.integrations.synthetic ? 'available' : 'neutral')}</dd></div>
        <div><dt>Existing Moodle sources</dt><dd>{configured(data.integrations.moodle)}</dd></div>
        <div><dt>Student information systems</dt><dd>{configured(data.integrations.sis)}</dd></div>
      </dl>
    </Panel>
    <Panel title="eMada readiness" detail="Awaiting an authorized API specification.">
      <p>Connection setup requires approved authentication, institutional permissions, available data fields, stable identity and course identifiers, synchronization rules, and a test tenant.</p>
    </Panel>
    <Panel title="Local AI" detail="Intelligence provider configuration">
      <p>{data.integrations.ai_model ? data.integrations.ai_model + ' · Configured' : 'Not configured'}</p>
    </Panel>
  </>
}

function Overview({ data, root }) {
  const moodle = data.integrations.managed_moodle
  const metrics = <WorkspaceMetrics items={[
      { label: 'Students', value: data.students, detail: 'Active memberships' },
      { label: 'Teachers', value: data.teachers, detail: 'Active memberships' },
      { label: 'Course offerings', value: data.offerings, detail: visualFreeze ? 'Institution-wide · all terms' : 'All academic terms' },
      { label: 'Enrolments', value: data.enrollments, detail: visualFreeze ? 'Institution-wide · active records' : 'Active student enrolments' },
    ]} />
  return <div className="aa-stack">
    {!data.synthetic && metrics}
    {!data.synthetic && <Panel title="Academic data sources" detail="Review connection health and the most recent Moodle synchronization."
      button={<Link className={action} to={root + '/integrations'}>Open integrations</Link>}>
      {import.meta.env.VITE_EDUPULSE_ADMIN_REVIEW === '1' && <p className="aa-review-note">Fictional institution with evidence imported from the isolated Moodle instance.</p>}
      <dl className="aa-source-facts aa-source-facts--overview">
        <div><dt>Moodle connection</dt><dd>{moodle ? moodleStatus[moodle.status] : 'Unavailable in this environment'}</dd></div>
        <div><dt>Last successful test</dt><dd>{auditTime(moodle?.last_test_at)}</dd></div>
        <div><dt>Last completed sync</dt><dd>{auditTime(moodle?.last_completed_at)}</dd></div>
        <div><dt>eMada</dt><dd>Awaiting API contract</dd></div>
      </dl>
      {moodle?.failed_at ? <p className="aa-error">Sync failed {auditTime(moodle.failed_at)}. Review synchronization history.</p>
        : moodle?.blocked > 0 ? <p className="aa-notice">{moodle.blocked} blocked result observations in the last completed sync. Review the course mappings or conflicts.</p>
          : moodle && moodle.status !== 'authorized' ? <p>Configure the Moodle connection and test its permissions to discover courses.</p>
            : moodle && !moodle.last_completed_at && <p>Discover a course and review its proposed import to record the first synchronization.</p>}
    </Panel>}
    {data.synthetic && metrics}
    {data.synthetic && <div className="aa-columns">
      <Panel title="Institution setup" detail={data.synthetic ? 'Manage local academic structures and people.' : 'Set up local terms and account access, then connect academic sources.'}>
        <dl className="aa-status-list">
          <div><dt>Departments</dt><dd>{data.departments}</dd></div>
          <div><dt>Academic term ownership</dt><dd>{ownershipBadge(data.ownership.academic_terms)}</dd></div>
          <div><dt>Course offering ownership</dt><dd>{ownershipBadge(data.ownership.course_offerings)}</dd></div>
        </dl>
        <div className="aa-actions"><Link to={root + '/structure'}>Academic structure</Link><Link to={root + '/people'}>Import people</Link><Link to={root + '/offerings'}>Manage offerings</Link></div>
      </Panel>
      <Panel title="Integration status" detail="Configuration for this institution.">
        <dl className="aa-status-list">
          <div><dt>Synthetic semester</dt><dd>{integrationBadge(data.integrations.synthetic || 'Not configured', data.integrations.synthetic ? 'available' : 'neutral')}</dd></div>
          <div><dt>Existing Moodle sources</dt><dd>{integrationBadge(data.integrations.moodle.length ? 'Configuration recorded' : 'Not configured', data.integrations.moodle.length ? 'available' : 'neutral')}</dd></div>
          <div><dt>eMada / SIS</dt><dd>{integrationBadge('Awaiting API specification', 'neutral')}</dd></div>
        </dl>
        <div className="aa-actions"><Link to={root + '/integrations'}>View integrations</Link></div>
      </Panel>
    </div>}
    <Panel title="Recent activity" detail="Audit timestamps in UTC">
      <Grid headings={['Activity', 'Actor', 'Recorded']}
        rows={data.activity.map(event => [event.id, event.description, event.actor, auditTime(event.time)])} empty="Administrative activity will appear here." />
    </Panel>
  </div>
}

function Structure({ base, root, data, offeringsOnly }) {
  const [state, reload] = useResource(base + 'structure/')
  const [kind, setKind] = useState(null)
  const [notice, setNotice] = useState('')
  const [courseQuery, setCourseQuery] = useState('')
  const [term, setTerm] = useState('')
  const [department, setDepartment] = useState('')
  const [status, setStatus] = useState('')
  if (!state?.data) return <LoadState state={state} reload={reload} />
  const { terms, departments, offerings } = state.data
  const query = courseQuery.trim().toLowerCase()
  const visible = offerings.filter(row => (!term || String(row.term_id) === term)
    && (!department || (department === 'none' ? !row.department_id : String(row.department_id) === department))
    && (!status || row.status === status)
    && [row.title, row.code].some(value => value.toLowerCase().includes(query)))
  const statuses = [...new Set(offerings.map(row => row.status))].sort()
  const create = kind => <button className={action} onClick={() => { setNotice(''); setKind(kind) }}>New {forms[kind]}</button>
  return <div className="aa-stack">
    {notice && <p className="aa-notice" role="status">{notice}</p>}
    {!offeringsOnly && <><div className="aa-columns">
      <Panel title="Academic terms" button={create('terms')}>
        <Grid headings={['Term', 'Academic dates', 'Status']} rows={terms.map(row => [row.id, <><strong>{row.name}</strong><small>{row.code}</small></>, date(row.start_date) + ' – ' + date(row.end_date), badge(row.status)])} />
      </Panel>
      <Panel title="Departments" button={create('departments')}>
        <Grid headings={['Department', 'Code']} rows={departments.map(row => [row.id, row.name, row.code])} empty="Create a department to organise new offerings." />
      </Panel>
    </div>{!data.synthetic && <Panel title="Academic ownership" detail="Local academic setup is a fallback when an authorized external source is unavailable.">
      <dl className="aa-status-list">
        <div><dt>Academic terms</dt><dd>{ownershipBadge(data.ownership.academic_terms)}</dd></div>
        <div><dt>Course offerings</dt><dd>{ownershipBadge(data.ownership.course_offerings)}</dd></div>
      </dl>
      <div className="aa-actions"><Link to={root + '/offerings'}>View course offerings</Link></div>
    </Panel>}</>}
    {(offeringsOnly || data.synthetic) && <Panel title={data.synthetic ? 'Course offerings' : 'Offering register'} button={data.synthetic ? create('offerings') : <Link className={action} to={root + '/integrations'}>Discover Moodle courses</Link>}>
      {!data.synthetic && <details><summary>Local offering exception</summary>
        <p>Use local setup for courses with no supported source, including authorized paper workflows.</p>{create('offerings')}
      </details>}
      <div className="aa-filters" role="group" aria-label="Course offering filters">
        <label>Search courses<input type="search" placeholder="Title or course code" value={courseQuery} onChange={e => setCourseQuery(e.target.value)} /></label>
        <label>Term<select value={term} onChange={e => setTerm(e.target.value)}><option value="">All terms</option>{terms.map(row => <option key={row.id} value={row.id}>{row.name} · {row.code}</option>)}</select></label>
        <label>Department<select value={department} onChange={e => setDepartment(e.target.value)}><option value="">All departments</option><option value="none">Unassigned</option>{departments.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>
        <label>Offering status<select value={status} onChange={e => setStatus(e.target.value)}><option value="">All statuses</option>{statuses.map(value => <option key={value}>{value}</option>)}</select></label>
      </div>
      <p className="aa-matches" role="status">{visible.length} of {offerings.length} offerings</p>
      <Grid headings={['Course', 'Source', 'Department', 'Term', 'Academic dates', 'Status']} empty={offerings.length ? 'No offerings match these filters.' : 'No offerings have been created.'} rows={visible.map(row => [row.id,
        <><Link to={root + '/offerings/' + row.id}>{row.title}</Link><small>{row.code} · {row.section}</small></>,
        <OfferingSource key={row.id} source={row.source} />, row.department || 'Not assigned', row.term, date(row.start_date) + ' – ' + date(row.end_date), badge(row.status)])} />
    </Panel>}
    {kind && <SetupForm kind={kind} base={base} structure={state.data} ownership={data.ownership} onboarding={!data.synthetic}
      close={() => setKind(null)} saved={message => { setKind(null); reload(); setNotice(message) }} />}
  </div>
}

function OfferingSource({ source }) {
  if (!source) return <span className="aa-muted">Source not recorded</span>
  const status = { moodle_import: 'Moodle import', moodle_mapping: 'Mapped to Moodle', synthetic: 'Synthetic semester',
    local: 'Local configuration', external_mapping: source.label }[source.kind]
  return <>{badge(status, source.kind.startsWith('moodle') ? 'available' : 'neutral')}
    {source.external_id && <small>Moodle course {source.external_id}</small>}</>
}

function CsvImport({ base, close, saved }) {
  const [contents, setContents] = useState('')
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function choose(event) {
    const file = event.target.files[0]
    setPreview(null)
    setContents('')
    setError('')
    if (!file) return
    if (file.size > 65536) return setError('Choose a CSV file no larger than 64 KiB.')
    setBusy(true)
    try {
      setContents(new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()))
    } catch {
      setError('Choose a readable CSV saved as UTF-8.')
    } finally {
      setBusy(false)
    }
  }
  async function submit(confirm) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const { data } = await api.post(base + 'import/' + (confirm ? 'confirm/' : 'preview/'),
        confirm ? { csv: contents, confirmation: preview.confirmation } : { csv: contents })
      if (confirm) saved(data)
      else setPreview(data)
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }
  return <Modal title="Import fictional people" close={close} busy={busy}>
    <p>Import up to 100 teachers and students. Sign-in setup is separate.</p>
    <a download="edupulse-fictional-people.csv" href={'data:text/csv;charset=utf-8,' + encodeURIComponent(csvTemplate)}>Download CSV template</a>
    <label className="aa-field">CSV file<input type="file" accept=".csv,text/csv" onChange={choose} disabled={busy} /></label>
    <button type="button" className="ed-button" disabled={!contents || busy} onClick={() => submit(false)}>Validate CSV</button>
    {error && <p className="aa-error" role="alert">{error}</p>}
    {preview && <>
      <p className="aa-notice" role="status">{preview.valid} valid · {preview.invalid} invalid</p>
      <Grid headings={['Row', 'Identifier', 'Name and role', 'Validation']} rows={preview.rows.map(row => [row.row, row.row, row.identifier || '—',
        [row.first, row.last].filter(Boolean).join(' ') + (roles[row.role] ? ' · ' + roles[row.role] : ''), row.errors.length
          ? <ul className="aa-row-errors">{row.errors.map(message => <li key={message}>{message}</li>)}</ul>
          : row.existing ? 'Already imported' : 'Ready to import'])} />
      <button type="button" className={action} disabled={!preview.confirmation || busy} onClick={() => submit(true)}>Confirm import</button>
    </>}
  </Modal>
}

const accountStates = { ready: 'Sign-in ready', pending: 'Sign-in not set up', inactive: 'Inactive' }

function People({ base, onboarding }) {
  const [query, setQuery] = useState('')
  const [role, setRole] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const [importing, setImporting] = useState(false)
  const [receipt, setReceipt] = useState(null)
  const [account, setAccount] = useState(null)
  const params = new URLSearchParams({ q: query.trim(), role, status, page: String(page) })
  const [state, reload] = useResource(base + 'people/directory/?' + params)
  const data = state?.data
  const results = useRef(null)
  const pageChange = useRef(false)
  useEffect(() => {
    if (data && pageChange.current) {
      pageChange.current = false
      results.current?.focus({ preventScroll: true })
      results.current?.scrollIntoView({ block: 'start' })
    }
  }, [data])
  const filter = setter => event => { pageChange.current = false; setter(event.target.value); setPage(1) }
  function goTo(nextPage) {
    pageChange.current = true
    setPage(nextPage)
  }
  const first = data?.total ? (data.page - 1) * data.page_size + 1 : 0
  const matches = data?.total === 1 ? 'Showing 1 person' : data?.total ? `Showing ${first}–${first + data.people.length - 1} of ${data.total} people` : '0 matching people'
  return <div className="aa-stack">
    {receipt && <p className="aa-notice" role="status">Import complete. {receipt.created} created · {receipt.already_present} already imported.</p>}
    <Panel title="Institutional directory" detail="Find members, check account status and review course participation."
      button={<div className="aa-actions">{onboarding && <button className={action} onClick={() => setAccount({ operation: 'provision' })}>Add person</button>}
        <button className={action} onClick={() => { setReceipt(null); setImporting(true) }}>Import CSV</button></div>}>
      <div className="aa-filters aa-directory-toolbar" role="group" aria-label="Directory filters">
        <label>Search people<input type="search" maxLength={120} placeholder="Name or institutional ID" value={query} onChange={filter(setQuery)} /></label>
        <label>Role<select value={role} onChange={filter(setRole)}><option value="">All roles</option>{Object.entries(roles).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        <label>Account status<select value={status} onChange={filter(setStatus)}><option value="">All statuses</option>{Object.entries(accountStates).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      </div>
      <div aria-busy={!state}>
        {!state && <p className="aa-matches" role="status">Loading directory…</p>}
        {state?.error && <InstitutionState title="Directory unavailable" onRetry={reload}>{state.error}</InstitutionState>}
        {data && <>
          <p className="aa-matches aa-directory-results" ref={results} tabIndex={-1} role="status">{matches}</p>
          <Grid headings={['Name', 'Institutional ID', 'Role', 'Account', 'Courses', ...(onboarding ? ['Actions'] : [])]} empty="No people match these filters."
            rows={data.people.map(person => [person.id, <strong className="aa-person-name">{person.name}</strong>,
              <span className="aa-person-id">{personId(person)}</span>, roles[person.role],
              badge(accountLabel(person), !person.active ? 'inactive' : person.sign_in_ready ? 'ready' : 'neutral'),
              person.courses.join(', ') || '—', ...(onboarding ? [person.managed && person.active
                ? <PersonActions person={person} select={setAccount} /> : '—'] : [])])} />
          {data.page_count > 1 && <nav className="aa-pagination" aria-label="People pages">
            <button className="ed-button" disabled={data.page === 1} onClick={() => goTo(data.page - 1)}>Previous</button>
            <span>Page {data.page} of {data.page_count}</span>
            <button className="ed-button" disabled={data.page === data.page_count} onClick={() => goTo(data.page + 1)}>Next</button>
          </nav>}
        </>}
      </div>
    </Panel>
    {importing && <CsvImport base={base} close={() => setImporting(false)}
      saved={result => { setReceipt(result); setImporting(false); setPage(1); reload() }} />}
    {account && <Modal title={account.operation === 'provision' ? 'Add a person' :
      account.operation === 'activation' ? 'Prepare account activation' : 'Confirm account deactivation'} close={() => setAccount(null)}>
      {account.operation === 'provision' ? <PersonForm base={base} saved={() => { setAccount(null); reload() }} /> :
        <AccountAction base={base} {...account} onComplete={() => { setAccount(null); reload() }} />}
    </Modal>}
  </div>
}

function PersonActions({ person, select }) {
  function open(event, operation) {
    const details = event.currentTarget.closest('details')
    details.open = false
    details.querySelector('summary').focus()
    select({ person, operation })
  }
  return <details className="aa-person-actions" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
  }} onKeyDown={event => {
    if (event.key === 'Escape' && event.currentTarget.open) {
      event.currentTarget.open = false
      event.currentTarget.querySelector('summary').focus()
    }
  }}>
    <summary className="ed-button" aria-label={`Actions for ${person.name}`}>Actions</summary>
    <div>
      {!person.sign_in_ready && <button onClick={event => open(event, 'activation')}>Prepare activation</button>}
      <button onClick={event => open(event, 'deactivate')}>Deactivate</button>
    </div>
  </details>
}

const roleDetails = {
  institution_admin: 'Manages sources, mappings and institutional access. Can grant publication authority to assigned teachers.',
  teacher: 'Accesses assigned offerings. Releasing grades requires a current publication grant for that offering.',
  student: 'Accesses their own enrolments, released grades and private academic plans where enabled.',
}

function Access({ base, root, onboarding }) {
  const [state, reload] = useResource(base + 'access/')
  if (!state?.data) return <LoadState state={state} reload={reload} />
  return <div className="aa-stack">
    <Panel title="Institutional roles" detail="Review active memberships and the scope of each role." button={<Link to={root + '/people'}>Open People</Link>}>
      <Grid headings={['Role', 'Active members', 'Workspace scope']}
        rows={state.data.roles.map(({ role, active_count }) => [role, <strong>{roles[role]}</strong>, active_count, roleDetails[role]])} />
    </Panel>
    {onboarding && <PublicationAuthority base={base} assignments={state.data.eligible_assignments ?? []}
      grants={state.data.publication_grants} reload={reload} />}
    {!onboarding && <Panel title="Current publication grants" detail="Publication requires a current offering-specific grant and active teaching assignment.">
      <Grid headings={['Teacher', 'Course offering', 'Expires (UTC)']}
        empty="There are no effective publication grants for this institution."
        rows={state.data.publication_grants.map(grant => [grant.id, grant.teacher,
          <>{grant.offering}<small>{grant.code} · {grant.section}</small></>,
          new Date(grant.expires_at).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' })])} />
    </Panel>}
  </div>
}

function AssignForm({ role, close, url, people, offering, saved }) {
  const [query, setQuery] = useState('')
  const [member, setMember] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const label = role === 'teacher' ? 'Assign teacher' : 'Enrol student'
  const candidates = people.filter(person => matchesPerson(person, query, role))
  async function submit(event) {
    event.preventDefault()
    if (busy || !member) return
    setBusy(true)
    try {
      await api.post(url, { membership: Number(member), course_offering: offering.id })
      saved(role === 'teacher' ? 'Teacher assigned.' : 'Student enrolled.')
    } catch (failure) {
      setError(errorMessage(failure))
    } finally {
      setBusy(false)
    }
  }
  return <Modal title={label} close={close} busy={busy}>
    <p>{offering.title} · {offering.section}</p>
    <form className="aa-form" onSubmit={submit}>
      <label>Search {role}s<input type="search" value={query} onChange={event => { setQuery(event.target.value); setMember('') }} /></label>
      <label>{roles[role]}<select required aria-label={roles[role]} value={member} onChange={event => setMember(event.target.value)}>
        <option value="">{candidates.length ? 'Select ' + role : 'No matching eligible ' + role + 's'}</option>
        {candidates.map(person => <option key={person.id} value={person.id}>{person.name}{person.identifier ? ' · ' + person.identifier : ''}</option>)}
      </select></label>
      {role === 'teacher' && <p>Publishing grades requires a separate offering grant.</p>}
      {error && <p className="aa-error" role="alert">{error}</p>}
      <button className={action} disabled={busy || !member}>{busy ? 'Saving…' : label}</button>
    </form>
  </Modal>
}

function Participants({ base, root, institution, offeringId, onboarding }) {
  const [state, reload] = useResource(base + 'offerings/' + offeringId + '/')
  const [role, setRole] = useState(null)
  const [notice, setNotice] = useState('')
  if (!state?.data) return <LoadState state={state} reload={reload} />
  const { people, offering, teachers, students } = state.data
  const current = [...teachers, ...students]
  const open = ['open', 'planned'].includes(offering.status)
  return <div className="aa-stack">
    <Link to={root + '/offerings'}>Back to course offerings</Link>
    <Panel title={offering.title} detail={[offering.code, 'Section ' + offering.section, offering.term, offering.department].filter(Boolean).join(' · ')}
      button={<OfferingSource source={offering.source} />} />
    {notice && <p className="aa-notice" role="status">{notice}</p>}
    <div className="aa-columns">
      {[['teacher', 'Assigned teachers', teachers], ['student', 'Enrolled students', students]].map(([key, title, ids]) =>
        <Panel key={key} title={title} button={open && <button className={action} onClick={() => { setNotice(''); setRole(key) }}>{key === 'teacher' ? 'Assign teacher' : 'Enrol student'}</button>}>
          <Grid headings={['Name', 'Institutional ID', 'Account']} rows={people.filter(person => ids.includes(person.id))
            .map(person => [person.id, person.name, personId(person), badge(accountLabel(person))])} />
        </Panel>)}
    </div>
    {role && <AssignForm role={role} offering={offering} people={people.filter(person => person.active && !current.includes(person.id))}
      url={'/institutions/' + institution + '/' + (role === 'teacher' ? 'teacher-assignments/' : 'enrollments/')}
      close={() => setRole(null)} saved={message => { setRole(null); setNotice(message); reload() }} />}
  </div>
}

function LoadState({ state, reload }) {
  return state?.error ? <InstitutionState title="Administration unavailable" onRetry={reload}>{state.error}</InstitutionState>
    : <InstitutionState title="Loading institution records" loading />
}

export default function AwardAdmin({ section = '' }) {
  const { institutionId, '*': segment } = useParams()
  const page = section || segment || ''
  const [area, offeringId, extra] = page.split('/')
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' })
  }, [institutionId, area, offeringId])
  const root = '/institutions/' + institutionId + '/admin'
  const base = '/institutions/' + institutionId + '/award-admin/'
  const [state, reload] = useResource(base)
  if (!state?.data) return <LoadState state={state} reload={reload} />
  const data = state.data
  const onboarding = !data.synthetic
  const labels = { '': data.name, structure: 'Academic structure', people: 'People', offerings: 'Course offerings',
    access: 'Access and permissions', integrations: 'Integrations', ...(onboarding ? { settings: 'Institution settings' } : {}) }
  if (!Object.hasOwn(labels, area) || extra !== undefined || (offeringId !== undefined && (area !== 'offerings' || !/^[1-9]\d*$/.test(offeringId)))) {
    return <InstitutionState title="Page unavailable"><Link to={'/institutions/' + institutionId}>Return to overview</Link></InstitutionState>
  }
  return <div className={"aa-workspace aa-v3" + (onboarding ? " aa-admin-onboarded" : "") +
    (visualFreeze ? " aw-freeze" + (area === "people" ? " aa-directory" : "") : "")}>
    <header className="aa-heading"><div><p>Institution administration</p><h1>{labels[area]}</h1>
      {area === '' && <p>{[data.term, data.checkpoint && (visualFreeze ? checkpointName(data.checkpoint) + ' academic checkpoint' : checkpointName(data.checkpoint)), data.academic_cutoff && (visualFreeze ? academicCheckpointTime(data.academic_cutoff) : date(data.academic_cutoff))].filter(Boolean).join(' · ') || (onboarding ? 'No active academic term' : 'Academic checkpoint unavailable')}</p>}
    </div></header>
    {area === '' && <Overview data={data} root={root} />}
    {area === 'structure' && <Structure base={base} root={root} data={data} />}
    {area === 'offerings' && (offeringId ? <Participants key={offeringId} base={base} root={root} institution={institutionId} offeringId={offeringId} onboarding={onboarding} /> : <Structure base={base} root={root} data={data} offeringsOnly />)}
    {area === 'people' && <People base={base} onboarding={onboarding} />}
    {area === 'access' && <Access base={base} root={root} onboarding={onboarding} />}
    {area === 'settings' && <InstitutionSettings base={base} name={data.name} code={data.code} refresh={reload} />}
    {area === 'integrations' && <div className="aa-stack">{!onboarding && <IntegrationSources data={data} />}
      {onboarding && <SimulatedSis key={institutionId} institution={institutionId} />}
      {import.meta.env.VITE_EDUPULSE_MANAGED_MOODLE === '1' && <ManagedMoodle key={institutionId} institution={institutionId} onboarding={onboarding} />}
      {onboarding && <IntegrationSources data={data} />}
      {import.meta.env.VITE_EDUPULSE_AWARD_HISTORY_POLICY === '1' && <AwardHistoryPolicy key={institutionId} institution={institutionId} />}
      {!onboarding && (data.integrations.sync_enabled && import.meta.env.VITE_EDUPULSE_AWARD_SYNC === '1'
        ? <AwardSyncControl institution={institutionId} />
        : <Panel title="Synthetic academic synchronization"><p>Synchronization is unavailable in this workspace.</p></Panel>)}
    </div>}
  </div>
}
