"""Deterministic V3 advisories over already authorized, version-pinned evidence."""
from collections import defaultdict
from decimal import Decimal

from ..offline_signals.engine import monotonic_change
from .award_intelligence import POLICY, validated_questions


DEMO_POLICY = {"id": "ep024-fictional-benchmark", "version": 1, "benchmark": 60,
               "label": "Fictional EP-024 demonstration policy"}
RULES = {
    "decline": ("concern", "Review these assessments together and agree on one next step."),
    "improvement": ("positive", "Ask which practices helped and encourage their continued use."),
    "recovery": ("positive", "Recognize the recovery and discuss practices worth keeping."),
    "consistent_strength": ("positive", "Recognize sustained results and offer a suitable extension."),
    "sustained_below_benchmark": ("concern", "Review the comparable work and agree on targeted support."),
    "midterm_below_benchmark": ("concern", "Review the marked midterm and agree on a practice task."),
    "midterm_relative": ("descriptive", "Use the cohort context alongside the individual assessment."),
    "confirmed_missing": ("concern", "Check the recorded obligation and discuss applicable submission options."),
    "repeated_lateness": ("concern", "Review verified due dates and discuss scheduling support."),
    "skill_gap": ("concern", "Practice the verified skill using the linked marked examples."),
    "skill_strength": ("positive", "Recognize the verified skill and offer a related challenge."),
}
RULE_LABELS = {
    "decline": "Declining performance", "improvement": "Improvement", "recovery": "Recovery",
    "consistent_strength": "Consistent strength", "sustained_below_benchmark": "Sustained below benchmark",
    "midterm_below_benchmark": "Midterm below benchmark", "midterm_relative": "Midterm cohort context",
    "confirmed_missing": "Confirmed missing work", "repeated_lateness": "Repeated lateness",
    "skill_gap": "Verified skill gap", "skill_strength": "Verified skill strength",
}
STUDENT_ACTIONS = {
    "decline": "Review the linked work and bring one question to your teacher.",
    "improvement": "Notice what helped and reuse that approach on the next assessment.",
    "recovery": "Identify which practice helped you recover and keep using it.",
    "consistent_strength": "Keep using the approach that worked and try a related challenge.",
    "sustained_below_benchmark": "Compare the marked work and ask your teacher about one practice priority.",
    "midterm_below_benchmark": "Rework one marked midterm question and ask your teacher about any step that remains unclear.",
    "confirmed_missing": "Check the recorded deadline and ask your teacher which submission options are available.",
    "repeated_lateness": "Plan a time to start your next task and set a reminder ahead of the deadline.",
    "skill_gap": "Practice the verified skill using the linked marked examples.",
    "skill_strength": "Try a more challenging exercise using the verified skill.",
}


def percent(row):
    return Decimal(row["score"]) * 100 / Decimal(row["maximum"])


def individual_evidence(row):
    if row.get("series_source") == "managed_moodle":
        return row.get("grading_scope") == "individual"
    return row.get("grading_scope") != "group"


def windows(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("assessed_on") and row.get("series") and individual_evidence(row):
            groups[row.get("series_source"), row["category"], row["series"]].append(row)
    size = POLICY["trend_count"]
    for group in groups.values():
        tail = sorted(group, key=lambda row: (row["assessed_on"], row["definition_id"]))[-size:]
        if (len(tail) == size and len({row["assessed_on"] for row in tail}) == size
                and {row["definition_id"] for row in tail} == set(tail[-1]["required_trend_ids"])):
            yield tail


def reference(row, *, submission=False):
    if submission:
        return {"id": row["id"], "title": row["title"], "reference_type": row.get("reference_type", "attempt"),
                "state": row["state"], "due": row["due"], "observed_at": row.get("observed_at"),
                "submitted_at": row.get("submitted_at")}
    return {"id": row["id"], "title": row["title"], "reference_type": "result",
            "score": row["score"], "maximum": row["maximum"],
            "percent": round(percent(row), 2), "assessed_on": row.get("assessed_on")}


def category_performance(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["category"]].append(row)
    return [{"category": name, "sample": len(group), "mean_percent": round(sum(map(percent, group)) / len(group), 2),
             "evidence": [reference(row) for row in group]} for name, group in sorted(groups.items())]


def evaluate(rows, *, policy=None, submissions=(), cohort=None):
    outcomes = dict.fromkeys(RULES, "insufficient_evidence")
    signals = []
    benchmark = DEMO_POLICY["benchmark"] if policy == DEMO_POLICY else None
    comparable = list(windows(rows))

    def checked(*rules):
        for rule in rules:
            if outcomes[rule] == "insufficient_evidence":
                outcomes[rule] = "evaluated_no_signal"

    def add(kind, reason, records, change=None, *, submission=False, detail=None, **values):
        polarity, action = RULES[kind]
        if kind == "decline" and records[0]["category"] == "quiz":
            action = "Review the three quizzes together and ask where the learner would like help. Agree on a short follow-up."
        outcomes[kind] = "signal"
        refs = [reference(row, submission=submission) for row in records]
        movement = {"change_pp": float(round(abs(change), 1))} if change is not None else {}
        signals.append({"kind": kind, "polarity": polarity, "reason": reason, "action": action,
                        "policy": DEMO_POLICY if "benchmark" in kind else {"id": "award-evidence-rules", "version": 1},
                        "category": records[0]["category"], **movement, "values": values | movement,
                        "evidence": [str(row["id"]) for row in refs], "assessments": refs, "detail": detail})

    for window in comparable:
        scores = [percent(row) for row in window]
        label = "quizzes" if window[0]["category"] == "quiz" else {
            "laboratory": "laboratories", "assignment": "assignments", "project": "projects",
        }.get(window[0]["category"], "assessments")
        drop = scores[0] - scores[-1]
        checked("decline", "improvement", "recovery", "consistent_strength")
        if monotonic_change(scores, POLICY["decline_pp"], decreasing=True):
            add("decline", f"Three comparable {label} fell by {drop:.1f} percentage points.", window, drop)
        elif monotonic_change(scores, POLICY["improvement_pp"], decreasing=False):
            add("improvement", f"Three comparable {label} improved by {-drop:.1f} percentage points.", window, drop)
        elif scores[1] < scores[0] and scores[2] - scores[1] >= POLICY["improvement_pp"] and scores[2] >= scores[0]:
            add("recovery", f"The latest of three comparable {label} recovered to at least the pre-dip mark.",
                window, scores[2] - scores[1])
        if min(scores) >= POLICY["strong_pct"]:
            add("consistent_strength", f"Three comparable {label} each reached at least {POLICY['strong_pct']}%.",
                window, minimum_percent=float(round(min(scores), 2)), threshold_percent=POLICY["strong_pct"], count=len(window))
        if benchmark is not None:
            checked("sustained_below_benchmark")
            if all(score < benchmark for score in scores):
                add("sustained_below_benchmark", f"Three comparable {label} were below the fictional {benchmark}% benchmark.",
                    window, percentages=[float(round(value, 2)) for value in scores], benchmark_percent=benchmark)

    for row in rows:
        if row["category"] != "midterm" or not row.get("assessed_on") or not individual_evidence(row):
            continue
        score = percent(row)
        if benchmark is not None:
            checked("midterm_below_benchmark")
            if score < benchmark:
                add("midterm_below_benchmark", f"{row['title']} scored {score:.1f}%, below the fictional {benchmark}% benchmark.",
                    [row], score_percent=float(round(score, 2)), benchmark_percent=benchmark)
        eligible = [item for item in (cohort or {}).get(row["definition_id"], ()) if individual_evidence(item)]
        if len(eligible) >= POLICY["midterm_peer_count"]:
            checked("midterm_relative")
            average = sum(map(percent, eligible)) / len(eligible)
            gap = average - score
            if gap >= POLICY["midterm_gap_pp"]:
                add("midterm_relative", f"{gap:.1f} percentage points below the mean of {len(eligible)} released midterm marks, including this result.",
                    [row], detail={"class_sample": len(eligible), "class_mean": round(average, 2)},
                    gap_pp=float(round(gap, 1)), cohort_count=len(eligible), cohort_mean_percent=float(round(average, 2)))

    timed = [row for row in submissions if row["state"] in ("late", "on_time")]
    if timed or any(row["state"] == "missing" for row in submissions):
        checked("confirmed_missing")
    for row in submissions:
        if row["state"] == "missing":
            add("confirmed_missing", f"{row['title']} has a confirmed missing submission.", [row],
                submission=True, submission_state="missing")
    recent = sorted(timed, key=lambda row: (row["due"], row["id"]))[-POLICY["late_window"]:]
    if len(recent) >= POLICY["late_count"]:
        checked("repeated_lateness")
        late = sum(row["state"] == "late" for row in recent)
        if late * 100 >= len(recent) * POLICY["late_share_pct"]:
            add("repeated_lateness", f"{late} of {len(recent)} recent verified submissions were late.",
                recent, submission=True, late_count=late, observed_count=len(recent))

    skills = defaultdict(list)
    for row in rows:
        items = row.get("questions", ())
        if not individual_evidence(row) or not isinstance(items, (list, tuple)) or not all(
            isinstance(item, dict) and set(item) == {"question", "skill", "score", "maximum"}
            and all(isinstance(item[key], str) and item[key] for key in ("question", "skill"))
            and all(type(item[key]) is int or isinstance(item[key], Decimal) and item[key].is_finite()
                    for key in ("score", "maximum")) for item in items
        ):
            continue
        for item in validated_questions(row | {"questions": items}):
            skills[item["skill"]].append((row, item))
    for skill, entries in sorted(skills.items()):
        distinct = {row["definition_id"]: row for row, _ in entries}
        if len(entries) < POLICY["skill_questions"] or len(distinct) < POLICY["skill_assessments"]:
            continue
        checked("skill_gap", "skill_strength")
        value = sum(item["score"] for _, item in entries) * 100 / sum(item["maximum"] for _, item in entries)
        kind = "skill_gap" if value <= POLICY["skill_gap_pct"] else "skill_strength" if value >= POLICY["skill_strength_pct"] else None
        if kind:
            add(kind, f"{skill}: {value:.1f}% across {len(entries)} verified tagged items.", list(distinct.values()),
                detail=[{"result": row["id"], **item} for row, item in entries],
                tagged_items=len(entries), assessment_count=len(distinct), score_percent=float(round(value, 2)),
                threshold_percent=POLICY["skill_gap_pct" if kind == "skill_gap" else "skill_strength_pct"])
    return {"signals": signals, "outcomes": outcomes}
