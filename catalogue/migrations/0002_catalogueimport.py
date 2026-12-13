from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalogue', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='CatalogueImport',
            fields=[
                ('name', models.CharField(max_length=80, primary_key=True, serialize=False)),
                ('installed_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
    ]
