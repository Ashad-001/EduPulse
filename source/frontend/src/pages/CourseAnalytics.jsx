import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import api from '../services/api'
import { DateValue, InstitutionState } from '../components/institutions/InstitutionUI'
import { categoryLabel } from './teacherCommandData'
import { performanceFilters, resultLabel } from './courseAnalyticsData'
import '../components/institutions/course-analytics.css'

function Bars({ title, rows, maximum, unit }) {
  return <figure className="ca-bars">
    <figcaption>{title}</figcaption>
    <ul>{rows.map(row => <li key={row.key}>
      <span>{row.label}{row.sample && <small>{row.sample}</small>}</span>
      <span className="ca-track" aria-hidden="true"><span style={{ width: `${100 * row.value / maximum}%` }} /></span>
      <strong>{row.value}{unit}</strong>
    </li>)}</ul>
  </figure>
}

function Distribution({ assessment }) {
  if (!assessment.distribution) return <p>Distribution and class mean withheld. {assessment.numeric_n} released numeric scores; at least 3 are required.</p>
  return <Bars title={`Score distribution · ${assessment.numeric_n} released numeric scores`}
    rows={assessment.distribution.map(band => ({ key: band.band, label: `${band.band}%`, value: band.count }))}
    maximum={assessment.numeric_n} unit="" />
}

function Participation({ assessment }) {
  const { submitted, verified_expected: expected, unknown } = assessment.participation
  if (!expected) return 'Unavailable · obligation and coverage unverified'
  return <><progress className="ca-participation" value={submitted} max={expected}
    aria-label={`Verified submissions for ${assessment.title}`} />
    <span>{submitted}/{expected} verified expected · {unknown} unknown</span></>
}

function AssessmentCatalogue({ data, base }) {
  if (!data.assessments.length) return <div className="tc-empty"><h3>No verified assessments</h3><p>No approved assessment catalogue or dates are available for this offering.</p></div>
  return <div className="ca-catalogue">{data.categories.map(category => <section key={category}>
    <h3>{categoryLabel(category)}</h3>
    {data.assessments.filter(item => item.category === category).map(item => <details className="tc-disclosure" key={item.id}>
      <summary>{item.title} <span>{item.released}/{item.roster_size} released</span></summary>
      <dl className="ca-facts">
        <div><dt>Maximum score</dt><dd>{item.maximum_score ?? 'Unavailable'}</dd></div>
        <div><dt>Assessment date</dt><dd><DateValue value={item.assessed_on} dateOnly /></dd></div>
        <div><dt>Due</dt><dd><DateValue value={item.due_at ?? item.due_date} dateOnly={!item.due_at} /></dd></div>
        <div><dt>Class mean</dt><dd>{item.average_percent === null ? 'Withheld' : `${item.average_percent}% · n=${item.numeric_n}`}</dd></div>
        <div><dt>Unreleased / Missing / No recorded result</dt><dd>{item.unreleased} / {item.missing} / {item.not_recorded}</dd></div>
        <div><dt>Verified submissions</dt><dd><Participation assessment={item} /></dd></div>
      </dl>
      <Distribution assessment={item} />
      <Link className="ed-text-button" to={`${base}?section=performance&assessment=${encodeURIComponent(item.id)}`}>Compare released student results</Link>
    </details>)}
  </section>)}</div>
}

function Students({ data, base, params, setParams }) {
  const filters = performanceFilters(params)
  const [search, setSearch] = useState(filters.q)
  const update = changes => setParams({ section: 'performance', ...filters, page: 1, ...changes })
  const { comparison } = data
  const selected = data.assessments.find(item => item.id === comparison.assessment_id)
  return <section aria-labelledby="ca-students">
    <h3 id="ca-students">Student comparison</h3>
    <form className="tc-filters" onSubmit={event => { event.preventDefault(); update({ q: search.trim() }) }}>
      <label>Find a student<input type="search" maxLength={100} value={search} onChange={e => setSearch(e.target.value)} /></label>
      <label>Assessment<select value={comparison.assessment_id ?? ''} onChange={e => update({ assessment: e.target.value })}>
        {data.assessments.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select></label>
      <label>Sort by<select value={filters.sort} onChange={e => update({ sort: e.target.value })}>
        <option value="name">Student name</option><option value="highest">Highest score</option><option value="lowest">Lowest score</option>
      </select></label>
      <button className="ed-button" type="submit">Search</button>
    </form>
    <div className="tc-table ca-student-table" role="region" aria-label="Authorized student performance comparison" tabIndex={0}>
      <table><caption className="ed-sr-only">{selected?.title} · Student results</caption>
        <thead><tr><th scope="col">Student</th><th scope="col">Score</th><th scope="col">Release status</th></tr></thead>
        <tbody>{comparison.results.map(row => {
          const result = resultLabel(row)
          return <tr key={row.enrollment_id}>
            <th scope="row"><Link className="ed-text-button" to={`${base}/roster/${row.enrollment_id}`}>{row.display_name}</Link>
              {row.identifier && <small>{row.identifier}</small>}</th>
            <td data-label="Score">{result.value === null ? 'Unavailable' : `${result.value}/${selected.maximum_score} · ${row.percent}%`}</td>
            <td data-label="Release status">{result.state}</td>
          </tr>
        })}</tbody>
      </table>
    </div>
    {!comparison.count && <p>No authorized students match these filters.</p>}
    {(comparison.previous || comparison.next) && <nav className="tc-pagination" aria-label="Student comparison pages">
      <button className="ed-button" disabled={!comparison.previous} onClick={() => update({ page: filters.page - 1 })}>Previous</button>
      <button className="ed-button" disabled={!comparison.next} onClick={() => update({ page: filters.page + 1 })}>Next</button>
    </nav>}
  </section>
}

function Performance({ data, base, params, setParams }) {
  const comparable = data.assessments.filter(item => item.average_percent !== null)
  const mean = data.course_average
  return <>
    {mean && <dl className="ca-summary"><div><dt>Mean of assessment percentages</dt><dd>{mean.percent}%</dd>
      <p>{mean.assessments} assessments, equally weighted · {mean.excluded_assessments} excluded · descriptive only</p></div></dl>}
    {comparable.length ? <Bars title="Released assessment averages · 0–100%"
      rows={comparable.map(item => ({ key: item.id, label: item.title, value: item.average_percent,
        sample: `n=${item.numeric_n} of ${item.roster_size} active students` }))} maximum={100} unit="%" />
      : <div className="tc-empty"><h3>Class aggregates withheld</h3><p>Each average and distribution needs at least 3 released numeric scores.</p></div>}
    {data.timeline.length > 0 && <Bars title="Assessment averages by verified assessment date"
      rows={data.timeline.map(row => ({ key: row.id, label: row.title, value: row.average_percent,
        sample: `${row.assessed_on} · n=${row.numeric_n}` }))} maximum={100} unit="%" />}
    {data.insights.length > 0 && <section><h3>Verified submission observations</h3>
      <ul>{data.insights.map(item => <li key={item.assessment_id}>{item.title} · {item.confirmed_non_submissions} of {item.verified_expected} verified expected submissions not received · {item.unknown} unknown</li>)}</ul>
    </section>}
    <Students key={params.get('q') ?? ''} data={data} base={base} params={params} setParams={setParams} />
  </>
}

export default function CourseAnalytics({ base, mode }) {
  const [params, setParams] = useSearchParams()
  const query = new URLSearchParams(mode === 'performance' ? performanceFilters(params) : {}).toString()
  const path = `${base}/academic-performance/?${query}`
  const [response, setResponse] = useState(null)
  const [retry, setRetry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    const load = () => api.get(path, { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setResponse({ path, data })
    }).catch(() => {
      if (!controller.signal.aborted) setResponse({ path, error: true })
    })
    load()
    window.addEventListener('focus', load)
    return () => { controller.abort(); window.removeEventListener('focus', load) }
  }, [path, retry])
  const assessments = mode === 'assessments'
  const label = assessments ? 'Assessment intelligence' : 'Class performance'
  const current = response?.path === path ? response : null
  const data = current?.data
  return <section className="ed-card tc-section ca-workspace" id={`tc-${mode}`} aria-labelledby="ca-title" aria-busy={!current}>
    <h2 id="ca-title">{label}</h2>
    {!current ? <InstitutionState title={`Loading ${label.toLowerCase()}`} loading />
      : current.error ? <InstitutionState title={`${label} unavailable`} onRetry={() => setRetry(value => value + 1)}>The current data or access could not be verified.</InstitutionState>
        : data.availability !== 'available' || !data.assessments.length ? <div className="tc-empty">
          <h3>{assessments ? 'No verified assessment catalogue' : 'Canonical performance unavailable'}</h3>
          <p>{assessments ? 'No approved definitions or assessment dates are available for this offering.' : 'Class averages and student comparisons require approved and released results.'}</p>
          <Link className="ed-text-button" to={`${base}?section=evidence`}>View separate Moodle source evidence</Link>
        </div> : assessments ? <AssessmentCatalogue data={data} base={base} />
          : <Performance data={data} base={base} params={params} setParams={setParams} />}
  </section>
}
