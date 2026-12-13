from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('training', '0001_initial')]

    operations = [
        migrations.AddField(
            model_name='taskfield',
            name='expect_blank',
            field=models.BooleanField(default=False, editable=False),
        ),
    ]
