import { useEffect, useState } from 'react'
import api from '../../services/api'
import { signalAcademicEvidenceChanged } from '../../services/teacherEvidenceRefresh'

export default function ManagedCourseGrades({ institution, offering }) {
  const path = `/institutions/${institution}/offerings/${offering}/managed-grades/`
  const [grades, setGrades] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selection, setSelection] = useState(null)
  const [sending, setSending] = useState(false)
  const [revision, reload] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    api.get(path, { signal: controller.signal }).then(({ data }) => setGrades(data.grades)).catch(failure => {
      if (!controller.signal.aborted) setError(failure.response?.data?.detail || 'Course grades could not be loaded.')
    })
    return () => controller.abort()
  }, [path, revision])

  async function publish(event) {
    event.preventDefault()
    const reason = new FormData(event.currentTarget).get('reason')
    setSending(true)
    setError('')
    setNotice('')
    try {
      await api.post(path, {
        enrollment_id: selection.grade.enrollment_id, revision_id: selection.grade.revision_id,
        expected_event_id: selection.grade.publication_head, action: 'release', request_id: selection.id, reason,
      })
      setSelection(null)
      setNotice('Grade released to this student.')
      signalAcademicEvidenceChanged(institution)
      reload(value => value + 1)
    } catch (failure) {
      setError(failure.response?.data?.detail || 'The grade could not be released.')
      if (failure.response?.status === 409) {
        setSelection(null)
        reload(value => value + 1)
      }
    } finally { setSending(false) }
  }

  return <section className="aa-panel aa-moodle-section" aria-label="Imported course grades">
    <h2>Imported course grades</h2>
    {error && <p role="alert" className="aa-error">{error}</p>}
    {notice && <p role="status" className="aa-notice">{notice}</p>}
    {!grades && !error && <p role="status">Loading authorized grades…</p>}
    {grades?.length === 0 && <p className="aa-empty">This course has no imported grades.</p>}
    {grades?.length > 0 && <>
      <p>Submission status and assessment time are unavailable. Release applies to the exact grade shown.</p>
      <ul className="aa-moodle-grades">{grades.map(grade => <li key={grade.revision_id}>
        <div><strong>{grade.title}</strong><span>{grade.student} · Moodle</span></div>
        <div><strong>{Number(grade.score)} / {Number(grade.maximum)}</strong>
          <span>{grade.publication_state === 'released' ? 'Released to student' :
            grade.publication_state === 'source_proof_stale' ? 'Private · source visibility expired' : 'Private'}</span>
          {grade.can_release && <button className="ed-button" onClick={() =>
            setSelection({ grade, id: window.crypto.randomUUID() })}>Review release</button>}</div>
      </li>)}</ul>
    </>}
    {selection && <form className="aa-form" onSubmit={publish}>
      <div><h3>Release confirmation</h3>
        <p>{selection.grade.student} · {selection.grade.title} · {Number(selection.grade.score)} / {Number(selection.grade.maximum)}</p>
        <p>Moodle gradebook observed {new Date(selection.grade.observed_at).toLocaleString()}.
          Historical coverage, first publication and provider revision are unknown.</p></div>
      <label>Reason for release<input name="reason" required maxLength={500} /></label>
      <div className="aa-actions">
        <button className="ed-button ed-primary" disabled={sending}>Release this grade</button>
        <button className="ed-button" type="button" disabled={sending} onClick={() => setSelection(null)}>Cancel</button>
      </div>
    </form>}
  </section>
}
