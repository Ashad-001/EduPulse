import { useEffect, useState } from 'react'
import api from '../../services/api'
import { errorMessage } from './awardAdmin.mjs'
import { MoodleImportReview } from './ManagedMoodleSync'
import { MoodleOwnership } from './InstitutionOnboarding'

const markStatus = {
  visible: 'Visible in Moodle',
  hidden: 'Hidden in Moodle',
  missing: 'No mark recorded',
  unavailable: 'Unavailable',
  unsupported: 'Unsupported item',
}

function MappingSelect({ id, targets, status, enabled, busy, kind, save }) {
  const field = kind + '-' + id
  const current = targets.find(row => row.id === status.target_id)
  if (status.status !== 'unmapped') {
    return <p className={status.status === 'conflict' ? 'aa-error' : 'aa-moodle-mapped'}>
      {status.status === 'conflict' ? 'Mapping requires reconciliation' : 'Mapped'}
      {' · '}{current?.label || 'Institutional record ' + status.target_id}
    </p>
  }
  if (!enabled) return <p className="aa-muted">Unmapped</p>
  return <form className="aa-moodle-map" onSubmit={event => {
    event.preventDefault()
    const target = new FormData(event.currentTarget).get(field)
    if (target) save('map', { kind, source_id: id, target_id: Number(target) })
  }}>
    <label htmlFor={field}>Map to {kind === 'membership' ? 'institutional identity' : 'existing offering'}</label>
    <div>
      <select id={field} name={field} required disabled={busy} defaultValue="">
        <option value="">Select an existing record</option>
        {targets.map(target => <option key={target.id} value={target.id}>{target.label}</option>)}
      </select>
      <button className="ed-button" disabled={busy}>Save mapping</button>
    </div>
  </form>
}

function SourceStructure({ structure, busy, save }) {
  const { offering, assessments, enrolments, terms } = structure
  const accept = (kind, item, extra = {}) =>
    save('structure', { kind, source_id: item.id, digest: item.digest, ...extra })
  return <section className="aa-moodle-section" aria-label="Moodle structure proposals">
    <h4>Review Moodle structure</h4>
    {offering && <form className="aa-form" onSubmit={event => {
      event.preventDefault()
      accept('offering', offering, { term_id: Number(new FormData(event.currentTarget).get('term')) })
    }}>
      <p><strong>{offering.title}</strong> · {offering.code} · Moodle course {offering.id}</p>
      {terms.length > 0 ? <>
        <label>Place in an institutional term<select name="term" required defaultValue="">
          <option value="">Choose an open term</option>
          {terms.map(term => <option key={term.id} value={term.id}>{term.name}</option>)}
        </select></label>
        <button className="ed-button ed-primary" disabled={busy}>Approve course import</button>
      </> : <p className="aa-empty">Set up an open institutional term in Academic structure to place this course.</p>}
    </form>}
    {assessments.map(item => <div className="aa-moodle-section" key={item.id}>
      <p><strong>{item.name}</strong> · {item.type === 'quiz' ? 'Quiz' : 'Assignment'} · Moodle module {item.course_module_id} · Maximum {item.maximum}</p>
      <button className="ed-button" disabled={busy} onClick={() => accept('assessments', item)}>Approve assessment import</button>
    </div>)}
    {enrolments.map(item => <div className="aa-moodle-section" key={item.id}>
      <p><strong>{item.recipient}</strong> · Mapped institutional student · Moodle user {item.id}</p>
      <button className="ed-button" disabled={busy} onClick={() => accept('enrolments', item)}>Approve student enrolment</button>
    </div>)}
    {!offering && !assessments.length && !enrolments.length && <p className="aa-muted">No new eligible structure proposals. Map unresolved participants below.</p>}
  </section>
}

export default function ManagedMoodleAcademic({ path, course, onSyncActivity, institution, onboarding = false }) {
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, refresh] = useState(0)
  const coursePath = path + 'courses/' + course.source_id + '/'
  useEffect(() => {
    const controller = new AbortController()
    setBusy(true)
    api.get(coursePath + 'preview/', { signal: controller.signal }).then(({ data }) => setPreview(data))
      .catch(failure => {
        if (!controller.signal.aborted) {
          setPreview(null)
          setError(errorMessage(failure))
        }
      }).finally(() => {
        if (!controller.signal.aborted) setBusy(false)
      })
    return () => controller.abort()
  }, [coursePath, revision])

  async function save(action, payload = {}) {
    setError('')
    setNotice('')
    setBusy(true)
    try {
      await api.post((action === 'bind' ? path : coursePath) + action + '/', {
        version: preview.version, mapping_version: preview.mapping_version, ...payload,
      })
      setNotice({ bind: 'Moodle source bound.', map: 'Mapping saved.', proposal: 'Offering proposal recorded.',
        structure: 'Moodle structure approved and recorded.' }[action])
      refresh(value => value + 1)
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  const targets = preview?.targets
  const offerings = targets?.offerings.map(row => ({
    id: row.id, label: row.title + ' · ' + row.course_code + ' · ' + row.section + ' · #' + row.id,
  }))
  const memberships = targets?.memberships.map(row => ({
    id: row.id,
    label: ([row.user__first_name, row.user__last_name].filter(Boolean).join(' ') || row.user__username)
      + ' · ' + row.institutional_role.replaceAll('_', ' ') + ' · #' + row.id,
  }))
  return <section className="aa-moodle-academic aa-stack" aria-busy={busy} aria-label="Moodle academic preview">
    <div className="aa-panel-head">
      <div><h3>{course.title}</h3><p>Moodle course {course.source_id} · External source preview</p></div>
      <button className="ed-button" disabled={busy} onClick={() => { setError(''); refresh(value => value + 1) }}>Reload preview</button>
    </div>
    {busy && <p role="status">Checking Moodle records…</p>}
    {error && <p className="aa-error" role="alert">{error}</p>}
    {notice && <p className="aa-notice" role="status">{notice}</p>}
    {preview && <>
      <dl className="aa-status-list">
        <div><dt>Source</dt><dd>{preview.source_id ? 'Bound · #' + preview.source_id : 'Unbound'}</dd></div>
        <div><dt>Offering ownership</dt><dd>{preview.offering_ownership}</dd></div>
        <div><dt>Historical coverage</dt><dd>Unknown</dd></div>
        <div><dt>First publication</dt><dd>Unknown</dd></div>
        <div><dt>Retrieved by EduPulse</dt><dd>{new Date(preview.retrieved_at).toLocaleString()}</dd></div>
      </dl>
      {!preview.source_id && <div className="aa-notice"><p>Bind this Moodle installation to save mappings.</p>
        <button className="ed-button ed-primary" disabled={busy} onClick={() => save('bind')}>Bind Moodle source</button>
      </div>}
      {onboarding && preview.source_id && onSyncActivity && <MoodleOwnership
        base={'/institutions/' + institution + '/award-admin/'} sourceId={preview.source_id}
        reload={onSyncActivity} />}
      {preview.structure && <SourceStructure structure={preview.structure} busy={busy} save={save} />}
      {!onboarding && preview.source_id && onSyncActivity && <MoodleImportReview key={preview.mapping_version} coursePath={coursePath}
        snapshot={preview} institution={institution} onActivity={onSyncActivity} onCommit={onSyncActivity} />}
      <div className="aa-moodle-section">
        <h4>Course mapping</h4>
        <MappingSelect id={course.source_id} targets={offerings} status={preview.course.mapping}
          enabled={preview.source_id && preview.offering_ownership !== 'unconfigured'} busy={busy}
          kind="course_offering" save={save} />
        {preview.proposal_exists ? <p>Offering proposal recorded.</p> : !onboarding && preview.source_id && preview.offering_ownership === 'local'
          && preview.course.mapping.status === 'unmapped' && <button className="ed-button" disabled={busy}
            onClick={() => save('proposal')}>Propose a new offering</button>}
      </div>
      {onboarding && preview.source_id && onSyncActivity && <MoodleImportReview key={preview.mapping_version} coursePath={coursePath}
        snapshot={preview} institution={institution} onActivity={onSyncActivity} onCommit={onSyncActivity} />}
      <div className="aa-moodle-section">
        <h4>Participants · {preview.participants.length}</h4>
        <p>Active enrolments reported by Moodle. Confirm each target using institutional records.</p>
        {!preview.participants.length && <p className="aa-empty">Moodle returned no active participants.</p>}
        {preview.participants.map(person => <details key={person.source_id}>
          <summary><strong>{person.display_name || 'Unnamed Moodle account'}</strong>
            <span>#{person.source_id} · {person.classifications.join(', ')} · {person.mapping.status}</span></summary>
          <MappingSelect id={person.source_id} targets={memberships} status={person.mapping} enabled={preview.source_id}
            busy={busy} kind="membership" save={save} />
          {person.grade_report_status === 'unavailable' && <p className="aa-muted">Grade report unavailable.</p>}
        </details>)}
      </div>
      <div className="aa-moodle-section">
        <h4>Assessment definitions · {preview.assessments.length}</h4>
        {!preview.assessments.length && <p className="aa-empty">No quiz or assignment definitions returned by this service.</p>}
        <ul className="aa-managed-courses">{preview.assessments.map(item => <li key={item.type + item.source_id}>
          <strong>{item.name}</strong><span>{item.type === 'assign' ? 'Assignment' : 'Quiz'} · Activity {item.source_id}
            {item.course_module_id && ' · Module ' + item.course_module_id}
            {' · '}{item.maximum === null ? 'Numeric maximum unavailable' : 'Maximum ' + item.maximum}</span>
        </li>)}</ul>
      </div>
      <div className="aa-moodle-section">
        <h4>Gradebook observations</h4>
        <p>Submission status unavailable. Moodle visibility does not establish an EduPulse release.</p>
        {!Object.values(preview.grades).some(rows => rows.length > 0) && <p className="aa-empty">No grade items returned.</p>}
        {preview.participants.filter(person => preview.grades[person.source_id]?.length).map(person =>
          <details key={person.source_id} open={preview.participants.find(row => preview.grades[row.source_id]?.length) === person}>
            <summary><strong>{person.display_name || 'Moodle user ' + person.source_id}</strong>
              <span>{preview.grades[person.source_id].length} items</span></summary>
            <ul className="aa-moodle-grades">{preview.grades[person.source_id].map(item => <li key={item.source_id}>
              <div><strong>{item.name}</strong><span>Moodle item {item.source_id}{item.grade_modified_at
                ? ' · Gradebook updated ' + new Date(item.grade_modified_at).toLocaleString() : ''}</span></div>
              <div>{item.state === 'visible' && <strong>{item.score} / {item.maximum}</strong>}
                <span className={item.state === 'hidden' ? 'aa-moodle-hidden' : ''}>{markStatus[item.state]}</span></div>
            </li>)}</ul>
          </details>)}
      </div>
    </>}
  </section>
}
