from django.db import migrations, models


def create_state_row(apps, schema_editor):
    state = apps.get_model("live_quiz", "LiveState")
    state.objects.using(schema_editor.connection.alias).get_or_create(
        pk=1, defaults={"payload": {"version": 1, "quizzes": {}, "sessions": {}}}
    )


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.CreateModel(
            name="LiveState",
            fields=[
                ("id", models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False, serialize=False)),
                ("payload", models.JSONField(default=dict)),
            ],
            options={
                "constraints": [models.CheckConstraint(condition=models.Q(id=1), name="live_state_singleton")],
            },
        ),
        migrations.RunPython(create_state_row, migrations.RunPython.noop),
    ]
