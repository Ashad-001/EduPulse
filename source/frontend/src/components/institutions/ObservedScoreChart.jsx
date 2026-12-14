import { orderedEvidence } from '../../pages/teacherEvidence'
import './observed-score.css'

export default function ObservedScoreChart({ rows }) {
  return <figure className="os-chart" aria-label="Observed Moodle scores on a zero to 100 scale">
    <figcaption>Observed Moodle scores <span>0–100 scale</span></figcaption>
    <div className="os-axis" aria-hidden="true"><span>0</span><span>50</span><span>100</span></div>
    {orderedEvidence(rows).map(row => <div className="os-row" key={row.packet_id}>
      <span>{row.title}</span>
      <div className="os-track" aria-hidden="true"><span style={{ width: `${row.score}%` }} /></div>
      <strong>{row.score}<span>/{row.maximum_score}</span></strong>
    </div>)}
  </figure>
}
