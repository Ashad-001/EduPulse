import { useEffect, useState } from 'react'
import api from '../services/api'
import { evaluationRows, metricDomain, primaryLeaders } from './researchData'
import './research-lab.css'

const metrics = { mae: 'MAE', rmse: 'RMSE', r2: 'R²' }
const format = value => Number.isFinite(value) ? value.toFixed(6) : 'Unavailable'

function Comparison({ report }) {
  const [evaluation, setEvaluation] = useState('cv')
  const [metric, setMetric] = useState('mae')
  const rows = evaluationRows(report.methods, evaluation, metric)
  const leaders = primaryLeaders(report.methods)
  const domain = metricDomain(rows.map(row => row.value))
  const position = value => (value - domain.min) / (domain.max - domain.min) * 100
  const zero = position(0)
  const ridge = report.methods.find(row => row.id === 'ridge')
  const linear = report.methods.find(row => row.id === 'linear_regression')
  const delta = linear.cv.mae.mean - ridge.cv.mae.mean
  return <>
    <section className="rl-verdict" aria-labelledby="rl-verdict-heading"><div><p className="ed-eyebrow">PRIMARY CRITERION · TRAINING CV MAE</p><h2 id="rl-verdict-heading">The simplest reference earns its place.</h2><p><strong>{leaders.overall.label}</strong> has the lowest mean absolute error across all five methods in training CV and on this holdout. It is a baseline, not a trained model.</p></div><dl><div><dt>Best baseline by CV MAE</dt><dd>{leaders.overall.label}<small>{format(leaders.overall.cv.mae.mean)} grade points</small></dd></div><div><dt>Best learned candidate by CV MAE</dt><dd>{leaders.learned.label}<small>{format(leaders.learned.cv.mae.mean)} grade points</small></dd></div></dl></section>
    <section className="ed-card rl-explorer" aria-labelledby="rl-comparison-heading">
      <div className="rl-section-heading"><div><p className="ed-eyebrow">EVALUATION EXPLORER</p><h2 id="rl-comparison-heading">Compare the evidence.</h2></div><label className="rl-metric-control">Chart metric<select value={metric} onChange={event => setMetric(event.target.value)}>{Object.entries(metrics).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label></div>
      <div className="rl-evaluation-controls" role="group" aria-label="Evaluation dataset"><button className="ed-button" aria-pressed={evaluation === 'cv'} onClick={() => setEvaluation('cv')}>Cross-validation</button><button className="ed-button" aria-pressed={evaluation === 'test'} onClick={() => setEvaluation('test')}>Held-out test set</button></div>
      <p className="rl-scope" role="status">{evaluation === 'cv' ? `${report.cross_validation.fold_count}-fold CV on ${report.split.train_count} training records only. Values are unweighted fold means; ± is population fold SD, not a confidence interval.` : `${report.split.test_count} held-out observations, evaluated once per method. This is the previously reported holdout, not a fresh external test set.`}</p>
      <figure className="rl-figure" aria-describedby="rl-chart-description"><figcaption id="rl-chart-description">{metrics[metric]} comparison · {metric === 'r2' ? 'Higher is better; negative values are retained. R² is not an accuracy percentage.' : 'Lower is better. Error is in native 0–20 grade points.'} Exact values and {evaluation === 'cv' ? 'fold standard deviations' : 'all metrics'} are in the table below.</figcaption>
        <ol className="rl-chart" key={evaluation + metric}>{rows.map(row => <li key={row.id}><div className="rl-chart-label"><span>{row.label}</span><span>{format(row.value)}{row.sd !== null && <small> ± {format(row.sd)}</small>}</span></div><div className="rl-chart-track" aria-hidden="true"><span className="rl-zero" style={{ left: zero + '%' }} /><span className={'rl-chart-bar ' + (row.kind === 'learned' ? 'rl-learned-bar' : '')} style={{ left: Math.min(zero, position(row.value)) + '%', width: Math.abs(position(row.value) - zero) + '%' }} /></div></li>)}</ol>
      </figure>
      <div className="rl-table-region" tabIndex={0} role="region" aria-label="Scrollable model comparison table"><table className="rl-table"><caption>{evaluation === 'cv' ? 'Training-only cross-validation: mean ± fold SD' : 'Held-out test results'} · native grade scale {report.contract.native_scale.join('–')}</caption><thead><tr><th scope="col">Method</th><th scope="col">Type</th>{Object.values(metrics).map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead><tbody>{report.methods.map(method => <tr key={method.id}><th scope="row">{method.label}{method.id === leaders.overall.id && <small>Lowest primary CV MAE</small>}{method.id === leaders.learned.id && <small>Selected learned candidate · CV MAE</small>}</th><td>{method.kind === 'baseline' ? 'Baseline' : 'Learned'}</td>{Object.keys(metrics).map(key => <td key={key}>{format(evaluation === 'cv' ? method.cv[key].mean : method.test[key])}{evaluation === 'cv' && <small>± {format(method.cv[key].std)}</small>}</td>)}</tr>)}</tbody></table></div>
      <p className="ed-caption">Selection uses training-only CV MAE, never test results. Other metrics may rank methods differently: Linear/Ridge have lower CV RMSE and higher CV R² than carry-forward. Baseline and candidate labels do not change when you explore another metric.</p>
    </section>
    <section className="rl-interpretation" aria-labelledby="rl-interpretation-heading"><div><p className="ed-eyebrow">READING THE RESULT</p><h2 id="rl-interpretation-heading">Complexity needs evidence.</h2></div><div><h3>Why carry-forward leads on MAE</h3><p>Using the first-period grade unchanged produced lower absolute error than the fitted mappings here. Continuity between early and final grades is a plausible interpretation, not an established cause. This result is specific to the recorded experiment.</p><h3>A very small Ridge advantage</h3><p>Ridge improves on Linear Regression’s mean CV MAE by {format(delta)} grade points. This tiny observed difference does not establish statistical significance or a practically meaningful advantage.</p><h3>No deployment conclusion</h3><p>The learned candidates do not beat carry-forward on the primary CV MAE criterion. This comparison does not justify deploying a learned model from this study, nor does it validate an institutional support decision.</p></div></section>
  </>
}

export default function ResearchLab() {
  const [reload, setReload] = useState(0)
  const [state, setState] = useState({ loading: true, report: null, error: null })
  useEffect(() => {
    const controller = new AbortController()
    setState({ loading: true, report: null, error: null })
    api.get('/research/benchmarks/uci-math-g1/', { signal: controller.signal }).then(({ data }) => {
      if (data?.schema_version !== 1 || !Array.isArray(data.methods) || data.methods.length !== 5) throw new Error('Invalid aggregate response')
      if (!controller.signal.aborted) setState({ loading: false, report: data, error: null })
    }).catch(error => {
      if (!controller.signal.aborted) setState({ loading: false, report: null, error: error.response?.status === 503 ? 'unavailable' : 'error' })
    })
    return () => controller.abort()
  }, [reload])
  const report = state.report
  return <div className="ed-dashboard rl-page" aria-busy={state.loading}>
    <header className="ed-page-heading"><div><p className="ed-eyebrow">RESEARCH LAB / OFFLINE BENCHMARK</p><h1>Let the baseline set the bar.</h1><p>This retrospective experiment uses the public UCI Student Performance Mathematics dataset from Portuguese secondary schools. It reports aggregate research results separately from fictional institutional demo records. It uses no live university data and makes no live student predictions.</p></div><button className="ed-button" disabled={state.loading} onClick={() => setReload(value => value + 1)}>{state.loading ? 'Loading research…' : 'Reload research'}</button></header>
    {state.loading && <section className="ed-card" role="status"><h2>Loading the recorded experiment</h2><div className="ed-skeleton ed-skeleton-large" /></section>}
    {state.error && <section className="ed-card rl-error" role="alert"><h2>{state.error === 'unavailable' ? 'Research report unavailable' : 'Research could not be loaded'}</h2><p>{state.error === 'unavailable' ? 'The recorded aggregate results or provenance are missing or invalid. No replacement figures are shown.' : 'Check your connection and try again. No cached results are presented as current.'}</p><button className="ed-button" onClick={() => setReload(value => value + 1)}>Retry research</button></section>}
    {report && <>
      <section className="rl-overview" aria-labelledby="rl-overview-heading"><div><span className="ed-status">Retrospective research</span><h2 id="rl-overview-heading">{report.dataset.name}</h2><p>{report.provenance.subject} · Predict the final-period grade from the first-period grade.</p><div className="rl-contract"><span>{report.contract.features.join(', ')}</span><span aria-label="predicts">→</span><span>{report.contract.target}</span></div><p>G2 is reserved for a later checkpoint and excluded here.</p></div><dl><div><dt>Records</dt><dd>{report.dataset.rows}</dd></div><div><dt>Native grade scale</dt><dd>{report.contract.native_scale.join('–')}</dd></div><div><dt>Training / test</dt><dd>{report.split.train_count} / {report.split.test_count}</dd></div><div><dt>Split seed</dt><dd>{report.split.seed}</dd></div><div><dt>Cross-validation</dt><dd>{report.cross_validation.fold_count} folds · training only</dd></div></dl></section>
      <Comparison report={report} />
      <section className="ed-card rl-provenance" aria-labelledby="rl-limits-heading"><div><p className="ed-eyebrow">PROVENANCE & LIMITS</p><h2 id="rl-limits-heading">Know where the evidence ends.</h2><ul><li>Portuguese secondary-school records from two schools; not university or Bahrain institutional data.</li><li>Retrospective, single random holdout. No temporal or external validation is established.</li><li>Fold SD describes variation across folds; it is not a confidence interval.</li><li>Grades are outcomes, not causal explanations or proof that an intervention works.</li><li>This G1 → G3 study does not validate EduPulse’s separate four-feature prediction contract.</li></ul><p className="ed-caption">Recorded report limitations: {report.limitations}</p></div><div><h3>Attribution</h3><p>{report.provenance.citation}</p><p>Creator: {report.provenance.creator}</p><div className="rl-provenance-links"><a href={report.provenance.official_url} target="_blank" rel="noreferrer">Official UCI dataset ↗</a><a href={report.provenance.doi_url} target="_blank" rel="noreferrer">DOI {report.dataset.doi} ↗</a><a href={report.provenance.license_url} target="_blank" rel="noreferrer">{report.provenance.license} licence ↗</a></div><p className="ed-caption rl-checksum">Dataset CSV SHA-256<br />{report.dataset.csv_sha256}</p></div></section>
    </>}
    <aside className="rl-production"><span className="ed-status">Not a serving model</span><div><h2>Research and production are separate.</h2><p>This lab reads recorded aggregate results. It does not train models, run inference or supply the model serving EduPulse predictions. Benchmark results do not generate student warnings or use institutional student records.</p></div></aside>
  </div>
}
