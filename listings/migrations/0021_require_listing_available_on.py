from django.db import migrations, models


def backfill_available_on(apps, schema_editor):
    """Give rows stored before the field was mandatory a ready date.

    The posting day is the closest truthful value: produce listed that day
    was on the market then, and the farmer can correct it by editing.
    """

    Listing = apps.get_model("listings", "Listing")
    for listing in (
        Listing.objects.filter(available_on__isnull=True).iterator()
    ):
        Listing.objects.filter(pk=listing.pk).update(
            available_on=listing.created_at.date()
        )


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0020_listing_expired_status"),
    ]

    operations = [
        migrations.RunPython(
            backfill_available_on,
            migrations.RunPython.noop,
        ),
        migrations.AlterField(
            model_name="listing",
            name="available_on",
            field=models.DateField(
                help_text="The day this produce is ready.",
            ),
        ),
    ]
