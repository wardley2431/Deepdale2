from datetime import timezone
from django import template

register = template.Library()

@register.filter
def zulu(value):
    if value is None or value == '':
        return '\u2014'
    if hasattr(value, 'astimezone'):
        return value.astimezone(timezone.utc).strftime('%H:%M %d.%b.%YZ').upper()
    return value
