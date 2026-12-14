import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { InstitutionState } from '../components/institutions/InstitutionUI'
import useInstitutions from '../context/InstitutionContext'
import api from '../services/api'
import './v3-assistant.css'

const teacherQuestions = [
  'Who should I help first?',
  'What positive academic patterns are present?',
  'Summarize performance in this course',
]
const learnerQuestions = [
  'Why was this learner flagged?',
  'Draft a support message',
  'Has subsequent performance changed?',
]
const studentQuestions = [
  'How am I performing?',
  'Can I achieve an 80% target?',
  'Create a study plan using my goals and deadlines',
  'Explain my teacher’s feedback',
]
const studentFollowups = {
  goal: ['What if I want 95?', 'What if I score 15 out of 20?', 'What should I study for my next quiz?'],
  what_if: ['What should I study for my next quiz?', 'How am I performing?'],
  study: ['Use my teacher’s advice', 'What marks do I need?'],
}
const labels = {
  recorded: 'Recorded evidence', computed: 'Academic finding', scenario: 'Hypothetical scenario', limitation: 'Evidence limitation',
}
const scenarioLabels = {
  standing: ['Current weighted standing', '%'], graded_weight: ['Graded weight', '%'],
  future_weight: ['Eligible remaining weight', '%'], maximum: ['Scenario maximum', ''], required: ['Required remaining average', '%'],
  projected: ['Projected outcome', ''], required_semester: ['Required semester GPA', ''], completed_gpa: ['Completed GPA', ''],
}

function Scenario({ scenario }) {
  if (!scenario) return null
  const entries = Object.entries(scenarioLabels).filter(([key]) => scenario[key] != null)
  const excluded = Object.entries(scenario.excluded ?? {})
  return <>
    {(excluded.length > 0 || scenario.excluded_work) && <p><strong>Conditional scenario.</strong> Excluded unresolved work
      {excluded.length > 0 && ' · ' + excluded.map(([state, weight]) => weight + '% ' + state.replaceAll('_', ' ')).join(' · ')}.</p>}
    <dl className="v3a-metrics" aria-label="Hypothetical calculation">
      {entries.map(([key, [name, unit]]) => <div key={key}><dt>{name}</dt>
        <dd>{scenario[key]}{unit || (scenario.kind === 'course' ? '%' : '')}</dd></div>)}
    </dl>
    {scenario.assessments?.length > 0 && <ul aria-label="Assumed assessment marks">
      {scenario.assessments.map(row => <li key={row.id ?? row.title}>
        {row.title} · {row.mark}/{row.maximum} · {row.assumption === 'proposed' ? 'Your assumption'
          : row.assumption === 'retained' ? 'Your earlier assumption' : 'Planner assumption'}
      </li>)}
    </ul>}
  </>
}

function Draft({ draft }) {
  if (!draft) return null
  return <section className="v3a-draft">
    <h3>Support message draft</h3>
    <blockquote aria-label="Draft text ready to copy">{draft.body}</blockquote>
    <p>Copy the draft into the learner’s support form. Review it there before confirming release.</p>
    {draft.can_release ? <Link to={draft.href}>Open teacher review →</Link>
      : <p>A current publication grant is required to release this message.</p>}
  </section>
}

function Answer({ value, ask }) {
  return <div className="v3a-answer">
    <header><strong>EduPulse</strong>{value.source &&
      <span>{value.source === 'local_model' ? 'Local AI · evidence checked' : 'Evidence-based fallback'}</span>}</header>
    <p className="v3a-intro">{value.intro}</p>
    {value.intent === 'learner' && value.facts.some(fact => fact.rule) &&
      <ul className="v3a-findings" aria-label="Supported findings">
        {value.facts.filter(fact => fact.rule).slice(0, 3).map((fact, index) =>
          <li key={index}>{fact.claim}</li>)}
      </ul>}
    <Draft draft={value.draft} />
    {value.intent !== 'draft' && !!value.actions.length && <section className="v3a-actions">
      <h3>Suggested next steps</h3>
      <ol>{value.actions.map(action => <li key={action}>{action}</li>)}</ol>
    </section>}
    {(value.facts.length > 0 || value.scenario) && <details className="v3a-evidence" open={value.intent === 'evidence' || undefined}>
      <summary>Supporting evidence{value.scenario ? ' and calculation' : ''}{value.facts.length > 0 && <span>{value.facts.length}</span>}</summary>
      <Scenario scenario={value.scenario} />
      {!!value.facts.length && <ul className="v3a-facts">{value.facts.map((fact, index) =>
        <li key={index} data-emphasis={fact.emphasis || undefined} className={'v3a-' + fact.kind}>
          <small>{labels[fact.kind]}</small><p>{fact.claim}</p>
          {fact.href && <Link to={fact.href}>{fact.label} →</Link>}
          {fact.references?.length > 0 && <ul aria-label="Supporting records">{fact.references.map(row =>
            <li key={row.reference_type + row.id}><Link to={row.href}>{row.title} →</Link></li>)}</ul>}
        </li>)}</ul>}
    </details>}
    {!!value.choices.length && <div className="v3a-chips">{value.choices.map(question =>
      <button key={question} className="ed-button" type="button" onClick={() => ask(question)}>{question}</button>)}</div>}
  </div>
}

const validId = value => /^\d{1,15}$/.test(value ?? '') ? Number(value) : null

function Chat({ endpoint, data, initial }) {
  const [context, setContext] = useState(initial)
  const [turns, setTurns] = useState([])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [locked, setLocked] = useState(false)
  const active = useRef(null)
  const input = useRef(null)
  const thread = useRef(null)
  const continuation = useRef('')
  const role = data.role
  const suggestions = role === 'teacher' ? context.learner ? learnerQuestions : teacherQuestions : studentQuestions
  const lastAnswer = turns.at(-1)?.answer
  const followups = lastAnswer?.status === 'answered' && (role === 'teacher' && context.learner
    ? lastAnswer.intent === 'attention' ? ['Why?', 'Show me the evidence.']
      : lastAnswer.intent === 'draft' ? ['Show me the evidence.']
        : ['Show me the evidence.', 'Draft a message for this learner.']
    : studentFollowups[lastAnswer.intent] ?? [])
  useEffect(() => () => active.current?.abort(), [])
  useEffect(() => {
    const log = thread.current
    if (!log || !turns.length) return
    if (busy) log.scrollTop = log.scrollHeight
    else {
      const answer = log.querySelector('.v3a-answer:last-of-type')
      if (answer) log.scrollTop += answer.getBoundingClientRect().top - log.getBoundingClientRect().top - 14
    }
  }, [turns.length, busy])

  function reset(next = context) {
    active.current?.abort()
    active.current = null
    continuation.current = ''
    setContext(next)
    setTurns([])
    setQuestion('')
    setError('')
    setLocked(false)
    setBusy(false)
    input.current?.focus({ preventScroll: true })
  }

  async function ask(text) {
    const value = text.trim()
    if (!value || active.current || locked || turns.length >= 24) return
    const operation = new AbortController()
    active.current = operation
    setBusy(true)
    setError('')
    setQuestion('')
    setTurns(previous => [...previous, { question: value }])
    try {
      const payload = continuation.current ? { continuation: continuation.current } : { context }
      const { data: answer } = await api.post(endpoint, { ...payload, question: value },
        { signal: operation.signal, timeout: 35000 })
      if (operation.signal.aborted) return
      continuation.current = answer.continuation
      setContext(answer.context)
      setTurns(previous => [...previous, { answer }])
    } catch (issue) {
      if (operation.signal.aborted) return
      setQuestion(value)
      setTurns(previous => previous.slice(0, -1))
      const status = issue.response?.status
      const code = issue.response?.data?.code
      if (code === 'context_expired' || code === 'context_invalid' || status === 404 || status === 403) setLocked(true)
      setError(code === 'context_expired' ? 'This conversation expired after 15 minutes of inactivity. Start a new conversation to use current evidence.'
        : code === 'context_invalid' ? 'This conversation could not be verified. Start a new conversation.'
        : status === 409 ? 'Academic records changed while preparing the answer. Ask again to use current evidence.'
        : status === 400 || status === 404 || status === 403 ? 'This conversation or academic scope is unavailable. Choose an authorized course or start a new conversation.'
          : 'The assistant could not complete this request. Try again or open your academic workspace.')
    } finally {
      if (active.current === operation) {
        active.current = null
        setBusy(false)
      }
    }
  }

  return <section className="v3a" aria-labelledby="v3a-title">
    <header className="v3a-head">
      <div><p>{role === 'teacher' ? 'Teaching' : 'Learning'} workspace</p><h1 id="v3a-title">Academic AI Assistant</h1>
        <p>{role === 'teacher' ? 'Review your assigned course evidence and plan support.' : 'Understand your released results and plan your next steps.'}</p></div>
      <button type="button" className="ed-button" onClick={() => reset()}>New conversation</button>
    </header>
    <div className="v3a-layout">
      <div className="v3a-chat">
        <section className="v3a-thread" ref={thread} tabIndex={0} role="log" aria-label="Conversation" aria-live="polite" aria-relevant="additions">
          {turns.length === 0 && <div className="v3a-welcome">
            <h2>{role === 'teacher' ? 'Who could use support?' : 'What would you like help with?'}</h2>
            <div className="v3a-chips">{suggestions.map(text => <button key={text} type="button"
              className="ed-button" onClick={() => ask(text)}>{text}</button>)}</div></div>}
          {turns.map((turn, index) => turn.question ? <div className="v3a-question" key={index}><small>You</small>
            <p>{turn.question}</p></div> : <Answer value={turn.answer} ask={ask} key={index} />)}
          {busy && <p className="v3a-progress" role="status">Reviewing the evidence available for your question…</p>}
        </section>
        <form className="v3a-compose" aria-busy={busy} onSubmit={event => { event.preventDefault(); ask(question) }}>
          {error && <p role="alert">{error}</p>}
          {!error && followups?.length > 0 && <div className="v3a-chips v3a-followups" aria-label="Suggested follow-ups">
            {followups.map(text => <button key={text} className="ed-button" type="button" onClick={() => ask(text)}>{text}</button>)}
          </div>}
          <label htmlFor="v3a-question">Ask an academic question</label>
          <div><textarea id="v3a-question" ref={input} maxLength={480} value={question}
            rows={2} placeholder="Ask about a result, next step or target…" onChange={event => setQuestion(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault()
                ask(question)
              }
            }} />
            <button className="ed-button ed-primary" disabled={busy || locked || !question.trim() || turns.length >= 24}>
              {busy ? 'Working…' : error && !locked ? 'Retry' : 'Ask'}</button></div>
          {turns.length >= 24 && <p role="status">Start a new conversation to continue.</p>}
        </form>
      </div>
      <aside className="v3a-context">
        <h2>Academic context</h2>
        <label>Course<select value={context.offering ?? ''} onChange={event =>
          reset(event.target.value ? { offering: Number(event.target.value) } : {})}>
          <option value="">{role === 'teacher' ? 'My assigned courses' : 'My enrolled courses'}</option>
          {data.courses.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        {context.learner && <p>Learner report selected. Follow-up questions use the selected learner.</p>}
        <p>Context expires after 15 minutes between turns and clears when you leave.</p>
      </aside>
    </div>
  </section>
}

export default function V3Assistant() {
  const { overview, selected } = useInstitutions()
  const [search] = useSearchParams()
  const [current, setCurrent] = useState(null)
  const [version, retry] = useState(0)
  const id = overview?.id
  const membership = selected?.membership_id
  const endpoint = '/institutions/' + id + '/academic-assistant/'
  const offering = validId(search.get('offering'))
  const learner = validId(search.get('learner'))
  useEffect(() => {
    if (!id || !membership) return
    const abort = new AbortController()
    api.get(endpoint, { signal: abort.signal }).then(({ data }) => {
      if (!abort.signal.aborted) setCurrent({ id, membership, data })
    }).catch(() => {
      if (!abort.signal.aborted) setCurrent({ id, membership, error: true })
    })
    return () => abort.abort()
  }, [endpoint, id, membership, version])
  if (current?.id !== id || current?.membership !== membership) return <InstitutionState title="Loading academic assistant" loading />
  if (current.error) return <InstitutionState title="Academic assistant unavailable" onRetry={() => {
    setCurrent(null)
    retry(value => value + 1)
  }} />
  const initial = offering ? { offering, ...(learner ? { learner } : {}) } : {}
  return <Chat key={[id, membership, offering, learner].join(':')} endpoint={endpoint} data={current.data} initial={initial} />
}
