"""Award administrator synchronization and recipient-only grade updates."""
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.exceptions import PermissionDenied as DjangoDenied
from django.urls import path
from rest_framework.exceptions import PermissionDenied, ValidationError as RequestInvalid
from rest_framework.response import Response
from rest_framework.views import APIView

from .services import award_sync


class AwardSync(APIView):
    def get(self, request, institution_id):
        return Response(award_sync.preview(request.user, institution_id))

    def post(self, request, institution_id):
        body = request.data
        if not isinstance(body, dict) or set(body) != {"current", "target", "confirmed"} or (
            body["confirmed"] is not True or not isinstance(body["current"], str) or not isinstance(body["target"], str)
        ):
            raise RequestInvalid("Confirm the exact proposed checkpoint transition.")
        try:
            result = award_sync.synchronize(request.user, institution_id, body["current"], body["target"])
        except DjangoDenied as exc:
            raise PermissionDenied("Current scoped publication authority is required for the entire batch.") from exc
        except (ObjectDoesNotExist, ValidationError) as exc:
            raise award_sync.SyncConflict from exc
        return Response(result)


class AwardGradeUpdates(APIView):
    def get(self, request, institution_id, offering_id=None):
        return Response(award_sync.notifications(request.user, institution_id, offering_id))

class AwardGradeUpdateRead(APIView):
    def post(self, request, institution_id, item_id):
        award_sync.read_notification(request.user, institution_id, item_id)
        return Response(status=204)


urlpatterns = [
    path("api/institutions/<int:institution_id>/award-sync/", AwardSync.as_view()),
    path("api/institutions/<int:institution_id>/award-grade-updates/", AwardGradeUpdates.as_view()),
    path("api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-grade-updates/", AwardGradeUpdates.as_view()),
    path("api/institutions/<int:institution_id>/award-grade-updates/<int:item_id>/read/", AwardGradeUpdateRead.as_view()),
]