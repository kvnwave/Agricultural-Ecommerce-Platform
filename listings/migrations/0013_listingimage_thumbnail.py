import listings.models
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("listings", "0012_remove_placeholder_categories"),
    ]

    operations = [
        migrations.AddField(
            model_name="listingimage",
            name="thumbnail",
            field=models.ImageField(
                blank=True,
                editable=False,
                upload_to=listings.models.listing_image_upload_path,
            ),
        ),
    ]
