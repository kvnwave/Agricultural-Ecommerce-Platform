from django.db import migrations

from listings.category_data import CATEGORY_TREE


def refresh_display_names(apps, schema_editor):
    """Drop Tagalog words that only restate an everyday English name.

    ``Tomato (Kamatis)`` becomes ``Tomato`` and ``Animal Feed (Pakain ng
    Hayop)`` becomes ``Animal Feed``; unfamiliar terms keep their local word,
    so ``Bitter Melon (Ampalaya)`` is unchanged. Only ``name`` is written.
    Slugs, public IDs, and parent links stay frozen, so category URLs and the
    browse ``category`` filter keep resolving, and listings stay attached.
    """

    Category = apps.get_model("listings", "Category")
    for parent in CATEGORY_TREE:
        for spec in (parent, *parent["children"]):
            Category.objects.filter(public_id=spec["id"]).update(
                name=spec["name"]
            )


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0010_category_tagalog_names"),
    ]

    operations = [
        migrations.RunPython(
            refresh_display_names,
            migrations.RunPython.noop,
        ),
    ]
