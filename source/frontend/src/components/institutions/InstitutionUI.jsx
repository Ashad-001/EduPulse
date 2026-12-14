import { Link } from 'react-router-dom'
import AppIcon from '../layout/AppIcon'
import { institutionDate, institutionStatus } from './institutionPresentation'

export function DateValue({ value, dateOnly = false }) {
  const { label, dateTime } = institutionDate(value, { dateOnly })
  return dateTime ? <time dateTime={dateTime} title={dateTime}>{label}</time> : label
}

export function StatusBadge({ value }) {
  const { label, tone } = institutionStatus(value)
  return <span className="iw-status-badge" data-tone={tone}>{label}</span>
}

export function InstitutionBrand() {
  return <Link to="/" className="ed-brand" aria-label="EduPulse public website"><AppIcon name="pulse" /><span>EduPulse</span></Link>
}

export function InstitutionState({ title, children, loading = false, onRetry }) {
  return <section className="iw-state ed-card" aria-busy={loading}>
    <h2>{title}</h2><p>{children}</p>
    {loading && <div className="iw-skeleton" aria-hidden="true"><span /><span /><span /></div>}
    {onRetry && <button className="ed-button ed-primary" onClick={onRetry}>Retry</button>}
  </section>
}
