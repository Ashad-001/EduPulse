import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0030_award_support_delivery")]

    operations = [
        migrations.CreateModel(
            name="AwardPrivateGoal",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("target", models.JSONField()),
                ("guide", models.JSONField(blank=True, null=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("owner", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="api.institutionmembership")),
            ],
            options={"ordering": ("-updated_at", "id")},
        ),
    ]
