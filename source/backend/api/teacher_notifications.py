"""Teacher-scoped in-app inbox. No external dispatch or client-selected events."""
from datetime import datetime, time, timedelta
from hashlib import sha256

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.response import Response

from .institutional_access import visible_enrollments, visible_offerings
from .models import AcademicInterventionEvent, AuditEvent, MoodleSourceReviewDecision, TeacherNotification, TeacherNotificationRead
from .services import moodle_source_review, teacher_support
from .teacher_intelligence import TeacherRead, attested_packets, offering_attention, teacher_scope

Kind = TeacherNotification.Kind
REVIEW = (Kind.EVIDENCE, Kind.REJECTED, Kind.RECONCILE)
SUPPORT = (Kind.CREATED, Kind.UPDATED, Kind.COMPLETED, Kind.DUE)
RETENTION = timedelta(days=90)
REVIEW_ACTIONS = {"evidence.source_review_reject": Kind.REJECTED,
                  "evidence.source_review_reconcile": Kind.RECONCILE}
SUPPORT_ACTIONS = ("support.intervention_created", "support.intervention_updated")
AUDIT_ACTIONS = (*REVIEW_ACTIONS, *SUPPORT_ACTIONS)


def enabled():
    return getattr(settings, "TEACHER_NOTIFICATIONS_ENABLED", False) is True


class Inbox:
    def __init__(self, actor, institution, teacher, offering_id=None):
        self.actor, self.institution, self.teacher = actor, institution, teacher
        self.now = timezone.now()
        self.cutoff = self.now - RETENTION
        self.offerings = visible_offerings(institution, teacher)
        if offering_id is not None:
            get_object_or_404(self.offerings, pk=offering_id)
            self.offerings = self.offerings.filter(pk=offering_id)
        self.roster = visible_enrollments(institution, teacher).filter(course_offering__in=self.offerings)
        self.review_packets = {}
        for offering in self.offerings:
            try:
                moodle_source_review.review._reviewer_grant(actor, institution, offering.pk)
            except PermissionDenied:
                continue
            for enrollment in self.roster.filter(course_offering=offering, pk=1, membership_id=3).select_related("membership__user"):
                candidates = attested_packets(institution, enrollment)
                for packet in candidates:
                    try:
                        view = moodle_source_review.inspect_packet(
                            actor=actor, institution_id=institution.pk, offering_id=offering.pk, packet_id=packet.pk)
                    except (PermissionDenied, ValidationError):
                        continue
                    self.review_packets[packet.pk] = (enrollment.pk, packet.created_at, view["decisions"])
        self.plans = teacher_support.plans_for(teacher, self.roster)

    def visible(self):
        targets = Q(kind=Kind.ATTENTION, target_id__isnull=True)
        for packet_id, (enrollment_id, _, _) in self.review_packets.items():
            targets |= Q(kind__in=REVIEW, target_id=packet_id, enrollment_id=enrollment_id)
        matching_plans = self.plans.filter(pk=OuterRef("target_id"), enrollment_id=OuterRef("enrollment_id"))
        return TeacherNotification.objects.filter(
            recipient=self.teacher, enrollment__in=self.roster, occurred_at__gte=self.cutoff, occurred_at__lte=self.now,
        ).annotate(owned_plan=Exists(matching_plans), is_read=Exists(
            TeacherNotificationRead.objects.filter(notification_id=OuterRef("pk")),
        )).filter(targets | Q(kind__in=SUPPORT, owned_plan=True))

    def deliver(self, kind, source, enrollment, target, when):
        if not self.cutoff <= when <= self.now:
            return False
        key = sha256(f"teacher.v1:{kind}:{enrollment}:{source}".encode()).hexdigest()
        _, created = TeacherNotification.objects.get_or_create(
            recipient=self.teacher, event_key=key,
            defaults={"kind": kind, "enrollment_id": enrollment, "target_id": target, "occurred_at": when},
        )
        return created

    def sync(self):
        created = 0
        for packet, (enrollment, received, decisions) in self.review_packets.items():
            if not decisions:
                created += self.deliver(Kind.EVIDENCE, packet, enrollment, packet, received)
        audit = AuditEvent.objects.filter(institution=self.institution, actor=self.actor, action__in=AUDIT_ACTIONS,
                                          timestamp__gte=self.cutoff, timestamp__lte=self.now)
        for audit_id, action, object_type, object_id, happened in audit.values_list(
            "id", "action", "object_type", "object_id", "timestamp"
        ).iterator():
            if not object_id.isascii() or not object_id.isdecimal() or len(object_id) > 19:
                continue
            if action in REVIEW_ACTIONS and object_type == "moodle_source_review_decision":
                decision = MoodleSourceReviewDecision.objects.filter(
                    pk=int(object_id), reviewer=self.actor, packet_id__in=self.review_packets,
                    decision="reject" if action == "evidence.source_review_reject" else "reconcile",
                ).first()
                if decision:
                    enrollment, _, _ = self.review_packets[decision.packet_id]
                    created += self.deliver(REVIEW_ACTIONS[action], audit_id, enrollment, decision.packet_id, happened)
            elif action in SUPPORT_ACTIONS and object_type == "academic_intervention_event":
                event = AcademicInterventionEvent.objects.filter(
                    pk=int(object_id), actor=self.actor, intervention__in=self.plans,
                ).select_related("intervention").first()
                if event:
                    kind = (Kind.CREATED if event.sequence == 1 else
                            Kind.COMPLETED if event.status == "completed" else Kind.UPDATED)
                    created += self.deliver(kind, audit_id, event.intervention.enrollment_id, event.intervention_id, happened)
        today = timezone.localdate(self.now)
        for plan in self.plans:
            latest = plan.events.order_by("-sequence").first()
            if latest and teacher_support.status_as_of(latest, today) == "follow_up_due":
                when = max(latest.created_at, timezone.make_aware(datetime.combine(latest.follow_up_on, time.min)))
                created += self.deliver(Kind.DUE, f"{plan.pk}:{latest.follow_up_on}", plan.enrollment_id, plan.pk, when)
        for offering in self.offerings:
            report = offering_attention(self.institution, offering, self.roster.filter(course_offering=offering), self.now)
            for signal in report["signals"]:
                digest = teacher_support.signal_snapshot(signal)["digest"]
                created += self.deliver(Kind.ATTENTION, digest, signal["enrollment_id"], None, self.now)
        return created


def _payload(row):
    path = f"/institutions/{row.recipient.institution_id}/offerings/{row.enrollment.course_offering_id}/roster/{row.enrollment_id}"
    if row.kind in REVIEW:
        path += f"/evidence/{row.target_id}"
    elif row.kind in SUPPORT:
        path += f"?view=support&plan={row.target_id}"
    else:
        path += "?view=attention"
    return {"id": row.pk, "kind": row.kind, "title": row.get_kind_display(), "read": row.is_read,
            "occurred_at": row.occurred_at, "offering": row.enrollment.course_offering.course_code, "path": path}


def _context(request, institution_id):
    moodle_source_review._isolated_target()
    return teacher_scope(request.user, institution_id)


class TeacherInbox(TeacherRead):
    @transaction.atomic
    def get(self, request, institution_id):
        scope, teacher = _context(request, institution_id)
        if not enabled():
            return Response({"available": False, "unread": None, "results": []})
        group = request.query_params.get("category", "")
        groups = {"": (), "review": REVIEW, "attention": (Kind.ATTENTION,), "support": SUPPORT}
        unread = request.query_params.get("unread", "")
        offering = request.query_params.get("offering")
        if group not in groups or unread not in ("", "1") or (offering is not None and
                (not offering.isascii() or not offering.isdecimal() or len(offering) > 18)):
            raise exceptions.ValidationError("Invalid inbox filters.")
        inbox = Inbox(request.user, scope, teacher, int(offering) if offering else None)
        rows = inbox.visible()
        total = rows.filter(is_read=False).count()
        if groups[group]:
            rows = rows.filter(kind__in=groups[group])
        if unread:
            rows = rows.filter(is_read=False)
        page = self.paginate_queryset(rows.select_related("recipient", "enrollment__course_offering").order_by("-occurred_at", "-pk"))
        result = self.get_paginated_response([_payload(row) for row in page])
        result.data.update(available=True, unread=total)
        return result

    @transaction.atomic
    def post(self, request, institution_id):
        scope, teacher = _context(request, institution_id)
        if not enabled():
            raise exceptions.PermissionDenied("In-app notification writes are disabled.")
        if request.data not in ({"action": "sync"}, {"action": "read_all"}):
            raise exceptions.ValidationError("Choose a supported inbox action.")
        inbox = Inbox(request.user, scope, teacher)
        if request.data["action"] == "sync":
            return Response({"created": inbox.sync()})
        read = 0
        for pk in inbox.visible().filter(is_read=False).values_list("pk", flat=True):
            _, created = TeacherNotificationRead.objects.get_or_create(notification_id=pk)
            read += created
        return Response({"read": read})


class TeacherInboxRead(TeacherRead):
    @transaction.atomic
    def post(self, request, institution_id, notification_id):
        scope, teacher = _context(request, institution_id)
        if not enabled():
            raise exceptions.PermissionDenied("In-app notification writes are disabled.")
        if request.data:
            raise exceptions.ValidationError("The notification is identified by its URL.")
        row = get_object_or_404(Inbox(request.user, scope, teacher).visible(), pk=notification_id)
        TeacherNotificationRead.objects.get_or_create(notification=row)
        return Response({"read": True})
