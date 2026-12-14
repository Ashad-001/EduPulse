import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("api", "0038_managed_moodle_connection")]

    operations = [
        migrations.AddField(
            model_name="managedmoodleconnection",
            name="source",
            field=models.OneToOneField(null=True, on_delete=django.db.models.deletion.PROTECT,
                                       to="api.integrationsource"),
        ),
        migrations.AddField(
            model_name="managedmoodleconnection",
            name="mapping_version",
            field=models.PositiveIntegerField(default=0),
        ),
    ]
