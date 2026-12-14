import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '../services/api'
import { DateValue, InstitutionState, StatusBadge } from '../components/institutions/InstitutionUI'
import { categoryLabel, countLabel, rosterParams } from './teacherCommandData'
import { sourceInstant } from './teacherEvidence'
import ObservedScoreChart from '../components/institutions/ObservedScoreChart'
import CourseAnalytics from './CourseAnalytics'
import AcademicAttention from '../components/institutions/AcademicAttention'
import { attentionStatus } from './academicAttentionData'
import { EvidenceReviewQueue } from './TeacherEvidenceReview'
import { decisionLabels } from './teacherWorkflowData'
import { InboxLink } from './TeacherNotifications'
import '../components/institutions/teacher-command.css'

function useProjection(path) {
  const [result, setResult] = useState({ status: 'loading' })
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    let pending
    const refresh = () => {
      if (document.hidden) return
      pending?.abort()
      const controller = new AbortController()
      pending = controller
      api.get(path, { signal: controller.signal }).then(({ data }) => {
        if (!controller.signal.aborted) setResult({ status: 'ready', data })
      }).catch(() => {
        if (!controller.signal.aborted) setResult({ status: 'error' })
      })
    }
    refresh()
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
    const timer = setInterval(refresh, 30000)
    return () => {
      pending?.abort()
      clearInterval(timer)
      window.removeEventListener('focus', refresh)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [path, retry])
  return [result, () => { setResult({ status: 'loading' }); setRetry(number => number + 1) }]
}

function Projection({ state, retry, label, children }) {
  if (state.status === 'loading') return <InstitutionState title={`Loading ${label}`} loading>Checking current access and records.</InstitutionState>
  if (state.status === 'error') return <InstitutionState title={`${label} unavailable`} onRetry={retry}>Access or current records could not be verified.</InstitutionState>
  return children(state.data)
}

function Section({ id, title, children }) {
  return <section className="ed-card tc-section" id={id} aria-labelledby={`${id}-title`}>
    <h2 id={`${id}-title`}>{title}</h2>{children}
  </section>
}

function EvidenceRows({ rows, coursePath }) {
  if (rows.length === 0) return <p>No authorized source observations are available.</p>
  return <ul className="tc-evidence-list">{rows.map(row => {
    const path = coursePath(row)
    return <li key={row.packet_id}>
      <div>
        <Link className="ed-text-button" to={`${path}/roster/${row.enrollment_id}/evidence/${row.packet_id}`}>{row.title}</Link>
        <small>{categoryLabel(row.category)} · Attempt {row.attempt_id} · Finished <DateValue value={sourceInstant(row.finished_at)} /></small>
      </div>
      <div><strong>{row.score}/{row.maximum_score}</strong><small>{row.review_status === 'unapproved' ? 'Unapproved' : row.review_status}</small></div>
    </li>
  })}</ul>
}

export function TeacherCommandCenter({ institution, heading }) {
  const root = `/institutions/${institution.id}`
  const [state, retry] = useProjection(`${root}/teacher-command-center/`)
  return <div className="tc-workspace">
    <header className="iw-heading tc-hero tc-command-hero">
      <p className="iw-eyebrow">{institution.name}</p>
      <h1 tabIndex={-1} ref={heading}>Teacher command center</h1>
      <InboxLink root={root} compact />
    </header>
    <Projection state={state} retry={retry} label="Command center">{data => <>
      <Section id="tc-assigned" title="Assigned courses">
        {data.courses.length ? <ul className="tc-courses">{data.courses.map(course => {
          const path = `${root}/offerings/${course.id}`
          const signalCount = course.attention?.students_with_signals ?? 0
          return <li key={course.id}>
            <div>
              <p className="iw-eyebrow">{course.code} · Section {course.section} · {course.term}</p>
              <h3><Link className="ed-text-button" to={path}>{course.title}</Link></h3>
            </div>
            <dl><div><dt>Active students</dt><dd>{course.active_students}</dd></div>
              <div><dt>Pending review</dt><dd>{countLabel(course.pending_reviews)}</dd></div></dl>
            <Link className="ed-text-button" to={`${path}?section=attention`}>
              {attentionStatus(course.attention?.status)}
              {signalCount > 0 && ` · ${signalCount} ${signalCount === 1 ? 'student' : 'students'}`}
            </Link>
            {course.evidence_availability === 'available' && <Link className="ed-button" to={`${path}?section=review`}>Review evidence</Link>}
          </li>
        })}</ul> : <p>No active teaching assignments were found.</p>}
      </Section>
      <div className="tc-columns">
        <Section id="tc-activity" title="Recent Moodle observations">
          <EvidenceRows rows={data.recent_evidence} coursePath={row => `${root}/offerings/${row.offering.id}`} />
        </Section>
        <Section id="tc-next" title="Academic readiness">
          <dl className="tc-facts">
            <div><dt>Academic attention</dt><dd>{attentionStatus(data.attention?.status)}</dd></div>
            <div><dt>Upcoming assessments</dt><dd>Schedule unavailable</dd></div>
            {data.interventions ? <>
              <div><dt>Active interventions</dt><dd>{data.interventions.active}</dd></div>
              <div><dt>Follow-ups due</dt><dd>{data.interventions.follow_up_due}</dd></div>
              <div><dt>Plans with recorded completion</dt><dd>{data.interventions.completed}</dd></div>
            </> : <div><dt>Intervention activity</dt><dd>Unavailable in this showcase.</dd></div>}
          </dl>
        </Section>
      </div>
      <Section id="tc-decisions" title="Recent review decisions">
        {data.recent_review_decisions?.length ? <ul className="tw-history">{data.recent_review_decisions.map(row =>
          <li key={row.last_decision.id}>
            <Link className="ed-text-button" to={`${root}/offerings/${row.offering.id}/roster/${row.enrollment_id}/evidence/${row.packet_id}`}>{row.title}</Link>
            <small>{decisionLabels[row.last_decision.decision]} · {row.last_decision.reviewer} · <DateValue value={row.last_decision.created_at} /></small>
          </li>)}</ul> : <p>No review decisions are visible for your assigned courses.</p>}
      </Section>
    </>}</Projection>
  </div>
}

const SECTIONS = [['overview', 'Overview'], ['roster', 'Roster'], ['assessments', 'Assessments'],
  ['performance', 'Performance'], ['evidence', 'Source evidence'], ['review', 'Review queue'], ['attention', 'Academic attention']]

function RosterResults({ path, base, filters, update }) {
  const [state, retry] = useProjection(path)
  return <Projection state={state} retry={retry} label="Roster">{data => <>
    {data.results.length === 0 ? <p>No active enrollments match these filters.</p>
      : <div className="tc-table" role="region" aria-label="Authorized course roster" tabIndex={0}>
        <table><caption className="ed-sr-only">Active, authorized course enrollments</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Identifier</th><th scope="col">Enrollment</th><th scope="col">Enrolled</th></tr></thead>
          <tbody>{data.results.map(row => <tr key={row.id}>
            <th scope="row"><Link className="ed-text-button" to={`${base}/roster/${row.id}`}>{row.display_name}</Link></th>
            <td data-label="Identifier">{row.student_identifier || 'Unavailable'}</td><td data-label="Enrollment"><StatusBadge value={row.status} /></td>
            <td data-label="Enrolled"><DateValue value={row.enrolled_at} /></td>
          </tr>)}</tbody>
        </table>
      </div>}
    {(data.previous || data.next) ? <nav aria-label="Roster pages" className="tc-pagination">
      <p>{data.count} matching {data.count === 1 ? 'enrollment' : 'enrollments'} · Page {filters.page}</p>
      <button className="ed-button" disabled={!data.previous} onClick={() => update({ page: filters.page - 1 })}>Previous</button>
      <button className="ed-button" disabled={!data.next} onClick={() => update({ page: filters.page + 1 })}>Next</button>
    </nav> : data.count > 0 && <p className="tc-match-count">{data.count} matching {data.count === 1 ? 'enrollment' : 'enrollments'}</p>}
  </>}</Projection>
}

function Roster({ base, params, setParams }) {
  const filters = rosterParams(params)
  const [query, setQuery] = useState(filters.q)
  const update = changes => {
    const next = new URLSearchParams({ section: 'roster', ...filters, ...changes })
    setParams(next)
  }
  const path = `${base}/teacher-roster/?${new URLSearchParams(filters)}`
  return <Section id="tc-roster" title="Student roster">
    <form className="tc-filters" onSubmit={event => { event.preventDefault(); update({ q: query.trim(), page: 1 }) }}>
      <label>Find a student<input value={query} maxLength={100} onChange={event => setQuery(event.target.value)} type="search" /></label>
      <label>Identifier<select value={filters.identifier} onChange={event => update({ identifier: event.target.value, page: 1 })}>
        <option value="all">All students</option><option value="recorded">Recorded</option><option value="unavailable">Unavailable</option>
      </select></label>
      <label>Sort by<select value={filters.sort} onChange={event => update({ sort: event.target.value, page: 1 })}>
        <option value="name">Name</option><option value="recent">Recently enrolled</option><option value="identifier">Student identifier</option>
      </select></label>
      <button className="ed-button ed-primary" type="submit">Search roster</button>
    </form>
    <RosterResults key={path} path={path} base={base} filters={filters} update={update} />
  </Section>
}

export function CourseIntelligence({ institutionId, offering, term, heading }) {
  const [params, setParams] = useSearchParams()
  const current = SECTIONS.some(([id]) => id === params.get('section')) ? params.get('section') : 'overview'
  const base = `/institutions/${institutionId}/offerings/${offering.id}`
  const [state, retry] = useProjection(`${base}/intelligence/`)
  return <div className="tc-workspace">
    <Link className="ed-text-button" to={`/institutions/${institutionId}`}>Back to command center</Link>
    <header className="iw-heading tc-hero">
      <p className="iw-eyebrow">{offering.course_code} · Section {offering.section}{term && ` · ${term.code}`}</p>
      <h1 ref={heading} tabIndex={-1}>{offering.title}</h1>
      <p>Course intelligence</p>
      <InboxLink root={`/institutions/${institutionId}`} offering={offering.id}
        category={current === 'review' ? 'review' : current === 'attention' ? 'attention' : undefined} compact />
    </header>
    <nav className="tc-tabs" aria-label="Course sections">{SECTIONS.map(([id, label]) =>
      <Link key={id} to={`${base}?section=${id}`} aria-current={current === id ? 'page' : undefined}>{label}</Link>)}</nav>
    {current === 'roster' ? <Roster key={params.get('q') ?? ''} base={base} params={params} setParams={setParams} /> :
      ['assessments', 'performance'].includes(current) ? <CourseAnalytics key={current} base={base} mode={current} /> :
      <Projection state={state} retry={retry} label="Course intelligence">{data => {
        const evidence = data.source_evidence
        if (current === 'review') return <Section id="tc-review" title="Evidence review queue">
          <EvidenceReviewQueue evidence={evidence} coursePath={base} />
        </Section>
        if (current === 'evidence') return <Section id="tc-evidence" title="Incoming source evidence">
          <p>{evidence.availability === 'restricted' ? 'A current offering-scoped review grant is required.' :
            evidence.availability === 'unavailable' ? 'Source evidence could not be verified.' : 'Observed Moodle scores are separate from canonical class performance.'}</p>
          {evidence.availability === 'available' && <>
            {evidence.rows.length > 0 && <ObservedScoreChart rows={evidence.rows} />}
            <EvidenceRows rows={evidence.rows} coursePath={() => base} />
          </>}
        </Section>
        if (current === 'attention') return <Section id="tc-attention" title="Academic attention and support">
          <AcademicAttention attention={data.attention} coursePath={base} supportEnabled={data.support_available} />
        </Section>
        return <Section id="tc-overview" title="Section overview">
          <div className="tc-overview-strip">
            <Link to={`${base}?section=roster`}><span>Active students</span><strong>{data.active_students}</strong><small>Open roster →</small></Link>
            <Link to={`${base}?section=evidence`}><span>Pending evidence review</span><strong>{countLabel(evidence.pending)}</strong><small>Source evidence →</small></Link>
          </div>
          <div className="tc-overview-context"><StatusBadge value={data.offering.status} /><span>Assessment schedule unavailable</span>
            <Link className="ed-text-button" to={`${base}?section=attention`}>Academic attention · {attentionStatus(data.attention?.status)}</Link></div>
        </Section>
      }}</Projection>}
  </div>
}
