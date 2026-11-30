"""Turn the single ``Listing.market`` FK into ``Listing.markets``.

The order matters: the join table is created, every existing membership is
copied across, and only then is the old column dropped. The autodetector
proposed removing the FK first, which would have discarded the choice farmers
had already made.
"""

from django.db import migrations, models

BATCH_SIZE = 1000


def copy_markets(apps, schema_editor):
    Listing = apps.get_model("listings", "Listing")
    through = Listing.markets.through
    rows = []
    queryset = (
        Listing.objects.exclude(market__isnull=True)
        .only("pk", "market_id")
        .iterator(chunk_size=BATCH_SIZE)
    )
    for listing in queryset:
        rows.append(
            through(listing_id=listing.pk, publicmarket_id=listing.market_id)
        )
        if len(rows) >= BATCH_SIZE:
            through.objects.bulk_create(rows, ignore_conflicts=True)
            rows = []
    if rows:
        through.objects.bulk_create(rows, ignore_conflicts=True)


def restore_market(apps, schema_editor):
    """Reverse direction is best effort: one listing could hold several."""

    Listing = apps.get_model("listings", "Listing")
    for listing in Listing.objects.only("pk").iterator(chunk_size=BATCH_SIZE):
        first = listing.markets.all().first()
        if first is not None:
            Listing.objects.filter(pk=listing.pk).update(market_id=first.pk)


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0017_listing_market"),
    ]

    operations = [
        migrations.AddField(
            model_name="listing",
            name="markets",
            field=models.ManyToManyField(
                blank=True,
                help_text="Public markets this produce is taken to.",
                related_name="listings",
                to="listings.publicmarket",
            ),
        ),
        migrations.RunPython(copy_markets, restore_market),
        migrations.RemoveField(
            model_name="listing",
            name="market",
        ),
    ]
