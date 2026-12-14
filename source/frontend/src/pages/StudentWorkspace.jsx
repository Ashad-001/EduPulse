import { AwardStudentHome, AwardStudentCourse } from '../components/award/AwardStudentWorkspace'
import { AwardInbox } from '../components/award/AwardSupport'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { InstitutionState } from '../components/institutions/InstitutionUI'
import api from '../services/api'
import { academicDate, matchingAssessments, releasedScore } from '../services/studentWorkspaceData.mjs'
import { StudentPerformanceHome, StudentPerformanceCourse } from './StudentPerformance'
import './student-workspace.css'

function useWorkspace(path, awardPath) {
  const [revision, setRevision] = useState(0)
  const [state, setState] = useState({ status: 'loading' })
  useEffect(() => {
    const controller = new AbortController()
    setState({ status: 'loading' })
    const load = awardPath ? api.get(awardPath, { signal: controller.signal }).catch(error => {
      if (error.response?.status === 404) return api.get(path, { signal: controller.signal })
      throw error
    }) : api.get(path, { signal: controller.signal })
    load.then(({ data }) => {
      if (!controller.signal.aborted) setState({ status: 'ready', data })
    }).catch(error => {
      if (!controller.signal.aborted) {
        setState({ status: [401, 403, 404].includes(error.response?.status) ? 'denied' : 'error' })
      }
    })
    return () => controller.abort()
  }, [path, awardPath, revision])
  return { ...state, retry: () => setRevision(value => value + 1) }
}

function WorkspaceState({ state }) {
  if (state.status === 'loading') return <InstitutionState title="Loading your academic workspace" loading>Checking your enrollment and academic records.</InstitutionState>
  if (state.status === 'denied') return <InstitutionState title="Workspace unavailable">Open a course from your current enrollments.</InstitutionState>
  return <InstitutionState title="Couldn’t load your workspace" onRetry={state.retry}>Try again to retrieve your academic records.</InstitutionState>
}

function Panel({ id, title, children }) {
  return <section className="sw-panel" aria-labelledby={id}><h2 id={id}>{title}</h2>{children}</section>
}

function Empty({ title, children }) {
  return <div className="sw-empty"><span aria-hidden="true" /><div><strong>{title}</strong><p>{children}</p></div></div>
}

function AssessmentList({ rows, root, upcoming = false }) {
  return <ul className="sw-assessments">{rows.map(row => {
    const score = releasedScore(row)
    return <li key={`${row.course_id ?? 'course'}:${row.id}`}>
      <div>
        {root ? <Link to={`${root}/offerings/${row.course_id}`}>{row.title}</Link> : <strong>{row.title}</strong>}
        <p>{row.course_code && `${row.course_code} · `}{row.category}</p>
      </div>
      <div className="sw-result">
        {!upcoming && <strong>{score ?? 'No released result'}</strong>}
        {score && <meter aria-label="Score as a share of maximum" min={0} max={Number(row.maximum)} value={Number(row.score)} />}
        {upcoming
          ? <span>{row.schedule_kind === 'due' ? 'Due' : 'Scheduled'} · {academicDate(row.upcoming_at)}</span>
          : row.imported && row.released_at
            ? <span>Released <time dateTime={row.released_at}>{academicDate(row.released_at)}</time></span>
          : <span>{academicDate(row.assessment_at || row.due_at || row.released_at)}</span>}
      </div>
    </li>
  })}</ul>
}

function Upcoming({ rows, availability, root }) {
  return <Panel id="sw-upcoming" title="Coming up">
    {rows.length > 0 ? <AssessmentList rows={rows} root={root} upcoming /> :
      <Empty title={availability === 'available' ? 'No upcoming dates posted' : 'Assessment dates unavailable'}>Verified assessment dates will appear here when your institution shares them.</Empty>}
    {availability === 'partial' && rows.length > 0 && <p className="sw-note">Some enrolled courses do not have verified dates available.</p>}
  </Panel>
}

function FeedbackList({ items, labelRelease = false }) {
  return <ul className="sw-updates">{items.map(item => <li key={item.id}>
    <strong>{item.author}{item.course_code && ` · ${item.course_code}`}</strong>
    <p>{item.body}</p>
    <p>{labelRelease && item.released_at
      ? <>Released <time dateTime={item.released_at}>{academicDate(item.released_at)}</time></>
      : academicDate(item.released_at)}</p>
  </li>)}</ul>
}

function PerformanceAside({ upcoming, availability, feedback, feedbackTitle, root, messages }) {
  return <aside aria-label="Upcoming assessments and feedback" className="sw-secondary">{messages}
    <Upcoming rows={upcoming} availability={availability} root={root} />
    <Panel id="sw-feedback" title={feedbackTitle}>
      {feedback?.items?.length ? <FeedbackList items={feedback.items} labelRelease /> :
        <Empty title="No released feedback">Feedback shared with you will appear here.</Empty>}
    </Panel>
  </aside>
}

export function StudentCommandCenter({ institution, heading, previewPath }) {
  const root = `/institutions/${institution.id}`
  const state = useWorkspace(root + '/student-workspace/', import.meta.env.EDUPULSE_AWARD === true ? root + '/award-student/' : null)
  useEffect(() => { if (state.status === 'ready') heading.current?.focus() }, [state.status, heading])
  if (state.status !== 'ready') return <WorkspaceState state={state} />
  if (state.data.award) return <AwardStudentHome data={state.data} heading={heading} institution={institution} />
  const { student, current_terms: terms, courses, recent_results: results, upcoming, schedule_availability: availability, last_activity_at: lastActivity, feedback } = state.data
  if (import.meta.env.EDUPULSE_STUDENT_SHOWCASE === true) {
    return <StudentPerformanceHome data={state.data} heading={heading} institution={institution} root={root}
      aside={<PerformanceAside upcoming={upcoming} availability={availability} feedback={feedback}
        feedbackTitle="Recent feedback" root={root} messages={import.meta.env.EDUPULSE_AWARD === true ? <AwardInbox institution={institution.id} /> : null} />} />
  }
  return <div className="sw-workspace">
    <header className="sw-hero">
      <div><p className="sw-kicker">{institution.name} <span aria-hidden="true">/</span> Student workspace</p>
        <h1 ref={heading} tabIndex={-1}>Welcome, {student.display_name}</h1>
        <p>See what’s ahead in your courses and keep track of the results your institution has released.</p></div>
      <div className="sw-term"><span>Current term</span>
        {terms.length ? <ul>{terms.map(term => <li key={term.id}>{term.name}</li>)}</ul> : <strong>Term unavailable</strong>}
      </div>
    </header>
    <div className="sw-layout">
      <div className="sw-primary">
        <section aria-labelledby="sw-courses">
          <div className="sw-section-heading"><div><h2 id="sw-courses">Your courses</h2><p>{courses.length} active {courses.length === 1 ? 'enrollment' : 'enrollments'}</p></div><Link className="sw-link" to={`${root}/offerings`}>My courses <span aria-hidden="true">→</span></Link></div>
          {courses.length ? <ul className="sw-courses">{courses.map(course => <li key={course.id}>
            <Link className="sw-course-card" to={`${root}/offerings/${course.id}`}>
              <div className="sw-card-meta"><span>{course.code}</span><span>Section {course.section}</span></div>
              <strong>{course.title}</strong>
              <div className="sw-card-foot"><span>{course.released_count == null ? 'Results unavailable' : `${course.released_count} released ${course.released_count === 1 ? 'result' : 'results'}`}</span><span aria-hidden="true">↗</span></div>
            </Link></li>)}</ul> : <Empty title="No enrolled courses available">Courses appear once your institution activates your enrollment.</Empty>}
        </section>
        <Panel id="sw-progress" title="Recent results">
          {results.length > 0 ? <AssessmentList rows={results} root={root} /> : <Empty title="No released results to show">Your academic progress will appear as verified results become available.</Empty>}
          {lastActivity && <p className="sw-note">Last verified result release · {academicDate(lastActivity)}</p>}
        </Panel>
      </div>
      <aside aria-label="Upcoming work and support" className="sw-secondary">
        {import.meta.env.EDUPULSE_AWARD === true && <AwardInbox key={institution.id} institution={institution.id} />}
        <Upcoming rows={upcoming} availability={availability} root={root} />
        <Panel id="sw-updates" title="Feedback and support">
          {feedback?.items?.length > 0 && <FeedbackList items={feedback.items} />}
          <dl className="sw-updates">
            {!feedback?.items?.length && <div><dt>Teacher feedback</dt><dd>Feedback isn’t available here yet.</dd></div>}
            <div><dt>Support actions</dt><dd>Student support plans aren’t available here yet.</dd></div>
            {import.meta.env.EDUPULSE_AWARD !== true && <div><dt>Notifications</dt><dd>Student notifications aren’t available here yet.</dd></div>}
          </dl>
        </Panel>
        {previewPath && <Link className="sw-link" to={previewPath}>Open Intelligence Preview</Link>}
      </aside>
    </div>
  </div>
}

export function StudentCourse({ institution, offeringId, preferAward = true }) {
  const root = `/institutions/${institution.id}`
  const state = useWorkspace(root + '/student-workspace/offerings/' + offeringId + '/',
    import.meta.env.EDUPULSE_AWARD === true && preferAward ? root + '/award-student/offerings/' + offeringId + '/' : null)
  const heading = useRef(null)
  const [query, setQuery] = useState('')
  useEffect(() => { if (state.status === 'ready') heading.current?.focus() }, [state.status])
  if (state.status !== 'ready') return <WorkspaceState state={state} />
  if (state.data.award) return <AwardStudentCourse data={state.data} heading={heading} institution={institution} />
  const { course, academics, feedback } = state.data
  if (import.meta.env.EDUPULSE_STUDENT_SHOWCASE === true) {
    return <StudentPerformanceCourse data={state.data} heading={heading} root={root}
      aside={<PerformanceAside upcoming={academics.upcoming} availability={academics.schedule_availability}
        feedback={feedback} feedbackTitle="Course feedback" />} />
  }
  const history = matchingAssessments(academics.history, query)
  const count = academics.history.filter(row => row.result_status === 'released').length
  return <div className="sw-workspace">
    <div className="sw-back"><Link className="sw-link" to={root}>← Student workspace</Link><Link className="sw-link" to={`${root}/offerings`}>My courses</Link></div>
    <header className="sw-hero">
      <div><p className="sw-kicker">{course.code} <span aria-hidden="true">/</span> Section {course.section}</p>
        <h1 ref={heading} tabIndex={-1}>{course.title}</h1>
        <p>{course.term.name} · {academicDate(course.term.start_date, true)} – {academicDate(course.term.end_date, true)}</p></div>
      <div className="sw-term"><span>Enrollment</span><strong>Active</strong><span>Since {academicDate(course.enrolled_at)}</span></div>
    </header>
    <div className="sw-layout">
      <div className="sw-primary">
        <Panel id="sw-course-progress" title="Your progress">
          {academics.availability === 'available'
            ? <div className="sw-count"><strong>{count}</strong><span>{count === 1 ? 'released result' : 'released results'}</span></div>
            : <Empty title="Progress unavailable">This course does not have verified academic results available here yet.</Empty>}
        </Panel>
        <Panel id="sw-history" title="Assessment history">
          {academics.history.length > 0 ? <>
            <label className="sw-search"><span>Find an assessment</span><input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search name or category" /></label>
            {history.length > 0 ? <AssessmentList rows={history} /> : <p role="status" className="sw-note">No assessments match that search.</p>}
          </> : <Empty title="No verified assessment history">Assignments, quizzes and exams will be listed here when verified records are available.</Empty>}
        </Panel>
      </div>
      <aside aria-label="Upcoming work and feedback" className="sw-secondary">
        <Upcoming rows={academics.upcoming} availability={academics.schedule_availability} />
        <Panel id="sw-feedback" title="Course feedback">
          {feedback?.items?.length
            ? <FeedbackList items={feedback.items} />
            : <Empty title="Feedback unavailable">Verified feedback shared with you will appear here.</Empty>}
        </Panel>
      </aside>
    </div>
  </div>
}
