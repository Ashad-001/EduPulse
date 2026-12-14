"""Service-only metadata API. Deliberately excluded from global authentication."""
import json
from django.core.exceptions import PermissionDenied as ModelPermissionDenied, ValidationError as ModelValidationError
from django.db import DatabaseError, IntegrityError
from django.urls import path
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, NotFound, ParseError, PermissionDenied, ValidationError
from rest_framework.parsers import BaseParser
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import ServicePrincipal
from .services import ingestion


class ServiceAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != b"edupulseservice": return None
        if len(parts) != 2: raise AuthenticationFailed("Invalid service credential.")
        try:
            proof = ingestion.authenticate_credential(parts[1].decode("ascii"))
            principal = ServicePrincipal.objects.get(pk=proof.principal_id)
        except (UnicodeError, ModelPermissionDenied, ServicePrincipal.DoesNotExist):
            raise AuthenticationFailed("Invalid or unavailable service credential.") from None
        return principal, proof
    def authenticate_header(self, request): return "EduPulseService"


class ServiceOnly(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.user, ServicePrincipal) and isinstance(request.auth, ingestion.CredentialProof)


class BoundedStrictJSON(BaseParser):
    media_type = "application/json"
    def parse(self, stream, media_type=None, parser_context=None):
        def pairs(values):
            result = {}
            for key, value in values:
                if key in result: raise ValueError
                result[key] = value
            return result
        def invalid_constant(value): raise ValueError
        try:
            raw = stream.read(16385)
            if len(raw) > 16384: raise ValueError
            result = json.loads(raw.decode("utf8"), object_pairs_hook=pairs, parse_constant=invalid_constant)
            if not isinstance(result, dict): raise ValueError
            return result
        except (ValueError, UnicodeError, RecursionError): raise ParseError("Invalid, duplicate-key or oversized JSON envelope.") from None


def run_data(run):
    return {"id": str(run.pk), "status": run.status, "received_count": run.received_count, "validated_count": run.validated_count,
            "rejected_count": run.rejected_count, "reviewed_count": run.reviewed_count, "failure_code": run.failure_code}


def item_data(item, replay=False):
    return {"id": item.pk, "run_id": str(item.run_id), "status": item.status, "reason": item.reason, "content_hash": item.content_hash, "replay": replay}


class IngestionView(APIView):
    authentication_classes = [ServiceAuthentication]
    permission_classes = [ServiceOnly]
    parser_classes = [BoundedStrictJSON]
    http_method_names = ["get", "post", "head", "options"]
    operation = None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.query_params: raise ValidationError("Query parameters are not accepted.")

    def handle_exception(self, exc):
        if isinstance(exc, ModelPermissionDenied):
            exc = NotFound("Resource is unavailable.") if str(exc) in ("Run is unavailable.", "Item is unavailable.") else PermissionDenied("Current service authority is required.")
        if isinstance(exc, ingestion.IngestionConflict): return Response({"detail":"State conflict; reconcile using the original idempotency identity."}, status=409)
        if isinstance(exc, ModelValidationError): return Response({"detail":"Invalid or unsupported ingestion envelope."}, status=400)
        if isinstance(exc, IntegrityError): return Response({"detail":"Persistence conflict; reconcile the original operation before retrying."}, status=409)
        if isinstance(exc, DatabaseError): return Response({"detail":"Persistence unavailable; reconcile the original operation before retrying."}, status=503)
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def get(self, request, run_id=None, **kwargs):
        if run_id is None or self.operation is not None: raise NotFound()
        return Response(run_data(ingestion.read_run(proof=request.auth, run_id=run_id)))

    def post(self, request, run_id=None, item_id=None):
        data = request.data
        if run_id is None:
            if set(data) != {"idempotency_key"}: raise ValidationError("Only idempotency_key is accepted.")
            run, replay = ingestion.start_run(proof=request.auth, idempotency_key=data["idempotency_key"])
            return Response(dict(run_data(run), replay=replay), status=200 if replay else 201)
        if self.operation == "items":
            item, replay = ingestion.receive_item(proof=request.auth, run_id=run_id, envelope=data)
            return Response(item_data(item, replay), status=200 if replay else 201)
        if self.operation == "fail":
            if set(data) != {"failure_code"}: raise ValidationError("Only failure_code is accepted.")
        elif data:
            raise ValidationError("An empty object is required.")
        if self.operation == "validate":
            return Response(item_data(ingestion.validate_item(proof=request.auth, run_id=run_id, item_id=item_id)))
        if self.operation not in ("seal", "cancel", "fail"): raise NotFound()
        return Response(run_data(ingestion.finish_run(proof=request.auth, run_id=run_id, operation=self.operation, failure_code=data.get("failure_code", ""))))


urlpatterns = [path("runs/", IngestionView.as_view(), name="ingestion-runs"), path("runs/<uuid:run_id>/", IngestionView.as_view(), name="ingestion-run")]
for operation in ("items", "seal", "cancel", "fail"):
    urlpatterns.append(path("runs/<uuid:run_id>/" + operation + "/", IngestionView.as_view(operation=operation), name="ingestion-"+operation))
urlpatterns.append(path("runs/<uuid:run_id>/items/<int:item_id>/validate/", IngestionView.as_view(operation="validate"), name="ingestion-validate"))
