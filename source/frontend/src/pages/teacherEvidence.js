export function orderedEvidence(rows) {
  return [...rows].sort((a, b) => a.finished_at - b.finished_at || a.packet_id - b.packet_id)
}

export function sourceInstant(seconds) {
  return Number.isSafeInteger(seconds) && seconds > 0 && seconds <= 253402300799
    ? new Date(seconds * 1000).toISOString() : null
}

export function unknown(value) {
  return value ?? 'UNKNOWN'
}
