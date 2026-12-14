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
            **({"source_reference": row["activity_reference"]} if row.get("activity_reference") else {}),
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


def manual_baseline(rows):
    groups = defaultdict(list)
    for row in rows:
        if (row.get("series") and row.get("activity_at") and row.get("activity_reference")
                and row["category"] in ("quiz", "assignment") and row["maximum"] > 0
                and row["activity_at"] <= row["released_at"]):
            groups[(row["series_source"], row["series"], row["category"], row["maximum"])].append(row)
    candidates = []
    for group in groups.values():
        series = sorted(group, key=lambda row: (row["activity_at"], str(row["id"])))
        latest = series[-3:]
        if (len({row["definition_id"] for row in latest}) == len(latest)
                and len({row["activity_at"] for row in latest}) == len(latest)
                and len(latest) >= DEFAULT_MINIMUM):
            candidates.append(latest)
    if not candidates:
        return []
    selected = max(candidates, key=lambda series: (series[-1]["activity_at"], str(series[-1]["id"])))
    return [{"reference": str(row["id"]), "series": row["series"], "series_source": row["series_source"],
             "activity_reference": row["activity_reference"]} for row in selected]


def compare_v3(plan, rows, boundary):
    signal = plan.signal or {}
    pins = {str(item["reference"]): item for item in (
        signal.get("evidence") or getattr(plan, "comparison_baseline", ()))}
    usable = {
        str(row["id"]): row for row in rows
        if row["category"] in ("quiz", "assignment") and row["series"] and row.get("activity_at")
        and row.get("activity_reference") and row["score"] is not None and row["maximum"] > 0
        and row["activity_at"] <= row["released_at"]
    }
    baseline = [usable[key] for key, pin in sorted(pins.items()) if key in usable and boundary is not None
                and usable[key]["released_at"] < boundary and usable[key]["activity_at"] < boundary
                and all(usable[key][field] == pin[field] for field in (
                    "series", "series_source", "activity_reference") if field in pin)]
    groups = {(row["series_source"], row["series"], row["category"], row["maximum"]) for row in baseline}
    missing = sorted(pins.keys() - {str(row["id"]) for row in baseline})
    timeline = []
    if len(groups) == 1 and not missing:
        series = groups.pop()
        baseline_definitions = {row["definition_id"] for row in baseline}
        for key, row in usable.items():
            if (row["series_source"], row["series"], row["category"], row["maximum"]) == series and (
                key in pins or row["activity_at"] > boundary and row["definition_id"] not in baseline_definitions
            ):
                timeline.append({**row, "submitted": row["activity_at"], "revision_id": key,
                                 "coverage": "confirmed", "publication": "released"})
    return {**compare(timeline, pins, boundary), "limitation": CAUSAL_LIMIT, "boundary": boundary,
            "baseline_references": sorted(pins), "unavailable_baseline": missing,
            "policy": "v3-support-comparison-v1"}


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
