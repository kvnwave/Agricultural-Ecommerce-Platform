# Reconciliation migration.
#
# This name is already recorded in databases that ran the earlier, reverted
# branch. Its net effect there was the `listing_sold_out_timestamp` check, so
# this file reproduces exactly that. The stricter constraint is added by 0007,
# which runs everywhere (including those databases).

from django.db import migrations, models
from django.utils import timezone


def normalize_sold_out_timestamps(apps, schema_editor):
    """Make existing rows satisfy the constraint before adding it."""

    Listing = apps.get_model("listings", "Listing")
    Listing.objects.filter(status="sold_out", sold_out_at__isnull=True).update(
        sold_out_at=timezone.now()
    )
    Listing.objects.filter(
        status__in=["draft", "active"],
        sold_out_at__isnull=False,
    ).update(sold_out_at=None, status_note="")


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0005_listingcreationevent"),
    ]

    operations = [
        migrations.RunPython(
            normalize_sold_out_timestamps,
            migrations.RunPython.noop,
        ),
        migrations.AddConstraint(
            model_name="listing",
            constraint=models.CheckConstraint(
                condition=~models.Q(
                    status="sold_out",
                    sold_out_at__isnull=True,
                ),
                name="listing_sold_out_timestamp",
            ),
        ),
    ]
