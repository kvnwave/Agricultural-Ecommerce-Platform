from django.db import migrations

from listings.category_data import CATEGORY_TREE


def _upsert(Category, spec, parent):
    """Adopt an existing category by name or slug, then apply the seed values.

    The old seed created Rice, Corn, Tomato, Eggplant, Banana, Mango, Coconut,
    and Leafy Greens. Matching by name keeps the listings that point at those
    rows attached while the rows gain their public ID and parent.
    """

    category = Category.objects.filter(public_id=spec["id"]).first()
    if category is None:
        category = Category.objects.filter(name=spec["name"]).first()
    if category is None:
        category = Category.objects.filter(slug=spec["slug"]).first()
    if category is None:
        return Category.objects.create(
            public_id=spec["id"],
            name=spec["name"],
            slug=spec["slug"],
            parent=parent,
        )

    category.public_id = spec["id"]
    category.name = spec["name"]
    category.slug = spec["slug"]
    category.parent = parent
    category.save(update_fields=["public_id", "name", "slug", "parent"])
    return category


def seed_category_tree(apps, schema_editor):
    Category = apps.get_model("listings", "Category")
    for parent_spec in CATEGORY_TREE:
        parent = _upsert(Category, parent_spec, None)
        for child_spec in parent_spec["children"]:
            _upsert(Category, child_spec, parent)


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0008_category_tree"),
    ]

    operations = [
        migrations.RunPython(seed_category_tree, migrations.RunPython.noop),
    ]
