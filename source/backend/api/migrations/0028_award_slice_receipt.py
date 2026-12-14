from django.db import migrations, models
from django.db.models.deletion import PROTECT


class Migration(migrations.Migration):
    dependencies = [("api", "0027_integrated_grade_publication")]
    operations = [
        migrations.CreateModel(
            name="AwardSliceReceipt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("digest", models.CharField(max_length=64)),
                ("contract", models.CharField(max_length=64)),
                ("seed", models.PositiveBigIntegerField()),
                ("checkpoints", models.JSONField()),
                ("observations", models.JSONField()),
                ("offering", models.OneToOneField(on_delete=PROTECT, to="api.courseoffering")),
                ("source", models.OneToOneField(on_delete=PROTECT, to="api.integrationsource")),
            ],
        ),
    ]
