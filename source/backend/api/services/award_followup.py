"""Compare released, compatible work around the pinned support checkpoint."""
from collections import defaultdict
from decimal import Decimal

from .. import models as m
from ..award_contract import instant

DEFAULT_MINIMUM = 2
DEFAULT_CHANGE = Decimal("10")
CAUSAL_LIMIT = "These observations cannot establish whether the support caused the change."
POLICY = "award-support-comparison-v1"


def eligible(timeline):
    return [item for item in timeline if item["publication"] == "released" and item["coverage"] == "confirmed"
            and item["score"] is not None and item["maximum"] > 0 and item["submitted"] is not None
            and item["category"] in ("quiz", "assignment") and item["revision_id"]]


def baseline_ids(report):
    return [row["revision_id"] for row in eligible(report["timeline"])]


def _point(row, phase):
    return {"assessment": row["title"], "submitted_at": row["submitted"], "score": row["score"],
            "maximum": row["maximum"], "revision_id": row["revision_id"], "phase": phase,
            "percent": float(Decimal(row["score"]) * 100 / Decimal(row["maximum"]))}


def compare(timeline, pins, boundary, *, minimum=DEFAULT_MINIMUM, change=DEFAULT_CHANGE):
    groups = defaultdict(lambda: {"before": [], "after": []})
    for item in sorted(eligible(timeline), key=lambda row: (row["submitted"], row["revision_id"])):
        if item["submitted"] <= boundary:
            phase = "before" if item["revision_id"] in pins else None
        else:
            phase = "after"
        if phase:
            groups[item["category"], item["maximum"]][phase].append(_point(item, phase))

    # Use the same category and scoring scale. Prefer quizzes when both windows
    # meet the threshold because the fixture pins recurring quizzes on one scale.
    for category in ("quiz", "assignment"):
        matches = [(key, values) for key, values in groups.items() if key[0] == category
                   and len(values["before"]) >= minimum and len(values["after"]) >= minimum]
        if matches:
            key, values = sorted(matches, key=lambda match: (-len(match[1]["after"]), match[0][1]))[0]
            break
    else:
        key, values = next(((key, values) for key, values in groups.items()
                            if key[0] == "quiz" and values["before"]), (None, None))
        if key is None:
            key, values = next(((key, values) for key, values in groups.items() if values["before"]),
                               (None, {"before": [], "after": []}))
    before, after = values["before"], values["after"]
    result = {"category": key[0] if key else None, "before": before, "after": after, "status": "insufficient",
              "before_mean": None, "after_mean": None, "change": None, "minimum": minimum, "threshold": change}
    if len(before) >= minimum and len(after) >= minimum:
        def mean(rows):
            return sum(Decimal(point["score"]) * 100 / Decimal(point["maximum"]) for point in rows) / len(rows)

        first, second = mean(before), mean(after)
        delta = second - first
        status = "improved" if delta >= change else "deteriorated" if delta <= -change else "no_meaningful_change"
        result.update(status=status, before_mean=first, after_mean=second, change=delta)
    return result


def follow_up(report, enrollment_id, teacher, receipt, cutoff, legacy_baseline):
    messages = m.AwardSupportMessage.objects.filter(
        intervention__enrollment_id=enrollment_id, intervention__teacher=teacher,
    ).select_related("intervention").order_by("-created_at", "-id")[:30]
    items = []
    for message in messages:
        boundary = instant(receipt.checkpoints[message.checkpoint])
        if boundary > cutoff:
            continue
        signal = message.intervention.signal or {}
        pins = signal.get("award_baseline_revision_ids")
        if pins is None:
            pins = legacy_baseline(message)
        outcome = compare(report["timeline"], pins or (), boundary)
        items.append({**outcome, "id": str(message.public_id), "action": message.body, "sent_at": message.created_at,
                      "checkpoint": message.checkpoint, "boundary": boundary, "policy": POLICY,
                      "baseline_verified": pins is not None, "causal_limit": CAUSAL_LIMIT})
    return items