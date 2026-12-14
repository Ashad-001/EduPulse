import { academicCheckpointTime } from './awardCheckpoint.mjs'
import { AwardFollowUp, SyncAudit } from './AwardSync'
import { PaperProvenance } from './AwardPaperMarks.jsx'
import { AwardSupport } from './AwardSupport'
import { AwardManagement } from './AwardManagement.jsx'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { AttentionLevel, Checkpoint, Load, MetricStrip, Signal, Status, day, percent, score, useTeacher } from './AwardTeacher'
import { WorkspaceMetrics, WorkspaceSectionLinks } from './AwardWorkspaceV2'
import './award-report.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const mobilePolish = import.meta.env.VITE_EDUPULSE_AWARD_MOBILE_POLISH === "1"

const weights = { future: 'Future work', submitted_unresolved: 'Submitted, no released mark',
  missing: 'Confirmed missing', excused: 'Excused', unknown: 'Unknown' }
const publication = { released: 'Released', withheld: 'Withheld · teacher only', unreleased: 'Recorded · unreleased' }
const typeName = type => ({ final_exam: 'Final exam', midterm: 'Midterm' })[type] ?? type

function Performance({ timeline }) {
  const grades = timeline.filter(row => row.percent != null).map((row, index) => ({
    ...row, label: row.category === "midterm" ? "Midterm" : row.category === "assignment" ? "Assign. " + row.title.split(" ").at(-1) : row.category === "quiz" ? "Quiz " + row.title.split(" ").at(-1) : "#" + (index + 1), score_pct: Number(row.percent.toFixed(1)),
    average_pct: row.class_mean == null ? null : Number(row.class_mean.toFixed(1)),
  }))
  return <section className="at-panel" id="performance"><h2>Performance on released work</h2>
    {grades.length ? <>
      <p>{grades.length} released marks · Percentage of each assessment’s maximum. Class means require eight released, confirmed marks from the same assessment.</p>
      <div className="ar-chart" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%"><BarChart data={grades} margin={{ left: -12, right: 8, top: 5 }}>
          <CartesianGrid vertical={false} stroke="#d9ded8" /><XAxis dataKey="label" tick={{ fontSize: 11 }} stroke="#50615d" tickLine={false} />
          <YAxis domain={[0, 100]} tickFormatter={n => `${n}%`} tick={{ fontSize: 11 }} />
          <Tooltip labelFormatter={(_, items) => items?.[0]?.payload.title}
            formatter={(value, name) => [`${value}%`, name]} />
          <Legend formatter={label => <span className="aw2-legend-label">{label}</span>} /><Bar dataKey="score_pct" name="Learner" fill="#146c60" radius={[4,4,0,0]} isAnimationActive={false} />
          <Bar dataKey="average_pct" name="Class mean" fill="#96a9a0" radius={[4,4,0,0]} isAnimationActive={false} />
        </BarChart></ResponsiveContainer>
      </div>
      <ul className="ar-chart-key">{grades.map(row => <li key={row.title}><strong>{row.title}</strong>
        <span>{percent(row.score_pct)} learner · {row.average_pct == null ? 'class mean unavailable'
          : `${percent(row.average_pct)} class mean (n=${row.class_sample})`}</span></li>)}</ul>
      <p>These are separate assessments. Comparable quiz trends use the stricter three-quiz rule.</p>
    </> : <p>No released marks at this checkpoint.</p>}
  </section>
}

function Timeline({ timeline }) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [order, setOrder] = useState('oldest')
  const visible = timeline.filter(row => row.title.toLowerCase().includes(query.trim().toLowerCase()) &&
    (!filter || row.state === filter || row.publication === filter))
  if (order === "newest") visible.reverse()
  return <section className="at-panel" id="timeline">
    <header className="aw2-table-tools"><h2>Semester timeline</h2>
      <label>Search assessments<input type="search" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label>Filter timeline<select value={filter} onChange={event => setFilter(event.target.value)}>
        <option value="">All states</option><option value="released">Released</option><option value="withheld">Withheld</option>
        <option value="late">Submitted late</option><option value="missing">Confirmed missing</option>
        <option value="not_yet_due">Not yet due</option><option value="unknown">Unknown</option>
      </select></label>
      <label>Deadline order<select value={order} onChange={event => setOrder(event.target.value)}>
        <option value="oldest">Earliest first</option><option value="newest">Latest first</option>
      </select></label>
    </header>
    <p>Sorted by verified academic deadline. A separate sitting date is unavailable.</p>
    {(query || filter) && <p role="status">{visible.length} of {timeline.length} assessments</p>}
    <div className="at-scroll"><table className="at-table ar-timeline">
      <thead><tr><th>Assessment</th><th>Academic dates</th><th>Mark and weight</th><th>Submission and release</th></tr></thead>
      <tbody>{visible.map(row => <tr key={row.title}><th scope="row">{row.title}<small>{typeName(row.category)}</small>
                {row.source === 'teacher_entered_paper_csv' && <small>Paper examination · teacher-entered CSV · totals only</small>}
        {row.source === 'simulated_teacher_paper_marks' && <small>Paper assessment · simulated teacher-entered marks
          {row.question_count === 0 && ' · totals only. Question-level evidence unavailable.'}</small>}</th>
        <td data-label="Academic dates">Due {day(row.due)} UTC
          {row.submitted && <small>Submitted {day(row.submitted)}</small>}
          {row.graded && <small>Marked {day(row.graded)}</small>}
          {row.academic_release && <small>Effective release {day(row.academic_release)}</small>}</td>
        <td data-label="Mark and weight"><strong>{score(row.score, row.maximum)}</strong><small>{Number(row.weight)}% course weight
          {row.score == null && ` · ${Number(row.maximum)} marks available`}</small></td>
        <td data-label="Submission and release"><Status value={row.state} /><small>{publication[row.publication] ?? 'No grade recorded at checkpoint'}</small></td>
      </tr>)}{visible.length === 0 && <tr><td colSpan={4}>No assessments match these filters.</td></tr>}</tbody>
    </table></div>
  </section>
}

function Behavior({ data }) {
  return <section className="at-panel" id="submissions"><h2>Submission behavior</h2>
    <MetricStrip values={[[ 'Eligible submissions', data.eligible ], ['On-time rate', percent(data.on_time_rate)],
      ['Late', data.late ?? 0], ['Confirmed missing', data.missing ?? 0]]} />
    <p>On-time rate is on-time submissions divided by eligible, timestamped submissions to due assessments.
      Confirmed coverage: {data.confirmed} of {data.past_expected ?? 0} expected due items.
      Excused and future work are outside that denominator. Submission and grading are separate states.</p>
    {data.details.length > 0 && <ul className="at-list">{data.details.map(row => <li key={row.title}>
      <span><strong>{row.title}</strong> · <Status value={row.state} /></span><time dateTime={row.due}>{day(row.due)}</time>
    </li>)}</ul>}
  </section>
}

function Skills({ signals }) {
  return <section className="at-panel" id="skills"><h2>Skill evidence</h2>
    {signals.length ? signals.map(item => <Signal key={item.reason} signal={item} />)
      : <p>No skill indicator meets the threshold at this checkpoint.</p>}
    <p>At least three reconciled tagged questions across two assessments are required. Totals-only paper marks supply no question evidence.</p>
  </section>
}

function Projection({ report }) {
  const standing = report.learner.intelligence.standing
  const result = report.projection
  const earned = standing.performance == null ? null : standing.performance * standing.graded_weight / 100
  return <section className="at-panel" id="standing"><h2>Standing and projection</h2>
    <p>{earned == null ? 'No released graded weight is available.' :
      `${earned.toFixed(2)} weighted points ÷ ${standing.graded_weight}% graded weight × 100 = ${percent(standing.performance)} on released graded work.`}</p>
    <details className="at-signal"><summary>Projection assumptions and unresolved weight</summary>
      <dl className="ar-breakdown">{Object.entries(weights).map(([key, label]) =>
        <div key={key}><dt>{label}</dt><dd>{report.unresolved[key]}%</dd></div>)}</dl>
      {result ? <p><strong>{percent(result.outcome)} conditional course outcome.</strong> Add {result.graded_points.toFixed(2)} earned points to
        {' '}{report.unresolved.future}% future weight earning {percent(standing.performance)}. This assumes all listed future work remains eligible.</p>
        : <p>{report.projection_blocked
          ? 'Projection unavailable. Unresolved course weight includes work whose eligibility or treatment is unverified.'
          : 'Projection unavailable. Three released grades and at least 30% graded weight are required.'}</p>}
      <p>60% is the demonstration benchmark. The official pass mark is unavailable.</p>
    </details>
  </section>
}

function ReportAudit({ audit, asOf }) {
  return <details className="at-panel at-audit" id="report-audit"><summary>Source and audit</summary>
    <SyncAudit sync={audit.sync} /><p>{audit.source}. Academic checkpoint {new Date(asOf).toISOString()}.</p>
    <p>Actual receipt recorded {new Date(audit.imported_at).toISOString()}. Actual ledger writes are distinct from effective academic release dates.</p>
    {audit.observations.length ? <ul className="at-list ar-audit-list">{audit.observations.map(row =>
      <li key={row.reference}><span><strong>{row.assessment}</strong><br />{row.reference}<br />
        Observed {row.observed} · {row.coverage} coverage
        {row.release_recorded && <><br />Release recorded {new Date(row.release_recorded).toISOString()}</>}</span>{row.paper && <details><summary>Paper examination provenance</summary><PaperProvenance paper={row.paper} /></details>}</li>)}</ul>
      : <p>No linked observations available at this checkpoint.</p>}
  </details>
}

function ReportSectionMenu({ sections }) {
  function choose(event, id) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    const target = document.getElementById(id)
    if (!target) return
    event.currentTarget.closest('details').open = false
    target.tabIndex = -1
    target.focus({ preventScroll: true })
  }

  function dismiss(event) {
    if (event.key !== 'Escape' || !event.currentTarget.open) return
    event.preventDefault()
    event.currentTarget.open = false
    event.currentTarget.querySelector('summary').focus()
  }

  return <details className="ar-section-menu" onKeyDown={dismiss}>
    <summary>Jump to a section</summary>
    <nav aria-label="Report sections">
      {sections.map(([id, label]) => <a key={id} href={'#' + id} onClick={event => choose(event, id)}>{label}</a>)}
    </nav>
  </details>
}

export default function AwardStudentReport() {
  const { institutionId, offeringId, learnerCode } = useParams()
  const [params] = useSearchParams()
  const request = useTeacher(institutionId, offeringId, learnerCode)
  const backParams = new URLSearchParams(params.get('checkpoint') ? { checkpoint: params.get('checkpoint') } : {})
  const dashboard = params.get('from') === 'dashboard'
  if (!dashboard) backParams.set('view', 'Roster')
  const back = `/institutions/${institutionId}${dashboard ? '' : `/offerings/${offeringId}` }?${backParams}`
  if (!request.data) return <div className="at"><Link to={back}>← Back to {dashboard ? 'dashboard' : 'roster'}</Link><Load request={request} /></div>
  const { report, as_of, checkpoint, active_checkpoint, support_available } = request.data
  const { learner, course } = report
  const reportPath = '/institutions/' + institutionId + '/offerings/' + offeringId + '/award-teacher/students/' + encodeURIComponent(learnerCode) + '/'
  const management = import.meta.env.VITE_EDUPULSE_AWARD_MANAGEMENT === '1'
  const intel = learner.intelligence
  const concerns = intel.signals.filter(signal => signal.level !== 'On track')
  const positive = intel.signals.filter(signal => signal.level === 'On track')
  const skills = intel.signals.filter(signal => signal.question_evidence)
  const performanceLink = ['performance', 'Performance']
  const sections = [
    ...(support_available ? [['academic-summary', 'Summary']] : []),
    ...(visualFreeze ? [performanceLink] : []),
    ...(management ? [['support-management', 'Teacher support']] : []),
    ...(report.follow_up ? [['follow-up', 'Follow-up']] : []),
    ...(!visualFreeze ? [performanceLink] : []),
    ['timeline', 'Timeline'], ['submissions', 'Submissions'], ['skills', 'Skills'],
    ['standing', 'Projection'], ['report-audit', 'Audit'],
  ]
  const analytics = (
    <div className="aw2-analytics">
      <section className="at-panel at-attention ar-concerns"><h2>{concerns.length ? 'Why this learner needs attention' : 'Attention assessment'}</h2>
        <p>{intel.trend_evaluable ? 'Comparable quiz trend evaluated.' :
          `Not enough comparable evidence for a sustained trend. ${intel.quiz_sample} released ${intel.quiz_sample === 1 ? 'quiz' : 'quizzes'} at this checkpoint.`}</p>
        {concerns.length ? concerns.map((signal, i) => <Signal key={i} signal={signal} />) :
          <p>{intel.level === 'Not enough evidence yet' ? 'Not enough evidence for an overall attention assessment.' : 'No concern meets the current evidence thresholds.'}</p>}
        <h3>Positive evidence</h3>
        {positive.length ? positive.map((signal, i) => <Signal key={i} signal={signal} />) :
          <p>No positive indicator meets the current threshold.</p>}
      </section>
      <Performance timeline={report.timeline} />
    </div>
  )
  return <article className={"at ar aw2-report" + (mobilePolish ? " ar-mobile-polish" : "") + (visualFreeze ? " aw-freeze" : "")}>
    <header className="aw2-report-header">
      <div><Link className="at-link" to={back}>← Back to {dashboard ? 'dashboard' : 'roster'}</Link>
        <h1>{learner.name}</h1>
        <p>{learner.code} · {course.title} ({course.code}) · {course.term}</p>
      </div>
      <div className="aw2-report-context">
        <span className="at-checkpoint"><b>{({ week_2: 'Week 2', week_6: 'Week 6', midterm: 'Midterm' })[checkpoint] ?? checkpoint} checkpoint</b> · {visualFreeze ? academicCheckpointTime(as_of) : day(as_of) + ' UTC'}</span>
        <Checkpoint request={request} />
      </div>
    </header>
    <WorkspaceMetrics items={[
      { label: 'Attention', value: <AttentionLevel level={intel.level} />, detail: 'At selected checkpoint' },
      { label: 'Weighted standing', value: percent(intel.standing.performance), detail: 'On released graded work' },
      { label: 'Released graded weight', value: `${intel.standing.graded_weight}%`, detail: 'Of course assessment weight' },
      { label: 'Conditional outcome', value: report.projection ? percent(report.projection.outcome) : 'Unavailable',
        detail: report.projection ? 'If eligible work earns the same rate' : 'See projection assumptions' },
    ]} />
    <WorkspaceSectionLinks sections={sections} />
    {mobilePolish && <ReportSectionMenu sections={sections} />}
    {support_available && <AwardSupport key={institutionId + '/' + offeringId + '/' + learnerCode + '/' + checkpoint}
      path={reportPath}
      checkpoint={checkpoint} active={active_checkpoint} learner={learner.name} course={course.title} />}
    {visualFreeze && analytics}
    {management && <AwardManagement key={reportPath + checkpoint} path={reportPath} checkpoint={checkpoint} />}
    {report.follow_up && <AwardFollowUp items={report.follow_up} />}
    {!visualFreeze && analytics}
    <Timeline timeline={report.timeline} />
    <Behavior data={report.behavior} />
    <Skills signals={skills} />
    <Projection report={report} />
    <ReportAudit audit={report.audit} asOf={as_of} />
  </article>
}
