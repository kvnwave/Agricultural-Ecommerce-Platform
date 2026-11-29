import secrets

import django.db.models.deletion
import listings.models
from django.db import migrations, models


def assign_public_ids(apps, schema_editor):
    """Give every existing category a unique URL-safe ID.

    The column starts nullable so the value can differ per row; a callable
    default on ``AddField`` would be evaluated once and break the unique
    constraint.
    """

    Category = apps.get_model("listings", "Category")
    used = set()
    for category in Category.objects.all().only("pk"):
        value = secrets.token_urlsafe(6)
        while value in used:
            value = secrets.token_urlsafe(6)
        used.add(value)
        Category.objects.filter(pk=category.pk).update(public_id=value)


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0007_listing_sold_out_timestamp_consistent"),
    ]

    operations = [
        migrations.AddField(
            model_name="category",
            name="public_id",
            field=models.CharField(
                blank=True,
                editable=False,
                max_length=16,
                null=True,
                unique=True,
            ),
        ),
        migrations.AddField(
            model_name="category",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="children",
                to="listings.category",
            ),
        ),
        migrations.RunPython(assign_public_ids, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="category",
            name="public_id",
            field=models.CharField(
                default=listings.models.generate_category_id,
                editable=False,
                max_length=16,
                unique=True,
            ),
        ),
    ]
