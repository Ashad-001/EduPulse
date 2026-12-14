"""Session-authenticated teacher routes for integrated Moodle evidence."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import permissions, serializers
from rest_framework.response import Response

from .services import integrated_review as review
from .teacher_intelligence import TeacherRead
from .teacher_workflow import ConfirmedCommand, Conflict, command


class ReviewCommand(ConfirmedCommand):
    confirmed = serializers.BooleanField()
    decision = serializers.ChoiceField(choices=review.DECISIONS)
    reason = serializers.CharField(max_length=1000, allow_blank=True)
    digest = serializers.RegexField(r'\A[0-9a-f]{64}\Z')
    scope_digest = serializers.RegexField(r'\A[0-9a-f]{64}\Z')
    mapping_version = serializers.IntegerField(min_value=1)
    expected_head = serializers.IntegerField(min_value=1, allow_null=True)
    request_id = serializers.UUIDField()


class IntegratedEvidence(TeacherRead):
    permission_classes = [permissions.IsAuthenticated]
    @transaction.atomic
    def get(self, request, offering_id, observation_id=None):
        institution, _, _ = review.authorize(request.user, offering_id)
        entries = review.scoped(offering_id).order_by('pk')
        try:
            if observation_id is not None:
                return Response(review.detail(get_object_or_404(entries, pk=observation_id), institution))
            page = self.paginate_queryset(entries)
            return self.get_paginated_response([review.detail(entry, institution) for entry in page])
        except (ValidationError, ValueError):
            raise Conflict() from None


class IntegratedEvidenceDecision(TeacherRead):
    permission_classes = [permissions.IsAuthenticated]
    def post(self, request, offering_id, observation_id):
        try:
            decision, created = review.decide(request.user, offering_id, observation_id, command(ReviewCommand, request))
        except OperationalError as error:
            if error.args[0] not in (1205, 1213):
                raise
            raise Conflict("The transaction rolled back. Retry with the same request ID.") from None
        except (ValidationError, ValueError):
            raise Conflict() from None
        return Response({'id':decision.pk,'decision':decision.decision,'replayed':not created},
                        status=201 if created else 200)
