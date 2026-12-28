from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0006_customer_order_orderline_contact")]
    operations = [
        migrations.AddField(model_name="inquiry", name="verification", field=models.JSONField(default=dict)),
        migrations.AddField(model_name="inquiry", name="reply", field=models.JSONField(default=dict)),
        migrations.CreateModel(name="IndustryPremium", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("industry", models.CharField(max_length=80, unique=True)),
            ("low", models.DecimalField(decimal_places=5, max_digits=7)),
            ("high", models.DecimalField(decimal_places=5, max_digits=7)),
            ("source_row", models.PositiveIntegerField()),
        ]),
    ]
