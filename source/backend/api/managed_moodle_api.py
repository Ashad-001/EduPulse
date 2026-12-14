from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .institutional_access import require_admin, visible_enrollments, visible_offerings
from .institutional_serializers import StrictInput
from .institutional_views import ScopedRequest
from . import models as m
from .services import academic_publication
from .services import managed_moodle as service
from .services import managed_moodle_mapping as mappings
from .services import managed_moodle_import as sync
from .services import managed_moodle_evidence as evidence
from .services import managed_moodle_structure as structure
from .services import onboarding
from .services.moodle import MoodleUnavailable


class Version(StrictInput):
    version = serializers.IntegerField(min_value=0, max_value=2147483646)


class Configuration(Version):
    url = serializers.CharField(max_length=400)
    token = serializers.CharField(max_length=32, write_only=True, trim_whitespace=False)
    installation_id = serializers.UUIDField(required=False)


class MappingVersion(Version):
    mapping_version = serializers.IntegerField(min_value=0, max_value=2147483646)


class MappingInput(MappingVersion):
    kind = serializers.ChoiceField(choices=(mappings.OFFERING, mappings.MEMBERSHIP))
    source_id = serializers.RegexField(r"\A[1-9][0-9]{0,18}\Z")
    target_id = serializers.IntegerField(min_value=1)


class AssessmentBindingInput(StrictInput):
    activity_type = serializers.ChoiceField(choices=tuple(sync.CATEGORIES))
    activity_id = serializers.RegexField(r"\A[1-9][0-9]{0,18}\Z")
    definition_revision_id = serializers.IntegerField(min_value=1)


class StructureConfirmation(MappingVersion):
    kind = serializers.ChoiceField(choices=("offering", "assessments", "enrolments"))
    source_id = serializers.RegexField(r"\A(?:(?:quiz|assign):)?[1-9][0-9]{0,18}\Z")
    digest = serializers.RegexField(r"\A[a-f0-9]{64}\Z")
    term_id = serializers.IntegerField(min_value=1, required=False)

    def validate(self, fields):
        if (fields["kind"] == "offering") != ("term_id" in fields):
            raise serializers.ValidationError("Select a local term only for new offerings.")
        return fields


class ConfirmImportInput(StrictInput):
    preview_id = serializers.UUIDField()
    digest = serializers.RegexField(r"\A[a-f0-9]{64}\Z")


class EvidencePolicyInput(MappingVersion):
    expected_version = serializers.IntegerField(min_value=0, max_value=2147483646)
    classifications = serializers.DictField()
    templates = serializers.DictField(required=False)


class MoodleConnectionView(ScopedRequest, APIView):
    operation = "configuration"

    def initial(self, request, *args, **kwargs):
        if not getattr(settings, "MOODLE_MANAGED_ENABLED", False) or settings.DEBUG:
            raise Http404
        super().initial(request, *args, **kwargs)
        require_admin(self.membership)

    def handle_exception(self, error):
        if isinstance(error, service.ConnectionConflict):
            return Response({"detail": str(error)}, status=409)
        if isinstance(error, IntegrityError):
            return Response({"detail": "The Moodle connection or mapping changed concurrently. Reload and retry."}, status=409)
        if isinstance(error, ValidationError):
            return Response({"detail": "The Moodle mapping failed validation."}, status=409)
        if isinstance(error, MoodleUnavailable):
            return Response({"detail": str(error)}, status=400 if self.request.method == "PUT" else 503)
        return super().handle_exception(error)

    def get(self, request, institution_id):
        if self.operation == "configuration":
            return Response(service.projection(service.current(self.institution)))
        if self.operation == "courses":
            return Response({"courses": service.courses(actor=request.user, institution=self.institution)})
        return Response(status=405)

    def put(self, request, institution_id):
        if self.operation != "configuration":
            return Response(status=405)
        serializer = Configuration(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(service.configure(actor=request.user, institution=self.institution, **serializer.validated_data))

    def post(self, request, institution_id):
        if self.operation not in {"test", "disconnect"}:
            return Response(status=405)
        serializer = Version(data=request.data)
        serializer.is_valid(raise_exception=True)
        arguments = {"actor": request.user, "institution": self.institution, **serializer.validated_data}
        if self.operation == "disconnect":
            return Response(service.disconnect(**arguments))
        result, failure = service.test_connection(**arguments)
        if failure:
            return Response({"connection": result, "detail": failure}, status=422)
        return Response(result)


class MoodleMappingView(MoodleConnectionView):
    operation = "preview"

    def get(self, request, institution_id, course_id=None):
        if self.operation != "preview":
            return Response(status=405)
        snapshot = mappings.preview(actor=request.user, institution=self.institution, course_id=str(course_id))
        if snapshot["source_id"] and sync.enabled() and onboarding.enabled(self.institution):
            snapshot["structure"] = structure.preview(self.institution, snapshot)
        return Response(snapshot)

    def put(self, request, **kwargs):
        return Response(status=405)

    def post(self, request, institution_id, course_id=None):
        if self.operation == "preview":
            return Response(status=405)
        input_type = {"map": MappingInput, "structure": StructureConfirmation}.get(self.operation, MappingVersion)
        serializer = input_type(data=request.data)
        serializer.is_valid(raise_exception=True)
        args = {"actor": request.user, "institution": self.institution, **serializer.validated_data}
        if self.operation == "bind":
            return Response(mappings.bind(**args))
        if self.operation == "structure":
            return Response(structure.confirm(course_id=str(course_id), **args), status=201)
        action = mappings.map_identity if self.operation == "map" else mappings.propose_offering
        return Response(action(course_id=str(course_id), **args), status=201)


class AutomationPolicyInput(StrictInput):
    expected_version = serializers.IntegerField(min_value=0)
    mode = serializers.ChoiceField(choices=("manual", "automatic", "disabled"))
    interval_minutes = serializers.IntegerField(min_value=5, max_value=1440, default=15)
    maximum_proof_age_minutes = serializers.IntegerField(min_value=1, max_value=5, default=5)


def automation_policy_payload(policy):
    if policy is None:
        return {"version": 0, "mode": "manual", "capability_version": 3,
                "interval_minutes": 15, "maximum_proof_age_minutes": 5}
    return {"id": policy.pk, "version": policy.version, "mode": policy.mode,
            "capability_version": policy.capability_version, "interval_minutes": policy.interval_minutes,
            "maximum_proof_age_minutes": policy.maximum_proof_age_minutes,
            "mapping_version": policy.mapping_version, "installation_id": str(policy.installation_id)}


def automation_run_payload(run):
    return {"id": run.pk, "status": run.status, "started_at": run.started_at, "finished_at": run.finished_at,
            "failure": run.failure, "attempts": run.attempts, "sync_commit_id": run.sync_commit_id,
            "import_summary": run.sync_commit.summary if run.sync_commit_id else None, "outcomes": run.outcomes}


class MoodleSyncView(MoodleConnectionView):
    operation = "history"

    def initial(self, request, *args, **kwargs):
        if not sync.enabled():
            raise Http404
        super().initial(request, *args, **kwargs)

    def handle_exception(self, error):
        if (self.operation in {"review", "confirm"} and self.request.method == "POST"
                and isinstance(error, (MoodleUnavailable, service.ConnectionConflict, ValidationError, IntegrityError))):
            sync.record_failure(self.request.user, self.institution, str(self.kwargs["course_id"]),
                                provider=isinstance(error, MoodleUnavailable))
        return super().handle_exception(error)

    def get(self, request, institution_id, course_id=None):
        if self.operation in ("automation-policy", "automation-run"):
            connector = mappings.verified_row(self.institution)
            course = sync.course_binding(mappings.active_source(connector), str(course_id))
            if course is None:
                raise Http404
            policy = m.ManagedMoodleAutomationPolicy.objects.filter(
                connection=connector, course=course).order_by("-version").first()
            if self.operation == "automation-run":
                runs = m.ManagedMoodleAutomationRun.objects.filter(policy__connection=connector, policy__course=course)
                recent = runs.select_related("sync_commit").order_by("-started_at")[:20]
                last = runs.filter(status="completed").order_by("-finished_at").first()
                next_at = None
                if policy and policy.mode == "automatic":
                    from datetime import datetime, timezone as utc
                    interval = policy.interval_minutes * 60
                    next_at = datetime.fromtimestamp((int(timezone.now().timestamp()) // interval + 1) * interval, utc.utc)
                return Response({"runs": [automation_run_payload(run) for run in recent],
                                 "last_success_at": last.finished_at if last else None, "next_at": next_at})
            return Response(automation_policy_payload(policy))
        if self.operation == "history":
            row = service.current(self.institution)
            last = sync.last_completed(self.institution, row.source_id if row else None)
            return Response({"runs": sync.history(self.institution),
                             "last_completed_at": last.created_at if last else None})
        if self.operation == "assessments":
            return Response({"assessments": sync.assessment_targets(self.institution, str(course_id))})
        if self.operation == "evidence-policy":
            if not getattr(settings, "MOODLE_MANAGED_EVIDENCE_ENABLED", False):
                raise Http404
            connector = mappings.verified_row(self.institution)
            course = sync.course_binding(mappings.active_source(connector), str(course_id))
            policy = evidence.latest_policy(course) if course else None
            return Response({"version": policy.version if policy else 0,
                             "classifications": policy.classifications if policy else {},
                             "digest": policy.digest if policy else None})
        return Response(status=405)


    def post(self, request, institution_id, course_id=None):
        scope = {"actor": request.user, "institution": self.institution, "course_id": str(course_id)}
        if self.operation == "automation-run":
            from .services.managed_moodle_automation import execute
            connector = mappings.verified_row(self.institution)
            course = sync.course_binding(mappings.active_source(connector), str(course_id))
            if course is None:
                raise Http404
            policy = m.ManagedMoodleAutomationPolicy.objects.filter(
                connection=connector, course=course).order_by("-version").first()
            if not policy or policy.mode != "automatic":
                raise service.ConnectionConflict("An active automatic policy is required.")
            run = execute(policy)
            return Response(automation_run_payload(run) if run else {"status": "already_claimed"})
        if self.operation == "automation-policy":
            from .services.managed_moodle_automation import change_policy
            serializer = AutomationPolicyInput(data=request.data)
            serializer.is_valid(raise_exception=True)
            return Response(automation_policy_payload(change_policy(**scope, **serializer.validated_data)), status=201)
        if self.operation == "evidence-policy":
            if not getattr(settings, "MOODLE_MANAGED_EVIDENCE_ENABLED", False):
                raise Http404
            serializer = EvidencePolicyInput(data=request.data)
            serializer.is_valid(raise_exception=True)
            policy = evidence.approve_policy(**scope, **serializer.validated_data)
            return Response({"id": policy.pk, "version": policy.version, "digest": policy.digest,
                             "classifications": policy.classifications})
        if self.operation in {"assessments", "confirm"}:
            serializer = (AssessmentBindingInput if self.operation == "assessments" else ConfirmImportInput)(
                data=request.data)
            serializer.is_valid(raise_exception=True)
            if self.operation == "assessments":
                bound = sync.bind_assessment(**scope, **serializer.validated_data)
                return Response({"id": bound.pk, "version": bound.version}, status=201)
            run = sync.confirm(**scope, **serializer.validated_data)
            return Response({"id": run.pk, "committed_at": run.created_at, "summary": run.summary})
        if self.operation == "review":
            if request.data:
                return Response({"detail": "Preview uses the selected course only."}, status=400)
            record = sync.create_preview(**scope)
            return Response({"id": record.pk, "digest": record.digest, "observed_at": record.observed_at,
                             "expires_at": record.created_at + sync.PREVIEW_AGE,
                             "plan": record.plan, "summary": sync.summarize(record.plan)}, status=201)
        return Response(status=405)


class ManagedReleaseInput(StrictInput):
    enrollment_id = serializers.IntegerField(min_value=1)
    revision_id = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=("release", "withdraw"))
    expected_event_id = serializers.IntegerField(min_value=1, allow_null=True)
    request_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=500)


class ManagedCourseGrades(ScopedRequest, APIView):
    def initial(self, request, *args, **kwargs):
        if not sync.enabled() or settings.DEBUG:
            raise Http404
        super().initial(request, *args, **kwargs)
        if self.membership.institutional_role != "teacher":
            raise Http404
        self.offering = get_object_or_404(visible_offerings(self.institution, self.membership), pk=kwargs["offering_id"])

    @transaction.atomic
    def get(self, request, institution_id, offering_id):
        roster = visible_enrollments(self.institution, self.membership).filter(course_offering=self.offering)
        records = m.ManagedMoodleImportedRevision.objects.filter(
            revision__result__participation__enrollment__in=roster,
            revision__result__current_revision_id=F("revision_id"),
            commit__preview__source__institution=self.institution,
        ).select_related("revision__definition_revision", "revision__result__participation__enrollment__membership__user",
                         "commit__preview").order_by("revision_id")[:200]
        can_publish = m.AcademicPublicationGrant.objects.filter(
            membership=self.membership, offering=self.offering, revoked_at__isnull=True,
            starts_at__lte=timezone.now(), expires_at__gt=timezone.now(),
        ).exists()
        rows = []
        for item in records:
            revision = item.revision
            enrollment = revision.result.participation.enrollment
            head = m.GradePublicationEvent.objects.filter(result=revision.result).order_by("-sequence").first()
            released = head is not None and head.action == "release" and head.revision_id == revision.pk
            stale = bool(released and head.source_policy_id and not m.ManagedMoodlePublicationProof.objects.filter(
                event=head, observed_at__lte=timezone.now(), expires_at__gt=timezone.now()).exists())
            rows.append({"revision_id": revision.pk, "enrollment_id": enrollment.pk,
                         "student": enrollment.membership.user.get_full_name() or enrollment.membership.user.get_username(),
                         "title": revision.definition_revision.title, "score": revision.raw_score,
                         "maximum": revision.maximum_score, "publication_head": head.pk if head else None,
                         "publication_state": "source_proof_stale" if stale else "released" if released else "unpublished",
                         "can_release": can_publish and not released and sync.current_visible_observation(revision),
                         "imported_at": revision.created_at, "observed_at": item.commit.confirmed_observed_at})
        return Response({"grades": rows})

    def post(self, request, institution_id, offering_id):
        serializer = ManagedReleaseInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        get_object_or_404(m.ManagedMoodleImportedRevision, revision_id=values["revision_id"],
            revision__result__participation__definition__course_offering=self.offering,
            commit__preview__source__institution=self.institution)
        try:
            event = academic_publication.publish_grade(actor=request.user, institution_id=institution_id,
                                                        offering_id=offering_id, **values)
        except ValidationError as error:
            return Response({"detail": error.messages[0]}, status=409)
        except IntegrityError:
            return Response({"detail": "The publication record changed. Reload the course and review again."}, status=409)
        return Response({"event_id": event.pk, "released_at": event.created_at})

root = "api/institutions/<int:institution_id>/integrations/moodle/connection/"
urlpatterns = [
    path(root, MoodleConnectionView.as_view()),
    *[path(root + operation + "/", MoodleConnectionView.as_view(operation=operation))
      for operation in ("test", "courses", "disconnect")],
    path(root + "bind/", MoodleMappingView.as_view(operation="bind")),
    path(root + "courses/<int:course_id>/preview/", MoodleMappingView.as_view()),
    path(root + "courses/<int:course_id>/map/", MoodleMappingView.as_view(operation="map")),
    path(root + "courses/<int:course_id>/proposal/", MoodleMappingView.as_view(operation="proposal")),
    path(root + "courses/<int:course_id>/structure/", MoodleMappingView.as_view(operation="structure")),
    path(root + "sync/", MoodleSyncView.as_view()),
    *[path(root + "courses/<int:course_id>/" + operation + "/", MoodleSyncView.as_view(operation=operation))
      for operation in ("assessments", "review", "confirm", "evidence-policy", "automation-policy", "automation-run")],
    path("api/institutions/<int:institution_id>/offerings/<int:offering_id>/managed-grades/",
         ManagedCourseGrades.as_view()),
]
