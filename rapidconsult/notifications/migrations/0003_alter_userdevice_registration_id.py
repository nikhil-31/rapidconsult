from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0002_userdevice_device_type"),
    ]

    operations = [
        migrations.AlterField(
            model_name="userdevice",
            name="registration_id",
            field=models.CharField(
                blank=True,
                max_length=512,
                null=True,
                unique=True,
                verbose_name="Registration ID",
            ),
        ),
    ]
