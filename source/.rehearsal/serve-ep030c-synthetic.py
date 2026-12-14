"""Run the accepted EP-024 academic fixture in an independent SQLite memory database."""
import json
import os
import secrets
import socket
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
from time import perf_counter
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

here = Path(__file__).resolve().parent
root = here.parent


class SyntheticServer(WSGIServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


# Claim the API port before generating fixtures or replacing credential bundles.
try:
    server = SyntheticServer(("127.0.0.1", 18061), WSGIRequestHandler)
except OSError as exc:
    raise SystemExit("Synthetic Semester API port 18061 is already in use or unavailable.") from exc

base = root.parent
sys.path[:0] = [str(root / "backend"), str(base)]
os.environ["DJANGO_SETTINGS_MODULE"] = "reviewer_settings"
from django.conf import settings
from django.db import connection, connections
from django.core.management import call_command
from django.utils import timezone
import django

settings.DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
settings.SECRET_KEY = secrets.token_hex(32)
settings.SIMPLE_JWT = {**settings.SIMPLE_JWT, "SIGNING_KEY": settings.SECRET_KEY}
settings.CSRF_TRUSTED_ORIGINS = ["http://127.0.0.1:15361", "http://127.0.0.1:15362"]
settings.SESSION_COOKIE_NAME = "edupulse_ep030c_synthetic_session"
settings.CSRF_COOKIE_NAME = "edupulse_ep030c_synthetic_csrf"
settings.BROWSER_REFRESH_COOKIE_NAME = "edupulse_ep030c_synthetic_refresh"
settings.INSTITUTION_ONBOARDING_ENABLED = True
settings.V3_TEACHER_ENABLED = True
settings.V3_STUDENT_ENABLED = True
settings.V3_ASSISTANT_ENABLED = True
settings.V3_TEACHER_LOCAL_AI = True
settings.AWARD_OLLAMA_HOST = "127.0.0.1"
settings.AWARD_NARRATIVE_MODEL = "qwen3:4b"
settings.AWARD_NARRATIVE_MODEL_REVISION = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
settings.TEACHER_WORKFLOW_ENABLED = True
settings.STUDENT_PUBLICATION_ENABLED = True
settings.MOODLE_MANAGED_ENABLED = False
settings.MOODLE_MANAGED_IMPORT_ENABLED = False
settings.MOODLE_SOURCE_AUTOMATION_ACTIVATION_ENABLED = False
settings.V3_TEACHER_EVIDENCE_CONTEXT = {}
django.setup()
assert connections["default"].vendor == "sqlite" and connections["default"].settings_dict["NAME"] == ":memory:"
call_command("migrate", interactive=False, verbosity=0)
from api import models as m
from api.services import academics, onboarding, teacher_academics, award_goal_math, v3_student
from django.core.wsgi import get_wsgi_application

password = secrets.token_urlsafe(32) + "Aa9!"
bootstrap = m.User.objects.create_superuser(username="synthetic-bootstrap", role="admin")
inst = onboarding.bootstrap(actor=bootstrap, name="EduPulse Synthetic Semester", code="RIDGE-V3",
    username="synthetic-demo-admin", password=password)
admin = m.User.objects.get(username="synthetic-demo-admin")
actor = {"actor": admin, "institution": inst}
today = timezone.localdate()
term = academics.create_academic_term(**actor, code="SYNTHETIC", name="Fictional Academic Semester",
    status="open",start_date=today-timedelta(days=70),end_date=today+timedelta(days=90))
records = {
    1: academics.create_course_offering(**actor, academic_term=term, course_code="COMP225",
        title="Database Systems", section="A", status="open")
}
instructor = onboarding.create_person(**actor, first_name="Rowan",last_name="Fictional Instructor",
    role="teacher",identifier="SYNTHETIC-T1")
names = ["Ayla", "Omar", "Sara", "Samir", "Lina", "Noor", "Adam", "Maya", "Nadia"]
students = []
for index,name in enumerate(names,1):
    student = onboarding.create_person(**actor,first_name=name,last_name="Fictional Learner",
        role="student",identifier="EP025A-STU-1" if index == 1 else f"SYNTHETIC-STU-{index:02}")
    academics.enroll_student(**actor,course_offering=records[1],membership=student)
    students.append(student)
fixture = root / "dev" / "ep024" / "seed_mixed.py"
exec(compile(fixture.read_bytes(),str(fixture),"exec"),globals())
from ep030d_support_fixture import seed_support

support_course, support_enrollment, comparison = seed_support(inst, admin, term, instructor, students[0], today)
settings.V3_STUDENT_PLANNING = {inst.pk: {
    "credits":{records[1].pk:3, support_course.pk:3},
    "points":dict(zip(award_goal_math.BOUNDARIES,("4","3.7","3.3","3","2.7","2.3","2","1.7","1.3","1","0"))),
    "history":{students[0].pk:[{"course":"COMP100","title":"Computing Foundations","term":1,"credits":3,"letter":"B"},
        {"course":"STAT100","title":"Introductory Statistics","term":2,"credits":3,"letter":"A"}]}
}}
# Reuse the accepted historical SIS response in this offline fixture. All identity,
# registration mapping, validation, receipt and audit checks still run normally.
from unittest.mock import patch
from api.services import simulated_sis
sys.path.insert(0,str(root/"dev"/"ep026"))
from simulated_sis import record as historical_record
focal = students[0]
provider = historical_record("EP025A-STU-1")
provider["student_identifier"] = focal.student_identifier
provider["registrations"] = [
    dict(term=3,term_code=term.code,course=offering.course_code,section=offering.section,credits=3)
    for offering in (records[1],support_course)
]
settings.EP026_SIMULATED_SIS = {"institution":inst.pk}
simulated_sis.configure(inst,admin,True)
exact_fixture = simulated_sis.validate(provider,focal.student_identifier)
with patch.object(simulated_sis,"fetch",side_effect=lambda identifier:exact_fixture if identifier==focal.student_identifier else None):
    preview = simulated_sis.preview(inst,admin,focal.pk)
    receipt = simulated_sis.confirm(inst,admin,preview["ticket"])
    assert simulated_sis.confirm(inst,admin,preview["ticket"]).pk==receipt.pk
roster = m.Enrollment.objects.filter(course_offering=records[1])
rows, _, _ = teacher_academics.evidence(inst,records[1],roster,timezone.now())
outcomes = teacher_academics.offering_outcomes(inst,records[1],roster,rows,timezone.now())
signals = sorted({signal["kind"] for outcome in outcomes.values() for signal in outcome["signals"]})
assert "decline" in signals and "recovery" in signals and "consistent_strength" in signals
planning = v3_student.planning_context(inst,students[0])
course = next(item for item in planning["courses"] if item["id"]==records[1].pk)
assert award_goal_math.course_plan(course,80)["state"] == "reachable"
assert award_goal_math.course_plan(course,95)["state"] == "unreachable"
assert len(planning["courses"])==2 and planning["history"]["source_reported"]["cumulative_gpa"]=="3.34"
semester = award_goal_math.gpa_plan(planning["courses"], planning["policy"]["points"], 3)
cumulative = award_goal_math.gpa_plan(planning["courses"], planning["policy"]["points"], 3, history=planning["history"]["courses"])
assert semester["state"] in ("reachable","already_achieved") and cumulative["state"] in ("reachable","already_achieved")
for label,member in (("administrator",None),("teacher",instructor),("student",students[0])):
    if member is None:
        username, secret = admin.username, password
    else:
        one_time = onboarding.issue_activation(**actor,membership_id=member.pk)
        secret = secrets.token_urlsafe(32)+"Aa9!"
        username = onboarding.activate(membership_id=member.pk,token=one_time,password=secret)
    account = dict(user=username,password=secret,institution=inst.pk,offering=records[1].pk,
        enrollment=roster.get(membership=students[0]).pk, support_offering=support_course.pk, support_enrollment=support_enrollment.pk)
    saved = subprocess.run(["powershell.exe","-NoProfile","-File",str(here/"Protect-EP030C.ps1"),label],
        input=json.dumps(account),text=True,capture_output=True)
    assert saved.returncode == 0, "Protecting synthetic role credential failed"
(here/"ep030c-synthetic-verification.json").write_text(json.dumps(dict(signals=signals,learners=len(students),
    released=len(rows),course=course["title"],reachable=80,unreachable=95, support=comparison, semester_gpa=semester, cumulative_gpa=cumulative, source_reported_gpa="3.34"),indent=2,default=str),encoding="utf-8")
application = get_wsgi_application()


def profiled_application(environ, start_response):
    if not environ.get("PATH_INFO", "").startswith("/api/"):
        return application(environ, start_response)
    started, query_ms, queries = perf_counter(), 0, 0
    def execute_query(execute, sql, params, many, context):
        nonlocal queries, query_ms
        queries += 1
        begin = perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            query_ms += (perf_counter() - begin) * 1000
    def headers(status, values, exc_info=None):
        values.append(("Server-Timing", f'app;dur={(perf_counter()-started)*1000:.2f}, db;dur={query_ms:.2f};desc="{queries} queries"'))
        return start_response(status, values, exc_info)
    with connection.execute_wrapper(execute_query):
        return application(environ, headers)


with server:
    server.set_app(profiled_application)
    child = subprocess.Popen(["node",str(here/"serve-ep030c-synthetic.mjs"),str(root),"production"],cwd=root/"frontend")
    profiling = subprocess.Popen(["node",str(here/"serve-ep030c-synthetic.mjs"),str(root),"profile-development"],
        cwd=root/"frontend") if "--profile-development" in sys.argv else None
    print("Synthetic semester API ready; frontend starting at http://127.0.0.1:15361",flush=True)
    try:
        server.serve_forever()
    finally:
        child.terminate()
        if profiling:
            profiling.terminate()
