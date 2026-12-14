import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import api from '../../services/api'
import { academicCheckpointTime, checkpointName } from './awardCheckpoint.mjs'
import { scheduleDateOffset, scheduleSegments } from './awardScheduleLayout.mjs'
import './award-schedule.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'
const days = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday']
const names = { class: 'Upcoming class', assessment: 'Assessment deadline', examination: 'Examination deadline' }
const captions = { class: 'Class meetings on your timetable', assessment: 'Published assessment due dates', examination: 'Published examination dates' }
const dateFormat = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const longDate = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const dayLabel = (value, full = false) => (full ? longDate : dateFormat).format(new Date(value + 'T00:00:00Z'))
const hm = value => value.slice(11, 16)
const recordedAt = new Intl.DateTimeFormat('en-GB', { dateStyle: 'short', timeStyle: 'short', timeZone: 'Asia/Bahrain' })
const hourLabel = value => String(Math.floor(value / 60)).padStart(2, '0') + ':00'
const times = (row, date) => {
  const start = date && date > row.starts_at.slice(0, 10) ? '00:00' : hm(row.starts_at)
  const end = date && date < row.ends_at.slice(0, 10) ? '24:00' : hm(row.ends_at)
  return start + '–' + end
}
const scope = institution => '/institutions/' + institution + '/award-schedule/'
const courseTone = offering => 'aplan-tone-' + (Number(offering) % 3)
const isEnabled = import.meta.env.VITE_EDUPULSE_AWARD_SCHEDULE === '1'

function useData(path, week, keepWeek = false) {
  const [revision, setRevision] = useState(0)
  const [entry, setEntry] = useState(null)
  const key = [path, week, revision].join('|')
  useEffect(() => {
    if (!path) return undefined
    const controller = new AbortController()
    api.get(path, { params: week ? { week } : undefined, signal: controller.signal })
      .then(({ data }) => { if (!controller.signal.aborted) setEntry({ key, path, data }) })
      .catch(() => { if (!controller.signal.aborted) setEntry({ key, error: true }) })
    return () => controller.abort()
  }, [key, path, week])
  const pending = entry?.key !== key
  const current = pending ? (keepWeek && entry?.path === path ? { data: entry.data } : {}) : entry
  const retry = useCallback(() => setRevision(value => value + 1), [])
  return { ...current, pending, retry }
}

function Load({ request, label }) {
  return request.error ? <div className="aplan-panel" role="alert"><p>{label} could not load.</p>
    <button className="ed-button" type="button" onClick={request.retry}>Try again</button></div>
    : <p className="aplan-panel" role="status">Loading {label.toLowerCase()}…</p>
}

function Clock({ data }) {
  if (data.checkpoint === 'current') return <div className="aplan-clock">
    <strong>Current timetable</strong><span>{dayLabel(data.academic_date, true)} · {data.timezone}</span>
  </div>
  return <div className="aplan-clock">
    <strong>{checkpointName(data.checkpoint)} checkpoint</strong>
    <span>Academic clock · {visualFreeze ? academicCheckpointTime(data.as_of) : dayLabel(data.academic_date, true) + ' · ' + hm(data.as_of)}</span>
    <small>{!visualFreeze && data.timezone + " · "}Simulated time</small>
  </div>
}

function Lesson({ row, compact, date }) {
  return <div className={'aplan-lesson ' + courseTone(row.offering) + ' ' + (row.status === 'cancelled' ? 'aplan-cancelled' : '')}>
    <span className="aplan-lesson-time">{times(row, date)}</span>
    <strong>{row.course}</strong>
    {row.status !== 'scheduled' && <span className="aplan-lesson-state">
      {row.status === 'cancelled' ? 'Cancelled' : 'Rescheduled from ' + dayLabel(row.nominal_date)}
    </span>}
    <span>{[row.kind, row.room].filter(Boolean).join(' · ') || 'Location and session type unavailable'}</span>
    {!compact && !row.room && row.kind && <small>Location unavailable</small>}
  </div>
}

function Grid({ week, rows, dates, current }) {
  const segments = scheduleSegments(rows, dates)
  if (!segments.length) return <p className="aplan-panel">No classes are scheduled this week.</p>
  const first = Math.floor(Math.min(...segments.map(row => row.from)) / 60) * 60
  const last = Math.ceil(Math.max(...segments.map(row => row.to)) / 60) * 60
  const hours = Array.from({ length: (last - first) / 60 }, (_, index) => first + index * 60)
  return <section className="aplan-grid-frame" style={{ '--schedule-days': dates.length }} aria-label={'Weekly class grid starting ' + dayLabel(week)}>
    <div className="aplan-grid-head"><span>Local time</span>
      {dates.map((date, i) => <div key={date} className={date === current ? 'aplan-today' : ''}>
        <strong>{days[i]}</strong><span>{dayLabel(date)}</span></div>)}
    </div>
    <div className="aplan-grid" style={{ gridTemplateRows: 'repeat(' + ((last - first) / 15) + ', 20px)' }}>
      {hours.map(hour => <div aria-hidden="true" className="aplan-hour" key={hour}
        style={{ gridRow: ((hour - first) / 15 + 1) + ' / span 4' }}>
        <span>{hourLabel(hour)}</span><i />
      </div>)}
      {segments.map(({ row, date, from, to, lane, laneCount }) => <div className="aplan-slot" key={row.id + date}
        title={[times(row, date), row.course, row.kind, row.room, row.status].filter(Boolean).join(' · ')}
        style={{ gridColumn: dates.indexOf(date) + 2, width: 100 / laneCount + '%', marginInlineStart: lane * 100 / laneCount + '%',
          gridRow: (Math.floor((from - first) / 15) + 1) + ' / ' + (Math.ceil((to - first) / 15) + 1) }}>
        <Lesson row={row} compact date={date} />
      </div>)}
    </div>
  </section>
}

function Week({ data, choose, pending }) {
  const [view, setView] = useState('grid')
  const calendar = data.timetable
  if (calendar.state !== 'available') return <div className="aplan-panel"><h2>Timetable unavailable</h2>
    <p>No verified class schedule has been imported for this semester.</p></div>
  return <WeekContent data={data} view={view} setView={setView} choose={choose} pending={pending} />
}

function WeekContent({ data, view, setView, choose, pending }) {
  const cal = data.timetable
  const dates = days.map((_, index) => scheduleDateOffset(cal.week, index))
  const shownDates = data.checkpoint === 'current' && scheduleSegments(cal.sessions, dates.slice(5)).length ? dates : dates.slice(0, 5)
  const [chosenDay, setDay] = useState(null)
  const day = dates.includes(chosenDay) ? chosenDay : dates.includes(data.academic_date) ? data.academic_date : dates[0]
  const selected = scheduleSegments(cal.sessions, [day])
  const courses = [...new Map(cal.sessions.map(row => [row.offering, row.course]))]
  return <>
    <section className="aplan-week-controls" aria-label="Timetable controls" aria-busy={pending}>
      <div><h2>{dayLabel(cal.week)} – {dayLabel(cal.week_end, true)}</h2>
        <p>{cal.week === cal.current_week ? 'Current academic week' : 'Selected week'} · Term {dayLabel(cal.term_start)} – {dayLabel(cal.term_end, true)}</p></div>
      <div className="aplan-controls">
        <button className="ed-button" type="button" disabled={!cal.previous} aria-disabled={pending || !cal.previous} onClick={() => { if (!pending) choose(cal.previous) }} aria-label="Previous week">← Previous</button>
        <button className="ed-button" type="button" disabled={!cal.next} aria-disabled={pending || !cal.next} onClick={() => { if (!pending) choose(cal.next) }} aria-label="Next week">Next →</button>
      </div>
    </section>
    <div className="aplan-toolbar">
      <ul className="aplan-legend" aria-label="Courses this week">
        {courses.map(([id, title]) => <li className={courseTone(id)} key={id}><i />{title}</li>)}
      </ul>
      <div className="aplan-controls aplan-view-buttons" aria-label="Calendar view">
        <button className="ed-button" type="button" aria-pressed={view === 'grid'} onClick={() => setView('grid')}>Week grid</button>
        <button className="ed-button" type="button" aria-pressed={view === 'agenda'} onClick={() => setView('agenda')}>Daily agenda</button>
      </div>
    </div>
    {view === 'grid' && <div className="aplan-desktop-grid">
      {visualFreeze && <p className="aplan-teaching-week">{shownDates.length === 5 ? 'Teaching week · Sunday–Thursday' : 'Full week'} · Bahrain local time</p>}
      <Grid week={cal.week} rows={cal.sessions} dates={shownDates} current={data.academic_date} /></div>}
    <section className={'aplan-agenda aplan-panel ' + (view === 'grid' ? 'aplan-small-agenda' : '')} aria-label="Daily agenda">
      <div className="aplan-days" aria-label="Select a day">
        {dates.map((date, index) => <button className="ed-button" type="button" key={date}
          aria-label={days[index] + ' ' + dayLabel(date)} aria-pressed={day === date} onClick={() => setDay(date)}>
          <span>{days[index].slice(0, 3)}</span><strong>{Number(date.slice(-2))}</strong>
        </button>)}
      </div>
      <h3>{days[dates.indexOf(day)]} · {dayLabel(day)}</h3>
      {selected.length ? <ol className="aplan-entries">{selected.map(({row}) => <li key={row.id}><Lesson row={row} date={day} /></li>)}</ol>
        : <p>No classes scheduled for this day.</p>}
    </section>
  </>
}

function EventLine({ item }) {
  return <div className="aplan-event">
    <span className="aplan-event-icon" aria-hidden="true">{item.category === 'class' ? '◷' : '▤'}</span>
    <span><strong>{item.title}</strong><small>{item.course}{item.room ? ' · ' + item.room : ''}</small></span>
    <span className="aplan-event-when">{dayLabel(item.event_date)}{item.event_at ? ' · ' + hm(item.event_at) : ''}
      {item.category === 'examination' && <small>Due date · Start time unavailable</small>}</span>
  </div>
}

export function AwardUpcoming({ institution, children }) {
  const id = institution.id
  const request = useData(scope(id))
  return <section className="aplan-panel aplan-summary" id="upcoming">
    <header><h2>Upcoming activity</h2><Link to={'/institutions/' + id + '/timetable'}>Timetable →</Link></header>
    {!request.data ? <Load request={request} label="Upcoming activity" /> : <>
      {visualFreeze && <Link className="aplan-inbox-link" to={'/institutions/' + id + '/reminders'}>{request.data.unread} unread academic reminders →</Link>}
      {Object.keys(request.data.upcoming).length ? <ul className="aplan-entries">
        {Object.entries(request.data.upcoming).map(([category, item]) => <li key={category}>
          <small className="aplan-kicker">{names[category]}</small><EventLine item={item} />
        </li>)}</ul> : <p>No verified upcoming activity at this checkpoint.</p>}
      {!request.data.upcoming.class && <p>No verified next class.</p>}
      {!visualFreeze && <Link className="aplan-inbox-link" to={'/institutions/' + id + '/reminders'}>{request.data.unread} unread academic reminders →</Link>}
      <details className="aplan-deadline-list"><summary>More assessment deadlines</summary>{children}</details>
    </>}
  </section>
}

function Inbox({ institution, request }) {
  const [pending, setPending] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const autoChecked = useRef(null)
  const isCurrent = request.data?.checkpoint === 'current'
  const retry = request.retry
  const path = scope(institution)
  useEffect(() => {
    if (!isCurrent || autoChecked.current === path) return
    autoChecked.current = path
    setPending(true)
    api.post(path + 'evaluate/', {}, { timeout: 15000 })
      .then(() => retry())
      .catch(() => setError('The automatic check was unavailable. You can check for reminders manually.'))
      .finally(() => setPending(false))
  }, [isCurrent, path, retry])
  async function act(path, evaluation = false) {
    setPending(true)
    setError('')
    setStatus('')
    try {
      const { data } = await api.post(scope(institution) + path, {}, { timeout: 15000 })
      setStatus(evaluation ? data.created ? data.created + ' new reminders added.' : 'Up to date. No new reminders.' : 'Reminder marked as read.')
      request.retry()
    } catch {
      setError('The reminder request could not be confirmed. You can retry safely.')
    } finally {
      setPending(false)
    }
  }
  return <div className="aplan-panel">
    <header><div><h2>Academic reminder inbox</h2>
      <p>{isCurrent ? 'The inbox checks for reminders when opened.' : 'Checking uses the active academic checkpoint.'}</p></div>
      <button className="ed-button aplan-primary" type="button" disabled={pending || !request.data}
        onClick={() => act('evaluate/', true)}>Check for reminders</button></header>
    {status && <p role="status">{status}</p>}{error && <p role="alert">{error}</p>}
    {request.data ? <>
      <p>{request.data.unread} unread · {request.data.reminders.length} upcoming</p>
      {request.data.reminders.length ? <ul className="aplan-entries">
        {request.data.reminders.map(item => <li className="aplan-reminder" key={item.id}>
          <div><small className="aplan-kicker">{names[item.category]} · {item.read ? 'Read' : 'Unread'}</small>
                        <EventLine item={item} />
            <small className="aplan-recorded">Delivered {recordedAt.format(new Date(item.delivered_at))} · Operational time</small></div>
          {!item.read && <button className="ed-button" type="button" disabled={pending}
            aria-label={'Mark as read: ' + item.course + ' ' + item.title}
            onClick={() => act('reminders/' + item.id + '/read/')}>Mark as read</button>}
        </li>)}</ul> : <p>No upcoming reminders delivered. Check for reminders to see what’s due near this checkpoint.</p>}
    </> : <Load request={request} label="Academic reminders" />}
  </div>
}

function PreferenceForm({ institution, initial }) {
  const [values, setValues] = useState(initial)
  const [saved, setSaved] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  async function save(event) {
    event.preventDefault()
    setStatus('')
    setError('')
    setBusy(true)
    try {
      const { data } = await api.put(scope(institution) + 'preferences/', values, { timeout: 15000 })
      setSaved(data)
      setValues(data)
      setStatus('Preferences saved.')
    } catch {
      setError('Preferences could not be saved. Try again.')
    } finally {
      setBusy(false)
    }
  }
  return <form className="aplan-panel" onSubmit={save}>
    <h2>In-app academic reminders</h2><p>Turning off a category hides its reminders and keeps your read history.</p>
    <div className="aplan-preferences">
      {Object.entries({ assessment: 'Assessment deadlines', examination: 'Examinations', class: 'Upcoming classes' })
        .map(([key, label]) => <label key={key}>
          <span><strong>{label}</strong><small>{captions[key]}</small></span>
          <input type="checkbox" checked={values[key]} disabled={busy} onChange={e => {
            setValues({ ...values, [key]: e.target.checked })
            setStatus('')
          }} />
        </label>)}
    </div>
    <button className="ed-button aplan-primary" type="submit" disabled={busy || Object.keys(values).every(k => values[k] === saved[k])}>
      {busy ? 'Saving…' : 'Save preferences'}
    </button>
    {status && <p role="status">{status}</p>}{error && <p role="alert">{error}</p>}
    <p>Teacher messages, grade updates and released results keep their existing access.</p>
  </form>
}

export default function AwardSchedule({ view }) {
  const { institutionId } = useParams()
  const [week, choose] = useState(null)
  const request = useData(scope(institutionId), view === 'timetable' ? week : null, view === 'timetable')
  const settings = useData(view === 'preferences' ? scope(institutionId) + 'preferences/' : null)
  if (!isEnabled) return null
  const title = { timetable: 'Timetable', reminders: 'Reminders', preferences: 'Notification preferences' }[view]
  return <article className={"as-workspace aplan" + (visualFreeze ? " aw-freeze" : "")}>
    <header className="aplan-header"><div><h1>{title}</h1>
      <p>{view === 'timetable' ? 'Your enrolled classes for the selected academic week.' : 'Student-controlled academic reminders.'}</p></div>
      {request.data && <Clock data={request.data} />}</header>
    {view === 'timetable' ? request.data ? <Week data={request.data} choose={choose} pending={request.pending} />
      : <Load request={request} label="Timetable" /> : <nav className="aplan-links" aria-label="Academic notifications">
        <Link to={'/institutions/' + institutionId + '/reminders'} aria-current={view === 'reminders' ? 'page' : undefined}>Reminder inbox</Link>
        <Link to={'/institutions/' + institutionId + '/notification-preferences'} aria-current={view === 'preferences' ? 'page' : undefined}>Preferences</Link>
      </nav>}
    {view === 'reminders' && <Inbox institution={institutionId} request={request} />}
    {view === 'preferences' && (settings.data ? <PreferenceForm institution={institutionId} initial={settings.data} />
      : <Load request={settings} label="Notification preferences" />)}
  </article>
}
