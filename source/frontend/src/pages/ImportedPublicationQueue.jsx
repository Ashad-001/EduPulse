import { useEffect, useState } from 'react'
import api from '../services/api'

const sourceTime = value => value ? new Date(value).toLocaleString() : 'UNKNOWN'

export default function ImportedPublicationQueue({ offeringId, courseTitle }) {
  const path = `/teacher/offerings/${offeringId}/imported-results/`
  const [rows, setRows] = useState(null)
  const [selected, setSelected] = useState(null)
  const [message, setMessage] = useState('')
  const [pending, setPending] = useState(false)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let active = true
    api.get(path).then(({ data }) => { if (active) setRows(data.results) })
      .catch(() => { if (active) setMessage('Canonical results could not be loaded.') })
    return () => { active = false }
  }, [path, version])

  async function release() {
    if (pending || !selected?.release_request) return
    setPending(true)
    setMessage('')
    try {
      await api.post(`${path}${selected.result_id}/publications/`, selected.release_request)
      setSelected(null)
      setVersion(value => value + 1)
      setMessage('Grade released to the enrolled student.')
    } catch (error) {
      setMessage(error.response?.status === 409
        ? 'The result or publication history changed. Reopen the course before continuing.'
        : 'Release was not confirmed. Retry the same request or reopen the course.')
    } finally {
      setPending(false)
    }
  }

  return <section className="cw-records cw-evidence" aria-label="Canonical Results Awaiting Publication">
    <h2>Canonical Results Awaiting Publication</h2>
    {message && <p role="status">{message}</p>}
    {!rows && !message && <p role="status">Loading canonical results…</p>}
    {rows?.length === 0 && <p>No applied results for this offering.</p>}
    {rows?.map(row => <article className="ed-card cw-evidence-detail" key={row.result_id}>
      <h3>{row.assessment} · {row.learner}</h3>
      <section className="cw-evidence-source">
        <h4>Moodle provenance</h4>
        <dl>
          <dt>Score</dt><dd>{row.score}/{row.maximum}</dd>
          <dt>{row.kind === 'quiz' ? 'Quiz attempt' : 'Assignment submission'}</dt><dd>{row.moodle_reference}</dd>
          <dt>Gradebook item / row</dt><dd>{row.grade_item} / {row.grade_row}</dd>
          <dt>Teacher approval</dt><dd>Decision {row.approval_id} · {row.approved_by} · {new Date(row.approved_at).toLocaleString()}</dd>
          <dt>Canonical application</dt><dd>{row.application_id} · {new Date(row.applied_at).toLocaleString()}</dd>
          <dt>Publication</dt><dd>{row.state === 'release' ? 'Released' : row.state === 'withdraw' ? 'Withdrawn' : 'Unpublished'}
            {row.publication_at && ` · ${new Date(row.publication_at).toLocaleString()}`}</dd>
        </dl>
      </section>
      {row.release_request && <button className="ed-button" type="button" disabled={pending}
        onClick={() => setSelected(row)}>Review release</button>}
      {selected?.result_id === row.result_id && <section className="cw-evidence-confirm" aria-label="Confirm student release">
        <p>Release {row.score}/{row.maximum} for {row.assessment} to {row.learner}?</p>
        <div className="cw-evidence-source">
          <dl>
            <dt>Source</dt><dd>Moodle</dd>
            <dt>Student recipient</dt><dd>{row.learner}</dd>
            <dt>Course</dt><dd>{courseTitle}</dd>
            <dt>Assessment</dt><dd>{row.assessment}</dd>
            <dt>Score / maximum</dt><dd>{row.score}/{row.maximum}</dd>
            <dt>Historical coverage</dt><dd>{row.historical_coverage?.toUpperCase() ?? 'UNKNOWN'}</dd>
            <dt>Moodle first-publication time</dt><dd>{sourceTime(row.moodle_first_publication_at)}</dd>
            <dt>Provider revision ID</dt><dd>{row.provider_revision ?? 'UNKNOWN'}</dd>
            <dt>Moodle grading time</dt><dd>{sourceTime(row.moodle_grading_at)}</dd>
            <dt>Moodle gradebook modification time</dt><dd>{sourceTime(row.moodle_grade_modified_at)}</dd>
            <dt>EduPulse publication time</dt><dd>Generated upon successful release</dd>
          </dl>
        </div>
        <div className="cw-evidence-actions">
          <button className="ed-button" type="button" disabled={pending} onClick={release}>Confirm release</button>
          <button className="ed-button" type="button" disabled={pending} onClick={() => setSelected(null)}>Cancel</button>
        </div>
      </section>}
    </article>)}
  </section>
}
