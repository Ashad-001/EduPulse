"""Serve the deterministic, fictional Ridge University institutional history."""
import json
from http.server import HTTPServer
from pathlib import Path
import re
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ep026"))
from simulated_sis import FictionalSIS, record


def ridge_record(identifier, fixture):
    number = int(identifier.rsplit("-", 1)[-1])
    moodle_id = fixture["learners"][number - 1]
    history = record(f"EP025A-STU-{1 + (number - 1) % 8}")
    history["student_identifier"] = identifier
    history["terms"].append({"id": 4, "label": "Fictional Spring 2025"})
    for row in history["completed_courses"]:
        row["course"] = row["course"].replace("EP025A-", "RIDGE-")
    credit = {"RIDGE-PROG": 3, "RIDGE-DB": 3, "RIDGE-MATH": 4}
    history["registrations"] = [
        {"term": 3, "term_code": "RIDGE-TERM", "course": code, "section": f"M{course['id']}", "credits": course["credits"] if "credits" in course else credit[code]}
        for code, course in fixture["courses"].items() if moodle_id in course["learner_ids"]
    ]
    return history


class RidgeSISServer(HTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class RidgeSIS(FictionalSIS):
    def do_GET(self):
        match = re.fullmatch(r"/fictional/v1/students/(RIDGE-STU-([1-9][0-9]{0,2}))", self.path)
        if not match or int(match[2]) > len(self.server.fixture["learners"]):
            self.send_error(404)
            return
        payload = json.dumps(ridge_record(match[1], self.server.fixture), sort_keys=True).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def validate_fixture(fixture):
    if fixture.get("fictional") is not True or fixture.get("version", 1) not in (1, 2):
        raise ValueError("Expected a versioned fictional Ridge fixture.")
    learners = fixture["learners"]
    courses = fixture["courses"]
    if not 8 <= len(learners) <= 120 or len(set(learners)) != len(learners):
        raise ValueError("Invalid Moodle learner identities.")
    if not courses or len({course["id"] for course in courses.values()}) != len(courses):
        raise ValueError("Invalid Moodle course identities.")
    people = set(learners)
    covered = set()
    for code, course in courses.items():
        roster = course["learner_ids"]
        if not set(roster) <= people or len(roster) != len(set(roster)):
            raise ValueError("Invalid Moodle registrations.")
        if code not in {"RIDGE-PROG", "RIDGE-DB", "RIDGE-MATH"} and (
                type(course.get("credits")) is not int or not 0 <= course["credits"] <= 30):
            raise ValueError("Expanded course credits must be explicit.")
        covered.update(roster)
    if covered != people:
        raise ValueError("Every fixture learner must have a registration.")


if __name__ == "__main__":
    fixture = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    validate_fixture(fixture)
    with RidgeSISServer(("127.0.0.1", 18160), RidgeSIS) as server:
        server.fixture = fixture
        print(f"Ridge SIS ready: {len(fixture['learners'])} fictional learners", flush=True)
        server.serve_forever()
