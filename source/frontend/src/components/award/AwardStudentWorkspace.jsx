import { AwardUpcoming } from './AwardSchedule.jsx'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import AppIcon from '../layout/AppIcon'
import { AwardGradeUpdates } from './AwardSync'
import { academicCheckpointTime, checkpointName } from './awardCheckpoint.mjs'
import { AwardInbox } from './AwardSupport'
import { WorkspaceMetrics, WorkspaceSectionLinks } from './AwardWorkspaceV2'
import api from '../../services/api'
import './award-student.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const types = { quiz: 'Quiz', assignment: 'Assignment', midterm: 'Midterm', final_exam: 'Final exam',
  project: 'Project', laboratory: 'Lab' }
const statuses = { released: 'Released', missing: 'Confirmed missing', submitted_ungraded: 'Submitted · awaiting mark',
  unreleased: 'Grade unreleased', excused: 'Excused', unknown: 'Evidence unavailable', not_yet_due: 'Not yet due' }
const number = new Intl.NumberFormat('en', { maximumFractionDigits: 2 })
const shortDate = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const date = value => value ? new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(value)) : 'Date unavailable'
const percentNumber = new Intl.NumberFormat('en', { maximumFractionDigits: 1 })
const percent = value => value == null ? 'Unavailable' : percentNumber.format(value) + '%'
const score = row => row.score == null ? '—' : number.format(row.score) + ' / ' + number.format(row.maximum)
const itemKey = row => row.title + ':' + row.due
const upcoming = course => course.assessments.filter(row => row.state === 'not_yet_due')

function Panel({ id, title, action, children }) {
  return <section id={id} className="as-panel" aria-labelledby={id ? id + '-heading' : undefined}>
    <div className="as-panel-head"><h2 id={id ? id + '-heading' : undefined}>{title}</h2>{action}</div>{children}
  </section>
}

function Header({ heading, data, title, subtitle, children }) {
  return <header className="as-header">
    <div>{children}<h1 ref={heading} tabIndex={-1}>{title}</h1><p>{subtitle}</p></div>
    <div className="as-clock"><strong>{checkpointName(data.checkpoint)} checkpoint</strong>
      <span>Academic date · {visualFreeze ? academicCheckpointTime(data.as_of) + ' · Simulated time' : date(data.as_of) + ' UTC'}</span></div>
  </header>
}

function CourseList({ courses, root }) {
  return <Panel id="course-list" title="My courses" action={<Link to={root + '/offerings'}>Course directory <span aria-hidden="true">↗</span></Link>}>
    {courses.length ? <ul className="as-course-list">{courses.map(course =>
      <li key={course.id}><Link to={root + '/offerings/' + course.id}>
        <span className="as-course-icon"><AppIcon name="reports" /></span>
        <span className="as-course-identity"><strong>{course.title}</strong><small>{course.code} · Section {course.section}</small></span>
        <span className="as-course-grade"><strong>{percent(course.standing)}</strong><small>Standing</small></span>
        <span className="as-course-weight"><meter min={0} max={100} value={course.graded_weight} aria-label={course.title + ' graded weight'} />
          <small>{percent(course.graded_weight)} graded weight</small></span>
        <span className="as-arrow" aria-hidden="true">↗</span>
      </Link></li>)}</ul> : <p className="as-empty">No active enrollments at this checkpoint.</p>}
  </Panel>
}

function MarksChart({ courses }) {
  const [selection, setSelection] = useState('')
  const course = courses.find(item => String(item.id) === selection) ?? courses[0]
  const data = (course?.assessments ?? []).filter(row => row.state === 'released' && row.due && row.percent != null)
    .map(row => ({ ...row, label: shortDate.format(new Date(row.due)) }))
  const options = courses.length > 1 && <label className="as-control"><span className="ed-sr-only">Course to chart</span>
    <select value={course?.id ?? ''} onChange={event => setSelection(event.target.value)}>
      {courses.map(item => <option value={item.id} key={item.id}>{item.title}</option>)}
    </select></label>
  return <Panel id="performance" title={visualFreeze ? "Released marks by date" : "Performance over time"} action={options}>
    {data.length ? <>
      <p className="as-caption">Released marks in {course.title}, ordered by scheduled assessment date.{visualFreeze && ' See Academic insights for comparable-assessment trends.'}</p>
      <div className="as-chart" role="img" aria-label={course.title + ' chronological released assessment marks'}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 14, bottom: 8, left: 0 }}>
            <CartesianGrid vertical={false} stroke="#d9ded8" />
            <XAxis dataKey="label" minTickGap={16} height={27} tick={{ fontSize: 11 }} />
            <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} width={42} tickFormatter={value => value + '%'} tick={{ fontSize: 11 }} />
            <Tooltip content={({ active, payload }) => active && payload?.length
              ? <div className="as-tooltip"><strong>{payload[0].payload.title}</strong><span>{score(payload[0].payload)} · {percent(payload[0].value)}</span></div> : null} />
            <Line type="linear" dataKey="percent" stroke="#146c60" strokeWidth={2.5} dot={{ r: 4, fill: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <details className="as-details"><summary>Chart data</summary><ul>{data.map(row =>
        <li key={itemKey(row)}>{row.title} · {date(row.due)} · {score(row)} ({percent(row.percent)})</li>)}</ul></details>
    </> : <p className="as-empty">A chart needs released marks with verified dates and scales.</p>}
  </Panel>
}

function Schedule({ rows, sectionId = 'upcoming' }) {
  return <Panel id={sectionId} title="Upcoming assessments">
    {rows.length ? <ul className="as-schedule">{rows.slice(0, 5).map(row => <li key={itemKey(row)}>
      <time dateTime={row.due}>{shortDate.format(new Date(row.due))}</time>
      <span><strong>{row.title}</strong><small>{types[row.category] ?? row.category}{row.weight != null && ' · ' + percent(row.weight) + ' weight'}</small></span>
    </li>)}</ul> : <p className="as-empty">No verified future deadlines at this checkpoint.</p>}
    {rows.length > 5 && <p className="as-caption">Showing the next five deadlines.</p>}
  </Panel>
}

function Insights({ courses, institution, single = false }) {
  const [summary, setSummary] = useState(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const course = courses[0]
  const items = courses.flatMap(item => item.insights.map(signal => ({ ...signal, course: item.title })))
  async function generate() {
    setBusy(true)
    setFailed(false)
    setSummary(null)
    try {
      const { data } = await api.post('/institutions/' + institution + '/award-student/offerings/' + course.id + '/explanation/')
      setSummary(data)
    } catch { setFailed(true) }
    finally { setBusy(false) }
  }
  return <Panel id="academic-insights" title="Academic insights" action={single && <button type="button" className="ed-button" onClick={generate} disabled={busy}>
    {busy ? 'Preparing…' : summary ? 'Regenerate explanation' : 'Explain these results'}
  </button>}>
    {items.length ? <ul className="as-insights">{items.slice(0, single ? 8 : 4).map((item, index) => <li key={item.course + item.claim + index}>
      <span className={'as-tag as-tag-' + item.kind}>{item.kind === 'strength' ? 'Strength' : 'Area to work on'}</span>
      <strong>{item.claim}</strong><p>{item.next_step}</p>
      <details className="as-details"><summary>Evidence</summary><p>{item.limitation}</p>
        <ul>{item.assessments.map(row => <li key={row.title + row.date}>{row.title} · {date(row.date)}</li>)}</ul>
      </details>
    </li>)}</ul> : <p className="as-empty">There is not enough verified evidence for a supported strength or improvement area. Review your released work and use Teacher messages for guidance shared by your teachers.</p>}
    {!summary && !courses.some(item => item.trend_evaluable) && <p className="as-caption">There is not enough comparable evidence to evaluate a sustained trend.</p>}
    {failed && <p role="alert">The explanation could not load. Your verified insights remain available.</p>}
    {summary && <div className="as-explanation" role="status"><strong>{summary.source === 'local_model' ? 'Local AI · Evidence checked' : 'Deterministic fallback'}</strong>
      {summary.student_summary.map(claim => <p key={claim}>{claim}</p>)}
      {summary.limitations.map(limit => <p className="as-caption" key={limit}>{limit}</p>)}
    </div>}
  </Panel>
}

function History({ rows }) {
  const [query, setQuery] = useState('')
  const [state, setState] = useState('past')
  const [type, setType] = useState('')
  const filtered = [...rows].reverse().filter(row =>
    (!state || (state === 'past' ? row.state !== 'not_yet_due' : row.state === state)) && (!type || row.category === type)
    && row.title.toLowerCase().includes(query.trim().toLowerCase()))
  const availableTypes = [...new Set(rows.map(row => row.category))]
  return <Panel id="assessment-history" title="Assessment history">
    <div className="as-filters">
      <label className="as-control"><span>Search assessments</span><input type="search" placeholder="Find an assessment" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label className="as-control"><span>Type</span><select value={type} onChange={event => setType(event.target.value)}><option value="">All types</option>
        {availableTypes.map(value => <option key={value} value={value}>{types[value] ?? value}</option>)}</select></label>
      <label className="as-control"><span>Status</span><select value={state} onChange={event => setState(event.target.value)}><option value="past">Through checkpoint</option><option value="">All statuses</option>
        {Object.entries(statuses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    </div>
    <p className="as-caption" role="status">{filtered.length} of {rows.length} assessments</p>
    {filtered.length ? <table className="as-table"><thead><tr>{['Assessment', 'Academic date', 'Weight', 'Mark', 'Status'].map(text => <th key={text} scope="col">{text}</th>)}</tr></thead>
      <tbody>{filtered.map(row => <tr key={itemKey(row)}>
        <th scope="row">{row.title}<small>{types[row.category] ?? row.category}</small></th>
        <td data-label="Academic date">Due {date(row.due)}{row.submitted && <small>Submitted {date(row.submitted)}</small>}</td>
        <td data-label="Weight">{row.weight == null ? '—' : percent(row.weight)}</td>
        <td data-label="Mark"><strong>{score(row)}</strong>{row.percent != null && <small>{percent(row.percent)}</small>}</td>
        <td data-label="Status"><span className={'as-tag as-tag-' + row.state}>{statuses[row.state]}</span>
          {row.submission === 'late' && <small>Submitted late</small>}
                    {row.paper_totals_only && <small>Paper examination · totals only</small>}
          {row.academic_release && <small>Released {date(row.academic_release)}</small>}
          {row.feedback?.length > 0 && <details className="as-details"><summary>Feedback</summary>
            {row.feedback.map(item => <p key={item.id}><strong>{item.author}</strong><br />{item.body}</p>)}
          </details>}</td>
      </tr>)}</tbody></table> : <p className="as-empty">No assessments match these filters.</p>}
  </Panel>
}

function Feedback({ feedback }) {
  return <Panel id="course-feedback" title="Released feedback">
    {feedback?.items?.length ? <ul className="as-feedback">{feedback.items.map(item =>
      <li key={item.id}><strong>{item.author}</strong><p>{item.body}</p><small>Shared {date(item.released_at)}</small></li>)}</ul>
      : <p className="as-empty">No released feedback for this course.</p>}
  </Panel>
}

export function AwardStudentHome({ data, heading, institution }) {
  const root = '/institutions/' + institution.id
  const { courses } = data
  const deadlines = courses.flatMap(upcoming).sort((a, b) => a.due.localeCompare(b.due))
  const results = courses.flatMap(course => course.assessments.filter(row => row.state === 'released').map(row => ({ ...row, course })))
    .sort((a, b) => (b.academic_release ?? '').localeCompare(a.academic_release ?? '')).slice(0, 4)
  const term = [...new Set(courses.map(course => course.term.name))].join(' · ')
  return <article className={"as-workspace" + (visualFreeze ? " aw-freeze" : "")}>
    <Header heading={heading} data={data} title={'Welcome, ' + data.student} subtitle={term || 'Student workspace'} />
    <WorkspaceMetrics items={[
      { label: 'Enrolled courses', value: courses.length, detail: 'Active in this semester' },
      { label: 'Upcoming assessments', value: deadlines.length, detail: 'After this checkpoint' },
      { label: 'Next deadline', value: deadlines.length ? shortDate.format(new Date(deadlines[0].due)) : 'Unavailable',
        detail: deadlines[0]?.title ?? 'No verified future deadlines' },
    ]} />
    <WorkspaceSectionLinks label="Student workspace sections" sections={[['course-list', 'Courses'], ['performance', 'Performance'], ['academic-insights', visualFreeze ? 'Academic guidance' : 'Insights'], ['upcoming', 'Upcoming'], ['teacher-messages', 'Messages']]} />
    <div className="as-grid">
      <div className="as-column"><CourseList courses={courses} root={root} /><MarksChart courses={courses} /><Insights courses={courses} /></div>
      <aside className="as-column" aria-label="Deadlines, messages and recent grades">
        {visualFreeze && <AwardInbox institution={institution.id} />}
        {import.meta.env.VITE_EDUPULSE_AWARD_SCHEDULE === '1' && <AwardUpcoming institution={institution}>
          <Schedule rows={deadlines} sectionId="upcoming-assessment-list" />
        </AwardUpcoming>}
        {(import.meta.env.EDUPULSE_AWARD === true && import.meta.env.VITE_EDUPULSE_AWARD_SYNC === '1') && <AwardGradeUpdates institution={institution.id} />}{!visualFreeze && <AwardInbox institution={institution.id} />}
        {import.meta.env.VITE_EDUPULSE_AWARD_SCHEDULE !== '1' && <Schedule rows={deadlines} />}
        <Panel id="recent-releases" title="Recent releases">
          {results.length ? <ul className="as-schedule as-releases">{results.map(row => <li key={itemKey(row)}>
            <span><Link to={root + '/offerings/' + row.course.id}>{row.title}</Link><small>{date(row.academic_release)} academic release</small></span>
            <strong>{score(row)}</strong>
          </li>)}</ul> : <p className="as-empty">No released results at this checkpoint.</p>}
        </Panel>
      </aside>
    </div>
  </article>
}

export function AwardStudentCourse({ data, heading, institution }) {
  const { course } = data
  const root = '/institutions/' + institution.id
  const deadlines = upcoming(course)
  return <article className={"as-workspace" + (visualFreeze ? " aw-freeze" : "")}>
    <Header heading={heading} data={data} title={course.title} subtitle={[course.code, course.term.name, ...course.teachers].join(' · ')}>
      <Link className="as-back" to={root}>← My dashboard</Link>
    </Header>
    <WorkspaceMetrics items={[
      { label: 'Weighted standing', value: percent(course.standing), detail: 'Released graded work' },
      { label: 'Graded weight', value: percent(course.graded_weight), detail: 'Share of total assessment weight' },
      { label: 'Upcoming assessments', value: deadlines.length, detail: 'After this checkpoint' },
    ]} />
    <WorkspaceSectionLinks label="Student workspace sections" sections={[['performance', 'Performance'], ['assessment-history', 'History'], ['academic-insights', 'Insights'], ['upcoming', 'Upcoming'], ['teacher-messages', 'Messages'], ['course-feedback', 'Feedback']]} />
    <div className="as-grid">
      <div className="as-column"><MarksChart courses={[course]} /><History rows={course.assessments} /></div>
      <aside className="as-column" aria-label="Course deadlines and support">
        <Insights courses={[course]} institution={institution.id} single />
        <Schedule rows={deadlines} /><Feedback feedback={data.feedback} />
        {(import.meta.env.EDUPULSE_AWARD === true && import.meta.env.VITE_EDUPULSE_AWARD_SYNC === '1') && <AwardGradeUpdates institution={institution.id} offering={course.id} />}<AwardInbox institution={institution.id} offering={course.id} />
      </aside>
    </div>
  </article>
}
