from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("website", "0012_merge_partner_and_programs")]

    operations = [
        migrations.AddField(
            model_name="plant", name="cultivation",
            field=models.TextField(blank=True, help_text="Describe how the plant is grown and maintained."),
        ),
        migrations.AddField(
            model_name="plant", name="preparation",
            field=models.TextField(blank=True, help_text="Describe documented preparation methods and cite their sources."),
        ),
        migrations.AlterField(
            model_name="plant", name="description",
            field=models.TextField(blank=True, help_text="Describe the plant's appearance, such as its leaves, flowers, stem and size.", verbose_name="physical description"),
        ),
        migrations.AlterField(
            model_name="plant", name="documented_uses",
            field=models.TextField(blank=True, help_text="Describe the plant's documented medicinal uses and include references that verify the information.", verbose_name="medicinal uses"),
        ),
        migrations.AlterField(
            model_name="plant", name="habitat",
            field=models.TextField(blank=True, help_text="Describe where the plant grows and its distribution."),
        ),
        migrations.AlterField(
            model_name="plant", name="references",
            field=models.TextField(blank=True, help_text="Add available references or source URLs that readers can use to verify the information, one per line."),
        ),
    ]
