"""Authenticated read-only demonstration of the offline synthetic catalog."""
from dataclasses import asdict

from django.conf import settings
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .demo_environment import DEMO_SETTINGS
from .institutional_access import resolve_scope
from .models import InstitutionMembership
from .offline_signals import engine, evaluation

SCENARIOS = {
    "SYNTHETIC-DECLINE": "Falling quiz results",
    "SYNTHETIC-MISSED": "Confirmed missing work",
    "SYNTHETIC-ISOLATED-LOW": "Below the configured expectation",
    "SYNTHETIC-TWO-OBSERVATIONS": "Too few comparable results",
    "SYNTHETIC-IMPROVEMENT": "Improving quiz results",
    "SYNTHETIC-STALE": "An out-of-date results feed",
}


class IntelligencePreview(APIView):
    permission_classes = [IsAuthenticated]

    def initial(self, request, *args, **kwargs):
        if settings.SETTINGS_MODULE != DEMO_SETTINGS:
            raise NotFound()
        super().initial(request, *args, **kwargs)

    def get(self, request, institution_id):
        _, membership = resolve_scope(request.user, institution_id)
        if request.query_params:
            raise ValidationError("This preview uses a fixed synthetic catalog.")
        role = membership.institutional_role
        payload = {"synthetic": True, "role": role}
        catalog = evaluation.catalog()
        if role == InstitutionMembership.Role.STUDENT:
            scenario = next(row for row in catalog if row.identifier == "SYNTHETIC-DECLINE")
            result = engine.evaluate(scenario.evidence, scenario.policy, scenario.context)
            signal = result.by_type("declining_performance")
            payload["example"] = {"signal_type": signal.signal_type, "outcome": signal.outcome}
        else:
            payload["scenarios"] = [
                {
                    "identifier": row.identifier,
                    "subject": f"SIM-STU-{index:03d}",
                    "title": SCENARIOS[row.identifier],
                    "description": row.description,
                    "outcomes": [asdict(outcome) for outcome in
                                 engine.evaluate(row.evidence, row.policy, row.context).outcomes],
                }
                for index, row in enumerate(
                    (row for row in catalog if row.identifier in SCENARIOS), start=1
                )
            ]
        return Response(payload, headers={"Cache-Control": "private, no-store"})
