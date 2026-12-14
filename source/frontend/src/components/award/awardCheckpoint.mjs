const names = { week_2: 'Week 2', week_6: 'Week 6', midterm: 'Midterm', week_12: 'Week 12', pre_final: 'Pre-final' }

export function checkpointName(name) {
  return names[name] ?? name
}
const bahrainDate = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', year: 'numeric',
})
const bahrainTime = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Bahrain', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

export function academicCheckpointTime(value) {
  if (typeof value !== 'string' || !/T.+(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return 'Academic time unavailable'
  const instant = new Date(value)
  if (!Number.isFinite(instant.getTime())) return 'Academic time unavailable'
  return bahrainDate.format(instant) + ' · ' + bahrainTime.format(instant) + ' Bahrain'
}
