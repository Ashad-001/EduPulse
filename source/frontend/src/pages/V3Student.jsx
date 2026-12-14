import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { WorkspaceMetrics, WorkspaceSectionLinks } from '../components/award/AwardWorkspaceV2'
import { DateValue, InstitutionState } from '../components/institutions/InstitutionUI'
import { observeAcademicEvidence } from '../services/teacherEvidenceRefresh'
import api from '../services/api'
import '../components/institutions/v3-teacher.css'
import '../components/institutions/v3-student.css'

const percent = value => value == null ? 'Unavailable' : value + '%'
const coursePath = (root, id) => root + '/offerings/' + id
const endpoint = id => '/institutions/' + id + '/student-academics/'
const releasedTime = new Intl.DateTimeFormat('en-GB', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Bahrain',
})

function useAcademics(id, path) {
  const [state, setState] = useState(null)
  const [revision, retry] = useState(0)
  useEffect(() => {
    let current
    function load() {
      if (document.hidden) return
      current?.abort()
      const controller = new AbortController()
      current = controller
      api.get(path, { signal: controller.signal }).then(({data}) => {
        if (!controller.signal.aborted) setState({path, data})
      }).catch(() => { if (!controller.signal.aborted) setState({path, error:true}) })
    }
    load()
    document.addEventListener('visibilitychange', load)
    window.addEventListener('focus', load)
    const stop = observeAcademicEvidence(id, load)
    const timer = setInterval(load, 30000)
    return () => {
      current?.abort()
      document.removeEventListener('visibilitychange', load)
      window.removeEventListener('focus', load)
      stop()
      clearInterval(timer)
    }
  }, [id, path, revision])
  return [state?.path === path ? state : null, () => retry(value => value + 1)]
}

function Panel({ title, children, id, action }) {
  return <section id={id} className="ed-card v3t-panel"><header className="v3s-panel-heading"><h2>{title}</h2>{action}</header>{children}</section>
}

function Read({ state, retry, children }) {
  if (!state) return <InstitutionState title="Loading your academic records" loading />
  if (state.error) return <InstitutionState title="Academic workspace unavailable" onRetry={retry}>Check your current enrolments and try again.</InstitutionState>
  return children(state.data)
}

function Guidance({ path, fingerprint, planner }) {
  const [guide,setGuide] = useState(null)
  const [loading,setLoading] = useState(false)
  const current = guide?.fingerprint === fingerprint ? guide : null
  async function explain() {
    setLoading(true)
    try {
      const {data} = await api.post(path + 'guide/', {})
      setGuide({...data, fingerprint})
    } catch { setGuide({error:true,fingerprint}) }
    finally { setLoading(false) }
  }
  return <Panel id="learner-guidance" title="AI study guidance">
    <p>Get study priorities drawn from your released work.</p>
    <div className="v3s-actions"><button type="button" className="ed-button" disabled={loading} onClick={explain}>{loading ? 'Preparing guidance…' : 'Explain my evidence with AI'}</button>
      {planner && <Link to={planner}>Plan a target and get tailored guidance</Link>}</div>
    {current?.error && <p role="status">Guidance is unavailable. Your released evidence is still on this page.</p>}
    {current?.steps && <div className="v3t-guidance" role="status">
      <strong>{current.source === 'local_model' ? 'Validated local AI' : 'Evidence-based guidance'}</strong>
      {current.steps.length ? <ul>{current.steps.map(row => <li key={row.evidence}><b>{row.evidence}</b><p>{row.action}</p></li>)}</ul>
        : <p>There is no released academic evidence to explain yet.</p>}
    </div>}
  </Panel>
}

function Messages({ records, root }) {
  const sorted = [...records].sort((a,b) => b.released_at.localeCompare(a.released_at))
  return sorted.length ? <ul className="v3t-list">{sorted.map(row => <li key={row.id}><div>
    <strong>{row.author}</strong><small>Released <time dateTime={row.released_at}>{releasedTime.format(new Date(row.released_at))}</time> · Bahrain time</small>
    <p className="v3s-message">{row.body}</p>{row.course && <Link to={coursePath(root,row.course.id)}>{row.course.title} →</Link>}
  </div></li>)}</ul> : <p className="v3t-empty">You have no released teacher messages.</p>
}

function Upcoming({ records, root }) {
  const sorted = [...records].sort((a,b) => a.day.localeCompare(b.day))
  return sorted.length ? <ul className="v3t-list">{sorted.map(row => <li key={row.id}>
    <div><strong>{row.title}</strong>{row.course && <small><Link to={coursePath(root,row.course.id)}>{row.course.title}</Link></small>}</div>
    <span><DateValue value={row.due} dateOnly={row.precision === 'date_only'} />{row.precision === 'date_only' ? ' · Date only' : ' · Deadline'}</span>
  </li>)}</ul> : <p className="v3t-empty">No verified upcoming assessment dates.</p>
}

function Courses({ courses, root }) {
  return courses.length ? <ul className="v3t-classes v3s-course-cards">{courses.map(item => <li key={item.course.id}>
    <Link to={coursePath(root,item.course.id)}><strong>{item.course.title}</strong><small>{item.course.code} · {item.course.term.name}</small></Link>
    {item.standing ? <dl><div><dt>Weighted standing</dt><dd>{percent(item.standing.performance)}</dd></div>
      <div><dt>Graded weight</dt><dd>{percent(item.standing.graded_weight)}</dd></div></dl>
      : <p>{item.results.length ? 'Weighted standing unavailable. A complete verified weight policy is needed.' : 'Awaiting released results.'}</p>}
    <small>{item.results.length} released {item.results.length === 1 ? 'mark' : 'marks'}{item.results.length > 0 && !item.trend_evaluated && ' · Insufficient comparable evidence'}</small>
    {item.upcoming[0] && <small>Next deadline · {item.upcoming[0].title} · <DateValue value={item.upcoming[0].due} dateOnly={item.upcoming[0].precision === 'date_only'} /></small>}
    {item.observations[0] && <small>{item.observations[0].claim}</small>}
  </li>)}</ul> : <p className="v3t-empty">No courses match.</p>
}

function Trend({ series, compact = false }) {
  const [selected, select] = useState(null)
  const active = series.find(item => item.id === selected) ?? series[0]
  if (!active) return null
  const points = active.points
  return <div className="v3s-trend">
    {series.length > 1 ? <label className="v3t-field">Assessment series<select value={active.id} onChange={event => select(Number(event.target.value))}>
      {series.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
    </select></label> : <p>{active.label}</p>}
    <div className="v3t-line" aria-hidden="true"><ResponsiveContainer width="100%" height={compact ? 126 : 185}>
      <LineChart data={points} margin={{right:16}}>
        <CartesianGrid vertical={false} stroke="#d9ded8"/><XAxis dataKey="assessed_on" tick={{fontSize:11}}/>
        <YAxis width={40} domain={[0,100]} ticks={[0,25,50,75,100]} tickFormatter={value=>value + '%'}/>
        <Tooltip formatter={value => [percent(value), 'Score']} />
        <Line dataKey="percent" stroke="#146c60" strokeWidth={3} isAnimationActive={false}/>
      </LineChart>
    </ResponsiveContainer></div>
    <ol className="v3t-chart-labels">{points.map(row => <li key={row.id}>{row.title}<b>{percent(row.percent)}</b></li>)}</ol>
  </div>
}

const goalStates = { reachable:'Reachable', unreachable:'Unreachable', already_achieved:'Target met in scenario',
  conditional:'Conditional', conditional_unreachable:'Unreachable under current assumptions', unavailable:'Insufficient evidence' }
const goalValue = target => target.unit === 'letter' ? target.value :
  new Intl.NumberFormat('en', { maximumFractionDigits: 2 }).format(target.value) + (target.unit === 'percent' ? '%' : '')

export function V3StudentHome({ institution, view = 'dashboard' }) {
  const path = endpoint(institution.id)
  const [state,retry] = useAcademics(institution.id,path)
  const [term,setTerm] = useState('')
  const root = '/institutions/' + institution.id
  return <div className="v3t v3s"><Read state={state} retry={retry}>{data => {
    const messages = data.courses.flatMap(item => item.feedback.map(row => ({...row,course:item.course})))
      .sort((a,b) => b.released_at.localeCompare(a.released_at))
    const recent = data.courses.flatMap(item => item.results.map(row => ({...row,course:item.course})))
      .sort((a,b) => b.released_at.localeCompare(a.released_at)).slice(0,4)
    const upcoming = data.courses.flatMap(item => item.upcoming.map(row => ({...row,course:item.course})))
    const terms = [...new Map(data.courses.map(item => [item.course.term.id,item.course.term])).values()]
    const featured = data.courses.find(item => item.observations.length)
      ?? data.courses.find(item => item.evaluated)
      ?? data.courses.find(item => item.standing)
    return <>
      <header className="v3t-header"><div><p>{institution.name}</p><h1>{view === 'courses' ? 'My courses' : view === 'messages' ? 'Teacher messages' : 'My academic dashboard'}</h1>
        {view === 'dashboard' && <p>Welcome{data.student ? ', ' + data.student : ''}. {data.current_terms.map(term => term.name).join(' · ') || 'Current term unavailable'}</p>}</div>
        {view === 'dashboard' && (import.meta.env.VITE_EDUPULSE_V3_ASSISTANT === '1'
          ? <Link className="ed-button" to={root + '/academic-assistant'}>Ask Academic AI</Link>
          : <a className="ed-button" href="#learner-guidance">AI study guidance</a>)}</header>
      {view === 'messages' ? <Panel title="Released teacher support"><Messages records={messages} root={root} /></Panel>
        : view === 'courses' ? <Panel title="Course progress">
          <label className="v3t-field">Academic term<select value={term} onChange={event => setTerm(event.target.value)}>
            <option value="">All terms</option>{terms.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select></label>
          <Courses courses={data.courses.filter(item => !term || String(item.course.term.id) === term)} root={root} />
        </Panel> : <>
          <WorkspaceMetrics items={[
            {label:'Course standing',value:percent(featured?.standing?.performance),detail:featured?.standing ? featured.course.title + ' · ' + percent(featured.standing.graded_weight) + ' graded' : 'Verified weighted marks required'},

            ...(data.history.source_reported ? [{
              label:'SIS-reported cumulative GPA',
              value:data.history.source_reported.cumulative_gpa ?? 'Unavailable',
              detail:data.history.gpa == null ? data.history.source_reported.source : 'Calculated GPA ' + data.history.gpa + ' · ' + data.history.credits + ' completed credits',
            }] : [{label:'Calculated cumulative GPA',value:data.history.gpa ?? 'Unavailable',detail:data.history.gpa == null ? 'Verified history required' : data.history.credits + ' completed credits'}]),
            {label:'Upcoming assessments',value:upcoming.length,detail:'Verified dates'},
            {label:'Private goals',value:data.goals.length,detail:'In your goal planner'},
          ]} />
          <div className="v3s-brief">
            <Panel title="Academic briefing" action={<Link to={root+'/offerings'}>My courses →</Link>}>
              {featured?.observations.length ? featured.observations.map(note => <div className="v3s-focus" key={note.kind + note.evidence.join()}>
                <strong>{featured.course.title}</strong><p>{note.claim} {note.next_step}</p></div>)
                : <p>{featured?.evaluated ? 'No finding was detected by the rules with enough evidence.' : 'There is insufficient evidence to evaluate academic rules. You can still review released marks.'}</p>}
              {featured?.trend_evaluated && <Trend series={featured.comparable_series} compact />}
              {featured && <Link to={coursePath(root,featured.course.id)}>Review {featured.course.title} →</Link>}
            </Panel>
            <div className="v3s-stack">
              <Panel title="Upcoming assessments"><Upcoming records={upcoming} root={root}/></Panel>
              <Panel title="My private goals" action={<Link to={root + '/goals'}>Goal planner →</Link>}>
                {data.goals.length ? <ul className="v3t-list">{data.goals.map(row => {
                  const course = data.courses.find(item => item.course.id === row.target.offering)?.course
                  return <li key={row.id}><Link to={root+'/goals?goal='+row.id}>{course?.title ??
                    ({semester:'Semester GPA',cumulative:'Cumulative GPA'}[row.target.kind] || 'Saved course goal')} · {goalValue(row.target)}</Link>
                    <small>{goalStates[row.state]}</small></li>
                })}</ul> : <p className="v3t-empty">Set a course or GPA target to explore what is achievable.</p>}
              </Panel>
              <Guidance path={path} fingerprint={JSON.stringify(data)} planner={root+'/goals'}/>
            </div>
          </div>
          <div className="v3t-columns"><Panel title="Recent released results">{recent.length ? <ul className="v3t-list">{recent.map(row => <li key={row.id}>
            <div><strong>{row.title}</strong><small><Link to={coursePath(root,row.course.id)}>{row.course.title}</Link></small></div>
            <strong>{row.score}/{row.maximum}</strong>
          </li>)}</ul> : <p className="v3t-empty">No released results yet.</p>}</Panel>
            <Panel title="Recent teacher messages" action={<Link to={root+'/teacher-messages'}>All messages →</Link>}>
              <Messages records={messages.slice(0,2)} root={root}/></Panel></div>
          <Link to={root + '/academic-history'}>View academic history and GPA coverage →</Link>
        </>}
    </>
  }}</Read></div>
}

const observationAnchor = row => (row.reference_type === 'moodle_observation' ? 'moodle-observation-' : 'attempt-') + row.id

export function V3StudentCourse({ institution, offeringId }) {
  const path = endpoint(institution.id) + 'courses/' + offeringId + '/'
  const [state,retry] = useAcademics(institution.id,path)
  const { hash } = useLocation()
  const ready = Boolean(state?.data)
  useEffect(() => {
    if (ready && hash) document.getElementById(hash.slice(1))?.scrollIntoView()
  }, [hash, ready])
  const root = '/institutions/' + institution.id
  return <div className="v3t v3s v3s-course"><Read state={state} retry={retry}>{data => <>
    <Link to={root + '/offerings'}>Back to my courses</Link>
    <header className="v3t-header"><div><p>{data.course.term.name} · {data.course.code}</p><h1>{data.course.title}</h1></div>
      {import.meta.env.VITE_EDUPULSE_V3_ASSISTANT === '1' && <Link className="ed-button"
        to={root + '/academic-assistant?offering=' + offeringId}>Ask about this course</Link>}</header>
    <WorkspaceSectionLinks sections={[['course-results','Results'],['course-upcoming','Upcoming'],['learner-guidance','AI guidance'],['course-messages','Messages']]} />
    <WorkspaceMetrics items={[
      {label:'Weighted standing',value:percent(data.standing?.performance),detail:'Released graded work'},
      {label:'Graded weight',value:percent(data.standing?.graded_weight),detail:'Verified weight policy'},
      {label:'Released marks',value:data.results.length,detail:data.trend_evaluated ? 'Comparable trend available' : 'Insufficient comparable evidence'},
    ]} />
    {data.pending_source_freshness > 0 && <p className="v3s-freshness" role="status">
      {data.pending_source_freshness} Moodle {data.pending_source_freshness === 1 ? 'mark is' : 'marks are'} temporarily excluded from standing while source visibility is rechecked.
    </p>}
    <div className="v3s-brief"><Panel title="Performance and focus">
      {data.observations.map(row => <div key={row.kind + row.evidence.join()}>
        <small>{row.polarity === 'positive' ? 'Strength or progress' : 'Area to review'}{row.policy?.label ? ' · ' + row.policy.label : ''}</small>
        <p><b>{row.claim}</b> {row.next_step}</p>
        <ul>{row.assessments.map(item => {
          const target = item.reference_type === 'result' ? 'grade-' + item.id : observationAnchor(item)
          return <li key={target}><Link to={'#' + target}>{item.title}</Link></li>
        })}</ul>
      </div>)}
      {data.trend_evaluated ? <Trend series={data.comparable_series} /> : <p className="v3t-empty">There is not enough comparable evidence to describe a trend.</p>}
      <details><summary>Evidence coverage by rule</summary>
        <ul>{Object.entries(data.rule_outcomes).map(([kind, state]) => <li key={kind}>
          <strong>{kind.replaceAll('_', ' ')}</strong> · {state === 'signal' ? 'Finding detected'
            : state === 'evaluated_no_signal' ? 'Evaluated with no finding' : 'Insufficient evidence'}
        </li>)}</ul>
      </details>
      {data.what_if && <p>Conditional outcome <b>{percent(data.what_if.outcome)}</b> if eligible remaining work earns {percent(data.what_if.assumed_percent)}. <Link to={root+'/goals?course='+offeringId}>Try a different target</Link></p>}
    </Panel>
    <div className="v3s-stack">
      <Panel title="Upcoming assessments" id="course-upcoming"><Upcoming records={data.upcoming} root={root}/></Panel>
      <Guidance path={path} fingerprint={JSON.stringify(data)} planner={root+'/goals?course='+offeringId}/>
    </div></div>
    <div className="v3t-columns">
      <Panel title="Performance by assessment category">
        {data.category_performance.length ? <ul className="v3t-list">{data.category_performance.map(row => <li key={row.category}>
          <strong>{row.category.replaceAll('_', ' ')}</strong><span>{percent(row.mean_percent)} · {row.sample} released marks</span>
        </li>)}</ul> : <p className="v3t-empty">No released category marks.</p>}
        <p className="v3t-muted">These are descriptive averages. Course standing uses verified weights.</p>
      </Panel>
      {!!data.submissions.length && <Panel title="Verified submission observations">
        <ul className="v3t-list">{data.submissions.map(row => <li key={observationAnchor(row)} id={observationAnchor(row)}>
          <div><strong>{row.title}</strong><small>{row.reference_type === 'moodle_observation' && 'Moodle · '}Due <DateValue value={row.due} /></small>
            {row.submitted_at && <small>Submitted <DateValue value={row.submitted_at} /></small>}</div>
          <span>{row.state.replaceAll('_', ' ')}{row.awaiting_grading ? ' · Awaiting grading' : ''}</span>
        </li>)}</ul>
      </Panel>}
    </div>
    <div className="v3t-columns">
    <Panel title="Released assessment history" id="course-results">
      {data.results.length ? <ul className="v3t-list">{data.results.map(row => <li key={row.id} id={'grade-' + row.id}>
        <div><strong>{row.title}</strong><small>{[row.category, row.assessment_subtype, row.submission_format, row.grading_scope !== 'unknown' && row.grading_scope, row.source].filter(Boolean).join(' · ')} · Released <DateValue value={row.released_at} /></small>
          <small>{row.assessed_on ? <DateValue value={row.assessed_on} dateOnly /> : 'Assessment date unavailable'}</small></div>
        <strong>{row.score}/{row.maximum} · {percent(row.percent)}</strong>
      </li>)}</ul> : <p className="v3t-empty">No released results yet.</p>}
    </Panel>
    <Panel title="Teacher feedback" id="course-messages"><Messages records={data.feedback} root={root}/></Panel>
    </div>
  </>}</Read></div>
}
