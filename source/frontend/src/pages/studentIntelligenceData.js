import { sourceInstant } from './teacherEvidence.js'

export const HISTORY_TABS = [
  ['overview', 'Overview'], ['history', 'Assessment history'], ['trajectory', 'Trajectory'],
  ['topics', 'Learning objectives'], ['activity', 'Evidence activity'], ['attention', 'Academic attention'], ['support', 'Support plans'],
]

export function filterHistory(rows, query, category, status) {
  const search = query.trim().toLowerCase()
  return rows.filter(row => (!search || row.title.toLowerCase().includes(search))
    && (!category || category === row.category) && (!status || status === row.status))
}

export function academicActivity(history, packets) {
  const events = []
  for (const row of history) {
    events.push({ key: 'assessment-' + row.id, kind: 'assessment', title: row.title,
      at: row.assessment_date, dateOnly: true })
    if (row.status === 'released') {
      events.push({ key: 'release-' + row.id, kind: 'release', title: row.title, at: row.released_at })
    }
  }
  for (const packet of packets ?? []) {
    events.push({ key: 'source-' + packet.packet_id, kind: 'source', title: packet.title,
      at: packet.observed_at, packet })
    for (const [index, decision] of (packet.decisions ?? []).entries()) {
      events.push({ key: 'decision-' + packet.packet_id + '-' + index,
        kind: decision.decision === 'reconcile' ? 'reconciliation' : 'review',
        title: packet.title, at: decision.created_at, packet })
    }
  }
  const instant = value => {
    const parsed = Date.parse(value)
    return Number.isFinite(parsed) ? parsed : -Infinity
  }
  return events.sort((first, second) =>
    instant(second.at) - instant(first.at) || first.key.localeCompare(second.key))
}

export function lastVerifiedActivity(history, packets) {
  const dated = history.flatMap(row => [
    ...(row.assessment_date ? [{ at: row.assessment_date, dateOnly: true, label: 'Verified assessment date' }] : []),
    ...(row.status === 'released' && row.released_at ? [{ at: row.released_at, label: 'Verified result release' }] : []),
  ])
  for (const packet of packets ?? []) {
    const at = sourceInstant(packet.finished_at)
    if (at) dated.push({ at, label: 'Moodle attempt finish · unapproved source' })
  }
  return dated.sort((a, b) => Date.parse(b.at) - Date.parse(a.at))[0] ?? null
}
