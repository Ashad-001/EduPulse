"""Read-only academic tools and response composition for the V3 assistant."""
import re
from dataclasses import dataclass, field
from datetime import datetime
from http.client import HTTPException
from zoneinfo import ZoneInfo

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound

from .. import models as m, v3_teacher_urls as teacher
from ..award_goal_urls import Target
from ..institutional_access import visible_enrollments, visible_offerings
from . import assistant_intents as intents, award_goal_planner, award_narrative, award_schedule, v3_student
from . import teacher_academics as academic
from . import v3_mixed_intelligence as mixed


def number(value):
    return f"{value:.2f}".rstrip("0").rstrip(".") if value is not None else "Unavailable"


@dataclass
class Answer:
    status: str = "answered"
    intro: str = ""
    facts: dict = field(default_factory=dict)
    actions: list = field(default_factory=list)
    choices: list = field(default_factory=list)
    draft: dict | None = None
    scenario: dict | None = None
    focus: tuple | None = None
    mark_overrides: dict | None = None
    checks: list = field(default_factory=list)

    def add(self, kind, claim, *, values=None, href=None, label=None, **details):
        self.facts[f"f{len(self.facts) + 1}"] = {"kind": kind, "claim": claim, "values": values,
            "href": href, "label": label, **details}


def scope(request, institution_id, role):
    if role == "teacher":
        institution, member = teacher.teacher(request, institution_id)
        return institution, member, visible_offerings(institution, member).select_related("academic_term")
    if role == "student":
        institution, member = v3_student.scope(request.user, institution_id)
        enrollments = v3_student.enrolments(institution, member)
        return institution, member, m.CourseOffering.objects.filter(
            pk__in=enrollments.values("course_offering_id")).select_related("academic_term")
    raise NotFound()


def match_courses(courses, question):
    exact = [row for row in courses if any(intents.contains(question, label) for label in (row.title, row.course_code))]
    if exact:
        return exact
    alias = intents.COURSE_QUALIFIER.search(question)
    return [row for row in courses if alias and intents.contains(row.title, alias[1])]


def match_learners(roster, question):
    exact, first = [], []
    for row in roster.select_related("membership__user", "course_offering")[:250]:
        identity = academic.learner_identity(row)
        name = row.membership.user.get_full_name()
        if any(intents.contains(question, value) for value in (name, identity["identifier"]) if value and len(value) >= 2):
            exact.append(row)
        elif intents.contains(question, row.membership.user.first_name):
            first.append(row)
    return exact or first


def mark_fact(answer, row, path, *, teacher_view=False):
    anchor = f"?assessment={row['id']}#learner-evidence" if teacher_view else f"#grade-{row['id']}"
    day = f" · assessed {row['assessed_on'].isoformat()}" if row.get("assessed_on") else ""
    answer.add("recorded", f"{row['title']}: {number(row['score'])}/{number(row['maximum'])} "
               f"({number(row['percent'])}%) · {row['source']}{day}",
               values={"score": number(row["score"]), "maximum": number(row["maximum"])},
               href=path + anchor, label=row["title"])


def signal_fact(answer, row, path, *, claim=None, student=False):
    links = []
    for evidence in row["assessments"]:
        identifier = evidence["id"]
        if evidence["reference_type"] == "attempt":
            anchor = f"#attempt-{identifier}"
        elif evidence["reference_type"] == "moodle_observation":
            anchor = f"#moodle-observation-{identifier}"
        else:
            anchor = f"#grade-{identifier}" if student else f"?assessment={identifier}#learner-evidence"
        links.append({**evidence, "href": path + anchor})
    answer.add("computed", claim or row["reason"], values=row["values"], references=links,
               rule=row["kind"], polarity=row["polarity"], policy=row["policy"], detail=row["detail"])


def coverage_fact(answer, rule, counts):
    answer.add("computed" if counts["eligible"] else "limitation",
               f"{mixed.RULE_LABELS[rule]}: {counts['eligible']} eligible enrolments, {counts['signal']} with a finding, "
               f"{counts['no_signal']} evaluated with no finding, {counts['insufficient']} with insufficient evidence.",
               values=counts, rule=rule)


def support_answer(request, institution, member, offering, root, mode):
    if not teacher.teacher_support.enabled():
        answer = Answer(intro="Support records are unavailable in this workspace.")
        answer.add("limitation", answer.intro)
        return answer
    roster = visible_enrollments(institution, member)
    if offering:
        roster = roster.filter(course_offering=offering)
    records = list(teacher.teacher_support.plans_for(member, roster).select_related(
        "enrollment__membership__user", "enrollment__course_offering").order_by("-pk")[:51])
    now = timezone.now()
    matches = []
    evidence = {}
    seen = set()
    for plan in records[:50]:
        enrollment = plan.enrollment
        if enrollment.pk in seen:
            continue
        seen.add(enrollment.pk)
        event = plan.events.order_by("-sequence").first()
        if mode == "due" and teacher.teacher_support.status_as_of(event, timezone.localdate(now)) != "follow_up_due":
            continue
        if mode in ("improved", "received") and not plan.events.filter(status="active").exists():
            continue
        comparison = None
        if mode == "improved":
            offering_id = enrollment.course_offering_id
            if offering_id not in evidence:
                rows, _, _ = academic.evidence(institution, enrollment.course_offering,
                                              roster.filter(course_offering_id=offering_id), now)
                evidence[offering_id] = academic.by_learner(rows)
            comparison = teacher.current_comparison(plan, evidence[offering_id].get(enrollment.pk, []))
            if comparison["status"] != "improved":
                continue
        matches.append((plan, event, comparison))
    label = {"improved": "subsequent verified improvement", "due": "a follow-up due",
             "received": "recorded support"}[mode]
    names = [academic.learner_identity(plan.enrollment)["name"] for plan, _, _ in matches[:6]]
    intro = f"Learners with {label}: " + ", ".join(names) + "." if names else f"No learners with {label} were found in the reviewed scope."
    if len(matches) > 6 or len(records) > 50:
        intro += " This answer shows a bounded selection."
    answer = Answer(intro=intro)
    for plan, event, result in matches[:6]:
        row = plan.enrollment
        path = f"{root}/offerings/{row.course_offering_id}/learners/{row.pk}#learner-support"
        values = {"plan_id": plan.pk, "sequence": event.sequence}
        claim = f"{academic.learner_identity(row)['name']} · {row.course_offering.title}"
        if result:
            values["change_pp"] = number(result["change"])
            claim += f" · {values['change_pp']} percentage points of subsequent improvement."
        elif mode == "due":
            claim += f" · follow-up due {event.follow_up_on.isoformat()}."
        answer.add("computed", claim, values=values, href=path, label="Review support")
    if mode == "improved":
        answer.add("limitation", teacher.award_followup.CAUSAL_LIMIT)
    return answer


def teacher_answer(request, institution, member, offering, learner, intent, root, *, rule_filter=None, assignments_only=False):
    if intent == "support":
        return support_answer(request, institution, member, offering, root, rule_filter or "received")
    if learner:
        path = f"{root}/offerings/{offering.pk}/learners/{learner.pk}"
        _, _, _, roster = teacher.course(request, institution.pk, offering.pk)
        now = timezone.now()
        metadata = academic.managed_metadata(institution, offering)
        cohort, _, _ = academic.evidence(institution, offering, roster, now, metadata=metadata)
        rows = academic.by_learner(cohort).get(learner.pk, [])
        outcome = academic.offering_outcomes(institution, offering, roster, cohort, now, metadata=metadata)[learner.pk]
        trend = academic.comparable_window(rows) or []
        signals = outcome["signals"]
        name = academic.learner_identity(learner)["name"]
        if intent == "positive":
            positives = [row for row in signals if row["polarity"] == "positive"]
            eligible = any(state != "insufficient_evidence" for rule, state in outcome["outcomes"].items()
                           if mixed.RULES[rule][0] == "positive")
            intro = (f"Positive findings for {name}: " + " ".join(row["reason"] for row in positives)
                     if positives else f"No supported positive finding was detected for {name} under the eligible rules."
                     if eligible else f"There is insufficient evidence to evaluate positive patterns for {name}.")
            answer = Answer(intro=intro, checks=[rows, outcome])
            for row in positives:
                signal_fact(answer, row, path)
            if not positives:
                answer.add("computed" if eligible else "limitation", intro)
            return answer
        change = next((row for row in signals if row["kind"] == "decline"), None)
        if change and intent in ("learner", "evidence", "draft"):
            references = {str(point["id"]) for point in change["assessments"]}
            trend = sorted((row for row in rows if str(row["id"]) in references), key=lambda row: row["assessed_on"])
        scores = ", ".join(f"{number(row['percent'])}%" for row in trend)
        if intent == "draft":
            intro = f"Here’s a draft to review before sending it to {name}."
        elif intent == "evidence" and rows:
            category = trend[0]["category"].replace("_", " ") if trend else None
            intro = f"Here are {name}’s linked {category} results: {scores}." if trend else f"Here are {name}’s available released marks."
        elif change and intent == "learner":
            category = "quiz" if change["category"] == "quiz" else change["category"].replace("_", " ")
            intro = f"{name}’s three comparable {category} scores fell from {number(trend[0]['percent'])}% to {number(trend[-1]['percent'])}%, a drop of {number(change['change_pp'])} percentage points."
        elif trend and not signals:
            intro = f"{name}’s comparable results were evaluated. No supported attention or positive pattern was detected."
        elif signals:
            finding = next((row for row in signals if row["polarity"] == "concern"), signals[0])
            intro = f"For {name} in {offering.title}: {finding['reason']}"
        elif not trend:
            intro = f"The available results for {name} cannot establish a trend or a topic weakness."
        else:
            intro = f"Here’s what the verified work shows for {name} in {offering.title}."
        standing = None
        if intent == "learner":
            weights = academic.weight_policy(institution, offering, config=metadata)
            standing = academic.weighted_standing(weights, rows)
            if standing:
                intro = (f"{name} is at {number(standing['performance'])}% across "
                         f"{number(standing['graded_weight'])}% graded weight. {intro}")
            elif rows:
                intro = f"{name} has {len(rows)} released results. {intro}"
        answer = Answer(intro=intro, checks=[rows, outcome, standing])
        if standing:
            answer.add("computed", f"Weighted standing: {number(standing['performance'])}% across "
                       f"{number(standing['graded_weight'])}% graded weight.", href=path, label="Learner overview",
                       values={key: number(standing[key]) for key in ("performance", "graded_weight")})
        if intent == "change":
            result = teacher.comparison(member, learner, rows)
            answer.checks.append(result)
            if result and result["status"] != "insufficient":
                answer.intro = (f"Comparable marks averaged {number(result['before_mean'])}% before recorded support "
                                f"and {number(result['after_mean'])}% afterward. This does not establish causation.")
                answer.add("computed", answer.intro, href=path + "#learner-support", label="Follow-up comparison")
                for point in result["before"] + result["after"]:
                    answer.add("computed", f"{point['assessment']}: {point['score']}/{point['maximum']} {point['phase']} support.",
                               values={"revision": point["revision_id"], "phase": point["phase"], "percent": point["percent"]},
                               href=path + "#grade-" + point["revision_id"], label=point["assessment"])
            else:
                answer.intro = "There is insufficient verified evidence for a before-and-after support comparison."
                answer.add("limitation", "There is insufficient verified evidence for a before-and-after support comparison.")
        for signal in signals:
            signal_fact(answer, signal, path)
        if trend and not signals:
            answer.add("computed", "The comparable assessments were evaluated. No supported attention or positive pattern was detected.")
        if not trend:
            answer.add("limitation", "There is insufficient comparable evidence to establish a trend. Submission and skill rules have separate evidence requirements.")
        for row in (() if intent == "draft" else trend or rows[:3]):
            mark_fact(answer, row, path, teacher_view=True)
        action = next((row["action"] for row in signals if row["polarity"] == "concern"),
                      "Discuss the available work and agree on one manageable next step.")
        answer.actions.append(action)
        if trend:
            answer.add("limitation", "The marks show what changed. They do not establish a cause or a topic-level weakness.")
        if intent == "draft":
            first = learner.membership.user.first_name
            greeting = f"Hi {first}," if first else "Hello,"
            topic = ("I’d like to review your recent assessments together and hear which question you’d like to work through."
                     if trend else "I’d like to hear how the course is going and discuss the available assessment work.")
            can_release = teacher.can_message(member, offering, now)
            answer.draft = {"body": f"{greeting} {topic}", "href": path + "#student-message",
                            "can_release": can_release}
        return answer

    if offering:
        signals, briefing, _ = teacher.course_snapshot(request, institution.pk, offering.pk)[-3:]
        attention = [{**row, "offering": offering.pk, "course": offering.title} for row in signals]
    else:
        _, _, attention, _, _, briefing = teacher.dashboard_snapshot(request, institution.pk)
    answer = Answer(intro=offering.title if offering else "Your assigned courses", checks=[briefing["version"], attention])
    polarity = "positive" if intent == "positive" else "concern"
    relevant = [row for row in attention if row["polarity"] == polarity and (not rule_filter or row["kind"] == rule_filter)
                and (not assignments_only or row["category"] == "assignment")]
    if intent in ("attention", "positive"):
        matches = {(row["offering"], row["learner"]["id"]): row for row in relevant}
        shown = set(list(matches)[:5])
        label = "Confirmed missing assignments" if assignments_only else (
            mixed.RULE_LABELS[rule_filter] if rule_filter else "Academic concerns" if polarity == "concern" else "Positive academic findings")
        if matches:
            names = [f"{row['learner']['name']}" + (f" ({row['course']})" if not offering else "")
                     for key, row in matches.items() if key in shown]
            answer.intro = f"{label}: {', '.join(names)}."
            if len(matches) > len(shown):
                answer.intro += f" {len(matches) - len(shown)} more matching enrolments are available in the teacher workspace."
            if len(matches) == 1:
                row = relevant[0]
                answer.focus = row["offering"], row["learner"]["id"]
                answer.intro += " " + row["reason"]
        else:
            answer.intro = f"No matching finding for {label.lower()} in this scope. Check rule coverage for evidence availability."
        selected = [row for row in relevant if (row["offering"], row["learner"]["id"]) in shown]
        if len(selected) > 12:
            answer.intro += " The linked workspace has the remaining findings for these enrolments."
        for row in selected[:12]:
            person = row["learner"]
            path = f"{root}/offerings/{row['offering']}/learners/{person['id']}"
            signal_fact(answer, row, path, claim=f"{person['name']} · {row['course']}. {row['reason']}")
        for rule, counts in briefing["rule_coverage"].items():
            if rule == rule_filter or not rule_filter and mixed.RULES[rule][0] == polarity:
                coverage_fact(answer, rule, counts)
        if len(matches) > len(shown) or len(selected) > 12:
            answer.add("computed", "Review all matching records in the teacher workspace.",
                       href=f"{root}/offerings/{offering.pk}#signals" if offering else f"{root}#dashboard-attention",
                       label="Open teacher workspace")
        return answer
    for key, fact in teacher.briefing_facts(briefing).items():
        if intent == "positive" and key == "attention":
            continue
        kind = "limitation" if key == "coverage" else "computed"
        answer.add(kind, fact["claim"], values=fact["values"])
    answer.actions.append("Review the linked records before deciding whether and how to offer support.")
    return answer


def assumed_marks(question, eligible):
    phrases = list(intents.NAMED_MARK.finditer(question))
    if not phrases:
        single = list(intents.MARK.finditer(question))
        if len(single) != 1 or len(eligible) != 1:
            return None
        raw, scale = single[0].groups()
        phrases = [(raw, scale, eligible[0]["title"])]
    else:
        phrases = [match.groups() for match in phrases]
        # Require every score expression to be bound to an identified row.
        if len(phrases) != len(re.findall(r"\d+(?:\.\d+)?\s*(?:out of|/)\s*\d+(?:\.\d+)?", question)):
            return None
    marks = {}
    for raw, scale, name in phrases:
        name = name.strip().casefold()
        matches = [row for row in eligible if name == row["title"].casefold()]
        if not matches and len(name) >= 4:
            matches = [row for row in eligible if intents.contains(row["title"], name)]
        if len(matches) != 1:
            return None
        row = matches[0]
        key = str(row.get("id") or row["title"])
        if (key in marks or not raw.isdecimal() or len(raw) > 4 or scale != str(row["maximum"])
                or int(raw) > row["maximum"]):
            return None
        marks[key] = int(raw)
    return marks


def student_target(member, course, question, previous):
    if previous and previous["kind"] == "cumulative" and re.search(
        r"\bwhat semester gpa\b.{0,36}\bneed\b", question, re.I
    ) and intents.requested_target(question)[1] is None:
        return previous, None
    if previous and previous["kind"] == "course" and previous.get("offering") != (course.pk if course else None):
        previous = None
    kind, value = intents.requested_target(question)
    if kind == "ambiguous":
        return None, "Which one target percentage should I calculate?"
    if kind == "gpa":
        if previous and previous["kind"] in ("semester", "cumulative"):
            kind = previous["kind"]
        else:
            return None, "Is your target for semester GPA or cumulative GPA?"
    if kind is None and previous:
        kind = previous["kind"]
    if kind is not None and value is None and previous and previous["kind"] == kind:
        value = previous["value"]
    goals = list(m.AwardPrivateGoal.objects.filter(owner=member).order_by("-updated_at")[:5])
    saved = [{key: val for key, val in row.target.items() if key != "label"} for row in goals
             if (kind is None or row.target["kind"] == kind)
             and (row.target["kind"] != "course" or course and row.target.get("offering") == course.pk)]
    if value is None:
        if len(saved) == 1:
            return saved[0], None
        return None, "Tell me one target percentage, or specify a semester or cumulative GPA target."
    if kind == "course" and course is None:
        return None, "Choose the course for that grade target."
    data = {"kind": kind, "unit": "percent" if kind == "course" else "gpa", "value": value}
    if kind == "course":
        data["offering"] = course.pk
    target = Target(data=data)
    if not target.is_valid():
        return None, "Enter a target between 0% and 100%, or a GPA between 0 and 4."
    return dict(target.validated_data), None


def goal_facts(answer, institution, member, target, root, assumed=None, previous_marks=None):
    data = v3_student.planning_context(institution, member)
    gpa_assumptions = {}
    if assumed and target["kind"] != "course":
        for letter, label in intents.COURSE_GRADE.findall(assumed):
            matches = [course for course in data["courses"] if course.get("credits")
                       and (intents.contains(course["title"], label) or course["code"].casefold() == label.strip())]
            if len(matches) != 1 or str(matches[0]["id"]) in gpa_assumptions or letter.upper() not in data["policy"]["points"]:
                gpa_assumptions = {}
                break
            gpa_assumptions[str(matches[0]["id"])] = letter.upper()
        if not gpa_assumptions:
            answer.status = "clarify"
            answer.intro = "Name the exact credit-bearing courses and the assumed letter grade for each."
            return
        assumed = None
    try:
        plan = award_goal_planner.calculate(data, target, gpa_assumptions or None)
    except (Http404, ValueError):
        plan = {"state": "unavailable", "reason": "A verified weight policy or eligible active course is unavailable."}
    answer.checks.append([target, plan])
    if plan["state"] == "unavailable":
        answer.intro = plan["reason"]
        answer.add("limitation", plan["reason"], href=root + "/goals", label="Goal planner")
        return
    if assumed:
        eligible = plan.get("assessments", [])
        proposed = assumed_marks(assumed, eligible)
        if not proposed:
            answer.status = "clarify"
            offered = intents.MARK.findall(assumed)
            answer.intro = "Name each remaining assessment and its exact scale so I can calculate the scenario."
            if len(offered) == 1 and all(value.isdecimal() and len(value) <= 4 for value in offered[0]):
                raw, scale = offered[0]
                answer.intro = f"Which assessment should use your proposed {raw}/{scale}? " + answer.intro
                answer.choices = [f"What if I score {raw} out of {scale} on {row['title']}?" for row in eligible
                                  if str(row["maximum"]) == scale and int(raw) <= row["maximum"]][:5]
            answer.add("limitation", answer.intro, href=root + "/goals", label="Check eligible assessments in the goal planner")
            return
        scales = {str(row.get("id") or row["title"]): row["maximum"] for row in eligible}
        retained = {key: value for key, value in (previous_marks or {}).items()
                    if type(value) is int and key in scales and 0 <= value <= scales[key]}
        if len(retained) != len(previous_marks or {}):
            answer.status = "clarify"
            answer.intro = "The eligible assessments changed. Restate the assumed marks for the current work."
            answer.add("limitation", answer.intro, href=root + "/goals", label="Check current eligible assessments")
            return
        marks = retained | proposed
        answer.mark_overrides = marks
        plan = award_goal_planner.calculate(data, target, marks)
        answer.checks.append(plan)
        comparison = "meets" if plan["scenario_meets_target"] else "falls below"
        mark_labels = " and ".join(f"{row['mark']}/{row['maximum']} on {row['title']}" for row in plan["assessments"])
        answer.intro = (f"With {mark_labels}, your projected grade is "
                        f"{number(plan['projected'])}%. That {comparison} your {number(plan['target'])}% target.")
        plan["assessments"] = [{**row, "assumption": "proposed" if str(row.get("id") or row["title"]) in proposed
                                else "retained" if str(row.get("id") or row["title"]) in retained else "planner_default"}
                               for row in plan["assessments"]]
        if any(row["assumption"] == "planner_default" for row in plan["assessments"]):
            defaults = [row["title"] for row in plan["assessments"] if row["assumption"] == "planner_default"]
            answer.intro += " The planner supplies the assumed marks for " + ", ".join(defaults) + "."
        if any(row["assumption"] == "retained" for row in plan["assessments"]):
            answer.intro += " Your other stated assumptions carry forward."
    answer.scenario = {key: plan[key] for key in (
        "kind", "state", "target", "standing", "graded_weight", "future_weight", "maximum",
        "required", "required_semester", "projected", "completed_gpa", "credits", "historical_credits",
        "assessments", "excluded", "excluded_work", "scenario", "semester", "historical_points") if key in plan}
    course_target = plan["kind"] == "course"
    suffix = "%" if course_target else " GPA"
    conditional = bool(plan.get("excluded") or plan.get("excluded_work"))
    caveat = ""
    if conditional:
        excluded = ", ".join(f"{number(weight)}% {state.replace('_', ' ')}" for state, weight in plan.get("excluded", {}).items())
        caveat = " This is conditional. It excludes " + (excluded or "unresolved work") + "."
    if plan["state"] == "conditional_unreachable":
        message = f"Eligible work alone falls short of the {number(plan['target'])}{suffix} target."
    elif plan["state"] == "conditional":
        message = f"The eligible work can reach {number(plan['target'])}{suffix} under these assumptions."
    elif plan["state"] == "unreachable":
        message = f"A target of {number(plan['target'])}{suffix} is unreachable with the eligible verified work."
    elif plan["state"] == "already_achieved":
        message = f"The lowest outcome in this hypothetical scenario meets the {number(plan['target'])}{suffix} target."
    else:
        message = f"Under this scenario, the target of {number(plan['target'])}{suffix} is reachable."
    if assumed:
        answer.intro += caveat
        answer.add("scenario", answer.intro, href=f"{root}/goals?course={target['offering']}", label="Check the hypothetical mark")
        return
    answer.intro = f"{message} The maximum is {number(plan['maximum'])}{suffix}." + caveat
    if plan.get("rounding_boundary"):
        answer.intro += " The maximum appears equal after rounding, but the exact value falls short."
    if gpa_assumptions and plan["projected"] is not None:
        answer.intro = f"With those course-grade assumptions, the scenario projects {number(plan['projected'])} GPA." + caveat
    answer.add("scenario", answer.intro,
               values={"target": plan["target"], "maximum": plan["maximum"]},
               href=root + "/goals" + (f"?course={target['offering']}" if course_target else ""), label="Explore in the goal planner")
    required = plan.get("required") if course_target else plan.get("required_semester", plan["target"])
    if required is not None:
        claim = f"Eligible remaining work needs an average of {number(required)}%." if course_target else (
            f"The scenario requires a semester GPA of {number(required)}.")
        if course_target and len(plan["assessments"]) == 1 and "unreachable" not in plan["state"]:
            row = plan["assessments"][0]
            claim += f" That is {row['mark']}/{row['maximum']} on {row['title']}."
            answer.intro = f"{message} You’d need {row['mark']}/{row['maximum']} on {row['title']}." + caveat
        answer.add("scenario", claim, values={"required": required})
    if not course_target:
        for course in plan.get("scenario", []):
            answer.add("scenario", f"{course['course']}: {course['letter']} across {course['credits']} credits.",
                       values={"credits": course["credits"], "grade": course["letter"]},
                       href=root + "/goals", label="Explore grade combinations")
    if plan.get("excluded") or plan.get("excluded_work"):
        answer.add("limitation", "This scenario excludes unresolved work. Its bounds depend on the eligible verified assessments.")


def student_answer(institution, member, offering, enrolments, intent, question, previous, root, previous_marks=None):
    if intent == "history":
        history = v3_student.planning_context(institution, member)["history"]
        source = history.get("source_reported")
        answer = Answer(intro="An official cumulative GPA is unavailable in your synchronized academic history.")
        if source:
            reference = {"receipt_id": source["receipt"], "receipt_digest": source["digest"]}
            if source["cumulative_gpa"] is not None:
                answer.intro = f"Your cumulative GPA is {source['cumulative_gpa']} in the fictional SIS record."
                answer.add("computed", answer.intro, values={**reference, "gpa": source["cumulative_gpa"]},
                           href=root + "/academic-history", label="Academic history")
            semesters = sorted(source["semesters"], key=lambda item: item["term"])[-6:]
            if re.search(r"\b(changed?|previous|progress|trend)\b", question, re.I) and len(semesters) >= 2:
                answer.intro = (f"Your recorded semester GPA moved from {semesters[0]['gpa']} "
                                f"to {semesters[-1]['gpa']} across {len(semesters)} available terms.")
            for row in semesters:
                term = next(item["label"] for item in source["terms"] if item["id"] == row["term"])
                answer.add("computed", f"{term} recorded semester GPA of {row['gpa']}.",
                           values={**reference, "gpa": row["gpa"], "term": row["term"]},
                           href=root + "/academic-history", label="Academic history")
            if len(semesters) < 2:
                answer.add("limitation", "There are fewer than two verified semester GPA records to compare.")
        else:
            answer.add("limitation", answer.intro)
        return answer, previous
    now = timezone.now()
    if offering:
        enrolments = enrolments.filter(course_offering=offering)
    items = [v3_student.course_data(institution, row, now) for row in enrolments[:8]]
    answer = Answer(intro=offering.title if offering else "Your released academic work")
    target = None
    if intent in ("goal", "study", "what_if"):
        target, clarification = student_target(member, offering, question, previous)
        if intent in ("goal", "what_if") and not target:
            return Answer(status="clarify", intro=clarification), previous
        if target:
            same_target = previous == target
            goal_facts(answer, institution, member, target, root, assumed=question if intent == "what_if" else None,
                       previous_marks=previous_marks if same_target else None)
            if answer.scenario and answer.scenario.get("required_semester") is not None and re.search(
                r"\bwhat semester gpa\b.{0,36}\bneed\b", question, re.I
            ):
                required = number(answer.scenario["required_semester"])
                answer.intro = f"You would need a semester GPA of {required} under the verified repeat-course policy."
                if answer.scenario["state"].endswith("unreachable"):
                    answer.intro += " The requested cumulative target exceeds the maximum under the available evidence."
            if target["kind"] != "course" and re.search(r"\bprioriti[sz]e\b", question, re.I):
                plan = answer.checks[0][1] if answer.checks else {}
                priorities = plan.get("priorities", [])
                if priorities:
                    leaders = [row for row in priorities if row["quality_point_range"] == priorities[0]["quality_point_range"]]
                    names = " and ".join(row["course"] for row in leaders)
                    answer.intro = (f"Prioritize {names} for the largest verified GPA leverage. "
                                    "This compares the eligible grade range weighted by course credits.")
                    for row in leaders:
                        answer.add("computed", f"{row['course']} spans {number(row['quality_point_range'])} quality points across {row['credits']} credits.",
                                   values={"credits": row["credits"], "quality_point_range": row["quality_point_range"]},
                                   href=root + "/goals", label="Compare GPA scenarios")
                elif answer.scenario:
                    answer.intro = "No eligible course grade can vary enough to prioritize one for this scenario."
        elif clarification and (intents.requested_target(question) != (None, None)):
            answer.add("limitation", clarification)
    if intent == "what_if":
        return answer, target
    deadlines, recent, guidance, sessions = [], [], [], []
    for item in items:
        course = item["course"]
        path = f"{root}/offerings/{course['id']}"
        if item["standing"] and intent in ("overview", "study", "goal"):
            standing = item["standing"]
            answer.add("computed", f"{course['title']}: {number(standing['performance'])}% weighted standing "
                       f"across {number(standing['graded_weight'])}% graded weight.",
                       values={key: number(standing[key]) for key in ("performance", "graded_weight")},
                       href=path, label=course["title"])
        if intent == "overview":
            for summary in item["category_performance"]:
                point = summary["evidence"][0]
                answer.add("computed", f"{summary['category'].replace('_', ' ').capitalize()}: {number(summary['mean_percent'])}% descriptive mean across {summary['sample']} released marks.",
                           values={"sample": summary["sample"], "percent": number(summary["mean_percent"])},
                           href=path + f"#grade-{point['id']}", label=point["title"])
            for insight in item["observations"]:
                signal_fact(answer, insight, path, student=True)
            for row in item["results"][:3]:
                mark_fact(answer, row, path)
            if not item["trend_evaluated"]:
                answer.add("limitation", f"{course['title']} has insufficient comparable evidence to establish a trend.",
                           href=path, label=course["title"])
        if intent in ("goal", "upcoming", "study"):
            for row in item["upcoming"][:2]:
                due = row["due"]
                date = due.strftime("%d %B %Y").lstrip("0")
                if isinstance(due, datetime):
                    local_due = timezone.localtime(due, ZoneInfo("Asia/Bahrain"))
                    date = local_due.strftime("%d %B %Y, %H:%M Bahrain time").lstrip("0")
                answer.add("recorded", f"{row['title']} is due {date}.", href=path + "#course-upcoming",
                           label="Verified assessment date")
                deadlines.append((row["day"], row["title"], date))
        if intent == "study" and item["results"]:
            mark_fact(answer, item["results"][0], path)
            recent.append(item["results"][0])
        if intent in ("feedback", "study"):
            for row in item["feedback"][:2]:
                answer.add("recorded", f"{row['author']} shared: {row['body']}",
                           href=path + "#course-messages", label="Released teacher message")
                guidance.append(row)
    if intent in ("upcoming", "study") and getattr(settings, "AWARD_SCHEDULE_ENABLED", False):
        calendar = award_schedule.workspace(member.user, institution.pk)
        sessions = [row for row in calendar["timetable"]["sessions"]
                    if row["status"] != "cancelled" and datetime.fromisoformat(row["starts_at"]) >= now
                    and (not offering or row["offering"] == offering.pk)][:2]
        answer.checks.append(sessions)
        for row in sessions:
            answer.add("recorded", f"{row['course']} · {row['kind']} · {row['starts_at'][:16].replace('T', ' ')} Bahrain time.",
                       href=root + "/timetable", label="Timetable")
    if intent == "study":
        deadline = min(deadlines) if deadlines else None
        answer.intro = (f"Start with a short practice block before {deadline[1]} on {deadline[2]}."
                        if deadline else "Start by reviewing one released assessment and choosing a practice exercise.")
        if guidance:
            answer.intro += f" Use {guidance[0]['author']}’s released advice to choose the exercise."
        answer.actions.extend([
            ("Rework one question from " + recent[0]["title"] + " without notes, then compare your approach with the marked work."
             if recent else "Work one example without notes, then check your approach."),
            ("Try the exercise in the linked teacher message and note one question for your teacher."
             if guidance else "Write down one question to take to your teacher."),
        ])
        if sessions:
            answer.actions.append("Schedule that practice around the next class shown in your timetable.")
        if answer.scenario and len(answer.scenario.get("assessments", [])) == 1 and answer.scenario["state"] == "reachable":
            mark = answer.scenario["assessments"][0]
            answer.actions.append(f"For your {number(answer.scenario['target'])}% target, use {mark['mark']}/{mark['maximum']} as your planning mark on {mark['title']}.")
        elif answer.scenario and answer.scenario["state"] == "unreachable" and answer.scenario["kind"] == "course":
            answer.actions.append(f"Your {number(answer.scenario['target'])}% target exceeds the {number(answer.scenario['maximum'])}% ceiling here. Use the goal planner to check a reachable target.")
        if intents.ADVICE_FOLLOW_UP.match(question) and guidance:
            msg = guidance[0]
            excerpt = msg["body"] if len(msg["body"]) <= 155 else msg["body"][:152].rstrip() + "…"
            answer.intro = f"Use {msg['author']}’s released advice for your practice block. “{excerpt}”"
            answer.actions = ["Try that task before the next verified deadline." if deadlines else "Turn that advice into one short practice task."]
            answer.scenario = None
            answer.facts = {key: fact for key, fact in answer.facts.items() if fact["label"] in (
                "Released teacher message", "Verified assessment date", "Timetable")}
    if intent == "feedback" and answer.facts:
        answer.intro = f"Start with the guidance {guidance[0]['author']} released for you." if guidance else answer.intro
        answer.actions.append("Turn the released guidance into one practice task. Ask the teacher to clarify anything you cannot apply.")
    if intent == "overview":
        findings = [insight for item in items for insight in item["observations"]]
        answer.actions.extend(list(dict.fromkeys(row["next_step"] for row in findings))[:3])
    if intent == "overview" and len(items) == 1:
        item = items[0]
        if item["standing"]:
            answer.intro = f"You’re at {number(item['standing']['performance'])}% across {number(item['standing']['graded_weight'])}% graded weight."
        elif item["results"]:
            row = item["results"][0]
            answer.intro = f"Your released mark for {row['title']} is {number(row['score'])}/{number(row['maximum'])}."
        if not item["trend_evaluated"]:
            answer.intro += " The available comparable evidence is insufficient to establish a trend."
    if not answer.facts:
        answer.intro = "The requested evidence is unavailable in your released records for this scope."
        answer.add("limitation", answer.intro)
    return answer, target or previous


def render(answer, role, intent):
    # Only internal categories and typed numbers reach local inference. Imported
    # titles, notes, names, links and raw questions never enter the model prompt.
    focus = {key: {"kind": fact["kind"], "values": fact["values"], "student_safe": role == "student"}
             for key, fact in list(answer.facts.items())[:8]}
    source, selected, draft_action = "fallback", list(focus)[:3], award_narrative.DRAFTS["check_in"]
    model = getattr(settings, "AWARD_NARRATIVE_MODEL", "")
    if model and focus:
        try:
            plan = award_narrative.validate_plan(award_narrative.local_plan(focus, model), focus)
            source, selected = "local_model", plan[role]
            draft_action = award_narrative.DRAFTS[plan["draft"]]
        except (OSError, HTTPException, ValueError, TypeError, KeyError):
            pass
    draft = answer.draft
    if draft:
        draft = {**draft, "body": f"{draft['body']} {draft_action}"}
    # Model emphasis is optional. It cannot suppress records or caveats.
    facts = [{**item, "emphasis": key in selected} for key, item in answer.facts.items()]
    return {"status": answer.status, "intro": answer.intro, "intent": intent, "source": source if focus else None,
            "facts": facts, "actions": answer.actions, "choices": answer.choices,
            "draft": draft, "scenario": answer.scenario}
