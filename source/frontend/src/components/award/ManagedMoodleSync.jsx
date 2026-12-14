import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../../services/api'
import { signalAcademicEvidenceChanged } from '../../services/teacherEvidenceRefresh'
import { auditTime, errorMessage } from './awardAdmin.mjs'

const states = {
  import: 'Ready to import', revise: 'New revision', unchanged: 'Unchanged',
  hidden: 'Hidden in Moodle', missing: 'No mark recorded', unavailable: 'Unavailable',
  unsupported: 'Unsupported grade item', binding_required: 'Assessment binding needed',
  active_enrollment_required: 'Active EduPulse enrolment needed',
  course_or_source_ownership_required: 'Course mapping or source ownership needed',
  assessment_revision_or_scale_conflict: 'Assessment version or maximum differs',
  canonical_conflict: 'Conflicting academic result', source_chronology_conflict: 'Unresolved grade chronology',
  duplicate_activity_grade_items: 'Multiple Moodle grade items for this assessment',
  invalid_score: 'Score outside the verified range', absent: 'Previously observed item is absent',
}
const names = {
  enrollment_required: 'Enrolment approval needed', assignment_required: 'Teaching assignment needed',
  role_conflict: 'Role conflict', enrolled: 'Active enrolment', assigned: 'Active teaching assignment',
  unmapped: 'Identity mapping needed', unresolved: 'Membership unavailable',
}

export function MoodleSyncHistory({ data, error, retry }) {
  return <section className="aa-moodle-section" aria-label="Moodle synchronization history">
    {error && <><p className="aa-error" role="alert">{error}</p><button className="ed-button aa-source-action" onClick={retry}>Retry history</button></>}
    {!data && !error && <p role="status">Loading synchronization history…</p>}
    {data && <>
      {!data.length && <p className="aa-empty">Course previews and confirmed imports will appear here.</p>}
    {data.map(run => <details key={run.id}>
        <summary><strong>{run.course_title || 'Moodle course ' + run.course_id}</strong>
          <span>{run.status === 'confirmed' ? (run.summary.imported ? run.summary.imported + ' imported' : 'No new imports')
            + ' · ' + run.summary.unchanged + ' unchanged · ' + run.summary.blocked + ' blocked' : run.status === 'expired' ? 'Preview expired'
            : run.status === 'failed' ? 'Sync failed' : 'Awaiting confirmation'}
            {' · '}{auditTime(run.committed_at || run.previewed_at)}</span></summary>
        <p>{run.source} · Moodle course {run.course_id} · Initiated by {run.actor}</p>
        {run.observed_at && <p>Evidence observed {auditTime(run.observed_at)}</p>}
        {run.failure ? <p>{run.failure}</p> : <>
          <RunCounts summary={run.summary} confirmed={run.status === 'confirmed'} />
          {Object.entries(run.summary.states).map(([key, value]) => <p key={key}>{states[key] || key} · {value}</p>)}
        </>}
      </details>)}
    </>}
  </section>
}

function RunCounts({ summary, confirmed = false }) {
  return <dl className="aa-moodle-sync-counts">
    {Object.entries({
      Processed: summary.processed, [confirmed ? 'Imported' : 'Eligible']: summary.imported, Unchanged: summary.unchanged,
      Skipped: summary.skipped, Blocked: summary.blocked, Absent: summary.absent,
    }).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
  </dl>
}

function SourceAutomation({ coursePath, institution }) {
  const [policy, setPolicy] = useState(null)
  const [history, setHistory] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState('manual')
  useEffect(() => {
    const control = new AbortController()
    Promise.all(['automation-policy/', 'automation-run/'].map(path => api.get(coursePath + path, { signal: control.signal })))
      .then(([configuration, runs]) => {
        setPolicy(configuration.data)
        setMode(configuration.data.mode)
        setHistory(runs.data)
      })
      .catch(failure => { if (!control.signal.aborted) setError(errorMessage(failure)) })
    return () => control.abort()
  }, [coursePath])
  async function submit(operation) {
    setBusy(true)
    setError('')
    try {
      if (operation === 'automation-policy/') {
        const { data } = await api.post(coursePath + operation, { expected_version: policy.version, mode })
        setPolicy(data)
      } else {
        await api.post(coursePath + operation, {})
        signalAcademicEvidenceChanged(institution)
      }
      setHistory((await api.get(coursePath + 'automation-run/')).data)
    } catch (failure) { setError(errorMessage(failure)) }
    finally { setBusy(false) }
  }
  return <details><summary>Source-governed synchronization</summary>
    <p>Reader V3 supports verified individual assignment grades for this mapped course.</p>
    {error && <p className="aa-error" role="alert">{error}</p>}
    {!policy && !error && <p role="status">Loading course policy…</p>}
    {policy && <form onSubmit={event => { event.preventDefault(); submit('automation-policy/') }}>
      <label>Synchronization mode <select value={mode} onChange={event => setMode(event.target.value)} disabled={busy}>
        <option value="manual">Manual review</option><option value="automatic">Source-governed publication</option>
        <option value="disabled">Disabled automation</option>
      </select></label>
      <button className="ed-button" disabled={busy || mode === policy.mode}>Save course policy</button>
      <p>Policy v{policy.version} · {policy.interval_minutes} minute interval · {policy.maximum_proof_age_minutes} minute proof age</p>
    </form>}
    {history && <>
      <p>Last successful run {history.last_success_at ? new Date(history.last_success_at).toLocaleString() : 'unavailable'}
        {' · Next run '}{history.next_at ? new Date(history.next_at).toLocaleString() : 'unscheduled'}</p>
      <button type="button" className="ed-button" disabled={busy || policy?.mode !== 'automatic'}
        onClick={() => submit('automation-run/')}>Run synchronization</button>
      {history.runs.map(run => <details key={run.id}><summary>Run {run.id} · {run.status}</summary>
        {run.failure && <p>Operational failure · {run.failure}</p>}
        <p>{run.import_summary?.imported ?? 0} imported · {run.outcomes.filter(row => row.status === 'release').length} confirmed visible
          {' · '}{run.outcomes.filter(row => row.status === 'withheld').length} withheld</p>
        <ul>{run.outcomes.map(row => <li key={row.grade_key}>{row.reason?.replaceAll('_', ' ') || row.status}
          {row.event_id && ' · Ledger event ' + row.event_id}{row.proof_id && ' · Proof ' + row.proof_id}</li>)}</ul>
      </details>)}
    </>}
  </details>
}

export function MoodleImportReview({ coursePath, snapshot, onActivity, onCommit, institution }) {
  const [targets, setTargets] = useState([])
  const [review, setReview] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [accepted, setAccepted] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    api.get(coursePath + 'assessments/', { signal: controller.signal }).then(({ data }) => setTargets(data.assessments))
      .catch(failure => { if (!controller.signal.aborted) setError(errorMessage(failure)) })
    return () => controller.abort()
  }, [coursePath])

  async function run(operation, body = {}) {
    setBusy(operation)
    setError('')
    setNotice('')
    try {
      const { data } = await api.post(coursePath + operation + '/', body)
      if (operation === 'review') {
        setReview(data)
        setAccepted(false)
        onActivity()
      } else {
        setReview(null)
        setAccepted(false)
        setNotice(operation === 'confirm'
          ? `Sync complete. ${data.summary.imported} imported, ${data.summary.unchanged} unchanged.`
          : 'Assessment binding saved. Create a fresh import preview.')
        if (operation === 'confirm') {
          signalAcademicEvidenceChanged(institution)
          onCommit()
        }
      }
    } catch (failure) {
      setError(errorMessage(failure))
      if (operation === 'confirm' && failure.response?.status === 409) {
        setReview(null)
        setAccepted(false)
      }
    } finally { setBusy('') }
  }
  return <section className="aa-moodle-section aa-moodle-import" aria-label="Governed Moodle import" aria-busy={Boolean(busy)}>
    <div className="aa-panel-head"><div><h3>Review academic import</h3>
      <p>Confirm eligible gradebook observations for this course. Teachers release grades separately.</p></div></div>
    {snapshot.course.mapping.status === 'mapped' && <SourceAutomation key={coursePath} coursePath={coursePath} institution={institution} />}
    {error && <p className="aa-error" role="alert">{error}</p>}
    {notice && <p className="aa-notice" role="status">{notice}</p>}
    {busy && <p role="status">Checking Moodle and institutional records…</p>}
    {snapshot.course.mapping.status === 'mapped' ? <details>
      <summary>Bind Moodle assessments</summary>
      <p>Choose an existing assessment on the same scale. Institution records control course enrolments and teaching assignments.</p>
      <Link to={'/institutions/' + institution + '/admin/offerings/' + snapshot.course.mapping.target_id}>Manage course roster and teaching assignments</Link>
      {snapshot.assessments.map(activity => {
        const options = targets.filter(item => item.category === (activity.type === 'assign' ? 'assignment' : 'quiz') &&
          Number(item.maximum_score) === activity.maximum)
        return <form className="aa-moodle-map" key={activity.type + activity.source_id} onSubmit={event => {
          event.preventDefault()
          run('assessments', { activity_type: activity.type, activity_id: activity.source_id,
            definition_revision_id: Number(new FormData(event.currentTarget).get('revision')) })
        }}>
          <label htmlFor={'binding-' + activity.type + '-' + activity.source_id}>{activity.name} · {activity.maximum ?? 'Unknown maximum'}</label>
          <div><select id={'binding-' + activity.type + '-' + activity.source_id} name="revision"
            defaultValue="" required disabled={Boolean(busy) || !options.length}>
            <option value="">{options.length ? 'Select matching assessment' : 'No matching institutional assessment'}</option>
            {options.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
          </select><button className="ed-button" disabled={Boolean(busy) || !options.length}>Save assessment binding</button></div>
        </form>
      })}
    </details> : <p className="aa-empty">Map this course to an institutional offering to make grades eligible.</p>}
    <button className="ed-button ed-primary" disabled={Boolean(busy)} onClick={() => run('review')}>Create import preview</button>
    {review && <>
      <p role="status">{review.summary.imported ? 'Import ready' :
        review.summary.blocked ? 'Mapping or reconciliation required' : 'No eligible grade changes'}</p>
      <p>Observed {new Date(review.observed_at).toLocaleString()} · Confirm by {new Date(review.expires_at).toLocaleTimeString()}</p>
      <RunCounts summary={review.summary} />
      {review.summary.academic_evidence && <div>
        <h4>Academic metadata</h4>
        <p>{review.summary.academic_evidence.reported} observations reported. {review.summary.academic_evidence.policy_version
          ? 'Classification policy version ' + review.summary.academic_evidence.policy_version + '.'
          : 'An approved classification policy is required.'}</p>
        <ul>{Object.entries(review.summary.academic_evidence.observations).map(([state, number]) =>
          <li key={state}>{number} observations {state === 'import' ? 'ready to record' : state === 'revise' ? 'with changes' : 'unchanged'}</li>)}
          {Object.entries(review.summary.academic_evidence.blocked).map(([state, number]) =>
            <li key={state}>{number} blocked · {state.replaceAll('_', ' ')}</li>)}</ul>
        <p>Learner visibility checks are advisory. Grades still require teacher release.</p>
      </div>}
      <details><summary>Participant and assessment checks</summary>
        <ul className="aa-managed-courses">
          {Object.entries(review.plan.participants).map(([id, state]) => <li key={id}>
            <strong>{snapshot.participants.find(row => row.source_id === id)?.display_name || 'Moodle user ' + id}</strong>
            <span>{names[state.status] || state.status}</span>
          </li>)}
          {Object.entries(review.plan.activities).map(([id, state]) => <li key={id}>
            <strong>{snapshot.assessments.find(row => row.type + ':' + row.source_id === id)?.name || id}</strong>
            <span>{state.status === 'bound' ? 'Assessment bound' : states[state.status]}</span>
          </li>)}
        </ul>
      </details>
      <details open><summary>Grade decisions</summary>
        <ul className="aa-moodle-grades">
          {[...review.plan.items, ...review.plan.absent.map(row => ({ ...row, state: 'absent' }))].map(item =>
            <li key={item.key}><div><strong>{snapshot.grades[item.user_id]?.find(row => row.source_id === item.grade_item_id)?.name
              || 'Moodle grade item ' + item.grade_item_id}</strong>
              <span>{snapshot.participants.find(row => row.source_id === item.user_id)?.display_name || 'Moodle user ' + item.user_id}</span></div>
              <div><strong>{states[item.state] || item.state}</strong>
                {item.score != null && <span>{item.score} / {item.maximum}</span>}</div></li>)}
        </ul>
      </details>
      <label className="aa-moodle-confirm"><input type="checkbox" checked={accepted} onChange={event => setAccepted(event.target.checked)} />
        I reviewed the eligible grades and skipped or blocked records.</label>
      <button className="ed-button ed-primary" disabled={!accepted || Boolean(busy)}
        onClick={() => run('confirm', { preview_id: review.id, digest: review.digest })}>
        {review.summary.imported ? 'Confirm eligible imports' : 'Record synchronization check'}
      </button>
    </>}
  </section>
}
