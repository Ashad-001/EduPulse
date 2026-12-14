export const decisionLabels = { unapproved: 'Pending review', reject: 'Rejected', reconcile: 'Reconciliation requested' }

export const supportKinds = {
  check_in: 'Academic check-in', tutoring: 'Tutoring recommendation',
  resources: 'Learning resources', support_plan: 'Academic support plan',
}

export const supportStatuses = {
  planned: 'Planned', active: 'Active', follow_up_due: 'Follow-up due', completed: 'Completed',
  closed: 'Closed', further_support: 'Further support required',
}

export const evidenceLimitations = {
  review_only: 'Eligible for review only.',
  historical_coverage_unknown: 'Historical coverage is unknown.',
  first_publication_unknown: 'First publication time is unknown.',
  provider_revision_unknown: 'Provider revision is unknown.',
  run_scoped_identity_only: 'Identity assurance applies to this run.',
}

export function packetDecisionOptions(packet) {
  if (!packet.review?.available || packet.review_status === 'reject') return []
  if (packet.requires_reconciliation) return packet.review_status === 'reconcile' ? [] : ['reconcile']
  return packet.review_status === 'reconcile' ? ['reject'] : ['reject', 'reconcile']
}

export function reviewQueue(rows, status) {
  return status ? rows.filter(row => row.review_status === status) : rows
}

export function workflowError(error) {
  const status = error.response?.status
  if (status === 409) return 'The record changed. Refresh and review the latest details before confirming again.'
  if (status === 403 || status === 404) return 'Access to this action is no longer available.'
  if (status === 400) {
    const detail = error.response?.data
    if (Array.isArray(detail)) return detail.join(' ')
    return 'Check the required fields and confirm the action again.'
  }
  return 'The outcome could not be confirmed. Check the current history or retry the same submission.'
}
