"""First local observations shared by the synthetic adapter and paper intake."""
from .. import models as m


def record_initial_observation(*, institution, enrollment, definition, author, submission,
                               submitted_at, graded_at, score):
    """The calling service owns the transaction and scope authorization."""
    participation = m.AssessmentParticipation.objects.create(
        institution=institution, enrollment=enrollment, definition=definition.definition,
    )
    attempt = m.AssessmentAttempt.objects.create(
        institution=institution, participation=participation, definition_revision=definition, attempt_sequence=1,
    )
    attempt_revision = m.AssessmentAttemptRevision.objects.create(
        attempt=attempt, sequence=1, origin="local", author=author,
        participation_state={"excused": "excused", "unknown": "unknown"}.get(submission, "expected"),
        submission_state={"submitted": "submitted", "missing": "not_submitted"}.get(submission, "unknown"),
        submitted_at=submitted_at, due_context="definition",
        late_state=("late" if submitted_at > definition.due_at else "on_time") if submitted_at else "unknown",
    )
    m.AssessmentAttempt.objects.filter(pk=attempt.pk).update(current_revision=attempt_revision)
    if score is None:
        return attempt_revision, None
    result = m.AssessmentResult.objects.create(institution=institution, participation=participation)
    revision = m.AssessmentResultRevision.objects.create(
        result=result, sequence=1, definition_revision=definition, attempt_revision=attempt_revision,
        origin="local", author=author, result_state="graded", authority_state="official",
        publication="unpublished", score_kind="numeric", raw_score=score,
        maximum_score=definition.maximum_score, graded_at=graded_at,
    )
    m.AssessmentResult.objects.filter(pk=result.pk).update(current_revision=revision)
    return attempt_revision, revision
