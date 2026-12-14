"""Allow pre-exam predictions without inventing exam scores or confidence."""
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0003_remove_studentprofile_major_and_more")]
    operations = [
        migrations.AlterField(
            model_name="prediction", name="final_exam_score",
            field=models.FloatField(null=True, blank=True, validators=[MinValueValidator(0.0), MaxValueValidator(100.0)]),
        ),
        migrations.AlterField(
            model_name="prediction", name="confidence",
            field=models.FloatField(null=True, blank=True, default=None),
        ),
    ]
