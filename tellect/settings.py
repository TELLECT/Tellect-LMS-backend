import os
import django
from pathlib import Path
from urllib.parse import urlsplit
from decouple import config
from datetime import timedelta

BASE_DIR = Path(__file__).resolve().parent.parent

ENVIRONMENT = config('ENVIRONMENT', default='development')

SECRET_KEY = config('SECRET_KEY', default='django-insecure-tellect-lms-default-secret-key-change-in-production')

# Fail fast in production when secrets are not provided.
if ENVIRONMENT == 'production':
    _insecure_default = 'django-insecure-tellect-lms-default-secret-key-change-in-production'
    if SECRET_KEY == _insecure_default or not SECRET_KEY:
        from django.core.exceptions import ImproperlyConfigured
        raise ImproperlyConfigured('SECRET_KEY must be set in production.')
    if config('DEBUG', default=False, cast=bool):
        from django.core.exceptions import ImproperlyConfigured
        raise ImproperlyConfigured('DEBUG must be False in production.')

DEBUG = config('DEBUG', default=False, cast=bool)
DEBUG_BACKEND_API_URL = os.environ.get("DEBUG_BACKEND_API_URL")
if DEBUG_BACKEND_API_URL is None:
    DEBUG_BACKEND_API_URL = 'http://localhost'

DEBUG_BACKEND_API_ADDR = urlsplit(DEBUG_BACKEND_API_URL).hostname or 'localhost'

# Render provides RENDER_EXTERNAL_HOSTNAME at runtime (e.g.
# tellect-lms-backend.onrender.com). Include it automatically.
# NOTE: 0.0.0.0 and private LAN IPs removed from defaults. Add via
# ALLOWED_HOSTS env var explicitly for local network testing.
_base_hosts = [h.strip() for h in config('ALLOWED_HOSTS', default=f'0.0.0.0,localhost,{DEBUG_BACKEND_API_ADDR},127.0.0.1').split(',') if h.strip()]
render_hostname = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
ALLOWED_HOSTS = [render_hostname] if render_hostname else []
for _host in _base_hosts:
    if _host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_host)
if "tellect-lms-backend.onrender.com" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("tellect-lms-backend.onrender.com")

# Required on Render (behind a TLS-terminating proxy) so Django builds
# correct https:// URLs and CSRF validation sees the right scheme.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Needed for POST/PUT/DELETE (session-auth admin, browsable API, etc.)
CSRF_TRUSTED_ORIGINS = ["https://tellect-lms-backend.onrender.com"]
_extra_csrf = [o.strip() for o in config('CSRF_TRUSTED_ORIGINS', default='').split(',') if o.strip()]
for _origin in _extra_csrf:
    if _origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_origin)
if render_hostname and f"https://{render_hostname}" not in CSRF_TRUSTED_ORIGINS:
    CSRF_TRUSTED_ORIGINS.append(f"https://{render_hostname}")

ENVIRONMENT = ENVIRONMENT  # defined above
MAINTENANCE_MODE = config('MAINTENANCE_MODE', default=False, cast=bool)
DJANGO_VERSION = django.get_version()
# Never log request bodies by default. Opt-in explicitly for local debugging only.
REQUEST_DEBUG_MIDDLEWARE = config('REQUEST_DEBUG_MIDDLEWARE', default=False, cast=bool)
if ENVIRONMENT == 'production' and REQUEST_DEBUG_MIDDLEWARE:
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('REQUEST_DEBUG_MIDDLEWARE must be False in production.')

# HTTPS / cookie hardening. Enabled automatically in production.
if not DEBUG:
    SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=ENVIRONMENT == 'production', cast=bool)
    # The host checks these from inside, without HTTPS.
    SECURE_REDIRECT_EXEMPT = [r'^health/$', r'^ready/$']
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=31536000 if ENVIRONMENT == 'production' else 0, cast=int)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = ENVIRONMENT == 'production'
    SECURE_HSTS_PRELOAD = ENVIRONMENT == 'production'
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = 'same-origin'
    X_FRAME_OPTIONS = 'DENY'
else:
    SECURE_SSL_REDIRECT = False

DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'drf_spectacular',
    'django_filters',
]

LOCAL_APPS = [
    'apps.authentication',
    'apps.courses',
    'apps.videos',
    'apps.pdfs',
    'apps.cbt',
    'apps.dashboard',
    'apps.groups',
    'apps.payments',
    'apps.notifications',
    'apps.certificates',
    'apps.analytics',
    'apps.announcements',
    'apps.support',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

if REQUEST_DEBUG_MIDDLEWARE:
    MIDDLEWARE.insert(1, 'tellect.middleware.RequestUrlPrintMiddleware')

ROOT_URLCONF = 'tellect.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'tellect.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

DATABASE_URL = config('DATABASE_URL', default='')
if DATABASE_URL:
    # Not optional: falling back to SQLite here would hide the real data.
    import dj_database_url
    DATABASES['default'] = dj_database_url.parse(
        DATABASE_URL, conn_max_age=config('DB_CONN_MAX_AGE', default=300, cast=int), conn_health_checks=True)
    # A pooler hands each query to any connection, which breaks these.
    DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = '-pooler' in DATABASES['default']['HOST']
elif os.environ.get('RENDER'):
    # Render wipes local files on every deploy, SQLite included.
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('DATABASE_URL must be set on Render.')

REDIS_URL = config('REDIS_URL', default='')
if REDIS_URL:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

AWS_ACCESS_KEY_ID = config('AWS_ACCESS_KEY_ID', default='')
AWS_SECRET_ACCESS_KEY = config('AWS_SECRET_ACCESS_KEY', default='')
AWS_STORAGE_BUCKET_NAME = config('AWS_STORAGE_BUCKET_NAME', default='')
AWS_S3_REGION_NAME = config('AWS_S3_REGION_NAME', default='us-east-1')
AWS_S3_CUSTOM_DOMAIN = config('AWS_S3_CUSTOM_DOMAIN', default='')
# Never default to public-read. Course content must not be world-readable
# unless explicitly configured.
AWS_DEFAULT_ACL = config('AWS_DEFAULT_ACL', default='private') or None
# Two files with the same name must not replace each other.
AWS_S3_FILE_OVERWRITE = False
# Cloudflare R2, Backblaze B2 and others speak S3 at their own address. They
# have no ACLs, and may refuse the checksums newer boto3 versions add.
AWS_S3_ENDPOINT_URL = config('AWS_S3_ENDPOINT_URL', default='') or None
if AWS_S3_ENDPOINT_URL:
    from botocore.config import Config
    AWS_DEFAULT_ACL = None
    AWS_S3_CLIENT_CONFIG = Config(
        signature_version='s3v4', s3={'addressing_style': 'path'},
        request_checksum_calculation='when_required', response_checksum_validation='when_required')
AWS_S3_OBJECT_PARAMETERS = {'CacheControl': 'max-age=86400'}
AWS_QUERYSTRING_AUTH = config('AWS_QUERYSTRING_AUTH', default=True, cast=bool)
AWS_QUERYSTRING_EXPIRE = config('AWS_QUERYSTRING_EXPIRE', default=3600, cast=int)

USE_S3 = all([AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_STORAGE_BUCKET_NAME])
STORAGES = {
    'default': {
        'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage' if USE_S3
        else 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}
if USE_S3:
    MEDIA_URL = f'https://{AWS_S3_CUSTOM_DOMAIN or f"{AWS_STORAGE_BUCKET_NAME}.s3.{AWS_S3_REGION_NAME}.amazonaws.com"}/media/'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'authentication.User'

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_FILTER_BACKENDS': ['django_filters.rest_framework.DjangoFilterBackend'],
    'DEFAULT_THROTTLE_CLASSES': [
        'tellect.throttling.AnonThrottle',
        'tellect.throttling.UserThrottle',
        'tellect.throttling.ScopedThrottle',
    ],
    # A whole campus can share one internet address, so the limits per address
    # are wide. Each account is protected by `account`, and each code by its
    # five tries. Change one with e.g. THROTTLE_REGISTER=500/hour.
    'DEFAULT_THROTTLE_RATES': {
        scope: config(f'THROTTLE_{scope.upper()}', default=rate) for scope, rate in {
            'anon': '600/minute',
            'user': '300/minute',
            'register': '200/hour',
            'login': '100/minute',
            'otp': '300/hour',
            'password_reset': '100/hour',
            # Per email address, whoever is asking.
            'account': '30/hour',
        }.items()
    }
}

# Render sits behind Cloudflare, which always sets this header itself.
# Leave empty when nothing in front of the server does.
CLIENT_IP_HEADER = config(
    'CLIENT_IP_HEADER', default='HTTP_CF_CONNECTING_IP' if os.environ.get('RENDER') else '')

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=config('JWT_ACCESS_MINUTES', default=15, cast=int)),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=config('JWT_REFRESH_DAYS', default=7, cast=int)),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    # Changing or resetting a password ends every other login at once. The
    # blacklist cannot do this: rotated refresh tokens are not recorded per user.
    'CHECK_REVOKE_TOKEN': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
}

# Email: Brevo when its key is set, console for local dev, otherwise SMTP.
BREVO_API_KEY = config('BREVO_API_KEY', default='')
EMAIL_BACKEND = config(
    'EMAIL_BACKEND',
    default='apps.authentication.brevo.EmailBackend' if BREVO_API_KEY
    else 'django.core.mail.backends.console.EmailBackend' if DEBUG
    else 'django.core.mail.backends.smtp.EmailBackend',
)
EMAIL_HOST = config('EMAIL_HOST', default='')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
# For testing before email works: the app shows students their code. Anyone can
# then take over a student account, so it never works in production.
SHOW_CODES_IN_APP = config('SHOW_CODES_IN_APP', default=False, cast=bool) and ENVIRONMENT != 'production'
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='Tellect Campus <no-reply@tellect.com>')
FRONTEND_URL = config('FRONTEND_URL', default='http://localhost:3000')

# Upload limits (defense in depth; serializers enforce per-type limits too).
DATA_UPLOAD_MAX_MEMORY_SIZE = config('DATA_UPLOAD_MAX_MEMORY_SIZE', default=10 * 1024 * 1024, cast=int)
FILE_UPLOAD_MAX_MEMORY_SIZE = config('FILE_UPLOAD_MAX_MEMORY_SIZE', default=10 * 1024 * 1024, cast=int)

CORS_ALLOWED_ORIGINS = [
    'http://localhost:3000',
    'http://127.0.0.1:3000',
    'http://localhost:8080',
    'https://tellect-lms-backend.onrender.com',
]
CORS_ALLOWED_ORIGIN_REGEXES = []
if DEBUG:
    # Flutter web dev random ports - dev only.
    CORS_ALLOWED_ORIGIN_REGEXES = [
        rf'^{DEBUG_BACKEND_API_URL}:\d+$',
        r'^http://localhost:\d+$',
        r'^http://127\.0\.0\.1:\d+$',
    ]
CORS_ALLOW_CREDENTIALS = True
# Native mobile apps don't enforce CORS, but browser-based tests do.
# Allow extra origins via env: CORS_EXTRA_ORIGINS=https://foo.com,https://bar.com
_extra_cors = [o.strip() for o in config('CORS_EXTRA_ORIGINS', default='').split(',') if o.strip()]
for _origin in _extra_cors:
    if _origin not in CORS_ALLOWED_ORIGINS:
        CORS_ALLOWED_ORIGINS.append(_origin)
if render_hostname and f"https://{render_hostname}" not in CORS_ALLOWED_ORIGINS:
    CORS_ALLOWED_ORIGINS.append(f"https://{render_hostname}")

SPECTACULAR_SETTINGS = {
    'TITLE': 'Tellect Campus Back-End API',
    'DESCRIPTION': 'API description for Tellect Campus',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'json': {
            'format': '{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        },
    },
    'handlers': {
        'console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'json',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
}

# Without these, paid courses cannot be bought and the app offers a request
# instead. Real payments: MONNIFY_BASE_URL=https://api.monnify.com
MONNIFY_API_KEY = config('MONNIFY_API_KEY', default='')
MONNIFY_SECRET_KEY = config('MONNIFY_SECRET_KEY', default='')
MONNIFY_CONTRACT_CODE = config('MONNIFY_CONTRACT_CODE', default='')
MONNIFY_BASE_URL = config('MONNIFY_BASE_URL', default='https://sandbox.monnify.com').rstrip('/')
