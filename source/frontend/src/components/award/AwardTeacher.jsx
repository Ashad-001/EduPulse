import { SyncAudit } from './AwardSync'
import { AwardPending } from './AwardManagement.jsx'
import AwardPaperMarks, { PaperProvenance } from './AwardPaperMarks.jsx'
import { academicCheckpointTime, checkpointName } from './awardCheckpoint.mjs'
import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import api from '../../services/api'
import { WorkspaceMetrics } from './AwardWorkspaceV2'
import './award-teacher.css'
import './award-teacher-v2.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const states = { submitted: 'Submitted', late: 'Submitted late', missing: 'Confirmed missing', excused: 'Excused', unknown: 'Unknown', not_yet_due: 'Not yet due' }
const metricNames = { graded: 'Graded', submitted: 'Submitted', late: 'Submitted late', awaiting: 'Awaiting marks', missing: 'Confirmed missing', excused: 'Excused', unknown: 'Unknown', not_yet_due: 'Not yet due' }
export const day = value => new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(value))
export const percent = value => value == null ? 'Unavailable' : `${Number(value.toFixed(1))}%`
const due = course => course.assessments.find(a => a.upcoming)
export const score = (value, maximum) => value == null ? '—' : `${Number(value)} / ${Number(maximum)}`
const relation = (institution, offering) => `/institutions/${institution}/offerings/${offering}`

export function useTeacher(institution, offering, learner) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(false)
  const [retry, setRetry] = useState(0)
  const [params, setParams] = useSearchParams()
  const preview = params.get('checkpoint') ?? ''
  const changeCheckpoint = checkpoint => setParams(current => {
    const next = new URLSearchParams(current)
    next.set('checkpoint', checkpoint)
    return next
  }, { replace: true })
  useEffect(() => {
    const abort = new AbortController()
    setData(null)
    setError(false)
    const root = offering ? relation(institution, offering) : `/institutions/${institution}`
    api.get(learner ? `${root}/award-teacher/students/${encodeURIComponent(learner)}/` : `${root}/award-teacher/`, { signal: abort.signal, params: preview ? { checkpoint: preview } : {} })
      .then(response => { if (!abort.signal.aborted) setData(response.data) })
      .catch(() => { if (!abort.signal.aborted) setError(true) })
    return () => abort.abort()
  }, [institution, offering, learner, retry, preview])
  return { data, error, changeCheckpoint, retry: () => setRetry(n => n + 1) }
}

export function Load({ request }) {
  return request.error ? <div className="at-panel" role="alert"><h2>Workspace unavailable</h2><button type="button" onClick={request.retry}>Try again</button></div>
    : <p className="at-panel" role="status">Loading teacher workspace…</p>
}
function Hero({ title, meta, asOf, checkpoint, children }) {
  return <header className="at-hero aw2-page-header">
    <div className="aw2-page-title"><h1>{title}</h1><p>{meta}</p></div>
    <div className="aw2-page-context">
      <span className="at-checkpoint"><b>{checkpointName(checkpoint)} checkpoint</b> · {visualFreeze ? academicCheckpointTime(asOf) : day(asOf) + ' UTC'}</span>
      {children}
    </div>
  </header>
}

export function MetricStrip({ values }) {
  return <dl className="at-metrics">{values.map(([label, description]) =>
    <div key={label}><dt>{label}</dt><dd>{description}</dd></div>)}</dl>
}
export function Status({ value }) {
  return <span className={`at-status at-status--${value}`}>{states[value] ?? value}</span>
}
function signalValue(value) {
  if (value == null) return ''
  if (typeof value !== 'object') return String(value)
  const labels = { late: 'Late', eligible: 'Eligible', class_mean: 'Class mean (%)', gap_pp: 'Gap (pp)',
    class_sample: 'Class sample', percentage: 'Tagged mark (%)', questions: 'Questions' }
  return Object.entries(value).map(([key, count]) => `${labels[key]} ${Number(Number(count).toFixed(1))}`).join(' · ')
}

export function Signal({ signal }) {
  return <details className="at-signal">
    <summary>{signal.reason}</summary>
    <dl><dt>Rule condition</dt><dd>{signal.threshold}</dd><dt>Computed evidence</dt><dd>{signalValue(signal.computed)}</dd>
      <dt>Sample</dt><dd>{signal.sample} assessment observations</dd><dt>Coverage</dt><dd>{signal.completeness}</dd>
      <dt>Checkpoint</dt><dd>{visualFreeze ? academicCheckpointTime(signal.checkpoint) : day(signal.checkpoint) + ' UTC'}</dd><dt>Limits</dt><dd>{signal.limitations}</dd></dl>
    <ul>{signal.observations.map((item, i) => <li key={i}><strong>{item.assessment}</strong> · due {day(item.due)} · {states[item.state] ?? item.state}
      {item.score != null && ` · ${score(item.score, item.maximum)}`}
      {item.submitted && ` · submitted ${new Date(item.submitted).toISOString()}`} · observed {day(item.observed)}
    </li>)}</ul>
    {signal.question_evidence && <ul aria-label="Tagged questions">{signal.question_evidence.map((row, i) =>
      <li key={i}>{row.assessment}, question {row.question} · {score(row.score, row.maximum)}</li>)}</ul>}
  </details>
}
export function Checkpoint({ request }) {
  if (!request.data) return null
  return <div className="at-checkpoint-control"><label>Checkpoint preview
    <select value={request.data.checkpoint} onChange={e => request.changeCheckpoint(e.target.value)}>
      {request.data.checkpoints.map(key => <option key={key} value={key}>{checkpointName(key)}</option>)}
    </select></label>
    <p>{request.data.checkpoint === request.data.active_checkpoint ? 'Active demo checkpoint' : 'Historical preview. Publication state remains unchanged.'}</p>
  </div>
}
export function AttentionLevel({ level }) {
  const tone = { 'Needs attention': 'attention', Watch: 'watch', 'On track': 'track' }[level]
  return <span className={`at-status${tone ? ` at-status--${tone}` : ''}`}>{level}</span>
}

function reportLink(institution, offering, learner, checkpoint, from) {
  return `${relation(institution, offering)}/students/${encodeURIComponent(learner)}?${new URLSearchParams({ checkpoint, from })}`
}

const attentionLevels = ['Needs attention', 'Watch', 'On track', 'Not enough evidence yet']

function Attention({ courses, institution, checkpoint }) {
  const learners = courses.flatMap(course => course.roster.map(row => ({ ...row, course: course.title, offering: course.id })))
  const elevated = learners.filter(item => item.intelligence.severity >= 2)
    .sort((a, b) => b.intelligence.severity - a.intelligence.severity || a.name.localeCompare(b.name))
  const positives = learners.map(item => ({
    item, signals: item.intelligence.signals.filter(signal => signal.level === 'On track')
  })).filter(group => group.signals.length).sort((a, b) =>
    Number(b.signals.some(signal => signal.type === 'recovery')) -
    Number(a.signals.some(signal => signal.type === 'recovery')))
  const abstained = learners.filter(item => !item.intelligence.trend_evaluable).length
  return <section className="at-panel at-attention aw2-attention">
    <header className="aw2-panel-heading"><h2>Needs your attention</h2>
      <nav aria-label="Open filtered rosters">{courses.map(course => <Link key={course.id}
        to={`${relation(institution, course.id)}?${new URLSearchParams({ checkpoint, view: 'Roster', attention: 'concerns' })}`}>
        {courses.length === 1 ? 'View all' : `View all · ${course.title}`} <span aria-hidden="true">↗</span>
      </Link>)}</nav>
    </header>
    <p>{elevated.length} learner-course records with supported concerns.
      {abstained > 0 && ` Not enough evidence yet for a trend in ${abstained} of ${learners.length} records.`}</p>
    {elevated.length > 0 && <table className="at-table aw2-academic-table">
      <thead><tr><th>Student and course</th><th>Standing</th><th>Academic concern</th><th>Attention</th><th><span className="ed-sr-only">Report</span></th></tr></thead>
      <tbody>{elevated.slice(0, 3).map(item => {
        const link = reportLink(institution, item.offering, item.code, checkpoint, 'dashboard')
        const concerns = item.intelligence.signals.filter(signal => signal.level !== 'On track')
        return <tr key={item.course + item.code}>
          <th scope="row"><Link to={link}>{item.name}</Link><small>{item.code} · {item.course}</small></th>
          <td data-label="Standing" className="aw2-number">{percent(item.intelligence.standing.performance)}</td>
          <td data-label="Academic concern"><Signal signal={concerns[0]} />
            {concerns.length > 1 && <small>+{concerns.length - 1} more in report</small>}</td>
          <td data-label="Attention"><AttentionLevel level={item.intelligence.level} /></td>
          <td><Link className="aw2-report-link" to={link}>Open report <span aria-hidden="true">↗</span></Link></td>
        </tr>
      })}</tbody></table>}
    <h3>Positive evidence</h3>
    {positives.length ? <ul className="aw2-positive">{positives.slice(0, 3).map(({ item, signals }) =>
      <li key={item.offering + ':' + item.code}><Link to={reportLink(institution, item.offering, item.code, checkpoint, 'dashboard')}>{item.name}</Link>
        <small>{item.course}</small><span>{signals[0].reason}{signals.length > 1 ? ` · +${signals.length - 1} in report` : ''}</span></li>)}</ul>
      : <p>No positive pattern meets the current evidence thresholds.</p>}
  </section>
}

function AttentionDistribution({ roster }) {
  const total = roster.length
  const colors = ['#ad5745', '#aa792a', '#146c60', '#96a9a0']
  const data = attentionLevels.map((name, i) => ({
    name, color: colors[i], value: roster.filter(row => row.intelligence.level === name).length,
  }))
  return <section className="at-panel aw2-attention-chart">
    <h2>Attention distribution</h2><p>{total} enrolled learner-course records at this checkpoint.</p>
    {total ? <div className="aw2-attention-plot">
      <div className="aw2-donut" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%"><PieChart>
          <Pie data={data} dataKey="value" innerRadius="60%" outerRadius="96%" stroke="none" isAnimationActive={false}>
            {data.map(row => <Cell key={row.name} fill={row.color} />)}
          </Pie><Tooltip formatter={(value, name) => [value, name]} />
        </PieChart></ResponsiveContainer>
        <div className="aw2-donut-label"><strong>{total}</strong><span>Records</span></div>
      </div>
      <ul>{data.map(row => <li key={row.name}><span className="aw2-legend-key">
        <span aria-hidden="true" style={{ background: row.color }} />{row.name}</span><strong>{row.value}</strong></li>)}</ul>
    </div> : <p>No active enrollments at this checkpoint.</p>}
  </section>
}

function Standing({ data, unfinished }) {
  return <><strong>{percent(data.performance)}</strong><small>{data.graded_weight}% weight graded · {data.remaining_weight}% remaining</small>
    {data.projection && <details className="at-signal"><summary>What-if projection</summary>
            <p>{unfinished.missing || unfinished.unresolved
        ? 'Outcome unavailable while the treatment of unresolved work is unverified.'
        : percent(data.projection.outcome) + ' if eligible future work earns the current graded-work percentage.'}</p>
      <p>{data.projection.graded_points.toFixed(1)} weighted points earned across {data.sample} released assessments.
        Demo benchmark: {data.projection.benchmark}%. Official pass mark unavailable.</p>
            <p>Unreleased weight: {unfinished.future}% future · {unfinished.missing}% confirmed missing · {unfinished.unresolved}% other unresolved.</p>
      <p>Projection requires three released grades and 30% graded weight. Missing and other unresolved work may be ineligible. Open the student report for the eligibility breakdown and a conservative outcome.</p>
    </details>}</>
}

export function AwardTeacherHome({ institution }) {
  const request = useTeacher(institution)
  if (!request.data) return <Load request={request} />
  const { teacher, courses, as_of } = request.data
  const roster = courses.flatMap(course => course.roster)
  const attentionCount = level => new Set(roster.filter(row => row.intelligence.level === level).map(row => row.code)).size
  const counts = courses.reduce((out, course) => {
    for (const key of ['submitted', 'late', 'awaiting']) out[key] = (out[key] ?? 0) + (course.workload[key] ?? 0)
    return out
  }, {})
  const recent = courses.flatMap(course => course.recent).sort((a, b) => b.observed_at.localeCompare(a.observed_at)).slice(0, 4)
  const upcoming = courses.flatMap(course => course.assessments.filter(a => a.upcoming).map(a => ({ ...a, course })))
    .sort((a, b) => a.due.localeCompare(b.due)).slice(0, 4)
  return <div className={"at aw2-teacher" + (visualFreeze ? " aw-freeze aw-freeze-teacher-home" : "")}>
    <Hero title={`Welcome, ${teacher}`} meta={courses[0]?.term ?? 'No assigned term'} asOf={as_of} checkpoint={request.data.checkpoint}><Checkpoint request={request} /></Hero>
    <WorkspaceMetrics items={[
      { label: 'Enrolled learners', value: new Set(roster.map(row => row.code)).size, detail: 'Across assigned courses' },
      { label: 'Needs attention', value: attentionCount('Needs attention'), detail: roster.length > 0 && roster.every(row => row.intelligence.severity === 0)
        ? 'Not enough evidence yet' : attentionCount('Watch') + ' under watch' },
      { label: 'Submissions received', value: (counts.submitted ?? 0) + (counts.late ?? 0), detail: `${counts.late ?? 0} submitted late` },
      { label: 'Awaiting marks', value: counts.awaiting ?? 0, detail: 'Submitted work' },
    ]} />
    <div className="aw2-teacher-grid">
      <Distribution assessments={courses.flatMap(course => course.assessments)} />
      <AttentionDistribution roster={roster} />
    </div>
    <Attention courses={courses} institution={institution} checkpoint={request.data.checkpoint} />
    <div className="at-split">
      <section className="at-panel"><h2>Your assigned courses</h2>
        {courses.length ? courses.map(course => <article className="at-course-link" key={course.id}>
          <h3><Link to={`${relation(institution, course.id)}?checkpoint=${request.data.checkpoint}`}>{course.title}</Link></h3>
          <p className="at-overline">{course.code} · Section {course.section}</p>
          <p>{course.term} · {course.class_size} enrolled students</p>
          <p>{due(course) ? `Next due · ${due(course).title} · ${day(due(course).due)}` : 'No upcoming assessment dates'}</p>
          <Link className="at-link" to={`${relation(institution, course.id)}?checkpoint=${request.data.checkpoint}`}>Open course workspace <span aria-hidden="true">↗</span></Link>
        </article>) : <p>No active teaching assignments.</p>}
      </section>
      <section className="at-panel"><h2>Upcoming assessments</h2>{upcoming.length
        ? <ul className="at-list">{upcoming.map(a => <li key={a.title}><strong>{a.title}</strong><time dateTime={a.due}>{day(a.due)}</time></li>)}</ul>
        : <p>No verified upcoming deadlines.</p>}</section>
    </div>
    <div className="at-split">
      {import.meta.env.VITE_EDUPULSE_AWARD_MANAGEMENT === '1' && request.data.checkpoint === request.data.active_checkpoint &&
        <AwardPending institution={institution} />}
      <section className="at-panel"><h2>Recent academic changes</h2><p>Grading observations in the seven days before the checkpoint.</p>
        {recent.length ? <ul className="at-list">{recent.map(r => <li key={r.student + r.assessment}>
          <span><strong>{r.student}</strong><br />{r.assessment} marked</span><time dateTime={r.graded_at}>{day(r.graded_at)}</time>
        </li>)}</ul> : <p>No grading observations in this period.</p>}</section>

    </div>
  </div>
}

function Distribution({ assessments }) {
  const available = assessments.filter(a => (a.counts.graded ?? 0) >= 3)
  const [selection, setSelection] = useState('')
  const a = available.find(a => a.title === selection) ?? available.at(-1)
  if (!a) return <section className="at-panel"><h2>Score distribution</h2><p>At least three marked results for one assessment are needed.</p></section>
  const bands = ['0–<25%', '25–<50%', '50–<75%', '75–100%'].map((band, i) => ({ band, count: a.distribution[i] }))
  return <section className="at-panel at-chart"><h2>Score distribution</h2>
    <label>Assessment<select value={a.title} onChange={e => setSelection(e.target.value)}>
      {available.map(item => <option key={item.title}>{item.title}</option>)}</select></label>
    <p>{a.counts.graded} marked results · Percentage of maximum mark</p>
    <div className="at-chart-frame" role="img" aria-label={bands.map(b => `${b.band}: ${b.count} students`).join('; ')}>
      <ResponsiveContainer width="100%" height="100%"><BarChart data={bands} margin={{ left: -20, right: 8, top: 8 }}>
        <CartesianGrid vertical={false} stroke="#d9ded8" /><XAxis dataKey="band" tick={{ fontSize: 11 }} />
        <YAxis allowDecimals={false} tick={{ fontSize: 11 }} /><Tooltip formatter={v => [v, 'Students']} />
        <Bar dataKey="count" fill="#146c60" radius={[4, 4, 0, 0]} isAnimationActive={false} />
      </BarChart></ResponsiveContainer>
    </div>
  </section>
}
function unfinishedWeight(assessments, code) {
  const weights = { future: 0, missing: 0, unresolved: 0 }
  for (const assessment of assessments) {
    const row = assessment.students.find(student => student.code === code)
    if (!row || (row.publication === 'released' && row.coverage === 'confirmed')) continue
    const bucket = row.state === 'not_yet_due' ? 'future' : row.state === 'missing' ? 'missing' : 'unresolved'
    weights[bucket] += Number(assessment.weight)
  }
  return weights
}

function Roster({ learners, assessments, institution, offering, checkpoint }) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [sort, setSort] = useState('name')
  const [params] = useSearchParams()
  const [attention, setAttention] = useState(params.get("attention") === "concerns" ? "concerns" : "")
  const rows = useMemo(() => learners.filter(row =>
    `${row.name} ${row.code}`.toLowerCase().includes(query.trim().toLowerCase()) &&
    (!filter || row.history_states.includes(filter) || row.state === filter) && (!attention || (attention === "concerns" ? row.intelligence.severity >= 2 : row.intelligence.level === attention))).sort((a, b) =>
    sort === 'standing' ? (b.intelligence.standing.performance ?? -1) - (a.intelligence.standing.performance ?? -1) :
    sort === 'attention' ? b.intelligence.severity - a.intelligence.severity :
    sort === 'quiz' ? (b.latest_quiz ?? -1) - (a.latest_quiz ?? -1) : a[sort].localeCompare(b[sort])), [learners, query, filter, sort, attention])
  return <section className="at-panel"><h2>Student roster</h2>
    <div className="at-controls">
      <label>Search students<input type="search" value={query} placeholder="Name or institutional ID" onChange={e => setQuery(e.target.value)} /></label>
      <label>Submission filter<select value={filter} onChange={e => setFilter(e.target.value)}><option value="">All states</option>{Object.entries(states).map(([key, title]) => <option key={key} value={key}>{title}</option>)}</select></label>
      <label>Attention filter<select value={attention} onChange={e => setAttention(e.target.value)}><option value="">All levels</option><option value="concerns">Supported concerns</option>
        {['Needs attention', 'Watch', 'On track', 'Not enough evidence yet'].map(level => <option key={level}>{level}</option>)}</select></label>
      <label>Sort by<select value={sort} onChange={e => setSort(e.target.value)}><option value="name">Name</option><option value="code">Institutional ID</option><option value="quiz">Latest quiz score</option><option value="standing">Weighted standing</option><option value="attention">Attention level</option></select></label>
    </div>
    <p role="status">{rows.length} of {learners.length} students</p>
    <p>Standing uses released grades and canonical assessment weights. Quiz change compares the last two marked quizzes on the same scale.</p>
    {rows.length ? <div className="at-scroll"><table className="at-table aw2-academic-table">
      <thead><tr><th>Student</th><th>Latest submission</th><th>Weighted standing</th><th>Quiz change</th><th>Attention</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.code}><th scope="row"><Link to={reportLink(institution, offering, row.code, checkpoint, "roster")}>{row.name}</Link><small>{row.code}</small></th>
        <td data-label="Latest submission"><Status value={row.state} /><small>{row.latest ?? 'No assessment observed'}</small></td>
        <td data-label="Weighted standing" className="aw2-number"><Standing data={row.intelligence.standing} unfinished={unfinishedWeight(assessments, row.code)} /></td>
        <td data-label="Quiz change">{row.trend == null ? 'Insufficient evidence' : `${row.trend > 0 ? '+' : ''}${row.trend} pp`}</td>
        <td data-label="Attention"><AttentionLevel level={row.intelligence.level} />
          {row.intelligence.signals.length > 0 && <small>{row.intelligence.signals[0].reason}</small>}
          {!row.intelligence.trend_evaluable && <small>Trend unavailable · {row.intelligence.quiz_sample} released quizzes</small>}
        </td>
      </tr>)}</tbody></table></div> : <p>No matching students.</p>}
  </section>
}
function Assessments({ assessments, paperAvailable, openPaper }) {
  return <section className="at-panel"><h2>Assessments</h2><p>Open an assessment for its student submission breakdown.</p>
    {assessments.map(a => <details className="at-assessment" key={a.definition_id ?? a.title}>
      <summary><span><strong>{a.title}</strong><small>{a.category.replace('_', ' ')} · Due {day(a.due)} UTC · {Number(a.maximum)} marks · {Number(a.weight)}% weight</small></span>      <span className="aw2-assessment-summary"><span className="at-status">{a.upcoming ? 'Upcoming' : `${a.counts.graded} graded`}</span>
        {!a.upcoming && <small>{(a.counts.submitted ?? 0) + (a.counts.late ?? 0)} submitted · {a.counts.missing ?? 0} missing</small>}</span></summary>
      {(a.paper_revision || a.paper_import_status) && import.meta.env.VITE_EDUPULSE_AWARD_PAPER === '1' &&
        <div className="ap-assessment"><p>{a.paper_revision ? 'Paper-based assessment · totals only' : 'Paper-based assessment · simulated teacher-entered marks'}</p>
          {paperAvailable && !a.upcoming && a.paper_revision
            ? <button type="button" className="ed-button" onClick={() => openPaper(a)}>Paper marks</button>
            : <><button type="button" className="ed-button" disabled>Paper marks</button>
                <p>{!paperAvailable ? 'Historical checkpoint previews are read-only.'
                  : a.upcoming ? 'The examination is outside the active academic cutoff.'
                  : 'No approved import configuration. Existing academic evidence is protected.'}</p></>}</div>}
      <MetricStrip values={Object.entries(metricNames).filter(([k]) => a.counts[k]).map(([k, v]) => [v, a.counts[k]])} />
      <div className="at-scroll"><table className="at-table aw2-academic-table">
        <thead><tr><th>Student</th><th>Submission</th><th>Mark</th><th>Publication</th></tr></thead>
        <tbody>{a.students.map(r => <tr key={r.code}><th scope="row">{r.name}<small>{r.code}</small></th>
          <td data-label="Submission"><Status value={r.state} /></td><td data-label="Mark">{score(r.score, a.maximum)}</td>
          <td data-label="Publication">{({ released: 'Released', withheld: 'Withheld', unreleased: 'Unreleased' })[r.publication] ?? 'No grade'}</td>
        </tr>)}</tbody>
      </table></div>
    </details>)}
  </section>
}
function Audit({ course, asOf, institution, checkpoint }) {
  const [open, setOpen] = useState(false)
  const [raw, setRaw] = useState(null)
  const [rawError, setRawError] = useState(false)
  const audit = course.audit
  useEffect(() => {
    if (!open) return
    const abort = new AbortController()
    api.get(`${relation(institution, course.id)}/award-evidence/`, { signal: abort.signal, params: { checkpoint } })
      .then(({ data }) => { if (!abort.signal.aborted) setRaw(data.rows) })
      .catch(() => { if (!abort.signal.aborted) setRawError(true) })
    return () => abort.abort()
  }, [open, course.id, institution, checkpoint])
  return <details className="at-panel at-audit">
    <summary>Source and audit</summary><SyncAudit sync={audit.sync} />
    <dl><dt>Source</dt><dd>{audit.source}</dd><dt>Academic cutoff</dt><dd>{new Date(asOf).toISOString()}</dd>
      <dt>Observations</dt><dd>{audit.observations}</dd><dt>Publication evidence</dt><dd>{audit.released} released · {audit.withheld} withheld</dd>
      <dt>Coverage</dt><dd>{audit.confirmed_missing} confirmed missing · {audit.coverage_unknown} unknown coverage</dd>
      {audit.has_paper_marks && <><dt>Paper assessment</dt><dd>Simulated teacher-entered marks</dd></>}
    </dl>
    <p>Academic dates follow the synthetic semester. Import and publication times are recorded separately.</p>
    <details onToggle={event => setOpen(event.currentTarget.open)}><summary>Raw observation evidence</summary>
      {rawError ? <p role="alert">Source evidence unavailable.</p> : raw ? <ul className="at-raw">{raw.map((row, index) =>
                <li key={index}>{row.assessment} · {row.observed_at} · {row.coverage} coverage · {score(row.score, row.maximum)} · {row.state}
          {row.paper && <details><summary>Paper examination provenance</summary><PaperProvenance paper={row.paper} /></details>}</li>)}</ul> : <p role="status">Loading source evidence…</p>}
    </details>
  </details>
}
export function AwardTeacherCourse({ institution, offering }) {
  const request = useTeacher(institution, offering)
  const [params] = useSearchParams()
  const [view, setView] = useState(params.get('view') === 'Roster' ? 'Roster' : 'Overview')
  const [paper, setPaper] = useState(null)
  const [paperChanged, setPaperChanged] = useState(false)
  if (!request.data) return <Load request={request} />
  const [course] = request.data.courses
  const next = due(course)
  return <div className="at aw2-teacher">
    <Link className="at-link" to={`/institutions/${institution}?checkpoint=${request.data.checkpoint}`}>← Teaching dashboard</Link>
    <Hero title={course.title} meta={`${course.code} · Section ${course.section} · ${course.term}`} asOf={request.data.as_of} checkpoint={request.data.checkpoint}><Checkpoint request={request} /></Hero>
    <nav aria-label="Course views" className="at-tabs aw2-section-links">{['Overview', 'Roster', 'Assessments'].map(label =>
      <button key={label} type="button" aria-pressed={view === label} onClick={() => setView(label)}>{label}</button>)}</nav>
    {view === 'Overview' && <>
      <WorkspaceMetrics items={[
        { label: 'Enrolled students', value: course.class_size, detail: 'Active at this checkpoint' },
        { label: 'Marked results', value: course.workload.graded ?? 0, detail: 'Across course assessments' },
        { label: 'Next deadline', value: next ? day(next.due) : 'Unavailable', detail: next?.title ?? 'No verified deadline' },
      ]} />
      <div className="at-split"><Distribution assessments={course.assessments} />
        <section className="at-panel"><h2>Assessment workload</h2><p>{next ? `Next due · ${next.title}` : 'No verified upcoming deadlines.'}</p>
          <MetricStrip values={Object.entries(metricNames).filter(([key]) => key !== 'graded').map(([key, label]) => [label, course.workload[key] ?? 0])} />
        </section></div>
    </>}
    {view === 'Roster' && <Roster learners={course.roster} assessments={course.assessments} institution={institution} offering={offering} checkpoint={request.data.checkpoint} />}
        {view === 'Assessments' && <Assessments assessments={course.assessments}
      paperAvailable={request.data.checkpoint === request.data.active_checkpoint} openPaper={setPaper} />}
    {paper && <AwardPaperMarks institution={institution} offering={offering} revision={paper.paper_revision}
      title={paper.title} checkpoint={request.data.checkpoint}
      updated={() => setPaperChanged(true)} close={() => { setPaper(null); if (paperChanged) request.retry(); setPaperChanged(false) }} />}
    <Audit key={request.data.checkpoint} course={course} asOf={request.data.as_of} institution={institution} checkpoint={request.data.checkpoint} />
    {import.meta.env.VITE_EDUPULSE_MANAGED_MOODLE_IMPORT === '1' && view === 'Assessments' &&
      <ManagedCourseGrades institution={institution} offering={offering} />}
  </div>
}
import ManagedCourseGrades from './ManagedCourseGrades'
