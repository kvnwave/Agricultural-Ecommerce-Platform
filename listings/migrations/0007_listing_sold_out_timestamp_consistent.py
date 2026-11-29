from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0006_listing_listing_sold_out_timestamp"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="listing",
            name="listing_sold_out_timestamp",
        ),
        migrations.AddConstraint(
            model_name="listing",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(status="sold_out", sold_out_at__isnull=False)
                    | models.Q(status="archived")
                    | models.Q(
                        status__in=["draft", "active"],
                        sold_out_at__isnull=True,
                    )
                ),
                name="listing_sold_out_timestamp_consistent",
            ),
        ),
    ]
