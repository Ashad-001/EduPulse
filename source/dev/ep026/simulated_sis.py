"""Loopback-only fictional SIS fixture. Run with Python 3."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
from decimal import Decimal


POINTS = dict(zip(
    ("A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "F"),
    ("4", "3.7", "3.3", "3", "2.7", "2.3", "2", "1.7", "1.3", "1", "0"),
))


def record(identifier):
    student = int(identifier.rsplit("-", 1)[1])
    first = ("B", "B-", "A", "C+", "B+", "C", "A-", "D")[student - 1]
    latest = ("A-", "B", "A", "B-", "B+", "B", "A", "C")[student - 1]
    rows = [
        {"course": "EP025A-MATH", "title": "Applied Mathematics", "term": 1, "credits": 4, "letter": first},
        {"course": "COMP100", "title": "Computing Foundations", "term": 1, "credits": 3, "letter": "B"},
        {"course": "STAT100", "title": "Introductory Statistics", "term": 2, "credits": 3, "letter": latest},
        {"course": "COMM110", "title": "Technical Communication", "term": 2, "credits": 2, "letter": "A"},
    ] if student != 8 else []
    terms = [{"id": 1, "label": "Fictional Autumn 2025"}, {"id": 2, "label": "Fictional Spring 2026"},
             {"id": 3, "label": "Fictional Autumn 2026"}]
    quality = sum(Decimal(POINTS[row["letter"]]) * row["credits"] for row in rows)
    credits = sum(row["credits"] for row in rows)
    series = [{"term": term, "gpa": str((sum(Decimal(POINTS[row["letter"]]) * row["credits"]
               for row in rows if row["term"] == term) / sum(row["credits"] for row in rows
               if row["term"] == term)).quantize(Decimal(".01")))} for term in (1, 2)] if rows else []
    return {"fictional": True, "student_identifier": identifier, "source_revision": 1,
            "policy_version": "ep026-fictional-v1", "repeat_policy": "latest_attempt", "points": POINTS,
            "terms": terms, "completed_courses": rows, "semester_gpas": series,
            "registrations": [{"term": 3, "term_code": "EP025A-TERM", "course": course, "section": section,
                               "credits": hours} for course, section, hours in (
                ("EP025A-PROG", "M10", 3), ("EP025A-DB", "M11", 0), ("EP025A-MATH", "M12", 4))],
            "semester_gpa": series[-1]["gpa"] if series else None,
            "cumulative_gpa": str((quality / credits).quantize(Decimal(".01"))) if credits else None,
            "gpa_credits": credits if rows else None, "quality_points": str(quality) if rows else None}


class FictionalSIS(BaseHTTPRequestHandler):
    def do_GET(self):
        match = re.fullmatch(r"/fictional/v1/students/(EP025A-STU-[1-8])", self.path)
        if not match:
            self.send_error(404)
            return
        body = json.dumps(record(match[1])).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 8267), FictionalSIS) as server:
        server.serve_forever()
