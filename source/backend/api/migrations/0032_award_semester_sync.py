from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("api", "0031_award_private_goals")]

    operations = [
        migrations.CreateModel(
            name="AwardSyncReceipt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("previous", models.CharField(max_length=32)),
                ("target", models.CharField(max_length=32)),
                ("academic_cutoff", models.DateTimeField()),
                ("observations", models.PositiveIntegerField()),
                ("released", models.PositiveIntegerField()),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.user")),
                ("semester", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.awardsemesterreceipt")),
            ],
            options={"constraints": [
                models.UniqueConstraint(fields=("semester", "previous"), name="award_sync_single_successor"),
                models.UniqueConstraint(fields=("semester", "target"), name="award_sync_single_target"),
            ]},
        ),
        migrations.CreateModel(
            name="AwardGradeUpdate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                ("event", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, to="api.gradepublicationevent")),
                ("sync", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.awardsyncreceipt")),
            ],
        ),
    ]