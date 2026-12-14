import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import api from '../services/api'
import useInstitutions from '../context/InstitutionContext'
import './intelligence-preview.css'

const rules = {
  declining_performance: 'Declining performance',
  confirmed_missing_submissions: 'Confirmed missing submissions',
  below_expectation: 'Below configured expectations',
  evidence_quality: 'Evidence quality and completeness',
}

const states = {
  attention_signal: 'Review suggested',
  no_signal: 'No signal under this policy',
  insufficient_evidence: 'Insufficient evidence',
  invalid_or_conflicting: 'Invalid or conflicting evidence',
  not_evaluable: 'Could not evaluate',
}

const supports = {
  declining_performance: 'Consider checking in and asking which topics would benefit from more practice.',
  confirmed_missing_submissions: 'Consider checking for barriers to submission and discussing a next step.',
  below_expectation: 'Consider reviewing the relevant feedback and offering targeted practice.',
  evidence_quality: 'Consider verifying the source records before drawing an academic conclusion.',
}

const readable = value => value.replaceAll('_', ' ')

function Evidence({ evidence }) {
  return <li>
    <strong>{evidence.reference}</strong>
    <dl>
      <div><dt>Assessment time</dt><dd>{evidence.assessment_at ?? 'Unavailable'}</dd></div>
      <div><dt>Source revision</dt><dd>{evidence.source_revision ?? 'Unavailable'}</dd></div>
      <div><dt>Provenance reference</dt><dd>{evidence.provenance_reference ?? 'Unavailable'}</dd></div>
      {evidence.raw_score !== null && <div><dt>Recorded score</dt><dd>{evidence.raw_score} / {evidence.maximum_score}</dd></div>}
      {evidence.expectation_threshold !== null && <div><dt>Expectation threshold</dt><dd>{evidence.expectation_threshold}%</dd></div>}
      {evidence.deadline && <div><dt>Deadline</dt><dd>{evidence.deadline} ({evidence.deadline_timezone})</dd></div>}
      {evidence.non_submission_confirmed_at && <div><dt>Non-submission confirmed</dt><dd>{evidence.non_submission_confirmed_at}</dd></div>}
    </dl>
  </li>
}

function Outcome({ signal }) {
  return <section className="ed-card ip-outcome">
    <p className="ip-state" data-outcome={signal.outcome}>{states[signal.outcome]}</p>
    <h3>{rules[signal.signal_type]}</h3>
    <p>{signal.explanation}</p>
    {!!signal.missing_information.length && <p><strong>Missing information</strong> · {signal.missing_information.map(readable).join(', ')}</p>}
    {!!signal.limitations.length && <p><strong>Limitations</strong> · {signal.limitations.map(readable).join(', ')}</p>}
    {signal.outcome === 'attention_signal' && <p><strong>Illustrative next step</strong> · {supports[signal.signal_type]}</p>}
    {signal.outcome === 'insufficient_evidence' && <p><strong>Illustrative next step</strong> · {supports.evidence_quality}</p>}
    <details>
      <summary>Evidence and policy</summary>
      {signal.evidence.length ? <ul className="ip-evidence">{signal.evidence.map(row => <Evidence key={row.reference} evidence={row} />)}</ul>
        : <p>This outcome has no cited evidence rows.</p>}
      <p><strong>Checkpoint</strong> · {signal.evaluated_at}</p>
      <p><strong>Policy</strong> · {signal.policy_id} / {signal.policy_version}</p>
      <dl>{signal.condition.map(([key, value]) => <div key={key}><dt>{readable(key)}</dt><dd>{readable(value)}</dd></div>)}</dl>
    </details>
  </section>
}

function StaffPreview({ scenarios, role }) {
  const [index, setIndex] = useState(0)
  const scenario = scenarios[index]
  return <>
    {role === 'institution_admin' && <section className="ed-card ip-overview">
      <h2>Synthetic evaluation overview</h2>
      <p>{scenarios.length} selected cases demonstrate four independent rules.</p>
      <ul>{Object.values(rules).map(label => <li key={label}>{label}</li>)}</ul>
    </section>}
    <section className="ed-card ip-picker">
      <label htmlFor="ip-scenario">Explore a synthetic scenario</label>
      <select id="ip-scenario" value={index} onChange={event => setIndex(Number(event.target.value))}>
        {scenarios.map((row, i) => <option key={row.identifier} value={i}>{row.title}</option>)}
      </select>
      <p className="ed-eyebrow">{scenario.subject} · {scenario.identifier}</p>
      <h2>{scenario.title}</h2>
      <p>{scenario.description}</p>
    </section>
    <div className="ip-results" key={scenario.identifier}>{scenario.outcomes.map(signal => <Outcome key={signal.signal_type} signal={signal} />)}</div>
  </>
}

export default function IntelligencePreview() {
  const { institutionId } = useParams()
  const { selected } = useInstitutions()
  const [response, setResponse] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const scope = [institutionId, selected.membership_id, selected.institutional_role, attempt].join(':')
  const current = response?.scope === scope ? response : null

  useEffect(() => {
    const controller = new AbortController()
    api.get('/demo/institutions/' + institutionId + '/intelligence/', { signal: controller.signal })
      .then(({ data }) => {
        if (!controller.signal.aborted) setResponse({ scope, data })
      })
      .catch(() => {
        if (!controller.signal.aborted) setResponse({ scope, error: true })
      })
    return () => controller.abort()
  }, [institutionId, scope])

  const data = current?.data
  const valid = data?.synthetic === true && data.role === selected.institutional_role &&
    (data.role === 'student' ? Boolean(data.example) : Boolean(data.scenarios?.length))
  return <div className="ip-page">
    <header className="ip-heading">
      <Link className="ed-text-button" to={'/institutions/' + institutionId}>Back to dashboard</Link>
      <p className="ed-eyebrow">DEMO ONLY / EXPLAINABLE RULES</p>
      <h1>Student Success Intelligence Preview</h1>
      <p>Explore how evidence, policy and data quality shape a possible support conversation. All scenario identities and evidence are simulated.</p>
    </header>
    {!current && <p role="status">Evaluating synthetic scenarios…</p>}
    {current && !valid && <div className="ed-card" role="alert"><p>The synthetic preview is unavailable.</p><button className="ed-button" onClick={() => setAttempt(value => value + 1)}>Retry preview</button></div>}
    {valid && (data.role === 'student' ? <section className="ed-card ip-outcome">
      <p className="ed-eyebrow">SIMULATED MESSAGE · GENERAL EXAMPLE</p>
      <h2>A check-in about coursework</h2>
      <p><strong>{rules[data.example.signal_type]}</strong> · {states[data.example.outcome]}</p>
      <p>Recent quiz results in this example suggest a check-in could help. A teacher could ask which topics feel difficult and discuss a manageable next step.</p>
      <p>This example is fictional and does not describe your progress.</p>
    </section> : <StaffPreview scenarios={data.scenarios} role={data.role} />)}
  </div>
}
