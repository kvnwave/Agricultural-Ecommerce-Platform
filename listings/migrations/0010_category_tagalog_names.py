from django.db import migrations

from listings.category_data import CATEGORY_TREE


def add_tagalog_names(apps, schema_editor):
    """Refresh display names without touching slugs or public IDs.

    Slug and ID stay frozen, so category URLs and the browse ``category``
    filter keep working exactly as before.
    """

    Category = apps.get_model("listings", "Category")
    for parent in CATEGORY_TREE:
        for spec in (parent, *parent["children"]):
            Category.objects.filter(public_id=spec["id"]).update(
                name=spec["name"]
            )


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0009_seed_category_tree"),
    ]

    operations = [
        migrations.RunPython(add_tagalog_names, migrations.RunPython.noop),
    ]
