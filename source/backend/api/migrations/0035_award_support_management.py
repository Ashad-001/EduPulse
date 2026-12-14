import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0034_award_paper_marks")]

    operations = [
        migrations.CreateModel(
            name="AwardHistorySharingPolicy",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("enabled", models.BooleanField(default=False)),
                ("institution", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to="api.institution")),
            ],
        ),
        migrations.CreateModel(
            name="AwardSupportActivity",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("action", models.CharField(choices=[
                    ("review", "Report reviewed"), ("start_support", "Support record opened"),
                    ("note", "Private note added"), ("follow_up", "Follow-up planned"),
                    ("complete", "Follow-up completed"), ("cancel", "Follow-up cancelled"),
                    ("feedback", "Assessment feedback recorded"), ("release", "Assessment feedback released"),
                ], max_length=16)),
                ("checkpoint", models.CharField(max_length=32)),
                ("request_id", models.UUIDField(default=uuid.uuid4)),
                ("request_digest", models.CharField(max_length=64)),
                ("evidence", models.CharField(blank=True, max_length=64)),
                ("body", models.CharField(blank=True, max_length=1000)),
                ("review_on", models.DateField(blank=True, null=True)),
                ("enrollment", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.enrollment")),
                ("feedback_revision", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="api.studentfeedbackrevision")),
                ("grade", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="api.assessmentresultrevision")),
                ("intervention", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="api.academicintervention")),
                ("parent", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="resolution", to="api.awardsupportactivity")),
                ("teacher", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.institutionmembership")),
            ],
            options={
                "indexes": [models.Index(fields=["teacher", "enrollment", "created_at"], name="award_activity_learner_time")],
                "constraints": [models.UniqueConstraint(fields=("teacher", "request_id"), name="award_activity_request_once")],
            },
        ),
    ]
