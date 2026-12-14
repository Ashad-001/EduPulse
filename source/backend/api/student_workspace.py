"""Student self-service reads. Teacher review and draft academic data stay outside this module."""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from django.conf import settings
from django.db.models import F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .browser_sessions import private
from .institutional_access import resolve_scope, visible_enrollments
from .models import AcademicTerm, InstitutionMembership


@dataclass(frozen=True)
class StudentAssessment:
    """A student-visible definition with an authoritative date, if supplied.

    An approved student-release reader must withhold all unpublished scores.
    """

    id: int | str
    title: str
    category: str
    assessment_at: datetime | None = None
    due_at: datetime | None = None
    score: Decimal | None = None
    maximum: Decimal | None = None
    released_at: datetime | None = None
    imported: bool = False


@dataclass(frozen=True)
class StudentAcademicFeed:
    institution_id: int
    offering_id: int
    enrollment_id: int
    assessments: tuple[StudentAssessment, ...]


def v3_student_enabled(institution_id):
    from .models import InstitutionOnboarding

    return (getattr(settings, "V3_STUDENT_ENABLED", False)
            and getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False)
            and InstitutionOnboarding.objects.filter(institution_id=institution_id).exists())


def v3_student_releases(institution_id, offering_id, enrollment_id, now):
    from .services.academic_publication import released_grades
    from .services.managed_moodle_import import enabled

    permitted = Q(revision__origin="local") if getattr(settings, "STUDENT_PUBLICATION_ENABLED", False) else Q(pk__in=[])
    if enabled():
        permitted |= Q(revision__origin="imported",
                       revision__managedmoodleimportedrevision__commit__preview__connection__institution_id=institution_id)
    return released_grades(institution_id, offering_id, enrollment_id, now).filter(permitted)


def load_student_feed(*, institution_id, offering_id, enrollment_id):
    local_enabled = getattr(settings, "STUDENT_PUBLICATION_ENABLED", False)
    imported_enabled = institution_id == 4 and getattr(settings, "INTEGRATED_STUDENT_IMPORTED_GRADES_ENABLED", False)
    from .services.managed_moodle_import import covers_offering, enabled as managed_enabled

    if not local_enabled and not imported_enabled and not managed_enabled():
        return None
    from .services.academic_publication import released_grades

    assessments = []
    local_filter = ~Q(revision__origin="imported") if local_enabled else Q(pk__in=[])
    imported_filter = (Q(revision__origin="imported",
                         integratedgradepublicationlink__application_item__result_revision_id=F("revision_id"))
                       if imported_enabled else Q(pk__in=[]))
    managed_filter = (Q(revision__origin="imported",
                        revision__managedmoodleimportedrevision__commit__preview__connection__institution_id=institution_id)
                      if managed_enabled() else Q(pk__in=[]))
    events = released_grades(institution_id, offering_id, enrollment_id, timezone.now()).filter(
        local_filter | imported_filter | managed_filter)
    award_checkpoint = getattr(settings, "AWARD_CHECKPOINT", None)
    v3 = v3_student_enabled(institution_id)
    if v3:
        events = v3_student_releases(institution_id, offering_id, enrollment_id, timezone.now()).filter(
            revision_id=F("result__current_revision_id"),
            revision__definition_revision_id=F("result__participation__definition__current_revision_id"),
        )
    elif award_checkpoint and covers_offering(institution_id, offering_id):
        events = events.filter(managed_filter)
    elif award_checkpoint:
        from .models import AwardSemesterReceipt

        receipt = AwardSemesterReceipt.objects.filter(source__institution_id=institution_id).first()
        from .services.award_sync import current_checkpoint, release_events
        if receipt:
            cutoff = receipt.checkpoints[current_checkpoint(receipt)]
            facts = [row for row in receipt.observations if row["released_at"] and
                     max(row["available_at"], row["observed_at"], row["released_at"],
                         receipt.enrollment_dates[row["enrollment"]]) <= cutoff]
            events = events.filter(Q(pk__in=release_events(receipt, facts).values()) | managed_filter)
        else:
            events = events.filter(managed_filter)
    for event in events:
        revision = event.revision
        if v3 and revision.origin == "imported":
            from .services.managed_moodle_import import current_visible_observation
            if not current_visible_observation(revision):
                continue
        definition = revision.definition_revision
        assessments.append(StudentAssessment(
            id=str(event.result_id), title=definition.title, category=definition.category,
            assessment_at=revision.attempt_revision.submitted_at if revision.attempt_revision else None,
            score=revision.raw_score, maximum=revision.maximum_score, released_at=event.created_at,
            imported=revision.origin == "imported",
        ))
    return StudentAcademicFeed(institution_id, offering_id, enrollment_id, tuple(assessments)) if assessments else None


def project_academics(enrollment, institution_id, now):
    scope = (institution_id, enrollment.course_offering_id, enrollment.pk)
    feed = load_student_feed(institution_id=scope[0], offering_id=scope[1], enrollment_id=scope[2])
    unavailable = {"availability": "unavailable", "schedule_availability": "unavailable",
                   "history": [], "upcoming": [], "last_activity_at": None}
    if getattr(settings, "STUDENT_SHOWCASE", False):
        from .student_demo_schedule import upcoming_for

        upcoming = [{"id": item.id, "title": item.title, "category": item.category,
                     "assessment_at": None, "due_at": item.due_at, "upcoming_at": item.due_at,
                     "schedule_kind": "due"} for item in upcoming_for(enrollment, now)]
        unavailable.update(upcoming=upcoming, schedule_availability="available" if upcoming else "unavailable")
    if not isinstance(feed, StudentAcademicFeed) or (feed.institution_id, feed.offering_id, feed.enrollment_id) != scope:
        return unavailable
    upcoming, history, activities = list(unavailable["upcoming"]), [], []
    seen = set()
    for item in feed.assessments:
        if item.id in seen or any(value is not None and timezone.is_naive(value)
                                  for value in (item.assessment_at, item.due_at, item.released_at)):
            return unavailable
        seen.add(item.id)
        dates = {"assessment_at": item.assessment_at, "due_at": item.due_at}
        summary = {"id": item.id, "title": item.title, "category": item.category, **dates}
        schedule = item.due_at if item.due_at and item.due_at > now else None
        kind = "due"
        if item.assessment_at and item.assessment_at > now and (schedule is None or item.assessment_at < schedule):
            schedule = item.assessment_at
            kind = "scheduled"
        if schedule is not None:
            upcoming.append({**summary, "upcoming_at": schedule, "schedule_kind": kind})
        released = item.released_at is not None and item.released_at <= now
        if released:
            if not all(isinstance(value, Decimal) and value.is_finite() for value in (item.maximum, item.score)):
                return unavailable
            if item.maximum <= 0 or not 0 <= item.score <= item.maximum:
                return unavailable
            activities.append(item.released_at)
        if released or (item.assessment_at is not None and item.assessment_at <= now) or (
            item.due_at is not None and item.due_at <= now
        ):
            history.append({
                **summary,
                **({"imported": True} if released and item.imported else {}),
                "result_status": "released" if released else "no_released_result",
                "released_at": item.released_at if released else None,
                "score": format(item.score.normalize(), "f") if released else None,
                "maximum": format(item.maximum.normalize(), "f") if released else None,
            })
    history.sort(key=lambda item: (item["assessment_at"] or item["due_at"] or item["released_at"], str(item["id"])), reverse=True)
    upcoming.sort(key=lambda item: (item["upcoming_at"], str(item["id"])))
    schedule = ("unavailable" if unavailable["schedule_availability"] == "unavailable"
                and all(item.imported and item.assessment_at is None and item.due_at is None for item in feed.assessments)
                else "available")
    return {"availability": "available", "schedule_availability": schedule, "history": history, "upcoming": upcoming,
            "last_activity_at": max(activities, default=None)}


def term_summary(term):
    return {"id": term.pk, "code": term.code, "name": term.name, "start_date": term.start_date,
            "end_date": term.end_date}


def course_summary(enrollment):
    course = enrollment.course_offering
    return {"id": course.pk, "code": course.course_code, "title": course.title, "section": course.section,
            "term": term_summary(course.academic_term), "enrollment_status": enrollment.status,
            "enrolled_at": enrollment.enrolled_at}


def student_feedback(enrollment, now):
    if not getattr(settings, "STUDENT_PUBLICATION_ENABLED", False):
        return {"availability": "unavailable"}
    from .services.academic_publication import released_feedback

    items = released_feedback(enrollment, now)
    return {"availability": "available" if items else "unavailable", "items": items}


class StudentWorkspace(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, institution_id, offering_id=None):
        institution, membership = resolve_scope(request.user, institution_id)
        if membership.institutional_role != InstitutionMembership.Role.STUDENT:
            raise PermissionDenied("An active student membership is required.")
        enrollments = visible_enrollments(institution, membership).select_related(
            "course_offering__academic_term",
        ).order_by("-course_offering__academic_term__start_date", "course_offering__course_code",
                   "course_offering__section", "pk")
        now = timezone.now()
        if offering_id is not None:
            enrollment = get_object_or_404(enrollments, course_offering_id=offering_id)
            return private(Response({"course": course_summary(enrollment),
                                     "academics": project_academics(enrollment, institution.pk, now),
                                     "feedback": student_feedback(enrollment, now)}))

        courses, terms, history, upcoming, last_activity, feedback = [], {}, [], [], [], []
        schedules_available = 0
        today = timezone.localdate(now)
        for enrollment in enrollments:
            course = course_summary(enrollment)
            term = enrollment.course_offering.academic_term
            if term.status == AcademicTerm.Status.OPEN and term.start_date <= today <= term.end_date:
                terms[term.pk] = course["term"]
            academics = project_academics(enrollment, institution.pk, now)
            feedback.extend({**item, "course_id": course["id"], "course_code": course["code"]}
                            for item in student_feedback(enrollment, now).get("items", []))
            schedules_available += academics["schedule_availability"] == "available"
            course["academic_availability"] = academics["availability"]
            course["released_count"] = (sum(row["result_status"] == "released" for row in academics["history"])
                                        if academics["availability"] == "available" else None)
            courses.append(course)
            history.extend({**row, "course_id": course["id"], "course_code": course["code"]}
                           for row in academics["history"] if row["result_status"] == "released")
            upcoming.extend({**row, "course_id": course["id"], "course_code": course["code"]}
                            for row in academics["upcoming"])
            if academics["last_activity_at"] is not None:
                last_activity.append(academics["last_activity_at"])
        history.sort(key=lambda item: item["released_at"], reverse=True)
        upcoming.sort(key=lambda item: item["upcoming_at"])
        feedback.sort(key=lambda item: item["released_at"], reverse=True)
        return private(Response({
            "student": {"display_name": request.user.get_short_name().strip() or request.user.get_username()},
            "current_terms": list(terms.values()), "courses": courses, "recent_results": history[:5],
            "upcoming": upcoming[:5], "last_activity_at": max(last_activity, default=None),
            "schedule_availability": ("available" if courses and schedules_available == len(courses)
                                      else "partial" if schedules_available else "unavailable"),
            "academic_availability": ("available" if courses and all(course["released_count"] is not None for course in courses)
                                      else "partial" if any(course["released_count"] is not None for course in courses)
                                      else "unavailable"),
            "feedback": ({"availability": "available", "items": feedback[:5]} if feedback else {"availability": "unavailable"}),
            "support": {"availability": "unavailable"},
            "notifications": {"availability": "unavailable"},
        }))
