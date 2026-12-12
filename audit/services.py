import json
from django.core.serializers.json import DjangoJSONEncoder
from .models import AuditEntry

SENSITIVE_KEYS = {'password', 'password1', 'password2', 'temporary_password', 'secret', 'token'}

def clean(value):
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items() if str(k).lower() not in SENSITIVE_KEYS}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if hasattr(value, '_meta'):
        return str(value)
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))

def record(actor, action, obj, before=None, after=None, context=None, settings_change=False):
    return AuditEntry.objects.create(
        actor=actor if actor and actor.pk else None,
        actor_name=(f'{actor.username} ({actor.get_full_name()})' if actor else 'System')[:200],
        action=action, object_type=obj.__class__.__name__, object_id=str(obj.pk or ''), object_label=str(obj)[:300],
        before=clean(before or {}), after=clean(after or {}), context=clean(context or {}), settings_change=settings_change)
