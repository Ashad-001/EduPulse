import { useEffect, useRef, useState } from 'react'
import useInstitutions from '../context/InstitutionContext'
import api from '../services/api'
import { fetchMoodlePreview } from '../services/moodlePreview.mjs'
import { fetchMoodleMetadata } from '../services/moodleMetadata.mjs'
import { DateValue, InstitutionState } from '../components/institutions/InstitutionUI'
import './institution-moodle.css'

const initialPreview = scope => ({ scope, status: 'idle', data: null, lastSuccess: null })
function useManualPreview(scope, institutionId, fetcher) {
  const [state, setState] = useState(initialPreview(scope))
  const request = useRef(null)
  const activeScope = useRef(scope)
  activeScope.current = scope
  useEffect(() => {
    setState(initialPreview(scope))
    return () => { request.current?.controller.abort(); request.current = null }
  }, [scope])
  async function retrieve() {
    if (!scope || activeScope.current !== scope || request.current) return
    const job = { controller: new AbortController() }
    request.current = job
    const current = () => request.current === job && activeScope.current === scope && !job.controller.signal.aborted
    setState(previous => ({ ...previous, scope, status: 'loading', data: null }))
    try {
      const data = await fetcher(api, institutionId, job.controller.signal)
      if (current()) setState({ scope, status: 'ready', data, lastSuccess: data.retrieved_at ?? data.retrievedAt })
    } catch (error) {
      if (!current()) return
      const code = error.response?.status
      const status = [401, 403].includes(code) ? 'unauthorized' : [404, 503].includes(code) ? 'unavailable' :
        error.name === 'MoodleMetadataInvalid' || code === 400 ? 'invalid' : 'network'
      setState(previous => ({ ...previous, scope, status, data: null }))
    } finally {
      if (request.current === job) request.current = null
    }
  }
  return [state.scope === scope ? state : initialPreview(scope), retrieve]
}

function Observation({ observation, kind = 'number' }) {
  if (observation.state === 'absent') return 'Absent · not provided'
  if (observation.state === 'null') return 'Null · unavailable'
  const n = observation.value
  if (kind === 'date') return n === 0 ? 'Not scheduled (0)' : <DateValue value={new Date(n * 1000).toISOString()} />
  if (kind === 'method') return `${({ 1: 'Highest grade', 2: 'Average grade', 3: 'First attempt', 4: 'Last attempt' })[n]} (${n})`
  if (kind === 'duration') return n === 0 ? 'No time limit (0)' : `${n} seconds`
  if (kind === 'attempts') return n === 0 ? 'Unlimited (0)' : n
  return n
}

function MetadataPreview({ state, retrieve }) {
  const data = state.data
  return <section className="mp-metadata ed-card" aria-labelledby="metadata-title" aria-busy={state.status === 'loading'}>
    <div className="mp-heading"><div><p className="iw-eyebrow">READ-ONLY / ASSESSMENT DEFINITIONS</p><h2 id="metadata-title">Academic Metadata Preview</h2></div>
      <button className="ed-button ed-primary" disabled={state.status === 'loading'} onClick={retrieve}>{state.status === 'loading' ? 'Retrieving assessment metadata…' : 'Retrieve Assessment Metadata'}</button></div>
    <p>Read-only Moodle metadata. No academic records have been imported. Displayed schedules are not necessarily individual student deadlines. Missing or inaccessible metadata does not prove that an assessment does not exist.</p>
    <div role="status" aria-live="polite">
      {state.status === 'idle' && <p>Assessment metadata has not been retrieved.</p>}
      {state.status === 'loading' && <p>Retrieving assessment definitions from the approved source…</p>}
      {state.status === 'unauthorized' && <p>You are not authorized to retrieve assessment metadata. Check your sign-in and institutional access before trying again.</p>}
      {state.status === 'unavailable' && <p>Assessment metadata is unavailable or disabled. No definitions can be confirmed.</p>}
      {state.status === 'invalid' && <p>The response is invalid or incomplete. Assessment metadata has not been displayed.</p>}
      {state.status === 'network' && <p>The connection failed. Assessment metadata could not be retrieved.</p>}
      {data && <p>Assessment metadata retrieved · <DateValue value={data.retrieved_at} /> · Source {data.source.id}: {data.source.namespace} · Moodle course {data.course_id} · EduPulse offering {data.bound_offering.id} · Not imported</p>}
    </div>
    {data && <>
      <section aria-labelledby="assignments-title"><h3 id="assignments-title">Assignments ({data.assignments.length})</h3>
        {!data.assignments.length && <p>No assignments were returned. Coverage is not proven complete.</p>}
        {data.assignments.map(item => <article className="mp-assessment" key={item.source_id}><h4>{item.name}</h4><dl>
          <div><dt>Type</dt><dd>Assignment</dd></div><div><dt>Moodle assignment ID</dt><dd>{item.source_id}</dd></div>
          <div><dt>Course-module ID</dt><dd><Observation observation={item.course_module_id} /></dd></div>
          <div><dt>Grading configuration</dt><dd>{item.grading.kind} · <Observation observation={item.grading.configuration} /></dd></div>
          <div><dt>Maximum grade</dt><dd>{item.grading.kind === 'numeric' ? item.grading.maximum_score : item.grading.kind === 'scale' ? `Scale ID ${item.grading.scale_id}` : item.grading.kind === 'none' ? 'Not graded (0)' : 'Unknown'}</dd></div>
          {Object.entries({ opens_at: 'Opening date', due_at: 'Due date', cutoff_at: 'Cutoff date', marking_due_at: 'Marking deadline' }).map(([key, title]) => <div key={key}><dt>{title}</dt><dd><Observation observation={item.dates[key]} kind="date" /></dd></div>)}
        </dl></article>)}
      </section>
      <section aria-labelledby="quizzes-title"><h3 id="quizzes-title">Quizzes ({data.quizzes.length})</h3>
        {!data.quizzes.length && <p>No quizzes were returned. Coverage is not proven complete.</p>}
        {data.quizzes.map(item => <article className="mp-assessment" key={item.source_id}><h4>{item.name}</h4><dl>
          <div><dt>Type</dt><dd>Quiz</dd></div><div><dt>Moodle quiz ID</dt><dd>{item.source_id}</dd></div><div><dt>Course-module ID</dt><dd>{item.course_module_id}</dd></div>
          <div><dt>Opening date</dt><dd><Observation observation={item.schedule.opens_at} kind="date" /></dd></div>
          <div><dt>Closing date</dt><dd><Observation observation={item.schedule.closes_at} kind="date" /></dd></div>
          <div><dt>Time limit</dt><dd><Observation observation={item.schedule.time_limit_seconds} kind="duration" /></dd></div>
          <div><dt>Attempt limit</dt><dd><Observation observation={item.attempt_limit} kind="attempts" /></dd></div>
          <div><dt>Grading method</dt><dd><Observation observation={item.grading.method} kind="method" /></dd></div>
          <div><dt>Maximum grade</dt><dd><Observation observation={item.grading.maximum_grade} /></dd></div>
          <div><dt>Raw maximum grade</dt><dd><Observation observation={item.grading.raw_maximum_grade} /></dd></div>
        </dl></article>)}
      </section>
    </>}
  </section>
}

export default function InstitutionMoodle() {
  const { owner, selected, overview, workspaceStatus } = useInstitutions()
  const allowed = workspaceStatus === 'ready' && selected?.institutional_role === 'institution_admin'
  const scope = allowed ? `${owner}:${overview.id}:${selected.membership_id}` : null
  const [current, refresh] = useManualPreview(scope, overview?.id, fetchMoodlePreview)
  const [metadata, retrieveMetadata] = useManualPreview(scope, overview?.id, fetchMoodleMetadata)
  if (!allowed) return <InstitutionState title="Administrator access required">A current institution-administrator membership is required.</InstitutionState>
  const data = current.data
  const lastTime = current.lastSuccess
  const loading = current.status === 'loading'
  return <div className="mp-page">
    <header className="mp-heading"><div><p className="iw-eyebrow">INSTITUTION / INTEGRATIONS</p><h1>Moodle LMS</h1><p>Inspect the source. Understand the approved scope.</p></div>
      <button className="ed-button ed-primary" disabled={loading} onClick={refresh}>{loading ? 'Retrieving preview…' : 'Refresh Preview'}</button></header>
    <aside className="ed-disclosure" role="note">Fictional local sandbox · Manual, read-only preview of approved Moodle courses.</aside>
    <section className="ed-card mp-identity" aria-label="Integration identity">
      <div><span className="mp-label">Owning institution</span><strong>{overview.name}</strong><span>{overview.code}</span></div>
      <div><span className="mp-label">Registered namespace</span><strong>moodle-local-sandbox</strong><span>Moodle LMS · local development</span></div>
      <div role="status"><span className="mp-label">Connection</span><strong>{data ? 'Connected · retrieved' : loading ? 'Checking Moodle' : current.status === 'idle' ? 'Not checked' : 'Preview unavailable'}</strong>
        <span>Last successful preview {lastTime ? <DateValue value={lastTime} /> : 'unavailable'}</span></div>
    </section>
    <section className="mp-boundary ed-card" aria-label="Mapping and import status">
      <div><h2>Approved course scope</h2><p>Only registered course associations can be retrieved.</p></div>
      <dl><div><dt>Course identity binding</dt><dd>{data ? 'Approved' : 'Awaiting verified response'}</dd></div>
        <div><dt>Academic / person mapping</dt><dd>not_checked</dd></div><div><dt>Academic data import</dt><dd>Not enabled</dd></div></dl>
      <p>Course association does not authorize importing accounts, enrollments or grades.</p>
    </section>
    <MetadataPreview state={metadata} retrieve={retrieveMetadata} />
    {current.status === 'idle' && <p>Course and account preview has not been retrieved. Use Refresh Preview to request it.</p>}
    {loading && <InstitutionState title="Retrieving approved Moodle records" loading>Checking the registered source and course permissions.</InstitutionState>}
    {current.status === 'unauthorized' && <InstitutionState title="Preview access unavailable">Your current account or institutional permission no longer authorizes this preview.</InstitutionState>}
    {current.status === 'unavailable' && <InstitutionState title="Source unavailable or preview disabled">An active registered source, approved course scope and local server configuration are required.</InstitutionState>}
    {['invalid', 'network'].includes(current.status) && <InstitutionState title="Moodle could not be retrieved" onRetry={refresh}>The connection failed or the response could not be validated. Try a fresh preview.</InstitutionState>}
    {data && <>
      <div className="mp-source"><h2>{data.siteName}</h2><p>{data.release ?? 'Version unavailable'} · Retrieved <DateValue value={data.retrievedAt} /></p></div>
      {!data.courses.length && <InstitutionState title="No approved courses returned">The verified response contains no course records.</InstitutionState>}
      {data.courses.map(course => <section className="ed-card mp-course" key={course.source_id}>
        <header><p className="iw-eyebrow">MOODLE COURSE ID {course.source_id}</p><h2>{course.title}</h2><p>Approved EduPulse offering {course.bound_offering.course_code} / {course.bound_offering.section} · {course.bound_offering.term_name} ({course.bound_offering.term_code})</p><p>{course.bound_offering.title} · Offering ID {course.bound_offering.id}</p></header>
        <dl className="mp-counts"><div><dt>Enrolled accounts</dt><dd>{course.accounts.length}</dd></div>
          {Object.entries(course.breakdown).map(([key, value]) => <div key={key}><dt>{({students: 'Students', teachers: 'Teachers', managers: 'Managers / admins', unknown: 'Unknown roles', service: 'Service accounts'})[key]}</dt><dd>{value}</dd></div>)}</dl>
        <p className="mp-caption">Moodle course roles only. Multiple-role categories may overlap. Service accounts are excluded from student counts. Institutional identities remain unverified.</p>
        {!course.accounts.length ? <p>No enrolled accounts were returned.</p> : <div className="mp-table" role="region" aria-label="Moodle enrolled accounts" tabIndex={0}><table><thead><tr><th>Moodle ID</th><th>Source account</th><th>Course roles</th><th>Classification</th></tr></thead><tbody>
          {course.accounts.map(account => <tr key={account.source_id}><td>{account.source_id}</td><td>{account.display_name ?? 'Name unavailable'}</td>
            <td>{account.roles.map(role => role.shortname).join(', ') || 'Unknown'}</td><td>{account.is_service_account ? 'Integration service account' : account.classifications.join(', ')}</td></tr>)}
        </tbody></table></div>}
      </section>)}
    </>}
  </div>
}
