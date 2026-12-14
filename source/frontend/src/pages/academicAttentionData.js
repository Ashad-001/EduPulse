const statusLabels = {
  evaluated_with_signal: 'Advisory signals available',
  evaluated_with_no_signal: 'Evaluated · No signal',
  not_evaluated: 'Not evaluated',
}

export const attentionStatus = status => statusLabels[status] ?? statusLabels.not_evaluated

export const ruleLabels = {
  declining_performance: 'Declining performance',
  confirmed_missing_submissions: 'Confirmed missing work',
  below_expectation: 'Below expectation',
  topic_weakness: 'Topic evidence for review',
}

const reasons = {
  approved_feed_unavailable: 'An approved canonical academic feed is unavailable.',
  coverage_unknown: 'Historical coverage is unknown.',
  coverage_incomplete: 'Historical coverage is incomplete.',
  coverage_window_incomplete: 'Coverage does not span the evaluation window.',
  source_stale: 'The source observation is stale.',
  canonical_evidence_conflict: 'Canonical evidence conflicts or could not be verified.',
  invalid_or_conflicting_evidence: 'The source records are invalid or conflicting.',
  conflicting_current_revisions: 'Current revisions conflict.',
  correction_unresolved: 'Correction or override authority is unresolved.',
  comparability_unconfirmed: 'Assessment comparability is unconfirmed.',
  insufficient_graded_observations: 'Too few eligible graded observations.',
  assessment_order_ambiguous: 'Assessment order is ambiguous.',
  unpublished_evidence_excluded: 'Unreleased grades were excluded.',
  publication_time_unknown: 'Authoritative publication time is unknown.',
  official_grade_unverified: 'Official grade authority is unverified.',
  result_observation_uncovered: 'Coverage ends before the result observation.',
  post_deadline_confirmation_required: 'A fresh confirmation after the applicable deadline is required.',
  canonical_result_unavailable: 'A canonical result is unavailable.',
  topic_mapping_unverified: 'Verified topic mappings are incomplete.',
  topic_grade_evidence_ineligible: 'Topic evaluation lacks eligible grades.',
  topic_evidence_insufficient: 'Too few verified results for this topic.',
  attempt_record_missing: 'No authoritative attempt observation is available.',
  submission_confirmation_unknown: 'Post-deadline submission confirmation is unknown.',
}

export const attentionReason = reason => reasons[reason] ?? 'An evidence prerequisite could not be verified.'

export function supportPath(profilePath, assessmentId) {
  return profilePath + '?' + new URLSearchParams({ view: 'history', assessment: assessmentId })
}
