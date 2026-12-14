import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { WorkspaceMetrics, WorkspaceSectionLinks } from '../components/award/AwardWorkspaceV2'
import { DateValue, InstitutionState } from '../components/institutions/InstitutionUI'
import ManagedCourseGrades from '../components/award/ManagedCourseGrades'
import useInstitutions from '../context/InstitutionContext'
import api from '../services/api'
import { observeAcademicEvidence } from '../services/teacherEvidenceRefresh'
import TeacherSupport from './TeacherSupport'
import '../components/institutions/v3-teacher.css'

export function useTeacherAcademics(path, institution, revision = 0) {
  const [result, setResult] = useState(null)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    if (!path) return
    let current
    const load = () => {
      if (document.hidden) return
      current?.abort()
      const controller = new AbortController()
      current = controller
      api.get(path, { signal: controller.signal }).then(({ data }) => {
        if (!controller.signal.aborted) setResult({ path, data })
      }).catch(() => {
        if (!controller.signal.aborted) setResult({ path, error: true })
      })
    }
    load()
    window.addEventListener('focus', load)
    document.addEventListener('visibilitychange', load)
    const unsubscribe = observeAcademicEvidence(institution, load)
    const timer = setInterval(load, 30000)
    return () => {
      current?.abort()
      clearInterval(timer)
      window.removeEventListener('focus', load)
      document.removeEventListener('visibilitychange', load)
      unsubscribe()
    }
  }, [path, institution, retry, revision])
  return [result?.path === path ? result : null, () => setRetry(n => n + 1)]
}

function Data({ state, retry, children }) {
  if (!state) return <InstitutionState title="Loading academic evidence" loading />
  if (state.error) return <InstitutionState title="Teacher workspace unavailable" onRetry={retry}>
    Choose an active teaching assignment and check your access.
  </InstitutionState>
  return children(state.data)
}

const count = n => n ?? 'Unavailable'
const pct = n => n == null ? 'Unavailable' : n + '%'
const comparisonPercent = n => n == null ? 'Unavailable' : Number(n).toFixed(2) + '%'
const comparisonStatus = { improved: 'Subsequent improvement', deteriorated: 'Subsequent decline',
  no_meaningful_change: 'No material observed change', insufficient: 'Insufficient comparable evidence' }

function ComparisonPoints({ title, points }) {
  return <div><h4>{title} · {points.length}</h4>
    {points.length ? <ul className="v3t-list">{points.map(point => <li key={point.revision_id}>
      <a href={'#grade-' + point.revision_id}>{point.assessment}</a>
      <small>{point.score}/{point.maximum} · <DateValue value={point.submitted_at} /> · Revision {point.revision_id}</small>
    </li>)}</ul> : <p className="v3t-empty">No eligible observations</p>}
  </div>
}
const meta = course => [course.code, 'Section ' + course.section, course.term].join(' · ')
const courseUrl = (root, id) => root + '/offerings/' + id
const baseUrl = id => '/institutions/' + id + '/teacher-academics/'
const names = { decline: 'Declining performance', improvement: 'Improvement', recovery: 'Recovery', consistent_strength: 'Consistent strength',
  sustained_below_benchmark: 'Sustained below benchmark', midterm_below_benchmark: 'Midterm below benchmark',
  midterm_relative: 'Midterm cohort context', confirmed_missing: 'Confirmed missing work', repeated_lateness: 'Repeated lateness',
  skill_gap: 'Verified skill gap', skill_strength: 'Verified skill strength' }
const positives = new Set(['improvement', 'recovery', 'consistent_strength', 'skill_strength'])
const categoryLabel = value => value.replaceAll('_', ' ')
const observationAnchor = row => (row.reference_type === 'moodle_observation' ? 'moodle-observation-' : 'attempt-') + row.id
const submissionReference = row => ['attempt', 'moodle_observation'].includes(row.reference_type)
const evidenceLink = (root, point) => submissionReference(point)
  ? root + '#' + observationAnchor(point) : root + '?assessment=' + point.id + '#learner-evidence'

function Header({ label, title, detail, action }) {
  return <header className="v3t-header"><div><p>{label}</p><h1>{title}</h1><p>{detail}</p></div>{action}</header>
}

function Panel({ title, children, id }) {
  return <section id={id} className="ed-card v3t-panel"><h2>{title}</h2>{children}</section>
}

function Briefing({ briefing, endpoint, attentionTarget }) {
  const [answer, setAnswer] = useState(null)
  const [busy, setBusy] = useState(false)
  const unseen = briefing.enrolments - briefing.evaluated
  const coverage = Object.entries(briefing.rule_coverage ?? {})
  const anyConcernEligible = coverage.some(([kind, row]) => !positives.has(kind) && kind !== 'midterm_relative' && row.eligible)
  const anyPositiveEligible = coverage.some(([kind, row]) => positives.has(kind) && row.eligible)
  const model = answer?.version === briefing.version ? answer : null
  async function explain() {
    setBusy(true)
    try {
      const { data } = await api.post(endpoint + 'explain/', {})
      setAnswer(data)
    } catch (error) {
      setAnswer({ version: briefing.version,
        error: error.response?.status === 409 ? 'The evidence changed. Run the explanation again after the briefing refreshes.'
          : 'An explanation is unavailable. The current academic briefing remains available.' })
    } finally { setBusy(false) }
  }
  return <section className="ed-card v3t-panel v3t-briefing" aria-labelledby="v3t-brief-title">
    <header>
      <div><h2 id="v3t-brief-title">Academic briefing</h2>
        <p>{!anyConcernEligible ? 'Insufficient evidence to evaluate academic concerns.'
          : briefing.attention ? <><strong>{briefing.attention} {briefing.attention === 1 ? 'enrolment' : 'enrolments'} with academic concerns.</strong>{' '}<a href={attentionTarget}>Review attention</a></>
            : 'No supported concern detected in evaluated evidence.'}</p></div>
      <button className="ed-button" type="button" onClick={explain} disabled={busy}>{busy ? 'Preparing explanation…' : 'Explain briefing with AI'}</button>
    </header>
    <div className="v3t-brief-grid">
      <div><h3>Evidence coverage</h3><p>{briefing.evaluated} of {briefing.enrolments} enrolments eligible for at least one advisory rule · {briefing.verified_results} released marks</p>
        {unseen > 0 && <small>{unseen} without enough evidence for any advisory rule</small>}</div>
      <div><h3>Positive patterns</h3><p>{!anyPositiveEligible ? 'Not enough evidence' : briefing.positive + ' enrolments with a positive signal'}</p>
        {Object.entries(briefing.patterns).filter(([kind]) => positives.has(kind)).map(([kind, count]) => <small key={kind}>{names[kind]} · {count}</small>)}</div>
      <div><h3>Class performance</h3><p>{briefing.performance.length === 1 ? pct(briefing.performance[0].average.percent) + ' assessment mean'
        : briefing.performance.length ? briefing.performance.length + ' courses with an assessment mean' : 'Mean unavailable'}</p>
        {briefing.performance.length === 1 && <small>Unweighted · {briefing.performance[0].average.assessments} eligible assessments</small>}</div>
      <div><h3>Teacher support</h3><p>{briefing.support ? briefing.support.active + ' active plans · ' + briefing.support.follow_up_due + ' follow-ups due' : 'Support summary unavailable'}</p></div>
    </div>
    <details><summary>Evidence coverage by rule</summary>
      <div className="v3t-coverage-scroll" tabIndex={0} role="region" aria-label="Evidence coverage by rule">
        <table className="v3t-coverage">
          <thead><tr><th scope="col">Rule</th><th scope="col">Eligible</th><th scope="col">Finding</th><th scope="col">No finding</th><th scope="col">Insufficient</th></tr></thead>
          <tbody>{coverage.map(([kind, row]) => <tr key={kind}><th scope="row">{names[kind]}</th>
            <td>{row.eligible}</td><td>{row.signal}</td><td>{row.no_signal}</td><td>{row.insufficient}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </details>
    {model?.error && <p role="status">{model.error}</p>}
    {model && !model.error && <div className="v3t-guidance" role="status">
      <strong>{model.source === 'local_model' ? 'Validated local AI' : 'Evidence-based explanation'}</strong>
      <p>{model.lead}</p><ul>{model.claims.map(claim => <li key={claim}>{claim}</li>)}</ul>
      <p>{model.action}</p><p className="v3t-muted">{model.limitation}</p>
    </div>}
  </section>
}

function LearnerLink({ root, row, plan = false }) {
  const target = courseUrl(root, row.offering) + '/learners/' + row.learner.id
  return <Link to={plan ? target + '?plan=' + row.id + '#learner-support' : target}>{row.learner.name}</Link>
}

const planStates = { planned: 'Planned', active: 'Active', further_support: 'Further support', follow_up_due: 'Follow-up due' }

function FollowUps({ root, rows }) {
  return rows.length ? <ul className="v3t-list v3t-followups">{rows.map(row => <li key={row.id}>
    <div><LearnerLink root={root} row={row} plan /><small>{row.course}</small></div>
    <div><span className="v3t-chip">{planStates[row.state]}</span>
      <small>{row.follow_up_on ? <DateValue value={row.follow_up_on} dateOnly /> : 'No follow-up date'}</small></div>
  </li>)}</ul> : <p className="v3t-empty">No open plans or scheduled follow-ups.</p>
}

function CoursePerformance({ root, courses }) {
  const eligible = courses.filter(row => row.average)
  return <Panel title="Course performance">
    {eligible.length ? <ul className="v3t-list v3t-performance">{eligible.map(row => <li key={row.id}>
      <div><Link to={courseUrl(root, row.id)}>{row.title}</Link><small>{row.average.assessments} assessments with sufficient released marks</small></div>
      <div><meter value={row.average.percent} max="100" aria-label={row.title + ' assessment mean'} />
        <strong>{pct(row.average.percent)}</strong></div>
    </li>)}</ul> : <p className="v3t-empty">There are too few released results for a course comparison.</p>}
    {!!eligible.length && <p className="v3t-muted">Each value is an unweighted mean of eligible assessments within its own course.</p>}
    {courses.filter(row => !row.average).map(row => <p key={row.id} className="v3t-muted">{row.title} · Assessment mean unavailable</p>)}
  </Panel>
}

function Classes({ root, items }) {
  if (!items.length) return <p className="v3t-empty">No active teaching assignments match.</p>
  return <ul className="v3t-classes">{items.map(course => <li key={course.id}>
    <Link to={courseUrl(root, course.id)}><strong>{course.title}</strong><small>{meta(course)}</small></Link>
    <dl><div><dt>Enrolments</dt><dd>{course.enrolments}</dd></div>
      <div><dt>Released results</dt><dd>{course.verified_results}</dd></div>
      <div><dt>Assessment mean</dt><dd>{pct(course.average?.percent)}</dd></div></dl>
    <div className="v3t-tags">
      {course.attention > 0 && <span className="v3t-alert">{course.attention} to review</span>}
      {course.positive > 0 && <span>{course.positive} with positive signals</span>}
      {course.not_evaluated > 0 && <span className="v3t-muted">{course.not_evaluated} without enough evidence for any advisory rule</span>}
    </div>
    <small>{course.last_sync ? <>Moodle sync <DateValue value={course.last_sync} /></> : course.sources.join(' · ') || 'Source information unavailable'}</small>
  </li>)}</ul>
}

export function V3TeacherHome({ institution, directory = false }) {
  const [state, retry] = useTeacherAcademics(baseUrl(institution.id), institution.id)
  const [query, setQuery] = useState('')
  const [source, setSource] = useState('')
  const [page, setPage] = useState(1)
  const root = '/institutions/' + institution.id
  return <div className="v3t"><Data state={state} retry={retry}>{data => {
    const matches = data.courses.filter(row => (!source || row.sources.includes(source)) &&
      (row.title + ' ' + meta(row)).toLowerCase().includes(query.trim().toLowerCase()))
    const size = 12
    const resultPage = Math.min(page, Math.max(1, Math.ceil(matches.length / size)))
    const unevaluated = data.courses.reduce((n, row) => n + row.not_evaluated, 0)
    const concernEligible = Object.entries(data.briefing.rule_coverage).some(([kind, row]) =>
      !positives.has(kind) && kind !== 'midterm_relative' && row.eligible)
    return <>
      <Header label={institution.name} title={directory ? 'My courses' : 'Teaching dashboard'}
        detail={directory ? 'Find an assigned offering and open its academic evidence.' : 'Welcome, ' + data.teacher + '. Review released evidence across your assigned offerings.'}
        action={!directory && (import.meta.env.VITE_EDUPULSE_V3_ASSISTANT === '1'
          ? <Link className="ed-button ed-primary" to={root + '/academic-assistant'}>Ask Academic AI</Link>
          : <Link className="ed-button ed-primary" to={root + '/offerings'}>Open my courses</Link>)} />
      {directory ? <Panel title="Assigned offerings">
        <div className="v3t-tools"><label className="v3t-field">Find a course<input type="search" value={query} placeholder="Title, code or term"
          onChange={event => { setQuery(event.target.value); setPage(1) }} /></label>
          <label className="v3t-field">Evidence source<select value={source} onChange={event => { setSource(event.target.value); setPage(1) }}>
            <option value="">All sources</option>
            {[...new Set(data.courses.flatMap(row => row.sources))].sort().map(item => <option key={item}>{item}</option>)}
          </select></label></div>
        <Classes root={root} items={matches.slice((resultPage - 1) * size, resultPage * size)} />
        {matches.length > size && <nav className="v3t-tools" aria-label="Offering pages">
          <button className="ed-button" disabled={resultPage === 1} onClick={() => setPage(resultPage - 1)}>Previous</button>
          <span>Page {resultPage} of {Math.ceil(matches.length / size)}</span>
          <button className="ed-button" disabled={resultPage * size >= matches.length} onClick={() => setPage(resultPage + 1)}>Next</button>
        </nav>}
      </Panel> : <>
        <WorkspaceMetrics items={[
          { label: 'Assigned courses', value: data.courses.length, detail: data.courses.reduce((n, row) => n + row.verified_results, 0) + ' released results' },
          { label: 'Unique learners', value: data.learners, detail: data.enrolments + ' active enrolments' },
          { label: 'Enrolments with concerns', value: concernEligible ? data.briefing.attention : '—', detail: unevaluated + ' without enough evidence for any advisory rule' },
          { label: 'Follow-ups due', value: count(data.support?.follow_up_due), detail: data.support ? data.support.active + ' active support plans' : 'Support workflow disabled' },
        ]} />
        {data.briefing && <Briefing briefing={data.briefing} endpoint={baseUrl(institution.id)} attentionTarget="#dashboard-attention" />}
        <div className="v3t-columns"><Panel title="Academic concerns" id="dashboard-attention">
          {data.attention.length ? <div className="v3t-table-wrap"><table className="v3t-table">
            <caption className="ed-sr-only">Academic concerns with verified evidence</caption>
            <thead><tr><th scope="col">Learner</th><th scope="col">Course</th><th scope="col">Concern</th></tr></thead>
            <tbody>{data.attention.map(row => <tr key={row.learner.id + row.kind + row.evidence.join()}>
              <th scope="row"><LearnerLink root={root} row={row} /></th><td>{row.course}</td>
              <td className="v3t-alert-text">{names[row.kind]}</td>
            </tr>)}</tbody></table></div>
            : <p className="v3t-empty">{concernEligible ? 'No supported concern in evaluated evidence.' : 'Evidence is insufficient for concern rules.'}</p>}
          {data.attention_count > data.attention.length && <Link to={root + '/offerings'}>View remaining concerns by course</Link>}
        </Panel><Panel title="Open plans and follow-ups"><FollowUps root={root} rows={data.follow_ups} /></Panel></div>
        <div className="v3t-columns"><CoursePerformance root={root} courses={data.courses} /><Panel title="Positive signals">
          <ul className="v3t-list">{data.courses.map(row => <li key={row.id}>
            <Link to={courseUrl(root, row.id) + '?attention=positive#signals'}>{row.title}</Link>
            <span>{Object.entries(row.rule_coverage).some(([kind, value]) => positives.has(kind) && value.eligible)
              ? row.positive + ' enrolments with positive signals' : 'Evidence is insufficient for positive rules'}</span>
          </li>)}</ul>
          {!data.courses.length && <p className="v3t-empty">No active teaching assignments.</p>}
        </Panel></div>
        {data.courses.some(row => row.last_sync) && <details className="ed-card v3t-panel"><summary>Data sources and synchronization</summary>
          <Classes root={root} items={data.courses.filter(row => row.last_sync)} />
        </details>}
      </>}
    </>
  }}</Data></div>
}

function Signals({ rows, evaluated, root, support }) {
  return <Panel title="Attention and positive signals">
    {rows.length ? <ul className="v3t-list">{rows.map(row =>
      <li key={row.kind + (row.learner?.id ?? '') + row.evidence.join()}><div>
        <strong className={row.polarity === 'concern' ? 'v3t-alert-text' : ''}>{names[row.kind]}</strong>
        <p>{row.reason}</p><small>{row.polarity} · {row.policy?.label || 'Verified academic evidence'}</small>
        {!row.learner && row.assessments?.map(point => <p key={point.id}><Link to={evidenceLink('', point)}>{point.title}</Link></p>)}
        </div>{row.learner && <Link to={root + '/learners/' + row.learner.id}>{row.learner.name}</Link>}</li>)}</ul>
      : <p className="v3t-empty">{evaluated ? 'No advisory signal in the evaluated evidence.' : 'Evidence is insufficient for the advisory rules.'}</p>}
    {support}
    <p className="v3t-muted">Missing or late submissions and topic weaknesses require evidence beyond a numeric grade.</p>
  </Panel>
}

function AttentionCenter({ data, root, update, filters }) {
  const [query, setQuery] = useState(filters.attention_q)
  const positive = filters.attention_kind === 'positive'
  const descriptive = filters.attention_kind === 'descriptive'
  const { results, count, page, pages } = data.attention
  return <Panel title="Student attention center" id="signals">
    <form className="v3t-tools" onSubmit={event => { event.preventDefault(); update({ attention_q: query.trim(), attention_page: 1 }) }}>
      <label className="v3t-field">Find a learner in attention<input type="search" maxLength={100}
        value={query} onChange={event => setQuery(event.target.value)} /></label>
      <button className="ed-button" type="submit">Filter attention</button>
    </form>
    <div className="v3t-signal-switch" aria-label="Academic signal view" role="group">
      <button type="button" className="ed-button" aria-pressed={!positive && !descriptive}
        onClick={() => update({ attention_kind: 'concerns', attention_page: 1 })}>Concerns · {data.briefing.attention}</button>
      <button type="button" className="ed-button" aria-pressed={positive}
        onClick={() => update({ attention_kind: 'positive', attention_page: 1 })}>Positive signals · {data.briefing.positive} learners</button>
      <button type="button" className="ed-button" aria-pressed={descriptive}
        onClick={() => update({ attention_kind: 'descriptive', attention_page: 1 })}>Cohort context</button>
    </div>
    <h3>{descriptive ? 'Descriptive academic observations' : positive ? 'Positive academic signals' : 'Academic concerns'}</h3>
    {!results.length && <p className="v3t-empty">{!Object.entries(data.briefing.rule_coverage ?? {}).some(([kind, row]) =>
      row.eligible && (filters.attention_kind === 'descriptive' ? kind === 'midterm_relative'
        : filters.attention_kind === 'positive' ? positives.has(kind) : !positives.has(kind) && kind !== 'midterm_relative'))
      ? 'Evidence is insufficient for these rules.' : filters.attention_q ? 'No signals match this search.'
        : 'No matching finding in the evaluated evidence.'}</p>}
    <div className="v3t-attention-list">{results.map(row => {
      const learner = root + '/learners/' + row.learner.id
      return <article key={row.learner.id + ':' + row.kind + row.evidence.join()} className="v3t-attention-record">
        <header><div><h4><Link to={learner}>{row.learner.name}</Link></h4>
          <small>{row.learner.identifier || 'Institutional ID unavailable'}</small></div>
          <div className="v3t-tags"><span className={row.polarity === 'concern' ? 'v3t-alert' : 'v3t-chip'}>{names[row.kind]}</span></div></header>
        <p>{row.reason}</p>
        <ol className="v3t-evidence-points" aria-label="Supporting assessments">{row.assessments.map(point => <li key={point.id}>
          <Link to={evidenceLink(learner, point)}>{point.title}</Link>
          <strong>{submissionReference(point) ? categoryLabel(point.state) : pct(point.percent)}</strong>
          <small><DateValue value={point.assessed_on || point.due} dateOnly={!point.due} /></small>
        </li>)}</ol>
        <footer><div><p><strong>Suggested next action</strong> {row.action}</p>
          <small>{row.policy?.label || categoryLabel(row.category)} · {row.support
            ? <Link to={learner + '?plan=' + row.support.id + '#learner-support'}>{planStates[row.support.state]} support plan</Link>
            : data.support ? 'No open support plan' : 'Support status unavailable'}</small></div>
          <Link className="ed-button" to={learner}>Open learner report</Link></footer>
      </article>
    })}</div>
    {pages > 1 && <nav className="v3t-tools" aria-label="Attention pages">
      <button className="ed-button" disabled={page === 1} onClick={() => update({ attention_page: page - 1 })}>Previous</button>
      <span>Page {page} of {pages} · {count} signals</span>
      <button className="ed-button" disabled={page === pages} onClick={() => update({ attention_page: page + 1 })}>Next</button>
    </nav>}
    <small className="v3t-muted">Missing work, lateness and topic weaknesses need evidence beyond a numeric mark.</small>
  </Panel>
}

function Assessments({ analytics }) {
  return <Panel title="Assessment evidence" id="course-assessments">
    {!analytics.assessments.length && <p className="v3t-empty">No verified released grades.</p>}
    <ul className="v3t-assessments">{analytics.assessments.map(row => <li key={row.id}>
      <div><h3>{row.title}</h3><p>{row.numeric_n} of {row.roster_size} with numeric results · {row.average_percent == null ? 'Mean unavailable' : pct(row.average_percent) + ' mean'}</p>
        {row.distribution === null && <small className="v3t-muted">Too few released results for a distribution.</small>}</div>
      {row.distribution && <div className="v3t-bars" aria-label={row.title + ' score distribution'}>
        {row.distribution.map(bin => <div key={bin.band}><span>{bin.band}%</span>
          <meter min="0" max={row.numeric_n} value={bin.count} aria-label={bin.band + '% score band'}
            aria-valuetext={bin.count + ' of ' + row.numeric_n + ' released results'} /><b>{bin.count}</b></div>)}
      </div>}
    </li>)}</ul>
  </Panel>
}

function LearnerTrend({ data }) {
  const [selected, select] = useState(null)
  const series = data.comparable_series
  const active = series.find(item => item.id === selected) ?? series[0]
  if (!active) return null
  const points = active.points.map(row => ({ ...row,
    day: new Intl.DateTimeFormat('en', {month: 'short', day: 'numeric', timeZone: 'UTC'}).format(new Date(row.assessed_on)),
  }))
  return <Panel title="Comparable assessment performance">
    {series.length > 1 ? <label className="v3t-field">Assessment series<select value={active.id} onChange={event => select(Number(event.target.value))}>
      {series.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
    </select></label> : <p>{active.label}</p>}
    <div className="v3t-line" aria-hidden="true">
      <ResponsiveContainer width="100%" height={188}>
        <LineChart data={points} margin={{top: 12, right: 22, left: 4, bottom: 0}}>
          <CartesianGrid vertical={false} stroke="#d9ded8" />
          <XAxis dataKey="day" tickLine={false} tick={{ fontSize: 11 }} padding={{left: 8, right: 8}} />
          <YAxis domain={[0,100]} ticks={[0,25,50,75,100]} width={38} tickLine={false}
            tick={{ fontSize: 11 }} tickFormatter={value => value + '%'} />
          <Tooltip formatter={value => [pct(value), 'Mark']} labelFormatter={(_, rows) => rows?.[0]?.payload?.title ?? ''} />
          <Line type="linear" dataKey="percent" stroke="#146c60" strokeWidth={3} dot={{r: 4, fill: '#146c60'}} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
    <ol className="v3t-chart-labels">{points.map(row => <li key={row.id}>
      <Link to={'?assessment=' + row.id + '#learner-evidence'}>{row.title}</Link>
      <small><DateValue value={row.assessed_on} dateOnly /></small><b>{pct(row.percent)}</b>
    </li>)}</ol>
  </Panel>
}

export function V3TeacherCourse({ institution, offeringId }) {
  const root = courseUrl('/institutions/' + institution.id, offeringId)
  const endpoint = baseUrl(institution.id) + 'courses/' + offeringId + '/'
  const { hash, search: locationSearch } = useLocation()
  const [search, setSearch] = useState('')
  const [signal, setSignal] = useState('')
  const [sort, setSort] = useState('name')
  const [filter, setFilter] = useState(() => ({ q: '', signal: '', sort: 'name', page: 1,
    attention_kind: new URLSearchParams(locationSearch).get('attention') === 'positive' ? 'positive' : 'concerns',
    attention_q: '', attention_page: 1 }))
  const [state, retry] = useTeacherAcademics(endpoint + '?' + new URLSearchParams(filter), institution.id)
  const update = fields => setFilter(current => ({ ...current, ...fields }))
  const ready = Boolean(state?.data)
  useEffect(() => {
    if (!ready || !hash) return
    const section = document.getElementById(hash.slice(1))
    if (section instanceof HTMLDetailsElement) section.open = true
    section?.scrollIntoView()
  }, [hash, ready])
  return <div className="v3t"><Link to={'/institutions/' + institution.id + '/offerings'}>Back to my courses</Link>
    <Data state={state} retry={retry}>{data => <>
      <Header label="Assigned course" title={data.course.title} detail={meta(data.course)}
        action={import.meta.env.VITE_EDUPULSE_V3_ASSISTANT === '1' && <Link className="ed-button"
          to={'/institutions/' + institution.id + '/academic-assistant?offering=' + offeringId}>Ask about this course</Link>} />
      <WorkspaceSectionLinks label="Course sections" sections={[
        ['course-overview','Overview'], ['signals','Attention'], ['course-roster','Roster'], ['course-assessments','Assessments'], ['course-support','Support'],
      ]} />
      <div id="course-overview">
      <p className="v3t-muted">{data.sources.length ? 'Evidence source · ' + data.sources.join(' · ') : 'No released evidence source'}</p>
      {data.last_sync && <p className="v3t-muted">Latest Moodle sync <DateValue value={data.last_sync} /></p>}
      {data.sources.includes('Moodle') && <p className="v3t-muted">Moodle historical coverage and native assessment and submission dates are unverified.</p>}
      </div>
      {data.briefing ? <>
        <Briefing briefing={data.briefing} endpoint={endpoint} attentionTarget="#signals" />
        <AttentionCenter data={data} root={root} update={update} filters={filter} />
      </> : <div id="signals"><Signals rows={data.signals} evaluated={data.trend_evaluated} root={root} /></div>}
      <Panel title="Student roster" id="course-roster">
        <form className="v3t-tools" onSubmit={event => { event.preventDefault(); update({ q: search.trim(), sort, signal, page: 1 }) }}>
          <label className="v3t-field">Find a learner<input type="search" maxLength={100} value={search} onChange={event => setSearch(event.target.value)} /></label>
          <label className="v3t-field">Signal<select value={signal} onChange={event => setSignal(event.target.value)}>
            <option value="">All learners</option><option value="attention">Needs attention</option>
            <option value="positive">Positive signal</option><option value="clear">Evaluated, no signal</option>
            <option value="unavailable">Insufficient evidence</option>
          </select></label>
          <label className="v3t-field">Sort by<select value={sort} onChange={event => setSort(event.target.value)}>
            <option value="name">Learner name</option><option value="standing">Highest standing</option><option value="evidence">Most released marks</option>
          </select></label>
          <button className="ed-button" type="submit">Apply filters</button>
        </form>
        {!!data.roster.results.length && <div className="v3t-table-wrap"><table className="v3t-table v3t-roster">
          <caption className="ed-sr-only">Showing {data.roster.count} matching enrolments</caption>
          <thead><tr><th scope="col">Learner</th><th scope="col">Weighted standing</th><th scope="col">Academic evidence</th><th scope="col">Support</th></tr></thead>
          <tbody>{data.roster.results.map(row => <tr key={row.id}>
            <th scope="row"><Link to={root + '/learners/' + row.id}>{row.name}</Link><small>{row.identifier || 'Institutional ID unavailable'}</small></th>
            <td data-label="Standing"><strong>{pct(row.standing?.performance)}</strong>
              {row.standing && <small>{row.standing.graded_weight}% weight graded</small>}</td>
            <td data-label="Evidence"><strong>{row.results} released {row.results === 1 ? 'mark' : 'marks'}</strong>
              <small>{row.signals.length ? row.signals.map(kind => names[kind]).join(' · ') : row.evaluated ? 'Evaluated, no signal' : 'Insufficient evidence'}</small></td>
            <td data-label="Support" className={!row.support ? 'v3t-no-plan' : undefined}>{row.support ? <Link to={root + '/learners/' + row.id + '?plan=' + row.support.id + '#learner-support'}>
              {planStates[row.support.state]}</Link> : '—'}</td>
          </tr>)}</tbody>
        </table></div>}
        {!data.roster.results.length && <p className="v3t-empty">No active students match.</p>}
        {(data.roster.previous || data.roster.next) && <nav className="v3t-tools" aria-label="Roster pages">
          <button className="ed-button" disabled={!data.roster.previous} onClick={() => setFilter({ ...filter, page: filter.page - 1 })}>Previous</button>
          <span>Page {filter.page}</span>
          <button className="ed-button" disabled={!data.roster.next} onClick={() => setFilter({ ...filter, page: filter.page + 1 })}>Next</button>
        </nav>}
      </Panel>
      <Assessments analytics={data.analytics} />
      <Panel title="Teacher support" id="course-support">
        <p>{data.support ? data.support.active + ' active plans · ' + data.support.follow_up_due + ' follow-ups due'
          : 'Support workflow unavailable in this environment.'}</p>
        {data.support && <FollowUps root={'/institutions/' + institution.id} rows={data.follow_ups} />}
      </Panel>
      {import.meta.env.VITE_EDUPULSE_MANAGED_MOODLE_IMPORT === '1' && data.last_sync &&
        <details className="ed-card v3t-panel"><summary>Imported grade publication</summary>
          <ManagedCourseGrades institution={institution.id} offering={offeringId} /></details>}
    </>}</Data>
  </div>
}

function Guidance({ endpoint, data, refresh, children, section }) {
  const [answer, setAnswer] = useState(null)
  const [draft, setDraft] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [state, setState] = useState('')
  const [explaining, setExplaining] = useState(false)
  const [sending, setSending] = useState(false)
  const [retrying, setRetrying] = useState(false)
  const request = useRef(null)
  const busy = useRef(false)
  const evidence = JSON.stringify(data.rows.map(({id, assessed_on, series}) => [id, assessed_on, series]))
  const explain = answer?.evidence === evidence ? answer : null
  async function explainEvidence() {
    setExplaining(true)
    try {
      const { data: result } = await api.post(endpoint + 'explain/', {})
      setAnswer({ ...result, evidence })
    } catch { setAnswer({ error: true, evidence }) }
    finally { setExplaining(false) }
  }
  async function send(event) {
    event.preventDefault()
    if (!confirmed || !draft.trim() || busy.current) return
    busy.current = true
    request.current ??= { body: draft, confirmed: true, request_id: crypto.randomUUID() }
    setSending(true)
    try {
      await api.post(endpoint + 'messages/', request.current)
      setDraft('')
      setConfirmed(false)
      request.current = null
      setRetrying(false)
      setState('Message released.')
      refresh()
    } catch (error) {
      const status = error.response?.status
      const ambiguous = !status || status >= 500
      setRetrying(ambiguous)
      setState(ambiguous ? 'Release could not be confirmed. Retry this exact message to avoid sending it twice.'
        : 'Message unavailable. Check your access and review the draft before trying again.')
      if (!ambiguous) {
        request.current = null
        setConfirmed(false)
      }
    } finally {
      busy.current = false
      setSending(false)
    }
  }
  return <>
    <div hidden={section !== "guidance"} id="learner-guidance-panel"><Panel title="Academic guidance" id="learner-guidance">
      <button className="ed-button" onClick={explainEvidence} disabled={explaining}>Explain learner evidence with AI</button>
      {explaining && <p role="status">Preparing evidence summary…</p>}
      {explain?.error && <p role="status">The explanation is unavailable. You can still review the assessment evidence.</p>}
      {explain && !explain.error && <>
        <div className="v3t-guidance">
          <small>{explain.source === 'local_model' ? 'Validated local AI' : 'Evidence summary'}</small>
          <p>{explain.lead}</p><strong>{explain.interpretation}</strong>
          {!explain.support_evidence.length && <ul>{explain.claims.map(claim => <li key={claim}>{claim}</li>)}</ul>}
          {!!explain.support_evidence.length && <ul>{explain.support_evidence.map(row => <li key={row.id}>
            <Link to={evidenceLink('', row)}>{row.title}</Link> · {submissionReference(row) ? categoryLabel(row.state) : pct(row.percent)} · <DateValue value={row.assessed_on || row.due} dateOnly={!row.due} />
          </li>)}</ul>}
          <p><b>Suggested next step</b> {explain.action}</p>
          <p className="v3t-muted">{explain.limitation}</p>
        </div>
        {data.can_message && <a href="#student-message" className="ed-button"
          aria-disabled={draft.trim() || sending || retrying ? true : undefined}
          onClick={event => {
            if (draft.trim() || sending || retrying) { event.preventDefault(); return }
            setDraft(explain.draft)
            setConfirmed(false)
            setState('Draft added. Review it before release.')
          }}>Use suggested message</a>}
      </>}
    </Panel>
    </div><div id="learner-support" className="v3t-support-grid" hidden={section !== "support"}>
      {children}
      <Panel title="Messages to this learner" id="student-message">
        <p className="v3t-muted">Released messages are visible to {data.learner.name}.</p>
        <p className="v3t-muted">Sending guidance leaves the support plan status unchanged. For a follow-up
          comparison, record the plan as Active before sending guidance and before subsequent work begins.</p>
        {state && <p role="status">{state}</p>}
        {data.can_message ? <form className="v3t-stack" onSubmit={send}>
          <label className="v3t-field">Support message draft<textarea value={draft} maxLength={1000} rows={3}
            disabled={sending || retrying} onChange={event => { setDraft(event.target.value); setConfirmed(false); setState('') }} required /></label>
          <label><input type="checkbox" checked={confirmed} disabled={sending || retrying} onChange={event => setConfirmed(event.target.checked)} /> I reviewed this message and authorize student release.</label>
          <button className="ed-button ed-primary" disabled={!confirmed || !draft.trim() || sending} type="submit">{retrying ? 'Retry this release' : 'Release support message'}</button>
        </form> : <p className="v3t-empty">A current publication grant is required to release a message.</p>}
        {data.messages.length > 0 && <details className="v3t-disclosure">
          <summary>Released messages · {data.messages.length}</summary>
          <ul className="v3t-list">{data.messages.map(row => <li key={row.id}><p>{row.body}</p><small><DateValue value={row.released_at} /></small></li>)}</ul>
        </details>}
      </Panel>
    </div>
  </>
}

export function V3Learner() {
  const { offeringId, enrollmentId } = useParams()
  const { search, hash } = useLocation()
  const { overview, selected, workspaceStatus } = useInstitutions()
  const [revision, bump] = useState(0)
  const allowed = workspaceStatus === 'ready' && overview?.onboarding && selected?.institutional_role === 'teacher'
  const endpoint = allowed ? baseUrl(overview.id) + 'courses/' + offeringId + '/learners/' + enrollmentId + '/' : null
  const [state, retry] = useTeacherAcademics(endpoint, overview?.id, revision)
  const query = new URLSearchParams(search)
  const assessment = query.get('assessment')
  const target = ['#learner-support', '#student-message'].includes(hash) ? hash.slice(1)
    : assessment && /^\d+$/.test(assessment) ? 'grade-' + assessment
      : /^#(?:attempt|moodle-observation)-\d+$/.test(hash) ? hash.slice(1) : hash === '#learner-evidence' ? 'learner-evidence' : null
  const sections = [
    ['overview', 'Overview'], ['evidence', 'Evidence'], ['guidance', 'Guidance'], ['support', 'Support'],
  ]
  const requested = query.get('view')
  const active = target === 'learner-support' || target === 'student-message' ? 'support'
    : target ? 'evidence' : sections.some(([id]) => id === requested) ? requested : 'overview'
  const sectionLink = id => {
    const params = new URLSearchParams()
    if (id !== 'overview') params.set('view', id)
    return { search: params.size ? '?' + params : '', hash: '' }
  }
  const loaded = Boolean(state?.data)
  useEffect(() => {
    if (!loaded || !target) return
    const section = document.getElementById(target)
    const disclosure = section?.closest('details')
    if (disclosure) disclosure.open = true
    section?.scrollIntoView()
  }, [target, loaded])
  if (!allowed) return <InstitutionState title="Teacher learner report unavailable" />
  const root = courseUrl('/institutions/' + overview.id, offeringId)
  return <div className="v3t"><Link to={root}>Back to course</Link>
    <Data state={state} retry={retry}>{data => <>
      <Header label={data.course.title} title={data.learner.name} detail={data.learner.identifier || 'Institutional ID unavailable'}
        action={import.meta.env.VITE_EDUPULSE_V3_ASSISTANT === '1' && <Link className="ed-button"
          to={'/institutions/' + overview.id + '/academic-assistant?offering=' + offeringId + '&learner=' + enrollmentId}>Ask about this learner</Link>} />
      <nav className="aw2-section-links v3t-report-navigation" aria-label="Learner report sections">
        {sections.map(([id, title]) => <Link key={id} to={sectionLink(id)}
          aria-current={active === id ? 'page' : undefined} preventScrollReset>{title}</Link>)}
      </nav>
      <div className="v3t-report-view" id="learner-overview" hidden={active !== 'overview'}>
      <WorkspaceMetrics items={[
        { label: 'Released results', value: data.rows.length, detail: 'Current verified revisions' },
        { label: 'Weighted standing', value: pct(data.standing?.performance), detail: data.standing ? data.standing.graded_weight + '% verified weight' : 'No complete verified weight policy' },
        { label: 'Comparable trend', value: data.trend_evaluated ? 'Evaluated' : 'Unavailable', detail: 'Requires an explicitly verified series' },
      ]} />
      <div className="v3t-columns">
      <Signals rows={data.signals} evaluated={data.evaluated} support={data.support_signals.length > 0 &&
        <Link to={'?signal=' + data.support_signals[0].digest + '#learner-support'}>Start a plan from this evidence</Link>} />
      <LearnerTrend data={data} />
      </div>
      <Panel title="Performance by assessment category">
        <ul className="v3t-list">{data.category_performance.map(row => <li key={row.category}>
          <div><strong>{categoryLabel(row.category)}</strong><meter min="0" max="100" value={row.mean_percent} aria-label={categoryLabel(row.category) + " mean score"} /></div><span>{pct(row.mean_percent)} · {row.sample} released marks</span>
        </li>)}</ul>
        <p className="v3t-muted">Descriptive averages across released results. Course standing uses verified weights.</p>
      </Panel>
      <Panel title="Recent released marks"><ul className="v3t-list">{data.rows.slice(0, 4).map(row => <li key={row.id}><Link to={"?assessment=" + row.id + "#learner-evidence"}>{row.title}</Link><strong>{row.score}/{row.maximum}</strong></li>)}</ul>{!data.rows.length && <p>No released marks yet.</p>}</Panel>
      </div>
      <div className="v3t-report-view" id="learner-evidence" hidden={active !== "evidence"}>

      {!!data.submissions.length && <Panel title="Verified submission observations">
        <ul className="v3t-list">{data.submissions.map(row => <li key={observationAnchor(row)} id={observationAnchor(row)}>
          <div><strong>{row.title}</strong><small>{row.reference_type === 'moodle_observation' && 'Moodle · '}Due <DateValue value={row.due} /> · Observed <DateValue value={row.observed_at} /></small>
            {row.submitted_at && <small>Submitted <DateValue value={row.submitted_at} /></small>}</div>
          <strong>{categoryLabel(row.state)}{row.awaiting_grading ? ' · Awaiting grading' : ''}</strong>
        </li>)}</ul>
      </Panel>}
      <details className="ed-card v3t-panel"><summary>Rule coverage</summary>
        {Object.entries(data.rule_outcomes).map(([kind, state]) => <p key={kind}>{names[kind]} · {categoryLabel(state)}</p>)}
      </details>
      {data.what_if && <details className="ed-card v3t-panel v3t-disclosure">
        <summary>What-if projection</summary>
        <p><strong>{pct(data.what_if.outcome)}</strong> conditional outcome if confirmed future work earns {pct(data.what_if.assumed_percent)}.</p>
        <p className="v3t-muted">{data.what_if.remaining_weight}% remaining weight · {data.what_if.assessments.join(', ')}. This scenario leaves academic records unchanged.</p>
      </details>}
      <Panel title="Released marks">
        <p className="v3t-muted">Ordered by EduPulse release. Assessment and submission dates appear separately when verified.</p>
        {!data.rows.length && <p className="v3t-empty">No released numeric results available.</p>}
        <ul className="v3t-list">{data.rows.map(row => <li key={row.id} id={'grade-' + row.id}
          className={String(row.id) === assessment ? 'v3t-highlight' : undefined}>
          <div><strong>{row.title}</strong><small>{[row.category, row.assessment_subtype, row.submission_format, row.grading_scope !== 'unknown' && row.grading_scope, row.source].filter(Boolean).map(categoryLabel).join(' · ')} · Released <DateValue value={row.released_at} /></small>
            <small>{row.assessed_on ? <>Assessed <DateValue value={row.assessed_on} dateOnly /></> : 'Assessment date unavailable'}
              {row.submitted ? <> · Submitted <DateValue value={row.submitted} /></> : ' · Submission status unknown'}</small>
            {row.source === 'Moodle' && <small>Historical coverage and provider revision ID unverified</small>}</div>
          <strong>{row.score}/{row.maximum}</strong></li>)}</ul>
      </Panel>
      </div>
      <Guidance section={active} key={endpoint} endpoint={endpoint} data={data} refresh={() => bump(n => n + 1)}>
      <Panel title="Private interventions and follow-up">
        <p className="v3t-muted">Your plans, notes and recorded outcomes stay in the teacher workspace.</p>
        <TeacherSupport key={endpoint} base={endpoint + 'support/'} profilePath={root + '/learners/' + enrollmentId}
          attention={{ signals: data.support_signals }} enabled={data.support_enabled} onChange={() => bump(n => n + 1)} />
        {data.follow_up && <div className="v3t-guidance"><h3>Subsequent performance</h3>
          <strong>{comparisonStatus[data.follow_up.status]}</strong>
          <p>{data.follow_up.status === 'insufficient' ? 'There is too little confirmed comparable work before and after the most recent plan.'
            : 'Before the most recent plan ' + comparisonPercent(data.follow_up.before_mean) + ' · later ' + comparisonPercent(data.follow_up.after_mean)}</p>
          {data.follow_up.boundary && <p>Support started <DateValue value={data.follow_up.boundary} /></p>}
          {data.follow_up.unavailable_baseline.length > 0 && <p>Original revisions no longer eligible {data.follow_up.unavailable_baseline.join(', ')}</p>}
          <details><summary>Exact comparison evidence</summary>
            <ComparisonPoints title="Before support" points={data.follow_up.before} />
            <ComparisonPoints title="After support" points={data.follow_up.after} />
          </details>
          {data.follow_up.history.length > 0 && <details><summary>Recorded comparisons</summary>
            {data.follow_up.history.map(record => <div key={record.sequence}>
              <p>Follow-up {record.sequence} · {comparisonStatus[record.status]}{record.stale && ' · Evidence changed since recording'}</p>
              <p>{[...record.before, ...record.after].map(point => 'Revision ' + point.revision_id).join(', ')}</p>
            </div>)}</details>}
          <p>{data.follow_up.limitation}</p></div>}
      </Panel></Guidance>
    </>}</Data>
  </div>
}
