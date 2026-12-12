from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from .models import Evidence

@receiver(post_delete, sender=Evidence, dispatch_uid='delete_private_evidence')
def remove_evidence_file(sender, instance, **kwargs):
    if instance.image and instance.image.name:
        storage, name = instance.image.storage, instance.image.name
        transaction.on_commit(lambda: storage.delete(name))
