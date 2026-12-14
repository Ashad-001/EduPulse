import AwardHistoryPolicy from './AwardHistoryPolicy'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import api from '../../services/api'
import { InstitutionState } from '../institutions/InstitutionUI'
import { WorkspaceMetrics } from './AwardWorkspaceV2'
import { AwardSyncControl } from './AwardSync'
import { academicCheckpointTime, checkpointName } from './awardCheckpoint.mjs'
import { accountLabel, csvTemplate, errorMessage, matchesPerson, roles } from './awardAdmin.mjs'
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

function SetupForm({ kind, base, structure, ownership, close, saved }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const choices = { academic_term: structure.terms.filter(term => ['planned', 'open'].includes(term.status)), department: structure.departments }
  const permitted = kind === 'departments' || ownership[kind === 'terms' ? 'academic_terms' : 'course_offerings'] === 'local'
  async function submit(event) {
    event.preventDefault()
    if (busy || !permitted) return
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
    <form className="aa-form" onSubmit={submit}>
      {fields[kind].map(([key, label, type]) => <label key={key}>{label}{choices[key]
        ? <select name={key} aria-label={label} required defaultValue=""><option value="">Select {label.toLowerCase()}</option>{choices[key].map(row => <option key={row.id} value={row.id}>{row.name} · {row.code}</option>)}</select>
        : <input name={key} type={type ?? 'text'} maxLength={key.includes('code') || key === 'section' ? 32 : 200} required />}</label>)}
      {error && <p className="aa-error" role="alert">{error}</p>}
      <button className={action} disabled={busy || !permitted}>{busy ? 'Saving…' : 'Create ' + forms[kind]}</button>
    </form>
  </Modal>
}

function IntegrationSources({ data }) {
  const configured = list => list.length ? list.map(source => source.display_name + ' · ' + source.status + ' configuration').join(', ') : 'Not configured'
  return <>
    <Panel title="Academic data sources">
      <dl className="aa-status-list">
        <div><dt>Synthetic semester</dt><dd>{integrationBadge(data.integrations.synthetic || 'Not configured', data.integrations.synthetic ? 'available' : 'neutral')}</dd></div>
        <div><dt>Moodle</dt><dd>{configured(data.integrations.moodle)}</dd></div>
        <div><dt>eMada / SIS</dt><dd>{configured(data.integrations.sis)}</dd></div>
      </dl>
    </Panel>
    <Panel title="Local AI" detail="Intelligence provider configuration">
      <p>{data.integrations.ai_model ? data.integrations.ai_model + ' · Configured' : 'Not configured'}</p>
    </Panel>
  </>
}

function Overview({ data, root }) {
  return <div className="aa-stack">
    <WorkspaceMetrics items={[
      { label: 'Students', value: data.students, detail: 'Active memberships' },
      { label: 'Teachers', value: data.teachers, detail: 'Active memberships' },
      { label: 'Course offerings', value: data.offerings, detail: visualFreeze ? 'Institution-wide · all terms' : 'All academic terms' },
      { label: 'Enrolments', value: data.enrollments, detail: visualFreeze ? 'Institution-wide · active records' : 'Active student enrolments' },
    ]} />
    <div className="aa-columns">
      <Panel title="Institution setup" detail="Manage local academic structures and people.">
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
          <div><dt>Moodle</dt><dd>{integrationBadge(data.integrations.moodle.length ? 'Configuration recorded' : 'Not configured', data.integrations.moodle.length ? 'available' : 'neutral')}</dd></div>
          <div><dt>eMada / SIS</dt><dd>{integrationBadge(data.integrations.sis.length ? 'Configuration recorded' : 'Not configured', data.integrations.sis.length ? 'available' : 'neutral')}</dd></div>
        </dl>
        <div className="aa-actions"><Link to={root + '/integrations'}>View integrations</Link></div>
      </Panel>
    </div>
    <Panel title="Recent administration" detail="Recorded audit dates">
      <Grid headings={['Activity', 'Administrator', 'Date recorded']}
        rows={data.activity.map((event, index) => [index, event.label, event.actor, date(event.time)])} empty="Administrative activity will appear here." />
    </Panel>
  </div>
}

function Structure({ base, root, data, offeringsOnly }) {
  const [state, reload] = useResource(base + 'structure/')
  const [kind, setKind] = useState(null)
  const [notice, setNotice] = useState('')
  if (!state?.data) return <LoadState state={state} reload={reload} />
  const { terms, departments, offerings } = state.data
  const create = kind => <button className={action} onClick={() => { setNotice(''); setKind(kind) }}>New {forms[kind]}</button>
  return <div className="aa-stack">
    {notice && <p className="aa-notice" role="status">{notice}</p>}
    {!offeringsOnly && <div className="aa-columns">
      <Panel title="Academic terms" button={create('terms')}>
        <Grid headings={['Term', 'Academic dates', 'Status']} rows={terms.map(row => [row.id, <><strong>{row.name}</strong><small>{row.code}</small></>, date(row.start_date) + ' – ' + date(row.end_date), badge(row.status)])} />
      </Panel>
      <Panel title="Departments" button={create('departments')}>
        <Grid headings={['Department', 'Code']} rows={departments.map(row => [row.id, row.name, row.code])} empty="Create a department to organise new offerings." />
      </Panel>
    </div>}
    <Panel title="Course offerings" button={create('offerings')}>
      <Grid headings={['Course', 'Department', 'Term', 'Academic dates', 'Status']} rows={offerings.map(row => [row.id,
        <><Link to={root + '/offerings/' + row.id}>{row.title}</Link><small>{row.code} · {row.section}</small></>,
        row.department || 'Not assigned', row.term, date(row.start_date) + ' – ' + date(row.end_date), badge(row.status)])} />
    </Panel>
    {kind && <SetupForm kind={kind} base={base} structure={state.data} ownership={data.ownership}
      close={() => setKind(null)} saved={message => { setKind(null); reload(); setNotice(message) }} />}
  </div>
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

function People({ base, access }) {
  const [state, reload] = useResource(base + 'people/')
  const [query, setQuery] = useState('')
  const [role, setRole] = useState('')
  const [importing, setImporting] = useState(false)
  const [receipt, setReceipt] = useState(null)
  if (!state?.data) return <LoadState state={state} reload={reload} />
  const people = state.data.people.filter(person => matchesPerson(person, query, role))
  return <div className="aa-stack">
    {access && <div className="aa-role-grid">
      <Panel title="Administrator"><p>Manages institutional setup, memberships and course participation. Private student goals and study guides are restricted to the student.</p></Panel>
      <Panel title="Teacher"><p>Accesses assigned course rosters and authorized academic records. Publishing requires a separate current offering grant.</p></Panel>
      <Panel title="Student"><p>Accesses their own enrolments, released records, private goals and study guides.</p></Panel>
    </div>}
    {receipt && <p className="aa-notice" role="status">Import complete. {receipt.created} created · {receipt.already_present} already imported.</p>}
    <Panel title={access ? 'Membership and account access' : 'Institutional directory'}
      button={!access && <button className={action} onClick={() => { setReceipt(null); setImporting(true) }}>Import CSV</button>}>
      <div className="aa-filters" role={visualFreeze ? "group" : undefined} aria-label={visualFreeze ? "Directory filters" : undefined}>
        <label>Search people<input type="search" placeholder="Name or institutional ID" value={query} onChange={event => setQuery(event.target.value)} /></label>
        <label>Role<select aria-label="Role" value={role} onChange={event => setRole(event.target.value)}><option value="">All roles</option>{Object.entries(roles).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      </div>
      {visualFreeze && <p className="aa-matches" role="status">{people.length} of {state.data.people.length} people match</p>}
      <Grid headings={['Name', 'Institutional ID', 'Role', 'Account', 'Courses']} empty="No people match this search."
        rows={people.map(person => [person.id, <strong className={visualFreeze ? "aa-person-name" : undefined}>{person.name}</strong>, visualFreeze ? <span className="aa-person-id">{personId(person)}</span> : personId(person),
          roles[person.role], badge(accountLabel(person), !person.active ? "inactive" : person.sign_in_ready ? "ready" : "neutral"), person.courses.join(', ') || '—'])} />
    </Panel>
    {importing && <CsvImport base={base} close={() => setImporting(false)} saved={result => { setReceipt(result); setImporting(false); reload() }} />}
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

function Participants({ base, root, institution, offeringId }) {
  const [state, reload] = useResource(base + 'offerings/' + offeringId + '/')
  const [role, setRole] = useState(null)
  const [notice, setNotice] = useState('')
  if (!state?.data) return <LoadState state={state} reload={reload} />
  const { people, offering, teachers, students } = state.data
  const current = [...teachers, ...students]
  const open = ['open', 'planned'].includes(offering.status)
  return <div className="aa-stack">
    <Link to={root + '/offerings'}>Back to course offerings</Link>
    <Panel title={offering.title} detail={[offering.code, 'Section ' + offering.section, offering.term, offering.department].filter(Boolean).join(' · ')} />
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
  const root = '/institutions/' + institutionId + '/admin'
  const base = '/institutions/' + institutionId + '/award-admin/'
  const [state, reload] = useResource(base)
  if (!state?.data) return <LoadState state={state} reload={reload} />
  const data = state.data
  const labels = { '': data.name, structure: 'Academic structure', people: 'People', offerings: 'Course offerings', access: 'Access and roles', integrations: 'Integrations' }
  if (!Object.hasOwn(labels, area) || extra !== undefined || (offeringId !== undefined && (area !== 'offerings' || !/^[1-9]\d*$/.test(offeringId)))) {
    return <InstitutionState title="Page unavailable"><Link to={'/institutions/' + institutionId}>Return to overview</Link></InstitutionState>
  }
  return <div className={"aa-workspace" + (visualFreeze ? " aw-freeze" + (area === "people" ? " aa-directory" : "") : "")}>
    <header className="aa-heading"><div><p>Institution administration</p><h1>{labels[area]}</h1>
      {area === '' && <p>{[data.term, data.checkpoint && (visualFreeze ? checkpointName(data.checkpoint) + ' academic checkpoint' : checkpointName(data.checkpoint)), data.academic_cutoff && (visualFreeze ? academicCheckpointTime(data.academic_cutoff) : date(data.academic_cutoff))].filter(Boolean).join(' · ') || 'Academic checkpoint unavailable'}</p>}
    </div></header>
    {area === '' && <Overview data={data} root={root} />}
    {area === 'structure' && <Structure base={base} root={root} data={data} />}
    {area === 'offerings' && (offeringId ? <Participants key={offeringId} base={base} root={root} institution={institutionId} offeringId={offeringId} /> : <Structure base={base} root={root} data={data} offeringsOnly />)}
    {(area === 'people' || area === 'access') && <People key={area} base={base} access={area === 'access'} />}
    {area === 'integrations' && <div className="aa-stack"><IntegrationSources data={data} />
      {import.meta.env.VITE_EDUPULSE_AWARD_HISTORY_POLICY === '1' && <AwardHistoryPolicy key={institutionId} institution={institutionId} />}
      {data.integrations.sync_enabled && import.meta.env.VITE_EDUPULSE_AWARD_SYNC === '1'
        ? <AwardSyncControl institution={institutionId} />
        : <Panel title="Synthetic academic synchronization"><p>Synchronization is unavailable in this workspace.</p></Panel>}
    </div>}
  </div>
}
