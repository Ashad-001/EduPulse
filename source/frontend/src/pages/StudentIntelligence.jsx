import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { DateValue } from '../components/institutions/InstitutionUI'
import AcademicAttention from '../components/institutions/AcademicAttention'
import TeacherSupport from './TeacherSupport'
import { InboxLink } from './TeacherNotifications'
import { categoryLabel } from './teacherCommandData'
import { resultLabel } from './courseAnalyticsData'
import { academicActivity, filterHistory, HISTORY_TABS, lastVerifiedActivity } from './studentIntelligenceData'

function Panel({ title, children, id }) {
  return <section className="te-card ed-card si-panel" id={id} aria-labelledby={id + '-title'}>
    <h2 id={id + '-title'}>{title}</h2>{children}
  </section>
}

function History({ academic, assessment, profilePath }) {
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('')
  const [order, setOrder] = useState('oldest')
  const categories = [...new Set(academic.history.map(row => row.category))]
  const matching = filterHistory(academic.history, query, category, status)
    .filter(row => !assessment || row.id === assessment)
  const rows = order === 'newest'
    ? [...matching.filter(row => row.assessment_date).reverse(), ...matching.filter(row => !row.assessment_date)]
    : matching
  const target = useRef(null)
  useEffect(() => { if (assessment) target.current?.focus() }, [assessment])
  return <Panel title="Canonical assessment history" id="si-history">
    {assessment && <p ref={target} tabIndex={-1}>Supporting assessment · <Link className="ed-text-button" to={`${profilePath}?view=history`}>Show all assessments</Link></p>}
    {academic.availability !== 'available' || !academic.history.length ? <div className="tc-empty">
      <h3>No approved assessment history</h3><p>Released academic results require an approved institutional feed.</p>
    </div> : <>
      <form className="tc-filters" onSubmit={event => event.preventDefault()}>
        <label>Find an assessment<input type="search" maxLength={100} value={query} onChange={event => setQuery(event.target.value)} /></label>
        <label>Category<select value={category} onChange={event => setCategory(event.target.value)}>
          <option value="">All categories</option>{categories.map(key => <option key={key} value={key}>{categoryLabel(key)}</option>)}
        </select></label>
        <label>Result status<select value={status} onChange={event => setStatus(event.target.value)}>
          <option value="">All statuses</option><option value="released">Released</option><option value="unreleased">Unreleased</option>
          <option value="missing">Missing</option><option value="not_recorded">No recorded result</option>
        </select></label>
        <label>Chronology<select value={order} onChange={event => setOrder(event.target.value)}>
          <option value="oldest">Oldest first</option><option value="newest">Newest first</option>
        </select></label>
      </form>
      <p role="status">{rows.length} matching assessments</p>
      {rows.length > 0 && <div className="te-table" role="region" aria-label="Canonical assessment history" tabIndex={0}>
        <table role="table"><caption className="ed-sr-only">Canonical assessment history for this enrollment</caption>
          <thead role="rowgroup"><tr role="row"><th scope="col">Assessment</th><th scope="col">Date</th><th scope="col">Score</th><th scope="col">Result status</th></tr></thead>
          <tbody role="rowgroup">{rows.map(row => {
            const result = resultLabel(row)
            return <tr key={row.id} role="row">
              <th scope="row" role="rowheader">{row.title}<small>{categoryLabel(row.category)}</small>
                <details className="si-provenance"><summary>Result provenance</summary><p>{row.provenance ?? 'UNKNOWN'}</p></details></th>
              <td role="cell" data-label="Date">{row.assessment_date ? <DateValue value={row.assessment_date} dateOnly /> : 'UNKNOWN'}</td>
              <td role="cell" data-label="Score">{result.value === null ? 'Unavailable' : `${result.value}/${row.maximum_score ?? 'UNKNOWN'}`}</td>
              <td role="cell" data-label="Result status">{result.state}</td>
            </tr>
          })}</tbody>
        </table>
      </div>}
    </>}
  </Panel>
}

function Trajectory({ academic }) {
  const [selected, setSelected] = useState('')
  const keyed = academic.trajectories.map((series, index) => ({ ...series, key: String(index) }))
  const series = keyed.find(item => item.key === selected) ?? keyed[0]
  return <Panel title="Canonical performance trajectory" id="si-trajectory">
    {series ? <>
      {keyed.length > 1 && <label className="si-control">Comparable series<select value={series.key} onChange={event => setSelected(event.target.value)}>
        {keyed.map(item => <option key={item.key} value={item.key}>{categoryLabel(item.category)} · Series {Number(item.key) + 1}</option>)}
      </select></label>}
      <figure className="si-series">
        <figcaption>{categoryLabel(series.category)} · {series.n} comparable released assessments · 0–100%</figcaption>
        <p>{series.direction === 'unchanged' ? 'No change' : `${series.delta_points > 0 ? '+' : ''}${series.delta_points} percentage points`} from first to last · Mean {series.average_percent}%</p>
        <ol>{series.points.map(point => <li key={point.id}><div><strong>{point.title}</strong><small><DateValue value={point.assessment_date} dateOnly /></small></div>
          <div className="si-bar" aria-hidden="true"><span style={{ width: `${point.percent}%` }} /></div><strong>{point.percent}%</strong></li>)}</ol>
        <dl className="si-distribution">{series.distribution.map(band => <div key={band.band}><dt>{band.band}%</dt><dd>{band.count}</dd></div>)}</dl>
      </figure>
    </> : <div className="tc-empty"><h3>Trajectory unavailable</h3><p>Three or more released, dated results in a verified comparable series are required.</p></div>}
    {academic.class_comparisons.length > 0 && <details className="te-disclosure">
      <summary>Same-assessment class comparisons</summary>
      <ul>{academic.class_comparisons.map(row => <li key={row.assessment_id}>{row.title} · Student {row.student_percent}% · Class {row.class_percent}% · {row.class_n} of {row.roster_size} active students</li>)}</ul>
    </details>}
  </Panel>
}

const eventLabels = { assessment: 'Assessment', release: 'Released result', source: 'Incoming source evidence',
  review: 'Review activity', reconciliation: 'Reconciliation history' }

function Activity({ academic, packets, profilePath }) {
  const [kind, setKind] = useState('')
  const events = academicActivity(academic.history, packets).filter(event => !kind || kind === event.kind)
  return <Panel title="Academic and evidence activity" id="si-activity">
    <label className="si-control">Show activity<select value={kind} onChange={event => setKind(event.target.value)}>
      <option value="">All activity</option>
      {Object.entries(eventLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    {events.length ? <ol className="si-timeline" aria-label="Academic activity, newest first">
      {events.map(event => <li key={event.key} data-kind={event.kind}>
        <span className="si-event-kind">{eventLabels[event.kind]}</span>
        <div>{event.packet ? <><Link className="ed-text-button" to={`${profilePath}/evidence/${event.packet.packet_id}`}>{event.title}</Link>
          <small>Moodle source {event.packet.source_id} · Attempt {event.packet.attempt_id} · Packet {event.packet.packet_id}{event.kind === 'source' && ' · Unapproved'}</small></> : <strong>{event.title}</strong>}</div>
        <div>{event.at ? <DateValue value={event.at} dateOnly={event.dateOnly} /> : 'UNKNOWN'}</div>
      </li>)}
    </ol> : <p role="status">No verified events match this view.</p>}
  </Panel>
}

function Topics({ academic }) {
  return <Panel title="Learning objectives" id="si-topics">
    {academic.topics.length ? academic.topics.map(topic => <details className="te-disclosure" key={topic.name}>
      <summary>{topic.name} · {topic.assessments.length} mapped released results</summary>
      <p>These scores apply to the whole assessments.</p>
      <ul>{topic.assessments.map(row => <li key={row.id}>{row.title} · {row.score}/{row.maximum_score}</li>)}</ul>
    </details>) : <div className="tc-empty">
      <h3>Topic analysis unavailable</h3><p>Verified links between assessments and learning objectives are required.</p>
    </div>}
  </Panel>
}

function Overview({ academic, packets }) {
  const last = lastVerifiedActivity(academic.history, packets)
  return <Panel title="Academic overview" id="si-overview">
    <div className="si-summary">
      <div><small>Canonical assessment coverage</small><strong>{academic.coverage
        ? `${academic.coverage.released}/${academic.coverage.assessments} released` : 'Unavailable'}</strong>
        <span>{academic.coverage ? 'Approved assessment records' : 'No approved feed'}</span></div>
      <div><small>Incoming source evidence</small><strong>{packets ? `${packets.length} observations` : 'Unavailable'}</strong>
        <span>{packets ? 'Review-only evidence' : 'Source access could not be verified'}</span></div>
      <div><small>Last verified academic activity</small><strong>{last ? <DateValue value={last.at} dateOnly={last.dateOnly} /> : 'UNKNOWN'}</strong>
        {last && <span>{last.label}</span>}</div>
    </div>
  </Panel>
}

export default function StudentIntelligence({ academic, attention, packets, profilePath, supportEnabled, supportBase, children }) {
  const [params] = useSearchParams()
  const requested = params.get('view')
  const current = HISTORY_TABS.some(([id]) => id === requested) ? requested : 'overview'
  return <>
    <nav className="tc-tabs si-tabs" aria-label="Student intelligence sections">
      {HISTORY_TABS.map(([id, label]) => <Link key={id} aria-current={id === current ? 'page' : undefined}
        to={id === 'overview' ? profilePath : `${profilePath}?view=${id}`}>{label}</Link>)}
    </nav>
    {current === 'history' ? <History academic={academic} assessment={params.get('assessment')} profilePath={profilePath} />
      : current === 'trajectory' ? <Trajectory academic={academic} />
        : current === 'topics' ? <Topics academic={academic} />
          : current === 'activity' ? <><Activity academic={academic} packets={packets} profilePath={profilePath} />{children}</>
            : current === 'attention' ? <Panel title="Academic attention and support" id="si-attention">
              <AcademicAttention attention={attention} profilePath={profilePath} supportEnabled={supportEnabled} />
            </Panel>
              : current === 'support' ? <Panel title="Support plans and follow-ups" id="si-support">
                <InboxLink root={profilePath.split('/offerings/')[0]} offering={profilePath.split('/')[4]} category="support" compact />
                <TeacherSupport key={JSON.stringify([params.get('signal'), params.get('plan')])} base={supportBase} profilePath={profilePath}
                  attention={attention} enabled={supportEnabled} />
              </Panel>
            : <><Overview academic={academic} packets={packets} />{children}</>}
  </>
}
