import os
os.environ.setdefault('DJANGO_SECRET_KEY', 'isolated-test-settings-key-never-for-production')
from .settings import *  # noqa: F403

DEBUG = True
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': BASE_DIR / 'dev.sqlite3'}}
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
STORAGES = {'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
            'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}
MEDIA_ROOT = BASE_DIR / 'test_media'
PASSWORD_HASHERS = ['django.contrib.auth.hashers.PBKDF2PasswordHasher']
