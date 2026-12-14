"""Compose checked academic claims with the local model; render facts on the server."""
import hashlib
import json
import logging
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from django.conf import settings

PROMPT_VERSION = "award-claims-v1"
logger = logging.getLogger(__name__)
DRAFTS = {
    "check_in": "Could we arrange a short check-in to review your progress and agree on a next step?",
    "practice": "I can help you choose a practice exercise and review your approach together.",
    "planning": "Could we look at the remaining work together and agree on a manageable plan?",
}
LEADS = {
    "summary": "Here is what the available academic evidence shows.",
    "progress": "These observations can guide a conversation about progress.",
    "review": "Use the observations below to focus the next check-in.",
}


def digest(value):
    def encode(item):
        if isinstance(item, (datetime, date)):
            return item.isoformat()
        return str(item)
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=encode).encode()).hexdigest()


def _day(value):
    if not value:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.astimezone(timezone.utc).date().isoformat()


def build_facts(projected):
    report = projected["report"]
    intelligence = report["learner"]["intelligence"]
    standing = intelligence["standing"]
    facts = {}

    def add(kind, claim, details=None, safe=False, values=None):
        facts[f"f{len(facts) + 1}"] = {"kind": kind, "claim": claim, "details": details or [], "student_safe": safe, "values": values}

    if standing["performance"] is not None:
        add("standing", f"Released graded work stands at {standing['performance']:.1f}% across {standing['graded_weight']:g}% of course weight.", safe=True, values={"percent": standing["performance"], "weight": standing["graded_weight"]})
    for signal in intelligence["signals"][:6]:
        # Peer comparisons never enter the student plan. Never project scores
        # from supporting observations (a submission signal can include withheld work).

        anchors = [{"assessment": row["assessment"], "due": _day(row["due"])}
                   for row in signal["observations"]]
        add(signal["type"], signal["reason"],
            [signal["limitations"], *[f"{row['assessment']} · {row['due']}" for row in anchors]],
            safe=signal["type"] != "class_expectation",
            values=signal["computed"] if signal["type"] != "class_expectation" else None)
    for row in report["timeline"]:
        if row["publication"] == "released" and row["coverage"] == "confirmed" and row["score"] is not None:
            add("released_result", f"{row['title']} earned {Decimal(str(row['score'])).normalize():f}/{Decimal(str(row['maximum'])).normalize():f}.",
                [f"Due {_day(row['due'])}"] if row["due"] else [], safe=True, values={"score": float(row["score"]), "maximum": float(row["maximum"])})
    behavior = report["behavior"]
    if behavior["confirmed"]:
        add("submissions", f"Confirmed submission records include {behavior.get('on_time', 0)} on time, {behavior.get('late', 0)} late and {behavior.get('missing', 0)} missing.",
            ["Excused and unknown records are excluded."], safe=True)
    if report["projection"]:
        projection = report["projection"]
        add("projection", f"Conditional outcome: {projection['outcome']:.1f}%.",
            [projection["assumption"]])
    limitations = []
    if not intelligence["trend_evaluable"]:
        limitations.append("There is not enough comparable evidence to evaluate a sustained trend.")
    if not limitations:
        limitations.append("This summary covers the recorded evidence at the selected checkpoint.")
    if report["projection_blocked"]:
        limitations.append("Unresolved assessment weight prevents an outcome projection.")
    return facts, limitations


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def local_plan(facts, model, required_teacher=()):
    # The runtime uses one of these two fixed local destinations. No URL from
    # a request, environment proxy or redirect can receive academic facts.
    host = getattr(settings, "AWARD_OLLAMA_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "host.docker.internal"):
        raise ValueError("Unsupported local inference host.")
    # Imported prose and student identifiers never reach inference. The
    # model plans emphasis using typed claims, and the server renders them.
    prompt = json.dumps({
        "task": "Compose a short progress explanation by selecting and ordering two or three distinct fact IDs when available for a teacher and separately for a student. Lead chooses stance and draft chooses a supportive next step. Include all listed required_teacher IDs in the teacher selection. Return only the specified JSON keys, no prose. Use only student-safe IDs for the student.",
        "facts": {key: {"type": value["kind"], "student_safe": value["student_safe"], "values": value["values"]} for key, value in facts.items()},
        "lead_choices": list(LEADS), "draft_choices": list(DRAFTS),
        **({"required_teacher": list(required_teacher)} if required_teacher else {}),
        "shape": {"lead": "lead key", "teacher": "array of fact IDs", "student": "array of fact IDs", "draft": "draft key"},
    })
    def references(audience):
        allowed = [key for key, fact in facts.items() if audience == "teacher" or fact["student_safe"]]
        if not allowed:
            return {"type": "array", "maxItems": 0}
        return {"type": "array", "items": {"type": "string", "enum": allowed},
                "minItems": min(2, len(allowed)), "maxItems": min(3, len(allowed))}

    schema = {
        "type": "object", "additionalProperties": False,
        "required": ["lead", "teacher", "student", "draft"],
        "properties": {
            "lead": {"type": "string", "enum": list(LEADS)},
            "teacher": references("teacher"),
            "student": references("student"),
            "draft": {"type": "string", "enum": list(DRAFTS)},
        },
    }
    request = Request(
        f"http://{host}:11434/api/generate",
        json.dumps({"model": model, "prompt": prompt, "format": schema, "stream": False,
                    "think": False, "keep_alive": "90s",
                    "options": {"num_ctx": 1024, "num_predict": 100, "temperature": 0}}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=22) as response:
        return json.loads(response.read(32769))["response"]


def validate_plan(output, facts, required_teacher=()):
    if not isinstance(output, str) or len(output) > 2048:
        raise ValueError("Unbounded model response.")
    def unique_fields(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate model fields.")
        return result

    plan = json.loads(output, object_pairs_hook=unique_fields)
    if not isinstance(plan, dict) or set(plan) != {"lead", "teacher", "student", "draft"}:
        raise ValueError("Unexpected model schema.")
    if (not isinstance(plan["lead"], str) or not isinstance(plan["draft"], str)
            or plan["lead"] not in LEADS or plan["draft"] not in DRAFTS):
        raise ValueError("Unrecognized framing.")
    for audience in ("teacher", "student"):
        ids = plan[audience]
        supported = [key for key, value in facts.items() if audience == "teacher" or value["student_safe"]]
        if (not isinstance(ids, list) or not min(2, len(supported)) <= len(ids) <= 3
                or any(not isinstance(key, str) or key not in supported for key in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("Invalid evidence reference.")
    if not set(required_teacher).issubset(plan["teacher"]):
        raise ValueError("The teacher explanation omitted material facts.")
    return plan


def required_teacher_facts(facts):
    """Prioritize evidence in the existing fact set without making new academic flags."""
    zeroes = [key for key, item in facts.items() if item["kind"] == "released_result"
              and (item["values"] or {}).get("score") == 0]
    missing = [key for key, item in facts.items() if item["kind"] == "missing"]
    concerns = [key for key, item in facts.items()
                if item["kind"] in ("decline", "class_expectation", "skill_gap", "repeated_lateness")]
    strengths = [key for key, item in facts.items()
                 if item["kind"] in ("skill_strength", "consistent_strength", "improvement", "recovery")]
    return tuple((zeroes[:1] + missing[:1] + concerns[:1] + strengths[:1])[:2])


def explain(projected, *, prioritize=None):
    facts, limitations = build_facts(projected)
    fingerprint = digest([projected["checkpoint"], projected["as_of"], facts, limitations])
    if prioritize is None:
        prioritize = getattr(settings, "AWARD_MANAGEMENT_ENABLED", False)
    required = required_teacher_facts(facts) if prioritize else ()
    prompt_version = "award-claims-v2-priority" if required else PROMPT_VERSION
    model = getattr(settings, "AWARD_NARRATIVE_MODEL", "")
    revision = getattr(settings, "AWARD_NARRATIVE_MODEL_REVISION", "")
    started = time.monotonic()
    outcome = "unavailable"
    if model and facts:
        try:
            response = local_plan(facts, model, required) if required else local_plan(facts, model)
            plan = validate_plan(response, facts, required)
            outcome = "validated"
        except TimeoutError:
            outcome = "timeout"
        except URLError as exc:
            outcome = "timeout" if isinstance(exc.reason, TimeoutError) else "unavailable"
        except (OSError, HTTPException):
            outcome = "unavailable"
        except (ValueError, KeyError, TypeError):
            outcome = "invalid"
    if outcome != "validated":
        plan = {"lead": "summary", "draft": "check_in", "teacher": list(dict.fromkeys([*required, *facts]))[:3],
                "student": [key for key, value in facts.items() if value["student_safe"]][:2]}
    logger.info("award narrative prompt=%s model=%s revision=%s checkpoint=%s facts=%s validation=%s",
                prompt_version, model, revision, projected["checkpoint"], fingerprint, outcome)

    def render(ids):
        return [{"id": key, "claim": facts[key]["claim"], "details": facts[key]["details"]} for key in ids]

    return {"source": "local_model" if outcome == "validated" else "fallback",
            "validation": outcome, "model": model if outcome == "validated" else None,
            "prompt_version": prompt_version, "model_revision": revision if outcome == "validated" else None,
            "fact_set": fingerprint, "checkpoint": projected["checkpoint"],
            "latency_ms": round((time.monotonic() - started) * 1000),
            "lead": LEADS[plan["lead"]], "evidence": render(plan["teacher"]),
            "student_summary": [fact["claim"] for fact in render(plan["student"])],
            "limitations": limitations, "draft": DRAFTS[plan["draft"]]}
