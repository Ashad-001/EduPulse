"""Merge only attributable, checkpoint-scoped paper records into Award read models."""
from django.utils import timezone

from .. import models as m
from . import academic_publication
from .award_paper import enabled
from .award_sync import current_checkpoint


def available_profiles(member, offering):
    if not enabled():
        return set()
    return set(m.AwardPaperAssessment.objects.filter(
        assignment__membership=member, assignment__status="active", assignment__course_offering=offering,
    ).values_list("revision_id", flat=True))


def _utc(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def checkpoint_facts(receipt, institution, offering_id, checkpoint, enrollments, *, student):
    if not enabled() or checkpoint != current_checkpoint(receipt):
        return []
    ids = list(enrollments.values_list("pk", flat=True))
    items = m.AwardPaperItem.objects.filter(
        receipt__semester=receipt, receipt__checkpoint__in=[
            name for name, value in receipt.checkpoints.items() if value <= receipt.checkpoints[checkpoint]
        ], attempt__attempt__participation__enrollment_id__in=ids,
        attempt__attempt__participation__institution=institution,
        attempt__attempt__participation__definition__course_offering_id=offering_id,
    ).select_related("receipt__profile__revision", "attempt__attempt__participation", "result", "receipt__teacher__user")
    events = {event.revision_id: event for event in
        academic_publication.released_grades_for_enrollments(institution.pk, offering_id, ids, timezone.now())}
    rows = []
    for item in items:
        batch = item.receipt
        result = item.result
        event = events.get(item.result_id)
        if student and not event:
            continue
        definition = batch.profile.revision
        attempt = item.attempt
        submission = ("excused" if attempt.participation_state == "excused" else
                      {"submitted": "submitted", "not_submitted": "missing"}.get(attempt.submission_state, "unknown"))
        state = "released" if event else "unreleased" if result else submission
        row = {
            "definition_id": str(definition.definition_id), "state": state,
            "score": result.raw_score if result else None, "maximum": definition.maximum_score,
            "questions": [], "coverage": "confirmed", "submission": submission, "submitted_at": None, "paper_totals_only": True,
            "canonical_submission": attempt.submission_state, "observed_at": _utc(batch.created_at),
            "graded_at": result.graded_at if result else None,
            "academic_release": _utc(event.created_at) if event else None,
        }
        if not student:
            row.update(
                assessment=definition.title, enrollment_id=attempt.attempt.participation.enrollment_id,
                revision_id=item.result_id, late_state="unknown", source="teacher_entered_paper_csv",
                source_reference=f"paper-{batch.pk}-{item.pk}", release_recorded=event.created_at if event else None,
                paper={"source": "Teacher-entered fictional paper marks · CSV",
                       "teacher": batch.teacher.user.get_full_name() or batch.teacher.user.username,
                       "assessment_date": definition.due_at, "imported_at": batch.created_at,
                       "confirmed": batch.created_at, "publication_expected": result is not None, "publication_recorded": event.created_at if event else None},
            )
        rows.append(row)
    return rows


def legacy_paper_revisions(receipt, offering):
    """Expose delivery from the pinned Award source without granting import access."""
    if not enabled():
        return set()
    pins = [row["attempt_revision"] for row in receipt.observations
            if row.get("source_kind") == "simulated_teacher_paper_marks"]
    return set(m.AssessmentAttemptRevision.objects.filter(
        pk__in=pins, attempt__participation__definition__course_offering=offering,
    ).values_list("attempt__definition_revision_id", flat=True))
