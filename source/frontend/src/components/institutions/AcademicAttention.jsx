import { Link } from 'react-router-dom'
import { DateValue } from './InstitutionUI'
import { attentionReason, attentionStatus, ruleLabels, supportPath } from '../../pages/academicAttentionData'
import './academic-attention.css'

function Signal({ item, profilePath, showLearner, supportEnabled }) {
  const title = ruleLabels[item.category]
  return <details className="aa-signal">
    <summary>
      <span><strong>{title}</strong>{item.topic && <span> · {item.topic}</span>}</span>
      <small>{showLearner && <>{item.student_name ?? `Enrollment ${item.enrollment_id}`} · </>}{item.evidence.length} supporting records</small>
    </summary>
    <div className="aa-signal-body">
      <p>{item.why}</p>
      <p><strong>Suggested action</strong> {item.action}</p>
      <p><strong>Rule</strong> {item.rule_id} · {item.policy_id} / {item.policy_version}</p>
      <ul className="aa-support">{item.evidence.map(row => <li key={row.reference}>
        <Link className="ed-text-button" to={supportPath(profilePath, row.assessment_id)}>{row.title}</Link>
        <span>{row.assessment_at ? <DateValue value={row.assessment_at} /> : 'Assessment date unknown'}
          {row.score !== null ? <> · <strong>{row.score}/{row.maximum_score}</strong></> : <> · Confirmed unsubmitted</>}
          {row.expectation !== null && <> · Expectation {row.expectation}%</>}</span>
        {row.deadline && <small>Effective deadline <DateValue value={row.deadline} />
          {' · Confirmed '}<DateValue value={row.confirmation_at} /></small>}
        <small>Record {row.reference} · Provenance {row.provenance_reference}</small>
      </li>)}</ul>
      {item.limitations.length > 0
        ? <ul>{[...new Set(item.limitations.map(attentionReason))].map(reason => <li key={reason}>{reason}</li>)}</ul>
        : <p>Cited records passed the evidence checks.</p>}
      {supportEnabled && item.digest && <Link className="ed-button"
        to={`${profilePath}?${new URLSearchParams({ view: 'support', signal: item.digest })}`}>Plan teacher support</Link>}
    </div>
  </details>
}

export default function AcademicAttention({ attention, coursePath, profilePath, supportEnabled }) {
  const data = attention ?? { status: 'not_evaluated', signals: [], concerns: ['approved_feed_unavailable'] }
  const signals = data.signals ?? []
  return <div className="aa">
    <div className="tc-status-feature aa-status" data-status={data.status}>
      <span className="tc-status-dot" aria-hidden="true" />
      <div><h3>{attentionStatus(data.status)}</h3>
        {signals.length > 0 && <p>Advisory only · Teacher review required</p>}
        {data.status === 'not_evaluated' && <p>{attentionReason(data.concerns?.[0])}</p>}
      </div>
    </div>
    {Number.isInteger(data.evaluated) && <dl className="aa-counts">
      <div><dt>Fully evaluated</dt><dd>{data.evaluated}</dd></div>
      <div><dt>Incomplete or unevaluated</dt><dd>{data.not_evaluated}</dd></div>
      <div><dt>Students with signals</dt><dd>{data.students_with_signals}</dd></div>
    </dl>}
    {data.policy && <p className="aa-policy">Policy {data.policy.id} / {data.policy.version} · <DateValue value={data.policy.evaluated_at} /></p>}
    {signals.map(item => <Signal key={JSON.stringify([item.enrollment_id, item.category, item.topic])}
      item={item} showLearner={!profilePath} supportEnabled={supportEnabled}
      profilePath={profilePath ?? `${coursePath}/roster/${item.enrollment_id}`} />)}
    {data.concerns?.length > 0 && <details className="te-disclosure aa-quality">
      <summary>Evidence quality and coverage</summary>
      <ul>{[...new Set(data.concerns.map(attentionReason))].map(reason => <li key={reason}>{reason}</li>)}</ul>
    </details>}
    {data.evaluations && <details className="te-disclosure aa-quality">
      <summary>Evaluation by rule</summary>
      <dl>{data.evaluations.map(rule => <div key={rule.category}>
        <dt>{ruleLabels[rule.category]}</dt><dd>{attentionStatus(rule.status)}</dd>
        {rule.reasons.length > 0 && <dd>{[...new Set(rule.reasons.map(attentionReason))].join(' ')}</dd>}
      </div>)}</dl>
    </details>}
  </div>
}
