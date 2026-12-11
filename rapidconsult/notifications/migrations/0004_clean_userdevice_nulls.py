from django.db import migrations
from django.db.models import Q


def clean_devices(apps, schema_editor):
    """Prepare existing rows for NOT NULL registration_id / type.

    A device without a token can never receive a push, so those rows are
    deleted. A device with a token but no type gets the old default ("fcm").
    Kept in its own migration so the row changes are committed before the
    schema change in 0005 (PostgreSQL refuses ALTER TABLE on a table with
    pending trigger events in the same transaction).
    """
    UserDevice = apps.get_model("notifications", "UserDevice")
    UserDevice.objects.filter(
        Q(registration_id__isnull=True) | Q(registration_id="")
    ).delete()
    UserDevice.objects.filter(Q(type__isnull=True) | Q(type="")).update(type="fcm")


class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0003_alter_userdevice_registration_id"),
    ]

    operations = [
        # Nothing to restore on reverse: the deleted rows were unusable.
        migrations.RunPython(clean_devices, migrations.RunPython.noop),
    ]
