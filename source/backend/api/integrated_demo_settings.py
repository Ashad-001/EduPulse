"""Loopback review runtime. Credentials arrive through the protected launcher."""
import os
import re
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


def secret(name):
    value = os.environ.pop('EDUPULSE_INTEGRATED_' + name, '')
    if not re.fullmatch('[0-9a-f]{64}', value):
        raise ImproperlyConfigured('Missing integrated private runtime configuration.')
    return value


if os.environ.get('EDUPULSE_INTEGRATED_RUNTIME') != '1':
    raise ImproperlyConfigured('Use the protected integrated runtime launcher.')

SECRET_KEY = secret('DJANGO_KEY')
DEBUG = False
ALLOWED_HOSTS = ['127.0.0.1']
AUTH_USER_MODEL = 'api.User'
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'rest_framework',
                  'api.test_settings.AuthorizationTestConfig']
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'api.integrated_demo_urls'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
USE_TZ = True
TIME_ZONE = 'UTC'
DATABASES = {'default': {
    'ENGINE': 'django.db.backends.mysql', 'HOST': '127.0.0.1',
    'PORT': int(os.environ['EDUPULSE_INTEGRATED_RELAY_PORT']), 'NAME': 'edupulse_integrated_demo',
    'USER': 'edupulse_integrated_runtime', 'PASSWORD': secret('DB_PASSWORD'),
    'OPTIONS': {'charset': 'utf8mb4', 'ssl_mode': 'REQUIRED', 'isolation_level': 'read committed'},
}}
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': ['rest_framework_simplejwt.authentication.JWTAuthentication'],
    'DEFAULT_PERMISSION_CLASSES': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_RENDERER_CLASSES': ['rest_framework.renderers.JSONRenderer'],
}
SIMPLE_JWT = {
    'SIGNING_KEY': secret('JWT_KEY'), 'ACCESS_TOKEN_LIFETIME': timedelta(minutes=5),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
}
BROWSER_REFRESH_COOKIE_NAME = 'edupulse_integrated_refresh'
CSRF_COOKIE_NAME = 'edupulse_integrated_csrf'
SESSION_COOKIE_NAME = 'edupulse_integrated_session'
BROWSER_REFRESH_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = 'Lax'
CSRF_TRUSTED_ORIGINS = ['http://127.0.0.1:5244']
INTEGRATED_TEACHER_REVIEW_ENABLED = True
INTEGRATED_BROWSER_SESSION_LOCKS = True
INTEGRATED_REVIEW_RECONCILIATION = (Path(__file__).resolve().parents[2] /
    'dev' / 'integrated-demo' / 'stage3-reconciliation.json')
# Feature deployment and exact command authorization are separate opt-ins.
INTEGRATED_IMPORTED_PUBLICATION_ENABLED = os.environ.get('EDUPULSE_INTEGRATED_IMPORTED_PUBLICATION') == '1'
INTEGRATED_STUDENT_IMPORTED_GRADES_ENABLED = os.environ.get('EDUPULSE_INTEGRATED_STUDENT_IMPORTED_GRADES') == '1'
INTEGRATED_PUBLICATION_APPLICATION_MANIFEST = os.environ.get('EDUPULSE_INTEGRATED_APPLICATION_MANIFEST', '')
INTEGRATED_PUBLICATION_AUTHORIZED_MANIFESTS = {}
for action in ('release', 'withdraw'):
    prefix = 'EDUPULSE_INTEGRATED_' + action.upper() + '_MANIFEST'
    path = os.environ.get(prefix)
    digest = os.environ.get(prefix + '_SHA256')
    if path and digest and re.fullmatch('[0-9a-f]{64}', digest):
        INTEGRATED_PUBLICATION_AUTHORIZED_MANIFESTS[action] = (path, digest)
