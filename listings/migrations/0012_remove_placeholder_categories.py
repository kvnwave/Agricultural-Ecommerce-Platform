from django.db import migrations

# Categories from the pre-taxonomy seed that the taxonomy does not adopt.
# "Leafy Greens" is a generic shelf label rather than a market good; the
# taxonomy lists the actual greens (pechay, kangkong, mustasa, ...).
PLACEHOLDER_SLUGS = ("leafy-greens",)


def remove_placeholders(apps, schema_editor):
    """Delete placeholder categories nothing points at any more.

    A placeholder that still has listings or subcategories is left alone:
    deleting it would cascade into product data, and remapping those products
    is a product decision rather than a schema cleanup.
    """

    Category = apps.get_model("listings", "Category")
    for slug in PLACEHOLDER_SLUGS:
        category = Category.objects.filter(slug=slug).first()
        if category is None:
            continue
        if category.listings.exists() or category.children.exists():
            continue
        category.delete()


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0011_plain_english_category_names"),
    ]

    operations = [
        migrations.RunPython(remove_placeholders, migrations.RunPython.noop),
    ]
