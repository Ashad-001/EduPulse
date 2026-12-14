"""Read-only teacher workspace over the award semester and canonical revisions."""

from collections import Counter, defaultdict
from datetime import timedelta


from django.conf import settings
from django.http import Http404

from .. import models as m
from ..award_contract import instant
from ..institutional_access import resolve_scope, visible_enrollments, visible_offerings
from .award_semester_import import checkpoint
from .award_sync import audit_projection, current_checkpoint, enabled
from .award_intelligence import evaluate, _pct
from .award_student_report import report_projection
from .award_paper_projection import available_profiles, legacy_paper_revisions
from . import award_local_paper


def _ledger_state(row):
    if row["submission"] != "submitted":
        return row["submission"]
    return "late" if row["late_state"] == "late" else "submitted"


def _percent(row):
    return float(row["score"] * 100 / row["maximum"])


def teacher_workspace(user, institution_id, offering_id=None, *, preview=None, allow_future_test=False, learner_code=None, include_followup=True):
    institution, member = resolve_scope(user, institution_id)
    if institution.code != "AWARD-EP003" or member.institutional_role != "teacher":
        raise Http404
    if learner_code is not None and offering_id is None:
        raise Http404
    offerings = visible_offerings(institution, member).select_related("academic_term").order_by("course_code")
    if offering_id is not None:
        offerings = offerings.filter(pk=offering_id)
    if offering_id is not None and not offerings.exists():
        raise Http404

    receipt = m.AwardSemesterReceipt.objects.get(source__institution=institution)
    if getattr(settings, "AWARD_ADMIN_V2_ENABLED", False) and not award_local_paper.enabled():
        offerings = offerings.filter(external_identities__record__source=receipt.source).distinct()
        if offering_id is not None and not offerings.exists():
            raise Http404
    active = current_checkpoint(receipt)
    active_at = instant(receipt.checkpoints[active])
    available = sorted((key for key, value in receipt.checkpoints.items() if instant(value) <= active_at),
                       key=receipt.checkpoints.get)
    name = preview if preview is not None else active
    future_allowed = allow_future_test and getattr(settings, "AWARD_SYNTHETIC_SLICE", False)
    if name not in receipt.checkpoints or (name not in available and not future_allowed):
        raise Http404
    cutoff = instant(receipt.checkpoints[name])
    courses = []
    for offering in offerings:
        local_ids = None
        if award_local_paper.enabled() and not m.ExternalOfferingIdentity.objects.filter(
                record__source=receipt.source, target=offering).exists():
            if name != active:
                continue
            local_ids = award_local_paper.projected_enrollments(institution, offering.pk, cutoff)
            if not local_ids:
                continue
        courses.append(_course(user, institution, member, offering, receipt, name, cutoff, learner_code,
                               include_followup, local_ids=local_ids))
    if offering_id is not None and not courses:
        raise Http404
    if learner_code is not None:
        return {"report": courses[0], "checkpoint": name, "as_of": cutoff, "checkpoints": available,
                "active_checkpoint": active}
    return {"teacher": user.get_full_name() or "Teacher", "checkpoint": name, "as_of": cutoff, "checkpoints": available, "active_checkpoint": active, "courses": courses}


def _course(user, institution, member, offering, receipt, name, cutoff, learner_code, include_followup, *, local_ids):
    external = (m.ExternalOfferingIdentity.objects.get(record__source=receipt.source, target=offering)
                if local_ids is None else None)
    enrollments = visible_enrollments(institution, member).filter(course_offering=offering).select_related("membership__user")
    source_ids = dict(m.ExternalMembershipIdentity.objects.filter(record__source=receipt.source,
                      target_id__in=enrollments.values("membership_id")).values_list("target_id", "record__external_id"))
    learners = {}
    for enrollment in enrollments:
        account = enrollment.membership.user
        if local_ids is not None:
            if enrollment.pk in local_ids:
                identifier = local_ids[enrollment.pk]
                learners[enrollment.pk] = {"name": account.get_full_name() or identifier, "code": identifier}
            continue
        source_id = source_ids.get(enrollment.membership_id, "")
        suffix = source_id.removeprefix("award-sem-student-")
        if not suffix.isascii() or not suffix.isdecimal():
            continue
        starts = receipt.enrollment_dates.get(f"{external.record.external_id}-student-{suffix}")
        if starts and instant(starts) <= cutoff:
            learners[enrollment.pk] = {"name": account.get_full_name(), "code": f"CEDAR-{suffix}"}

    target = next((key for key, learner in learners.items() if learner["code"] == learner_code), None)
    if learner_code is not None and target is None:
        raise Http404
    facts = checkpoint(user, institution.pk, offering.pk, name)
    evidence = {(row["definition_id"], row["enrollment_id"]): row for row in facts}
    definitions = m.AssessmentDefinitionRevision.objects.filter(
        definition__institution=institution, definition__course_offering=offering, sequence=1,
    ).order_by("due_at", "title")
    paper_profiles = available_profiles(member, offering)
    legacy_paper = legacy_paper_revisions(receipt, offering)
    assessments, by_student, recent = [], {key: [] for key in learners}, []
    workload = Counter()
    for definition in definitions:
        future = definition.due_at > cutoff
        counts, rows, bins = Counter(), [], [0, 0, 0, 0]
        for enrolled, learner in learners.items():
            row = evidence.get((str(definition.definition_id), enrolled))
            state = _ledger_state(row) if row else ("not_yet_due" if future else "unknown")
            score = row["score"] if row else None
            graded = score is not None
            counts[state] += 1
            counts["graded"] += graded
            counts["awaiting"] += state in ("late", "submitted") and not graded
            if graded:
                pct = _percent(row)
                bins[min(3, int(pct // 25))] += 1
            publication = row["state"] if graded else None
            rows.append({**learner, "state": state, "score": score, "publication": publication,
                         "coverage": row["coverage"] if row else "unknown"})
            if not future or row:
                by_student[enrolled].append((definition, state, row))
            if row and not row.get("paper") and row["graded_at"] and instant(row["observed_at"]) >= cutoff - timedelta(days=7):
                recent.append({"assessment": definition.title, "student": learner["name"],
                               "observed_at": row["observed_at"], "graded_at": row["graded_at"]})
        workload.update(counts)
        assessments.append({"definition_id": str(definition.definition_id), "title": definition.title, "category": definition.category, "due": definition.due_at,
                            "maximum": definition.maximum_score, "weight": definition.weight, "upcoming": future,
                            "counts": dict(counts), "distribution": bins, "students": rows,
                            **({"paper_revision": definition.pk} if definition.pk in paper_profiles else {}),
                            **({"paper_import_status": "protected_evidence"} if definition.pk in legacy_paper and
                               definition.pk not in paper_profiles else {})})
    peers = defaultdict(list)
    for history in by_student.values():
        for definition, _, row in history:
            if (definition.category == "midterm" and definition.due_at <= cutoff and row
                    and row["state"] == "released" and row["coverage"] == "confirmed"
                    and row["score"] is not None and row["maximum"] > 0):
                peers[definition.pk].append(_pct(row["score"], row["maximum"]))
    roster = []
    for enrolled, learner in learners.items():
        if target is not None and enrolled != target:
            continue
        history = by_student[enrolled]
        quizzes = [row for definition, _, row in history if definition.category == "quiz"
                   and row and row["score"] is not None and row["maximum"] > 0]
        latest = history[-1] if history else None
        comparable = len(quizzes) >= 2 and quizzes[-2]["maximum"] == quizzes[-1]["maximum"]
        roster.append({**learner, "intelligence": evaluate(history, peers, cutoff), "latest": latest[0].title if latest else None,
                       "state": latest[1] if latest else "not_yet_due",
                       "history_states": sorted({state for _, state, _ in history}),
                       "latest_quiz": _percent(quizzes[-1]) if quizzes else None,
                       "trend": round(_percent(quizzes[-1]) - _percent(quizzes[-2]), 1) if comparable else None})
    if target is not None:
        owned = [row for row in facts if row["enrollment_id"] == target]
        report = report_projection(roster[0], assessments, {row["definition_id"]: row for row in owned}, owned, receipt)
        if include_followup and enabled():
            from .award_followup import baseline_ids, follow_up
            from .award_narrative import build_facts, digest

            def legacy_baseline(message):
                before = teacher_workspace(user, institution.pk, offering.pk, preview=message.checkpoint,
                                           learner_code=learner_code, include_followup=False)
                facts_at_send, limitations = build_facts(before)
                if digest([message.checkpoint, before["as_of"], facts_at_send, limitations]) == message.fact_set:
                    return baseline_ids(before["report"])
                return None

            report["follow_up"] = follow_up(report, target, member, receipt, cutoff, legacy_baseline)
        report["audit"]["sync"] = audit_projection(receipt, name) if external else None
        if external is None:
            report["audit"]["source"] = "Fictional institution-attested paper roster"
        return {**report, "course": {"title": offering.title, "code": offering.course_code,
                                    "term": offering.academic_term.name}}
    recent.sort(key=lambda item: item["observed_at"], reverse=True)
    return {"id": offering.pk, "title": offering.title, "code": offering.course_code, "section": offering.section,
            "term": offering.academic_term.name, "class_size": len(learners), "workload": dict(workload),
            "assessments": assessments, "roster": roster, "recent": recent[:5],
            "audit": {"source": "Fictional award semester fixture" if external else "Fictional institution-attested paper roster",
                      "sync": audit_projection(receipt, name) if external else None, "observations": len(facts),
                      "released": sum(row["state"] == "released" for row in facts),
                      "withheld": sum(row["state"] == "withheld" for row in facts),
                      "confirmed_missing": sum(row["submission"] == "missing" for row in facts),
                      "coverage_unknown": sum(row["coverage"] == "unknown" for row in facts),
                      "has_paper_marks": any(row["source"] == "simulated_teacher_paper_marks" for row in facts)}}
