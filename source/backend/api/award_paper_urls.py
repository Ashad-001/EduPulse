from django.http import HttpResponse
from django.urls import path
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .institutional_serializers import StrictInput
from .institutional_views import ScopedRequest
from .services import award_paper
from .services.award_paper_csv import MAX_BYTES


class PaperCSV(StrictInput):
    csv = serializers.CharField(max_length=MAX_BYTES, trim_whitespace=False)


class PaperConfirmation(PaperCSV):
    confirmation = serializers.CharField(max_length=2048)


class PaperRelease(StrictInput):
    revision = serializers.IntegerField(min_value=1)


class PaperView(ScopedRequest, APIView):
    operation = None

    @staticmethod
    def scope_args(request, institution_id, offering_id, revision_id):
        checkpoint = request.query_params.get("checkpoint")
        return request.user, institution_id, offering_id, revision_id, checkpoint

    def get(self, request, institution_id, offering_id, revision_id):
        args = self.scope_args(request, institution_id, offering_id, revision_id)
        if self.operation == "template":
            response = HttpResponse(award_paper.template(*args), content_type="text/csv; charset=utf-8")
            response["Content-Disposition"] = 'attachment; filename="edupulse-paper-marks.csv"'
            return response
        if self.operation is None:
            return Response(award_paper.inspect(*args))
        return Response(status=405)

    def post(self, request, institution_id, offering_id, revision_id):
        if self.operation not in ("preview", "confirm", "release"):
            return Response(status=405)
        args = self.scope_args(request, institution_id, offering_id, revision_id)
        serializer = {"preview": PaperCSV, "confirm": PaperConfirmation, "release": PaperRelease}[self.operation]
        data = serializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        if self.operation == "release":
            return Response(award_paper.release(*args, result_revision=values["revision"]))
        if self.operation == "preview":
            return Response(award_paper.preview(*args, contents=values["csv"]))
        return Response(award_paper.confirm(*args, contents=values["csv"], confirmation=values["confirmation"]))


root = "api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-paper/<int:revision_id>/"
urlpatterns = [path(root, PaperView.as_view())] + [
    path(root + operation + "/", PaperView.as_view(operation=operation))
    for operation in ("template", "preview", "confirm", "release")
]
