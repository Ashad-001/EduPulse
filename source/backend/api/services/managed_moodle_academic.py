"""Bounded academic preview from Moodle 4.5; provider facts are never canonical."""
from collections import defaultdict
from datetime import datetime, timezone
from time import monotonic

from .managed_moodle_transport import ASSIGNMENTS, GRADE_ITEMS, QUIZZES, ManagedReader
from . import managed_moodle_contract as contract
from .moodle import MoodleUnavailable, identifier, label
from .moodle_metadata import assignment, envelope, number, quiz, unique_activities

MAX_PARTICIPANTS = 20
MAX_ITEMS = 100


def grade_item(row, definitions):
    if not isinstance(row, dict):
        raise MoodleUnavailable("Moodle returned an invalid grade item.")
    item_id = identifier(row.get("id"))
    item_type = row.get("itemtype")
    module = row.get("itemmodule")
    definition = None
    if item_type == "mod" and module in ("quiz", "assign"):
        definition = definitions.get((module, identifier(row.get("iteminstance"))))
        if definition and row.get("cmid") not in (None, 0) and identifier(row["cmid"]) != definition["course_module_id"]:
            raise MoodleUnavailable("Moodle grade item and course module do not match.")
    supported = ((item_type == "manual" or definition is not None)
                 and row.get("scaleid") == 0 and row.get("outcomeid") == 0)
    maximum = row.get("grademax")
    minimum = row.get("grademin")
    score = row.get("graderaw")
    hidden = row.get("gradeishidden")
    hidden_by_date = row.get("gradehiddenbydate")
    if hidden in (True, 1) or hidden_by_date in (True, 1):
        state = "hidden"
    elif not supported:
        state = "unsupported"
    elif (type(hidden) not in (bool, int) or hidden != 0
          or type(hidden_by_date) not in (bool, int) or hidden_by_date != 0
          or row.get("gradeneedsupdate") in (True, 1)):
        state = "unavailable"
    elif "graderaw" not in row:
        state = "unavailable"
    elif score is None:
        state = "missing"
    elif maximum is None or minimum is None or not number(maximum) or not number(minimum) <= number(score) <= maximum:
        state = "unavailable"
    else:
        state = "visible"
    return {
        "source_id": item_id,
        "name": label(row["itemname"]) if row.get("itemname") else f"Grade item {item_id}",
        "type": module if definition else "manual" if item_type == "manual" else "unsupported",
        "activity_id": definition["source_id"] if definition else None,
        "maximum": number(maximum) if supported and maximum is not None else None,
        "score": score if state == "visible" else None,
        "state": state,
        "grade_modified_at": verified_time(row.get("grademodified")) if state == "visible" else None,
        "submission_status": "unavailable",
    }


def verified_time(value):
    if type(value) is not int or not 0 < value < 253402300800:
        return None
    return datetime.fromtimestamp(value, timezone.utc).isoformat()


def project_definition(parsed, activity_type):
    if activity_type == "assign":
        maximum = parsed["grading"]["maximum_score"]
        module = parsed["course_module_id"].get("value")
        grading_kind = parsed["grading"]["kind"]
        dates = parsed["dates"]
    else:
        maximum = parsed["grading"]["maximum_grade"].get("value")
        module = parsed["course_module_id"]
        grading_kind = "numeric" if maximum else "unknown"
        dates = parsed["schedule"]
    return {
        "source_id": parsed["source_id"], "course_module_id": module,
        "type": activity_type, "name": parsed["name"], "maximum": maximum,
        "grading_kind": grading_kind,
        "opens_at": verified_time(dates["opens_at"].get("value")),
        "due_at": verified_time(dates["due_at" if activity_type == "assign" else "closes_at"].get("value")),
    }


def fetch(url, token, course_id, *, grades=True, installation_id=None):
    reader = ManagedReader(url, token)
    reader.page_size = MAX_PARTICIPANTS + 1
    reader.max_pages = 1
    site = reader.managed_site()
    if not site["academic"]:
        raise MoodleUnavailable("An exact academic preview Moodle service is required.")
    rich = site.get("rich", False)
    if rich or installation_id:
        contract.verify_installation(reader, site, installation_id)
    course = next((row for row in reader.courses(site) if row["source_id"] == course_id), None)
    if course is None:
        raise MoodleUnavailable("This Moodle course is outside the verified reader scope.")
    people = reader.enrolled_users(course_id, active_only=True)
    people = [row for row in people if row["source_id"] != site["integration_user_source_id"]]
    for row in people:
        row["enrolment_status"] = "active_reported"
    if token in str((course, people)).casefold():
        raise MoodleUnavailable("Moodle returned unsafe preview text.")
    if not grades:
        return {"course": course, "participants": people}

    started = monotonic()
    scope = {"courseids[0]": course_id}
    courses = envelope(reader._call(ASSIGNMENTS, **scope, includenotenrolledcourses=0), "courses")
    if len(courses) != 1 or not isinstance(courses[0], dict) or identifier(courses[0].get("id")) != course_id:
        raise MoodleUnavailable("Moodle did not return the exact assignment course.")
    assignments = courses[0].get("assignments")
    quizzes = envelope(reader._call(QUIZZES, **scope), "quizzes")
    if not isinstance(assignments, list) or len(assignments) + len(quizzes) > MAX_ITEMS:
        raise MoodleUnavailable("Moodle assessment definitions exceed the course preview limit.")
    assignment_rows = [assignment(row, course_id) for row in assignments]
    quiz_rows = [quiz(row, course_id) for row in quizzes]
    modules = set()
    unique_activities(assignment_rows, modules)
    unique_activities(quiz_rows, modules)
    definitions = [project_definition(row, "assign") for row in assignment_rows]
    definitions.extend(project_definition(row, "quiz") for row in quiz_rows)
    by_activity = {(row["type"], row["source_id"]): row for row in definitions}
    results = defaultdict(list)
    metadata, capture, context = {}, {}, None
    for person in people:
        if person["role_data_status"] != "valid" or person["classifications"] != ["student"]:
            continue
        if monotonic() - started > 25:
            raise MoodleUnavailable("The Moodle course preview exceeded its time limit.")
        user_id = person["source_id"]
        rows = envelope(reader._call(GRADE_ITEMS, courseid=course_id, userid=user_id), "usergrades")
        if (len(rows) > 1 or rows and (not isinstance(rows[0], dict)
                or identifier(rows[0].get("courseid")) != course_id
                or identifier(rows[0].get("userid")) != user_id)):
            raise MoodleUnavailable("Moodle grade report returned an unexpected course or learner.")
        items = rows[0].get("gradeitems") if rows else []
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise MoodleUnavailable("Moodle grade items exceed the course preview limit.")
        seen = set()
        for raw_item in items:
            item = grade_item(raw_item, by_activity)
            if item["source_id"] in seen:
                raise MoodleUnavailable("Moodle returned duplicate grade items.")
            seen.add(item["source_id"])
            results[user_id].append(item)
        person["grade_report_status"] = "returned" if rows else "unavailable"
        if rich:
            this_context, payload, proof = contract.read(reader, installation_id, course_id, user_id)
            if context is not None and this_context != context:
                raise MoodleUnavailable("Moodle returned inconsistent course metadata contexts.")
            context = this_context
            known = {grade["source_id"]: grade for grade in results[user_id]}
            for fact in payload["items"]:
                definition = by_activity.get((fact["type"], fact["activity_id"]))
                grade = known.get(fact["grade_item_id"])
                if (not definition or fact["module_id"] != definition["course_module_id"] or not grade
                        or (grade["type"], grade["activity_id"]) != (fact["type"], fact["activity_id"])):
                    raise MoodleUnavailable("Moodle academic metadata does not match an exact grade item and course module.")
                source_state = {"visible": "visible", "hidden": "hidden", "ungraded": "missing"}.get(fact["grade_state"])
                if source_state and (grade["state"] != source_state or
                        source_state == "visible" and fact["grade_modified_at"] != grade["grade_modified_at"]):
                    raise MoodleUnavailable("Moodle grade evidence changed during retrieval. Review it again.")
                if grade["state"] == "visible" and (fact["visibility"] == "hidden" or not fact["learner_visible"]):
                    grade.update(state="unavailable", score=None, grade_modified_at=None)
            approved = {fact["grade_item_id"] for fact in payload["items"]}
            results[user_id] = [grade for grade in results[user_id] if grade["source_id"] in approved]
            metadata[user_id], capture[user_id] = payload, proof
    preview = {
        "course": course, "participants": people, "assessments": definitions, "grades": dict(results),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "coverage": "unknown", "publication_time": None, "provider_revision": None,
    }
    if rich:
        preview.update(rich={"installation_id": str(installation_id), "context_id": context, "learners": metadata},
                       capture=capture)
    # Only the normalized projection can leave the boundary.
    if token in str(preview).casefold():
        raise MoodleUnavailable("Moodle returned unsafe preview text.")
    return preview
