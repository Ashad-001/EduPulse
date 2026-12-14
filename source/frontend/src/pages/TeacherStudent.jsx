import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, useParams } from 'react-router-dom'
import { DateValue, InstitutionState, StatusBadge } from '../components/institutions/InstitutionUI'
import useInstitutions from '../context/InstitutionContext'
import api from '../services/api'
import { orderedEvidence, sourceInstant, unknown } from './teacherEvidence'
import ObservedScoreChart from '../components/institutions/ObservedScoreChart'
import StudentIntelligence from './StudentIntelligence'
import { PacketReview } from './TeacherEvidenceReview'
import '../components/institutions/teacher-evidence.css'
import '../components/institutions/teacher-command.css'
import '../components/institutions/student-intelligence.css'

async function readEvidence(base, options) {
  const packets = []
  let page = 1
  while (true) {
    const { data } = await api.get(`${base}source-evidence/`, { ...options, params: { page } })
    packets.push(...data.results)
    if (!data.next) return orderedEvidence(packets)
    page += 1
  }
}

function useScopedReads(base, packetId) {
  const [state, setState] = useState({ loading: true })
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let pending
    function load() {
      if (document.hidden) return
      pending?.abort()
      const controller = new AbortController()
      pending = controller
      const options = { signal: controller.signal }
      Promise.allSettled([
        api.get(`${base}student-intelligence/`, options),
        readEvidence(base, options),
        packetId ? api.get(`${base}source-evidence/${packetId}/`, options) : null,
      ]).then(([profile, list, detail]) => {
        if (controller.signal.aborted) return
        if (profile.status === 'rejected') throw profile.reason
        const failed = list.status === 'rejected' ? list.reason : detail.status === 'rejected' ? detail.reason : null
        setState({
          profile: profile.value.data,
          packets: list.status === 'fulfilled' ? list.value : null,
          detail: detail.value?.data,
          evidenceError: failed && (failed.response?.status ?? 'network'),
        })
      }).catch(error => {
        if (!controller.signal.aborted) setState({ error: error.response?.status ?? 'network' })
      })
    }
    load()
    window.addEventListener('focus', load)
    document.addEventListener('visibilitychange', load)
    const timer = setInterval(load, 30000)
    return () => {
      pending?.abort()
      clearInterval(timer)
      window.removeEventListener('focus', load)
      document.removeEventListener('visibilitychange', load)
    }
  }, [base, packetId, retry])
  return [state, () => { setState({ loading: true }); setRetry(value => value + 1) }, () => setRetry(value => value + 1)]
}

function EvidenceList({ packets, profilePath }) {
  return <section className="ed-card te-card" aria-labelledby="te-observed">
    <h2 id="te-observed">Incoming source evidence</h2>
    {packets.length === 0 ? <p>No incoming source evidence is linked to this enrollment.</p> : <>
      <p>{packets.length} observed Moodle results on a 0–100 scale, ordered by attempt finish time.</p>
      <ObservedScoreChart rows={packets} />
      <div className="te-table" tabIndex={0} role="region" aria-label="Observed Moodle results table">
        <table>
          <caption className="ed-sr-only">Observed Moodle results by assessment</caption>
          <thead><tr><th scope="col">Assessment</th><th scope="col">Score</th><th scope="col">Finished</th><th scope="col">Source status</th></tr></thead>
          <tbody>{packets.map(packet => <tr key={packet.packet_id}>
            <th scope="row"><NavLink className="ed-text-button" to={`${profilePath}/evidence/${packet.packet_id}`}>{packet.title}</NavLink>
              <small>Attempt {packet.attempt_id} · Packet {packet.packet_id} · Moodle source {packet.source_id}, course {packet.course_id}</small></th>
            <td data-label="Score"><strong>{packet.score}/{packet.maximum_score}</strong></td>
            <td data-label="Finished"><DateValue value={sourceInstant(packet.finished_at)} /></td>
            <td data-label="Source status">{packet.release_state === 'published' ? 'Published at observation' : unknown(packet.release_state)}
              <small>{packet.review_status === 'unapproved' ? 'Unapproved' : packet.review_status}</small></td>
          </tr>)}</tbody>
        </table>
      </div>
    </>}
  </section>
}

function EvidenceDetail({ packet, profilePath, coursePath, offering, base, reload }) {
  const lifecycle = packet.lifecycle
  const fields = [
    ['Institution', packet.institution.name], ['Offering', `${offering.code} · ${offering.section} (offering ${packet.offering_id})`],
    ['Moodle source', packet.source_id], ['Moodle course / context', `${packet.course_id} / ${packet.context_id}`],
    ['Module / attempt', `${packet.module_id} / ${packet.attempt_id}`], ['Grade item / row', `${packet.grade_item_id} / ${packet.grade_row_id}`],
    ['Publication state', packet.release_state === 'published' ? 'Published at observation' : unknown(packet.release_state)],
    ['Run', packet.run], ['Identity assurance', 'Operator-attested for this run'],
    ['Approval eligibility', packet.approval_ready ? 'Yes' : 'No'],
    ['Canonical application', packet.canonical_applied ? 'Yes' : 'No'],
    ['Observation time', <DateValue value={packet.observed_at} />],
  ]
  return <aside className="ed-card te-card te-detail" aria-labelledby="te-packet">
    <Link className="ed-text-button" to={`${coursePath}?section=review`}>Back to review queue</Link>
    <Link className="ed-text-button" to={`${profilePath}?view=activity`}>Student evidence activity</Link>
    <div className="te-score-panel">
      <p className="iw-eyebrow">Moodle · Packet {packet.packet_id}</p>
      <h2 id="te-packet" tabIndex={-1}>{packet.title}</h2>
      <p className="te-score">{packet.score}<span> / {packet.maximum_score}</span></p>
      <p><strong>{packet.review_status === 'unapproved' ? 'Unapproved source evidence' : packet.review_status}</strong></p>
    </div>
    <dl className="te-facts te-limits">
      <div><dt>Historical coverage</dt><dd>{unknown(packet.historical_interval)}</dd></div>
      <div><dt>First publication</dt><dd>{packet.published_at ? <DateValue value={sourceInstant(packet.published_at)} /> : 'UNKNOWN'}</dd></div>
      <div><dt>Provider revision</dt><dd>{unknown(packet.provider_revision)}</dd></div>
    </dl>
    <details className="te-disclosure"><summary>Source and lifecycle provenance</summary>
      <dl className="te-facts">{fields.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      <h3>Ledger sequence {lifecycle.sequence}</h3>
      <ol className="te-events">
        <li>Start · {lifecycle.references.started_seq}</li><li>Grade · {lifecycle.references.grade_seq}</li>
        <li>Submit · {lifecycle.references.submitted_seq}</li><li>Reconcile · {lifecycle.references.reconciled_seq}</li>
      </ol>
      <p>Ledger head digest</p><code>{lifecycle.head}</code>
    </details>
    <PacketReview packet={packet} base={base} reload={reload} />
  </aside>
}

function StudentWorkspace({ base, coursePath, profilePath, packetId }) {
  const [data, retry, refresh] = useScopedReads(base, packetId)
  const heading = useRef(null)
  const ready = Boolean(data.profile)
  const detailReady = Boolean(data.detail)
  useEffect(() => { if (ready) heading.current?.querySelector(detailReady ? '#te-packet' : 'h1')?.focus() }, [ready, detailReady])
  return <section className="te-workspace" ref={heading}>
    <Link className="ed-text-button" to={`${coursePath}?section=roster`}>Back to course roster</Link>
    {data.loading ? <InstitutionState title="Checking academic profile access" loading>Loading the authorized enrollment and evidence.</InstitutionState>
      : data.error ? <InstitutionState title="Academic profile unavailable" onRetry={data.error === 'network' || data.error >= 500 ? retry : undefined}>The enrollment or teaching assignment could not be verified.</InstitutionState>
        : <>
          <header className="iw-heading te-profile-heading">
            <p className="iw-eyebrow">{data.profile.offering.code} · Section {data.profile.offering.section} · {data.profile.offering.term}</p>
            <h1 tabIndex={-1}>{data.profile.student.display_name}</h1>
            <p>{data.profile.institution.name} · {data.profile.offering.title}</p>
            <StatusBadge value={data.profile.enrollment.status} />
            <p>Membership {data.profile.student.membership_id} · Enrollment {data.profile.enrollment.id}{data.profile.student.identifier ? ` · ${data.profile.student.identifier}` : ''} · Enrolled <DateValue value={data.profile.enrollment.enrolled_at} /></p>
          </header>
          <div className="te-layout" data-detail={Boolean(data.detail)}>
            <div className="te-main">
              <StudentIntelligence academic={data.profile.academic} attention={data.profile.attention}
                supportEnabled={data.profile.support_available} supportBase={`${base}interventions/`}
                packets={data.packets} profilePath={profilePath}>
                {data.packets ? <EvidenceList packets={data.packets} profilePath={profilePath} /> :
                  <InstitutionState title="Incoming evidence unavailable" onRetry={data.evidenceError === 'network' || data.evidenceError >= 500 ? retry : undefined}>The academic profile is still available.</InstitutionState>}
              </StudentIntelligence>
            </div>
            {data.detail && <EvidenceDetail packet={data.detail} profilePath={profilePath} coursePath={coursePath}
              offering={data.profile.offering} base={base} reload={refresh} />}
            {packetId && !data.detail && <InstitutionState title="Evidence detail unavailable">The selected packet could not be verified.</InstitutionState>}
          </div>
        </>}
  </section>
}

export default function TeacherStudent() {
  const { institutionId, offeringId, enrollmentId, packetId } = useParams()
  const { owner, overview, selected, workspaceStatus } = useInstitutions()
  const validId = value => /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value))
  if (workspaceStatus !== 'ready' || selected?.institutional_role !== 'teacher' || String(overview?.id) !== institutionId ||
      ![offeringId, enrollmentId, ...(packetId ? [packetId] : [])].every(validId)) {
    return <InstitutionState title="Academic profile unavailable">Choose an active enrollment from your assigned course roster.</InstitutionState>
  }
  const coursePath = `/institutions/${institutionId}/offerings/${offeringId}`
  const profilePath = `${coursePath}/roster/${enrollmentId}`
  return <StudentWorkspace key={`${owner}:${selected.membership_id}:${profilePath}:${packetId ?? ''}`}
    base={`${coursePath}/enrollments/${enrollmentId}/`} coursePath={coursePath} profilePath={profilePath} packetId={packetId} />
}
