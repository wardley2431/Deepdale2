from django.db import models


class LiveState(models.Model):
    """Single transaction boundary for the upstream quiz bank and sessions."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    payload = models.JSONField(default=dict)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="live_state_singleton")]
