import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  academicDate, matchingAssessments, releasedPercentage, releasedScore, resultStatusLabel,
} from '../services/studentWorkspaceData.mjs'
import './student-performance.css'

const percentFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 })
const categoryLabels = {
  quiz: 'Quiz', assignment: 'Assignment', midterm: 'Midterm', final_exam: 'Final exam',
  project: 'Project', laboratory: 'Lab', other: 'Other assessment', unknown: 'Unknown type',
}
const categoryLabel = value => Object.hasOwn(categoryLabels, value) ? categoryLabels[value] : (value ?? 'Unknown type')
const percentLabel = value => `${percentFormat.format(value)}%`

function PerformancePanel({ id, title, description, children }) {
  return <section className="sp-panel" aria-labelledby={id}>
    <div className="sp-panel-heading">
      <h2 id={id}>{title}</h2>
      {description && <p>{description}</p>}
    </div>
    {children}
  </section>
}

function Header({ heading, kicker, title, description, children }) {
  return <header className="sp-hero">
    <div className="sp-hero-main">
      <p className="sp-kicker">{kicker}</p>
      <h1 ref={heading} tabIndex={-1}>{title}</h1>
      <p className="sp-hero-description">{description}</p>
    </div>
    <div className="sp-hero-facts">{children}</div>
  </header>
}

function Fact({ label, value }) {
  return <div><dt>{label}</dt><dd>{value}</dd></div>
}

function Time({ value }) {
  return <time dateTime={value}>{academicDate(value)}</time>
}

function CourseSummary({ courses, root }) {
  const maximum = Math.max(1, ...courses.map(course => course.released_count ?? 0))
  return <PerformancePanel id="sp-courses" title="Course performance"
    description={courses.some(course => course.released_count != null)
      ? `Released assessments by course · count scale 0–${maximum}` : undefined}>
    {courses.length ? <ul className="sp-course-list">{courses.map(course => <li key={course.id}>
      <Link to={`${root}/offerings/${course.id}`}>
        <div className="sp-course-identity"><span>{course.code} · Section {course.section}</span><strong>{course.title}</strong></div>
        <div className="sp-course-count">
          <span>{course.released_count == null ? 'Count unavailable' : `${course.released_count} released`}</span>
          {course.released_count != null && <meter aria-hidden="true" min={0} max={maximum} value={course.released_count} />}
        </div>
        <span className="sp-arrow" aria-hidden="true">↗</span>
      </Link>
    </li>)}</ul> : <p className="sp-empty">No active enrollments are available.</p>}
    <Link to={`${root}/offerings`} className="sp-directory">Open My courses <span aria-hidden="true">→</span></Link>
  </PerformancePanel>
}

function RecentResults({ rows, root }) {
  return <PerformancePanel id="sp-activity" title="Recent releases">
    {rows.length ? <ul className="sp-recent-list">{rows.map(row => <li key={`${row.course_id}:${row.id}`}>
      <div><Link to={`${root}/offerings/${row.course_id}`}>{row.title}</Link>
        <p>{row.course_code} · {categoryLabel(row.category)}</p></div>
      <div><strong>{releasedScore(row)}</strong>{row.released_at && <p><Time value={row.released_at} /></p>}</div>
    </li>)}</ul> : <p className="sp-empty">No released results to show.</p>}
  </PerformancePanel>
}

function ScoreComparison({ history }) {
  const scores = history.map(row => ({ row, percent: releasedPercentage(row) }))
    .filter(item => item.percent !== null)
    .sort((a, b) => b.percent - a.percent || a.row.title.localeCompare(b.row.title))
  return <PerformancePanel id="sp-comparison" title="Score comparison"
    description={scores.length ? 'Each bar shows a released score as a share of that assessment’s maximum.' : undefined}>
    {scores.length ? <figure className="sp-chart">
      <div className="sp-chart-axis" aria-hidden="true"><div>
        {[0, 25, 50, 75, 100].map(tick => <span key={tick} style={{ left: `${tick}%` }}>{tick}%</span>)}
      </div></div>
      <ol className="sp-chart-list">
        {scores.map(({ row, percent }) => <li key={row.id}>
          <strong>{row.title}</strong>
          <meter aria-label={`${row.title} percentage`} min={0} max={100} value={percent} />
          <span>{percentLabel(percent)}</span>
        </li>)}
      </ol>
      <figcaption>Ordered by percentage. {scores.some(({ row }) => !row.assessment_at)
        ? 'A timeline requires verified assessment dates.' : 'Assessment dates are listed in the history below.'}</figcaption>
    </figure> : <p className="sp-empty">There are no released numeric scores with a verified maximum to compare.</p>}
  </PerformancePanel>
}

function AssessmentHistory({ history }) {
  const [query, setQuery] = useState('')
  const rows = matchingAssessments(history.map(row => ({ ...row, category: categoryLabel(row.category) })), query)
  return <PerformancePanel id="sp-history" title="Assessment history">
    {history.length === 0 ? <p className="sp-empty">No assessment history is available for this course.</p> : <>
      <label className="sw-search"><span>Find an assessment</span><input type="search" value={query}
        onChange={event => setQuery(event.target.value)} placeholder="Search name or type" /></label>
      {rows.length === 0 ? <p role="status" className="sp-empty">No assessments match that search.</p> :
        <ul className="sp-history-list">
          {rows.map(row => {
            const score = releasedScore(row)
            const percent = releasedPercentage(row)
            return <li key={row.id} className="sp-history-row">
              <div><strong>{row.title}</strong><p>{row.category}</p></div>
              <div className="sp-history-score"><strong>{score ?? '—'}</strong>
                {percent !== null && <span>{percentLabel(percent)}</span>}</div>
              <div className="sp-history-state">
                <span className={row.result_status === 'released' ? 'sp-chip sp-chip-released' : 'sp-chip'}>
                  {resultStatusLabel(row.result_status)}
                </span>
                {row.assessment_at && <p>Assessed <Time value={row.assessment_at} /></p>}
                {row.due_at && <p>Due <Time value={row.due_at} /></p>}
                {row.result_status === 'released' && row.released_at && <p>Published <Time value={row.released_at} /></p>}
              </div>
            </li>
          })}
        </ul>}
    </>}
  </PerformancePanel>
}

export function StudentPerformanceHome({ data, heading, institution, root, aside }) {
  const knownCourses = data.courses.filter(course => course.released_count != null)
  const count = knownCourses.reduce((total, course) => total + course.released_count, 0)
  const term = data.current_terms.map(item => item.name).join(' · ') || 'Term unavailable'
  return <div className="sw-workspace sp-workspace">
    <Header heading={heading} kicker={institution.name} title={`Welcome, ${data.student.display_name}`}
      description="Track your released grades, feedback and upcoming assessments.">
      <dl className="sp-facts">
        <Fact label={knownCourses.length === data.courses.length ? 'Released grades' : 'Known released grades'}
          value={knownCourses.length ? count : 'Unavailable'} />
        <Fact label="Current term" value={term} />
      </dl>
    </Header>
    <div className="sw-layout">
      <div className="sw-primary">
        <CourseSummary courses={data.courses} root={root} />
        <RecentResults rows={data.recent_results} root={root} />
      </div>
      {aside}
    </div>
  </div>
}

export function StudentPerformanceCourse({ data, heading, root, aside }) {
  const { course, academics } = data
  const count = academics.history.filter(row => row.result_status === 'released').length
  return <div className="sw-workspace sp-workspace">
    <nav className="sp-breadcrumb" aria-label="Course navigation">
      <Link to={root}>Student workspace</Link>
      <span aria-hidden="true">/</span>
      <Link to={`${root}/offerings`}>My courses</Link>
      <span aria-hidden="true">/</span>
      <span aria-current="page">{course.code}</span>
    </nav>
    <Header heading={heading} kicker={`${course.code} · Section ${course.section}`} title={course.title}
      description={`${course.term.name} · ${academicDate(course.term.start_date, true)} – ${academicDate(course.term.end_date, true)}`}>
      <dl className="sp-facts">
        <Fact label="Released grades" value={academics.availability === 'available' ? count : 'Unavailable'} />
        <Fact label="Enrollment" value="Active" />
      </dl>
    </Header>
    <div className="sw-layout">
      <div className="sw-primary">
        <ScoreComparison history={academics.history} />
        <AssessmentHistory history={academics.history} />
      </div>
      {aside}
    </div>
  </div>
}
