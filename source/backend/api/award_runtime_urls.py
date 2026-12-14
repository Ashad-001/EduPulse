"""Read-only award checkpoint projection for an assigned teacher."""

from django.urls import include, path
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .institutional_access import resolve_scope
from .services.award_semester_import import checkpoint


class AwardTeacherEvidence(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, institution_id, offering_id):
        from .services.award_sync import current_checkpoint
        from django.http import Http404

        institution, member = resolve_scope(request.user, institution_id)
        if member.institutional_role != "teacher" or institution.code != "AWARD-EP003":
            raise Http404
        from .models import AwardSemesterReceipt
        receipt = AwardSemesterReceipt.objects.get(source__institution=institution)
        active = current_checkpoint(receipt)
        name = request.query_params.get("checkpoint", active)
        if name not in receipt.checkpoints or receipt.checkpoints[name] > receipt.checkpoints[active]:
            raise Http404
        rows = checkpoint(request.user, institution_id, offering_id, name)
        return Response({"checkpoint": name, "count": len(rows), "rows": rows})


class AwardTeacherWorkspace(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, institution_id, offering_id=None, learner_code=None):
        from .services.award_teacher import teacher_workspace
        payload = teacher_workspace(
            request.user, institution_id, offering_id,
            preview=request.query_params.get("checkpoint"), learner_code=learner_code,
        )
        if learner_code is not None:
            payload["support_available"] = True
        return Response(payload)


urlpatterns = [
    path('', include('api.award_admin_urls')),
    path('', include('api.award_paper_urls')),
    path('', include('api.award_sync_urls')),
    path('', include('api.award_goal_urls')),
    path('', include('api.award_student_urls')),
    path('', include('api.award_support_urls')),
    path('', include('api.award_management_urls')),
    path('', include('api.award_history_policy_urls')),
    path('', include('api.award_schedule_urls')),
    path("api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-teacher/students/<str:learner_code>/",
         AwardTeacherWorkspace.as_view()),
    path("api/institutions/<int:institution_id>/award-teacher/", AwardTeacherWorkspace.as_view()),
    path("api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-teacher/",
         AwardTeacherWorkspace.as_view()),
    path("api/institutions/<int:institution_id>/offerings/<int:offering_id>/award-evidence/",
         AwardTeacherEvidence.as_view()),
    path("", include("api.integrated_demo_urls")),
]

urlpatterns += [path('', include('api.managed_moodle_api'))]
urlpatterns += [path('', include('api.v3_teacher_urls'))]
urlpatterns += [path('', include('api.v3_student_urls'))]
urlpatterns += [path('', include('api.v3_assistant_urls'))]
