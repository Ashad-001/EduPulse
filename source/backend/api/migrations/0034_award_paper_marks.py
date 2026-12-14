import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0033_award_admin_structure")]

    operations = [
        migrations.CreateModel(
            name="AwardPaperAssessment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("mark_step", models.DecimalField(blank=True, decimal_places=8, max_digits=24, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("assignment", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.teacherassignment")),
                ("revision", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to="api.assessmentdefinitionrevision")),
            ],
        ),
        migrations.CreateModel(
            name="AwardPaperReceipt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("checkpoint", models.CharField(max_length=32)),
                ("contract", models.CharField(max_length=32)),
                ("digest", models.CharField(max_length=64)),
                ("roster_digest", models.CharField(max_length=64)),
                ("row_count", models.PositiveIntegerField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("profile", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to="api.awardpaperassessment")),
                ("semester", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.awardsemesterreceipt")),
                ("teacher", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.institutionmembership")),
            ],
        ),
        migrations.CreateModel(
            name="AwardPaperItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("attempt", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to="api.assessmentattemptrevision")),
                ("result", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="api.assessmentresultrevision")),
                ("receipt", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="items", to="api.awardpaperreceipt")),
            ],
        ),
        migrations.AddConstraint(
            model_name="awardpaperassessment",
            constraint=models.CheckConstraint(
                condition=models.Q(mark_step__isnull=True) | models.Q(mark_step__gt=0), name="award_paper_positive_step",
            ),
        ),
    ]
