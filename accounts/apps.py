from django.apps import AppConfig
from django.db.models.signals import post_migrate

class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'accounts'

    def ready(self):
        from .permissions import create_role_groups
        # Refresh after each app; the final callback sees permissions created for
        # the whole project, including the later training/catalogue/audit apps.
        post_migrate.connect(create_role_groups, dispatch_uid='deepdale_roles')
