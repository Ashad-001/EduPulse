import { validDate } from '../../services/academicData.js'

const calendarOptions = { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' }
const timestampOptions = { ...calendarOptions, hour: '2-digit', minute: '2-digit', timeZoneName: 'short' }
const timestampPattern = /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/
const calendarFormatter = new Intl.DateTimeFormat(undefined, calendarOptions)
const timestampFormatter = new Intl.DateTimeFormat(undefined, timestampOptions)

export function institutionDate(value, { dateOnly = false, locale } = {}) {
  if (value == null || value === '') return { label: 'Not recorded', dateTime: null }
  const valid = dateOnly ? validDate(value) :
    typeof value === 'string' && timestampPattern.test(value) && validDate(value.slice(0, 10)) && Number.isFinite(Date.parse(value))
  if (!valid) return { label: 'Date unavailable', dateTime: null }

  // Calendar dates are anchored and rendered in UTC to preserve their day.
  // Event timestamps are parsed with their offset and displayed in explicit UTC.
  const date = new Date(dateOnly ? value + 'T00:00:00Z' : value)
  const formatter = locale
    ? new Intl.DateTimeFormat(locale, dateOnly ? calendarOptions : timestampOptions)
    : dateOnly ? calendarFormatter : timestampFormatter
  return { label: formatter.format(date), dateTime: value }
}

const statuses = {
  active: { label: 'Active', tone: 'ready' },
  open: { label: 'Open', tone: 'ready' },
  local: { label: 'Local', tone: 'ready' },
  inactive: { label: 'Inactive', tone: 'neutral' },
  deactivated: { label: 'Deactivated', tone: 'neutral' },
  revoked: { label: 'Revoked', tone: 'neutral' },
  withdrawn: { label: 'Withdrawn', tone: 'neutral' },
  planned: { label: 'Planned', tone: 'neutral' },
  closed: { label: 'Closed', tone: 'neutral' },
  archived: { label: 'Archived', tone: 'neutral' },
  completed: { label: 'Completed', tone: 'neutral' },
  external: { label: 'External', tone: 'neutral' },
  unconfigured: { label: 'Unconfigured', tone: 'warning' },
}

export function institutionStatus(value) {
  if (typeof value === 'string' && Object.hasOwn(statuses, value)) return statuses[value]
  return { label: value == null || value === '' ? 'Status unavailable' : 'Unknown status', tone: 'neutral' }
}
