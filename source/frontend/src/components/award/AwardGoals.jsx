import { academicCheckpointTime, checkpointName } from './awardCheckpoint.mjs'
import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import api from '../../services/api'
import { WorkspaceMetrics } from './AwardWorkspaceV2'
import './award-student.css'
import './award-goals.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const mobilePolish = import.meta.env.VITE_EDUPULSE_AWARD_MOBILE_POLISH === "1"

const KINDS = { course: 'Course grade', semester: 'Semester GPA', cumulative: 'Cumulative GPA' }
const states = { reachable: 'Target reachable', unreachable: 'Unreachable', already_achieved: 'Lowest hypothetical outcome meets target',
  conditional: 'Conditional scenario', conditional_unreachable: 'Unreachable under these assumptions', unavailable: 'Insufficient evidence' }
const fmt = new Intl.NumberFormat('en', { maximumFractionDigits: 2 })
const num = value => value == null ? 'Unavailable' : fmt.format(value)
const pct = value => value == null ? 'Unavailable' : num(value) + '%'
const academicDate = value => new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(value))
const labels = { missing: 'Missing', excused: 'Excused', unknown: 'Unknown',
  unreleased: 'Unreleased', submitted_ungraded: 'Awaiting mark', not_yet_due: 'Pending early work' }
const blank = (kind, offering) => ({ kind, unit: kind === 'course' ? 'percent' : 'gpa',
  value: kind === 'course' ? '80' : '3.0', ...(kind === 'course' ? { offering } : {}), label: '' })
const targetValue = target => target.unit === 'percent' ? pct(target.value) : target.value
const targetName = (target, courses) => target.kind === 'course'
  ? courses.find(row => row.id === target.offering)?.title ?? 'Original course unavailable'
  : KINDS[target.kind]

function Panel({ title, action, children }) {
  return <section className="as-panel ag-panel"><div className="as-panel-head"><h2>{title}</h2>{action}</div>{children}</section>
}

function Policies({ policy }) {
  return <details className="as-panel ag-policy"><summary>Calculation policy and assumptions</summary>
    <p>{policy.label} · {policy.version} · {policy.percentage_version}</p>
    <div className="ag-scale">{Object.entries(policy.boundaries).map(([letter, threshold]) =>
      <div key={letter}><strong>{letter}</strong><span>{threshold}% minimum</span><span>{policy.points[letter]} points</span></div>)}</div>
    <p>{policy.rounding}</p>
    <ul>{policy.assumptions.map(rule => <li key={rule}>{rule}</li>)}</ul>
  </details>
}

function History({ history, courses, root }) {
  const source = history.source_reported
  if (history.availability === 'unavailable' && !source) return <Panel title="Academic history"><p>Verified history is unavailable.</p></Panel>
  if (history.availability === 'no_history') return <Panel title="Academic history">
    <p>No completed prior courses. Your first completed semester GPA will also be your cumulative GPA.</p></Panel>
  const context = history.related.filter(row => courses.some(course => course.subject === row.subject))
  const terms = [...new Set(history.courses.map(row => row.term))].sort((a, b) => b - a)
  const termLabel = id => source?.terms.find(term => term.id === id)?.label ?? 'Prior term ' + id
  return <div className="ag-history">
    <WorkspaceMetrics items={[
      ...(source ? [
        { label: 'SIS cumulative GPA', value: source.cumulative_gpa ?? 'Unavailable', detail: source.source },
        { label: 'SIS latest semester GPA', value: source.semester_gpa ?? 'Unavailable', detail: source.source },
      ] : []),
      { label: 'Calculated cumulative GPA', value: num(history.gpa), detail: 'Validated prior terms' },
      { label: 'GPA credits', value: history.credits, detail: 'Latest attempts by course' },
      { label: 'Quality points', value: num(history.quality_points), detail: 'Grade points × credits' },
    ]} />
    {source && <Panel title="Institutional records">
      <p>Receipt {source.receipt} · {source.source}</p>
      {history.reconciled === false && <p role="status">GPA totals and completed courses need reconciliation before cumulative planning.</p>}
      <h3>Recorded semester GPA</h3>
      {source.semesters.length ? <ul className="ag-related">{source.semesters.map(row =>
        <li key={row.term}><strong>{termLabel(row.term)}</strong><span>{row.gpa}</span></li>)}</ul>
        : <p>Semester GPA history unavailable.</p>}
      <h3>Current registrations</h3>
      {history.registrations.length ? <ul className="ag-related">{history.registrations.map(row =>
        <li key={row.enrollment_id}><Link to={root + '/offerings/' + row.offering_id}>{row.title}</Link>
          <span>{row.credits ? row.credits + ' credits' : 'Non-credit'}</span></li>)}</ul>
        : <p>Current registration evidence unavailable.</p>}
    </Panel>}
    <Panel title="Related coursework">
      {context.length ? <ul className="ag-related">{context.map(row => <li key={row.subject}>
        <strong>{row.subject}</strong><span>{row.count} courses · {num(row.average)} grade points · Overall {num(row.overall)}</span>
        <small>Last recorded in prior term {row.last_term}</small></li>)}</ul> : <p>At least two completed courses in a shared catalog subject are needed.</p>}
    </Panel>
    <Panel title="Previous terms">
      {terms.map((term, index) => <details className="ag-term" open={index === 0} key={term}>
        <summary>{termLabel(term)}</summary>
        <table className="as-table"><thead><tr>{['Course', 'Subject', 'Credits', 'Grade', 'Points', 'GPA treatment'].map(name =>
          <th key={name} scope="col">{name}</th>)}</tr></thead><tbody>
          {history.courses.filter(row => row.term === term).map(row => <tr key={row.course}>
            <th scope="row">{row.title ?? row.course.replaceAll('-', ' ')}</th><td data-label="Subject">{row.subject ?? 'Unavailable'}</td>
            <td data-label="Credits">{row.credits}</td><td data-label="Grade">{row.letter}</td>
            <td data-label="Points">{row.points}</td><td data-label="GPA treatment">{row.included ? 'Latest attempt' : 'Replaced by retake'}</td>
          </tr>)}</tbody></table>
      </details>)}
    </Panel>
  </div>
}

function MobileScenario({ plan, calculating, error }) {
  const course = plan?.kind === 'course'
  const unreachable = plan?.state.includes('unreachable')
  const label = unreachable ? 'Scenario maximum' : course ? 'Required future average' : 'Required semester GPA'
  const value = unreachable ? (course ? pct(plan.maximum) : num(plan.maximum)) :
    course ? pct(plan?.required) : num(plan?.required_semester ?? plan?.target)
  return <div className="ag-mobile-scenario">
    <div role="status">
      {calculating ? 'Calculating…' : error ? 'Check your target or assumptions.' :
        !plan || plan.state === 'unavailable' ? (plan?.reason || 'Choose a valid target.') :
        <><span>{label}</span><strong>{value}</strong><small>{states[plan.state]}</small></>}
    </div>
    <a href="#goal-scenario">Scenario details</a>
  </div>
}

function Result({ plan, editMark, marks, resetMarks, companion }) {
  if (!plan) return <Panel title="Your scenario"><p>Enter a valid target to calculate a scenario.</p></Panel>
  if (plan.state === 'unavailable') return <Panel title="Your scenario"><p role="status">{plan.reason}</p></Panel>
  const isCourse = plan.kind === 'course'
  const display = isCourse ? pct : num
  return <>
    <Panel title={companion ? 'Target feasibility' : 'Your scenario'} action={<span className={'as-tag ' + (plan.state.includes('unreachable') ? 'ag-negative' : 'as-tag-strength')}>
      {states[plan.state]}</span>}>
      <div className="ag-results">
        <div><span>{isCourse ? 'Required future average' : 'Required semester GPA'}</span>
          <strong>{num(isCourse ? plan.required : plan.required_semester ?? plan.target)}{isCourse && plan.required != null ? '%' : ''}</strong></div>
        <div><span>Scenario maximum</span><strong>{display(plan.maximum)}</strong></div>
        <div><span>Projected under scenario</span><strong>{display(plan.projected)}</strong></div>
      </div>
      {isCourse ? <div className="ag-details">
        {companion && <span><b>{pct(plan.standing)}</b> current standing</span>}
        <span><b>{num(plan.earned)}</b> weighted points earned</span><span><b>{pct(plan.graded_weight)}</b> graded weight</span>
        <span><b>{pct(plan.future_weight)}</b> eligible remaining weight</span>
      </div> : <div className="ag-details">
        <span><b>{plan.credits}</b> current semester credits</span>
        {plan.semester != null && <span><b>{num(plan.semester)}</b> hypothetical semester GPA</span>}
        {plan.kind === 'cumulative' && <>
          <span><b>{num(plan.completed_gpa)}</b> completed GPA</span>
          <span><b>{plan.historical_credits}</b> historical GPA credits</span>
          <span><b>{num(plan.historical_points)}</b> historical quality points</span>
          <span><b>{plan.retained_credits}</b> credits retained after retakes</span>
        </>}
      </div>}
      {isCourse && Object.keys(marks).length > 0 && !plan.scenario_meets_target && <p>These assumed marks fall below your target.</p>}
      {plan.completed_target_met && <p>Your completed GPA already meets the target. New grades can change it.</p>}
      {plan.first_semester && <p>With no completed prior courses, your first semester and cumulative GPA are the same.</p>}
      {Object.keys(plan.excluded ?? {}).length > 0 &&
        <p>Excluded weight: {Object.entries(plan.excluded).map(([status, weight]) => (labels[status] ?? status) + ' ' + pct(weight)).join(' · ')}</p>}
      {plan.excluded_work && <p>The scenario excludes unresolved work. Review individual course assumptions before relying on it.</p>}
      {plan.rounding_boundary && <p>The rounded maximum matches the target. The exact calculation falls short.</p>}
      {plan.official_target_status && <p>{{ met_in_reported_record: 'The latest reported cumulative GPA meets this target.',
        below_in_reported_record: 'The latest reported cumulative GPA is below this target.',
        unavailable: 'A source-reported cumulative GPA is unavailable.' }[plan.official_target_status]}</p>}
    </Panel>
    {isCourse ? <Panel title={companion ? 'What-if marks' : 'Upcoming assessment scenario'}
      action={companion && Object.keys(marks).length > 0 && <button type="button" className="ed-button" onClick={resetMarks}>Reset marks</button>}>
      <p className="as-caption">{companion ? 'Change an assumed mark to see how it affects your projected grade. Your official marks stay the same.' : 'One possible allocation in whole marks. Edit an assumed mark to recalculate.'}</p>
      {plan.assessments.length ? <table className="as-table ag-marks"><thead><tr>
        <th scope="col">Assessment</th><th scope="col">Weight</th><th scope="col">Assumed mark</th>
      </tr></thead><tbody>{plan.assessments.map(row => <tr key={row.id ?? row.title}>
        <th scope="row">{row.title}<small>{academicDate(row.due)}</small></th><td data-label="Weight">{pct(row.weight)}</td>
        <td data-label="Assumed mark">{companion && <input type="range" min="0" max={row.maximum} step="1"
          aria-label={row.title + ' what-if slider'} value={marks[row.id ?? row.title] ?? row.mark}
          onChange={event => editMark(row.id ?? row.title, event.target.value)} />}
          <input type="number" min="0" max={row.maximum} step="1" value={marks[row.id ?? row.title] ?? row.mark}
            aria-label={row.title + ' assumed mark'} onChange={event => editMark(row.id ?? row.title, event.target.value)} /> / {row.maximum}</td>
      </tr>)}</tbody></table> : <p>No eligible future assessments at this checkpoint.</p>}
    </Panel> : plan.scenario.length > 0 && <Panel title={plan.state.includes('unreachable')
      ? 'Projected course-grade combination' : 'One feasible course-grade combination'}>
      <ul className="ag-related">{plan.scenario.map(row => <li key={row.course}>
        <strong>{row.course}</strong><span>{row.letter} · {pct(row.percentage)} · {row.credits} credits · {num(row.points)} grade points</span>
        {Object.keys(row.marks).length > 0 && <details><summary>Assessment marks in this scenario</summary><ul>
          {Object.entries(row.marks).map(([name, mark]) => <li key={name}>{name} · {mark} marks</li>)}
        </ul></details>}</li>)}</ul>
    </Panel>}
  </>
}

export default function AwardGoals({ historyOnly = false }) {
  const { institutionId } = useParams()
  const [search] = useSearchParams()
  const goalParam = search.get('goal')
  const courseParam = search.get('course')
  const root = '/institutions/' + institutionId
  const path = '/institutions/' + institutionId + '/award-goals/'
  const [data, setData] = useState(null)
  const [loadError, setLoadError] = useState('')
  const [view, setView] = useState('planner')
  const [target, setTarget] = useState(null)
  const [plan, setPlan] = useState(null)
  const [marks, setMarks] = useState({})
  const [goal, setGoal] = useState(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [focus, setFocus] = useState('')
  const [guide, setGuide] = useState(null)
  const [pending, setPending] = useState('')
  const [notice, setNotice] = useState('')
  const [calcError, setCalcError] = useState('')
  const [calculating, setCalculating] = useState(false)
  const [generation, setGeneration] = useState(0)

  useEffect(() => {
    const abort = new AbortController()
    api.get(path, { signal: abort.signal }).then(({ data: result }) => {
      if (abort.signal.aborted) return
      setData(result)
      const selected = result.v3 && goalParam ? result.goals.find(item => String(item.id) === goalParam) : null
      const courseId = result.v3 && courseParam ? result.courses.find(item => String(item.id) === courseParam)?.id : result.courses[0]?.id
      const initial = selected ?? (result.v3 && !goalParam && !courseParam ? result.goals[0] : null)
      setTarget(initial?.target ?? blank(courseId ? 'course' : 'semester', courseId))
      setGoal(initial?.id ?? null)
      setGuide(initial?.saved_guide ?? null)
      setMarks(initial?.saved_guide?.marks ?? {})
      setNotice(goalParam && !selected ? 'That goal is unavailable. No saved goal was opened.' :
        courseParam && !courseId ? 'That course is unavailable for planning.' : '')
    }).catch(error => {
      if (!abort.signal.aborted) setLoadError(error.response?.status === 404 ?
        'The private planner is unavailable in this runtime.' : 'The private planner could not load.')
    })
    return () => abort.abort()
  }, [path, generation, goalParam, courseParam])

  useEffect(() => {
    if (!target || historyOnly) return
    const abort = new AbortController()
    setCalculating(true)
    setCalcError('')
    const timer = setTimeout(() => {
      api.post(path + 'calculate/', { target, ...(Object.keys(marks).length ? { marks } : {}) }, { signal: abort.signal })
        .then(({ data: result }) => { if (!abort.signal.aborted) setPlan(result) })
        .catch(() => { if (!abort.signal.aborted) { setCalcError('Check the target and use whole marks within each scale. The displayed scenario is the last valid one.') } })
        .finally(() => { if (!abort.signal.aborted) setCalculating(false) })
    }, 220)
    return () => { abort.abort(); clearTimeout(timer) }
  }, [path, target, marks, historyOnly])

  function change(next, resetMarks = true) {
    setTarget(next)
    if (resetMarks) { setMarks({}); setPlan(null) }
    setGuide(null)
    setNotice('')
    setConfirmDelete(false)
  }

  function editMark(title, value) {
    const next = { ...marks }
    if (value === '') delete next[title]
    else next[title] = Number(value)
    setMarks(next)
    setGuide(null)
  }

  async function execute(name, operation) {
    setPending(name)
    setNotice('')
    try { await operation() }
    catch { setNotice('The action could not be completed. Check your current target and try again.') }
    finally { setPending('') }
  }

  function selectGoal(item) {
    change(item.target)
    setGoal(item.id)
    setGuide(item.saved_guide)
    setMarks(item.saved_guide?.marks ?? {})
    if (item.guide_stale) setNotice('Academic facts changed. Generate a fresh study guide.')
  }

  function saveGoal() {
    execute('save', async () => {
      const { data: saved } = await (goal ? api.patch(path + goal + '/', target) : api.post(path, target))
      setGoal(saved.id)
      setData(current => ({ ...current, goals: [saved, ...current.goals.filter(item => item.id !== saved.id)] }))
      setNotice('Private goal saved.')
    })
  }

  function removeGoal() {
    execute('remove', async () => {
      await api.delete(path + goal + '/')
      setData(current => ({ ...current, goals: current.goals.filter(item => item.id !== goal) }))
      setGoal(null)
      setGuide(null)
      setConfirmDelete(false)
      setNotice('Private goal removed.')
    })
  }

  function generate() {
    execute('guide', async () => {
      const { data: generated } = await api.post(path + 'guide/', { target, focus, ...(Object.keys(marks).length ? { marks } : {}) })
      setGuide(generated)
    })
  }

  function saveGuide() {
    execute('attach', async () => {
      const { data: saved } = await api.put(path + goal + '/guide/', { token: guide.save_token })
      setGuide(saved.saved_guide)
      setData(current => ({ ...current, goals: current.goals.map(item => item.id === saved.id ? saved : item) }))
      setNotice('Private study guide saved.')
    })
  }

  if (!data || !target) return <div className="as-workspace"><Panel title={historyOnly ? 'Academic history' : 'My goals'}>
    <p role={loadError ? 'alert' : 'status'}>{loadError || 'Loading your verified academic records…'}</p>
    {loadError && <button type="button" className="ed-button" onClick={() => { setLoadError(''); setGeneration(n => n + 1) }}>Try again</button>}
  </Panel></div>

  return <article className={"as-workspace ag-workspace" + (data.v3 ? " ag-companion" : "") + (mobilePolish || data.v3 ? " ag-mobile-polish" : "") + (visualFreeze ? " aw-freeze" : "")}>
    <header className="as-header"><div><h1>{historyOnly ? 'Academic history' : 'My goals'}</h1><p>{historyOnly
      ? 'Completed coursework and the evidence behind your GPA.' : 'Private targets and scenarios based on your released work.'}</p></div>
      <div className="as-clock"><strong>{data.v3 ? 'Current released evidence' : checkpointName(data.checkpoint) + ' checkpoint'}</strong>
        <span>{data.v3 ? data.as_of : visualFreeze ? academicCheckpointTime(data.as_of) : academicDate(data.as_of) + ' UTC'}</span></div></header>
    {data.v3 ? <nav className="aw2-section-links ag-switch" aria-label="Academic planning">
      <Link to={root + '/goals'} aria-current={!historyOnly ? 'page' : undefined}>Goal planner</Link>
      <Link to={root + '/academic-history'} aria-current={historyOnly ? 'page' : undefined}>Academic history</Link>
    </nav> : <nav className="aw2-section-links ag-switch" aria-label="My goals sections">
      <button type="button" aria-pressed={view === 'planner'} onClick={() => setView('planner')}>Goal planner</button>
      <button type="button" aria-pressed={view === 'history'} onClick={() => setView('history')}>Academic history</button>
    </nav>}
    {historyOnly && <p className="ag-history-note">Completed GPA is calculated from the prior coursework shown here. Official GPA requires an institutional record. Semester and cumulative projections in the goal planner are hypothetical.</p>}
    {historyOnly || view === 'history' ? <History history={data.history} courses={data.courses} root={root} /> : <div className="ag-grid">
      <div className="as-column">
        <Panel title="Academic target" action={goal && <button type="button" className="ed-button" disabled={!!pending}
          onClick={() => { setGoal(null); change(blank(target.kind, target.offering ?? data.courses[0]?.id)) }}>New goal</button>}>
          <div className="ag-fields"><label className="as-control">Target type<select value={target.kind} disabled={!!pending}
            onChange={event => { if (!data.v3) setGoal(null); change({ ...blank(event.target.value, data.courses[0]?.id), label: target.label }) }}>
            {Object.entries(KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            {target.kind === 'course' && <>
              <label className="as-control ag-course-field">Course<select value={target.offering ?? ''} disabled={!!pending} onChange={event => change({ ...target, offering: Number(event.target.value) })}>
                {!data.courses.some(course => course.id === target.offering) &&
                  <option value={target.offering ?? ''} disabled>{target.offering ? 'Original course unavailable' : 'Select a course'}</option>}
                {data.courses.map(course => <option key={course.id} value={course.id}>{course.title}</option>)}</select></label>
              <label className="as-control">Format<select value={target.unit} disabled={!!pending}
                onChange={event => change({ ...target, unit: event.target.value, value: event.target.value === 'letter' ? 'B' : '80' })}>
                <option value="percent">Percentage</option><option value="letter">Letter grade</option></select></label>
            </>}
            <label className="as-control">Target {target.unit === 'gpa' ? 'GPA' : 'grade'}{target.unit === 'letter' ?
              <select value={target.value} disabled={!!pending} onChange={event => change({ ...target, value: event.target.value })}>
                {Object.keys(data.policy.boundaries).map(letter => <option key={letter}>{letter}</option>)}</select> :
              <input type="number" min="0" max={target.unit === 'gpa' ? 4 : 100} step=".01" value={target.value} disabled={!!pending}
                onChange={event => change({ ...target, value: event.target.value })} />}</label>
            {(mobilePolish || data.v3) && <MobileScenario plan={plan} calculating={calculating} error={calcError} />}
            <label className="as-control">Private label <input maxLength={70} value={target.label} disabled={!!pending}
              onChange={event => change({ ...target, label: event.target.value }, false)} placeholder="Optional" /></label>
          </div>
          {calcError && <p role="alert">{calcError}</p>}
          <div className="ag-actions">
            <button type="button" className="ed-button aw-support-primary" disabled={!!pending || calculating || !plan || !!calcError} onClick={saveGoal}>{goal ? 'Save changes' : 'Save private goal'}</button>
            {goal && <button type="button" className="ed-button" disabled={!!pending} onClick={() => setConfirmDelete(true)}>Remove goal</button>}
            {confirmDelete && <button type="button" className="ed-button" disabled={!!pending} onClick={removeGoal}>Confirm removal</button>}
          </div>
          {notice && <p role="status">{notice}</p>}
        </Panel>
        <div className="as-column" id="goal-scenario" tabIndex={-1} aria-busy={calculating}>
          {data.v3 && <p className="ag-scenario-note">What-if results update with your assumptions. They do not change released marks or official GPA.</p>}
          {data.v3 && target.kind !== 'course' && data.courses.some(course => course.credits) &&
            <Panel title="What-if course grades">
              <div className="ag-fields">{data.courses.filter(course => course.credits).map(course =>
                <label key={course.id} className="as-control">{course.title}
                  <select value={marks[course.id] ?? ''} onChange={event => {
                    const next = { ...marks }
                    if (event.target.value) next[course.id] = event.target.value
                    else delete next[course.id]
                    setMarks(next)
                    setGuide(null)
                  }}>
                    <option value="">Find a feasible grade</option>
                    {Object.keys(data.policy.points).map(letter => <option key={letter}>{letter}</option>)}
                  </select>
                </label>)}</div>
            </Panel>}
          <Result plan={plan}
          editMark={editMark} marks={marks} companion={data.v3} resetMarks={() => { setMarks({}); setGuide(null) }} /></div>
      </div>
      <aside className="as-column" aria-label="Private goals and study guide">
        <Panel title="Saved goals">
          {!data.goals.length ? <p>No private goals saved.</p> : <ul className="ag-related">{data.goals.map(item =>
            <li key={item.id}><button type="button" className="ed-button" disabled={!!pending} aria-pressed={data.v3 ? goal === item.id : undefined} onClick={() => selectGoal(item)}>
              {data.v3 ? targetName(item.target, data.courses) + ' · ' + targetValue(item.target) : (item.target.label || KINDS[item.target.kind]) + ' · ' + item.target.value}
            </button>{data.v3 && <small>{states[item.plan.state]}{item.target.label && ' · ' + item.target.label}</small>}
              {item.guide_stale && <small>Study guide needs an update.</small>}</li>)}</ul>}
        </Panel>
        <Panel title="Study guide">
          <label className="as-control">What would you like help with? <textarea maxLength={500} value={focus} rows={3}
            onChange={event => setFocus(event.target.value)} placeholder="Optional. For example, planning practice time." /></label>
          <div className="ag-actions"><button type="button" className="ed-button aw-support-primary" disabled={!!pending || !plan || calculating || !!calcError} onClick={generate}>
            {pending === 'guide' ? 'Generating…' : 'Generate study guide'}</button>
            {goal && guide?.save_token && <button type="button" className="ed-button" disabled={!!pending} onClick={saveGuide}>Save study guide</button>}</div>
          {guide?.notice && <p role="status">{guide.notice}</p>}
          {guide?.steps?.length > 0 && <div className="ag-guide" aria-live="polite"><span className="as-tag as-tag-strength">
            {guide.source === 'local_model' ? 'Local AI · Evidence checked' : 'Deterministic fallback'}</span>
            <ol>{guide.steps.map((step, index) => <li key={index}><strong>{step.evidence}</strong><p>{step.action}</p></li>)}</ol>
          </div>}
        </Panel>
      </aside>
    </div>}
    <Policies policy={data.policy} />
  </article>
}
