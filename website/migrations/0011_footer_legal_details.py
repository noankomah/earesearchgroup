from django.db import migrations


def add_footer_legal_details(apps, schema_editor):
    blocks = apps.get_model("website", "ContentBlock").objects.using(schema_editor.connection.alias)
    for key, label, value in (
        ("footer-legal-name", "Registered organisation name", "EFFECTIVE ALTRUIST RESEARCH GROUP LBG"),
        ("footer-registration-number", "Registration number", "CG088961225"),
    ):
        blocks.get_or_create(key=key, defaults={
            "page": "footer", "label": label, "kind": "text", "value": value,
        })


class Migration(migrations.Migration):
    dependencies = [("website", "0010_slideshow_order")]

    operations = [
        migrations.RunPython(add_footer_legal_details, migrations.RunPython.noop),
    ]
