"""Historical support fixture for the dedicated in-memory synthetic showcase."""
from datetime import datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import connection, transaction

from api import models as m
from api.services import academic_publication, academics, onboarding, teacher_academics, teacher_support
from api.v3_teacher_urls import V3Support, current_comparison


def seed_support(institution, actor, term, teacher, student, today):
    if connection.vendor != "sqlite" or connection.settings_dict["NAME"] != ":memory:" or institution.code != "RIDGE-V3":
        raise RuntimeError("The fictional history requires the isolated in-memory showcase.")
    scope = dict(actor=actor, institution=institution)
    offering = academics.create_course_offering(**scope, academic_term=term, course_code="COMP240",
        title="Programming Practice", section="A", status="open")
    academics.assign_teacher(**scope, course_offering=offering, membership=teacher)
    enrollment = academics.enroll_student(**scope, course_offering=offering, membership=student)
    common = dict(actor=teacher.user, institution_id=institution.pk, offering_id=offering.pk, enrollment_id=enrollment.pk)
    zone = ZoneInfo("Asia/Bahrain")
    def at(day, hour=12):
        return datetime.combine(today + timedelta(days=day), time(hour), zone)
    from django.conf import settings
    dates, future = {}, {}
    settings.V3_TEACHER_EVIDENCE_CONTEXT[(institution.pk, offering.pk)] = dict(assessments=dates, future=future,
        weights=[], local_label="Synthetic historical support rehearsal")
    policy = settings.V3_TEACHER_EVIDENCE_CONTEXT[(institution.pk, offering.pk)]
    with transaction.atomic():
        with patch("django.utils.timezone.now", return_value=at(-45)):
            onboarding.publication_grant(**scope, membership_id=teacher.pk, offering_id=offering.pk,
                decision="Synthetic historical teaching and support", days=60)
        for index, (day, mark) in enumerate(zip((-35,-28,-21,-10,-4,12), (9,7,5,8,9,None), strict=True), 1):
            if index == 4:
                with patch("django.utils.timezone.now", return_value=at(-18)):
                    plan, _ = teacher_support.create(teacher=teacher,enrollment=enrollment,actor=teacher.user,
                        values=dict(request_id=uuid4(),kind="check_in",concern="Three weekly quizzes declined.",
                            evidence_note="Synthetic historical released quiz results.",action_plan="Review one missed problem and practise a similar one.",
                            follow_up_on=None),signal=lambda _:None,baseline=V3Support.capture_baseline)
                    assert len(plan.comparison_baseline)==3
                    teacher_support.append(plan=plan,actor=teacher.user,
                        values=dict(request_id=uuid4(),expected_sequence=1,status="active",follow_up_on=None,note="",outcome=""))
                    guidance=academic_publication.record_feedback(**common,
                        body="Review one missed quiz problem and practise a similar problem before the next check-in.")
                    academic_publication.publish_feedback(**common,revision_id=guidance.pk,action="release",
                        expected_event_id=None,request_id=uuid4(),reason="Synthetic teacher-reviewed guidance")
            definition=m.AssessmentDefinition.objects.create(institution=institution,course_offering=offering)
            pin=m.AssessmentDefinitionRevision.objects.create(definition=definition,sequence=1,author=teacher.user,
                title=f"Practice quiz {index}" if mark is not None else "Programming final",
                category="quiz" if mark is not None else "final_exam",score_kind="numeric",maximum_score=10,
                weight=10 if mark is not None else 50,weight_unit="percentage",weight_scope="course",
                due_precision="instant",due_at=at(day,14),due_timezone="Asia/Bahrain",publication="published",availability="available")
            m.AssessmentDefinition.objects.filter(pk=definition.pk).update(current_revision=pin)
            dates[pin.pk]=dict(series="Weekly independent practice",assessed_on=at(day).date()) if mark is not None else {}
            policy["weights"].append(pin.pk)
            if mark is None:
                future[pin.pk]=at(day).date()
                continue
            with patch("django.utils.timezone.now", return_value=at(day,16)):
                participation=m.AssessmentParticipation.objects.create(institution=institution,enrollment=enrollment,definition=definition)
                attempt=m.AssessmentAttempt.objects.create(institution=institution,participation=participation,definition_revision=pin,attempt_sequence=1)
                revision=m.AssessmentAttemptRevision.objects.create(attempt=attempt,sequence=1,origin="local",
                    author=teacher.user,participation_state="expected",submission_state="submitted",submitted_at=at(day),
                    due_context="definition",late_state="on_time")
                m.AssessmentAttempt.objects.filter(pk=attempt.pk).update(current_revision=revision)
                result=m.AssessmentResult.objects.create(institution=institution,participation=participation)
                grade=m.AssessmentResultRevision.objects.create(result=result,sequence=1,origin="local",author=teacher.user,
                    definition_revision=pin,attempt_revision=revision,result_state="graded",authority_state="official",
                    score_kind="numeric",raw_score=mark,maximum_score=10,graded_at=at(day,15))
                m.AssessmentResult.objects.filter(pk=result.pk).update(current_revision=grade)
                academic_publication.publish_grade(**common,revision_id=grade.pk,action="release",expected_event_id=None,
                    request_id=uuid4(),reason="Synthetic historical quiz grade")
    from django.utils import timezone
    rows,_,_=teacher_academics.evidence(institution,offering,m.Enrollment.objects.filter(pk=enrollment.pk),timezone.now())
    comparison=current_comparison(plan,rows)
    assert comparison["status"]=="improved" and comparison["change"]==15
    assert len(academic_publication.released_feedback(enrollment,timezone.now()))==1
    return offering, enrollment, comparison
