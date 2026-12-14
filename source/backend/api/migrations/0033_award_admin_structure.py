import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0032_award_semester_sync")]

    operations = [
        migrations.CreateModel(
            name="AcademicDepartment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=32, validators=[django.core.validators.RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]*\Z")])),
                ("name", models.CharField(max_length=200)),
                ("institution", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.institution")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("institution", "code"), name="department_institution_code")]},
        ),
        migrations.CreateModel(
            name="CourseOfferingDepartment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("department", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.academicdepartment")),
                ("offering", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="department_link", to="api.courseoffering")),
            ],
        ),
    ]
