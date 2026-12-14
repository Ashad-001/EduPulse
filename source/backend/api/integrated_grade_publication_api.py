"""Feature-gated teacher API for exact imported result publication."""
from django.core.exceptions import ValidationError
from django.db import OperationalError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .services import integrated_grade_publication as publication
from .teacher_intelligence import TeacherRead
from .teacher_workflow import Conflict


class ImportedResults(TeacherRead):
    permission_classes = [IsAuthenticated]

    def get(self, request, offering_id):
        return Response({'results': publication.teacher_queue(request.user,offering_id)})


class ImportedPublication(TeacherRead):
    permission_classes = [IsAuthenticated]

    def post(self, request, offering_id, result_id):
        try:
            event,created=publication.publish(request.user,offering_id,result_id,request.data)
        except (ValidationError, ValueError):
            raise Conflict() from None
        except OperationalError as error:
            if error.args[0] not in (1205,1213):
                raise
            raise Conflict('The transaction rolled back. Retry with the same request ID.') from None
        return Response({'id':event.pk,'action':event.action,'replayed':not created},status=201 if created else 200)
