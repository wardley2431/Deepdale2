from django.conf import settings
from django.db import models

class AuditEntry(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    actor_name = models.CharField(max_length=200)
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=80)
    object_id = models.CharField(max_length=80, blank=True)
    object_label = models.CharField(max_length=300)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    context = models.JSONField(default=dict)
    settings_change = models.BooleanField(default=False, db_index=True)
    class Meta:
        ordering = ['-created_at', '-pk']
    def __str__(self):
        return f'{self.actor_name}: {self.action} {self.object_label}'
