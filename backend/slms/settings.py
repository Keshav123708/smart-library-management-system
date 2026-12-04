"""Django settings for the Smart Library Management System (SLMS).

All deployment-specific values are read from environment variables (or a
``.env`` file next to ``manage.py``). See ``.env.example`` for the full list.
"""
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ('1', 'true', 'yes', 'on')


def env_list(name, default=''):
    return [item.strip() for item in os.getenv(name, default).split(',') if item.strip()]


SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', 'dev-only-insecure-key-change-me-before-deploying-slms')
DEBUG = env_bool('DJANGO_DEBUG', True)
ALLOWED_HOSTS = env_list('DJANGO_ALLOWED_HOSTS', 'localhost,127.0.0.1')

INSTALLED_APPS = [
    'daphne',  # ASGI server: `runserver` then serves HTTP + WebSockets
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'channels',
    'rest_framework',
    'rest_framework_simplejwt',
    'corsheaders',
    'drf_spectacular',
    'accounts.apps.AccountsConfig',
    'library.apps.LibraryConfig',
    'smart.apps.SmartConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'slms.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'slms.wsgi.application'
ASGI_APPLICATION = 'slms.asgi.application'

# --------------------------------------------------------------------------
# Real-time updates (Django Channels). Redis is required when more than one
# process is involved (web workers + scheduler); the in-memory layer is only
# for single-process development and tests.
# --------------------------------------------------------------------------
REDIS_URL = os.getenv('REDIS_URL', '')
if REDIS_URL:
    CHANNEL_LAYERS = {
        'default': {
            'BACKEND': 'channels_redis.core.RedisChannelLayer',
            'CONFIG': {'hosts': [REDIS_URL], 'capacity': 1500, 'expiry': 10},
        }
    }
else:
    CHANNEL_LAYERS = {'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}

# Runtime files: trained ML models, development VAPID keys.
VAR_DIR = Path(os.getenv('SLMS_VAR_DIR', BASE_DIR / 'var'))

# --------------------------------------------------------------------------
# Database — MySQL as specified in the report (Section 3.4). SQLite is kept
# as a zero-setup fallback for local development and CI unit tests.
# --------------------------------------------------------------------------
DB_ENGINE = os.getenv('DB_ENGINE', 'sqlite').lower()

if DB_ENGINE == 'mysql':
    import pymysql

    pymysql.version_info = (2, 2, 1, 'final', 0)  # satisfy Django's mysqlclient version check
    pymysql.install_as_MySQLdb()
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': os.getenv('DB_NAME', 'slms'),
            'USER': os.getenv('DB_USER', 'slms'),
            'PASSWORD': os.getenv('DB_PASSWORD', ''),
            'HOST': os.getenv('DB_HOST', '127.0.0.1'),
            'PORT': os.getenv('DB_PORT', '3306'),
            'OPTIONS': {
                'charset': 'utf8mb4',
                'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
            },
            'CONN_MAX_AGE': 60,
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / os.getenv('SQLITE_NAME', 'db.sqlite3'),
        }
    }

AUTH_USER_MODEL = 'accounts.User'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
     'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
]

LANGUAGE_CODE = 'en-in'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'
                    if not DEBUG else 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# --------------------------------------------------------------------------
# REST API + JWT (RFC 7519). Every endpoint requires a valid JWT except login.
# --------------------------------------------------------------------------
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_THROTTLE_CLASSES': ['rest_framework.throttling.ScopedRateThrottle'],
    'DEFAULT_THROTTLE_RATES': {
        'login': '20/min', 'gate_scan': '120/min', 'reports': '30/min',
        'assistant': '20/min', 'ai': '12/min', 'issues': '10/min',
    },
}

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=int(os.getenv('JWT_ACCESS_MINUTES', '60'))),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=int(os.getenv('JWT_REFRESH_DAYS', '7'))),
    'ROTATE_REFRESH_TOKENS': True,
    'AUTH_HEADER_TYPES': ('Bearer',),
    'SIGNING_KEY': os.getenv('JWT_SIGNING_KEY', SECRET_KEY),
}

SPECTACULAR_SETTINGS = {
    'TITLE': 'SLMS API',
    'DESCRIPTION': 'Smart Library Management System — Nava Nalanda Central Library, TIET.',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'SERVE_PERMISSIONS': ['rest_framework.permissions.AllowAny'],
    'COMPONENT_SPLIT_REQUEST': True,
}

CORS_ALLOWED_ORIGINS = env_list('CORS_ALLOWED_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173')
CSRF_TRUSTED_ORIGINS = env_list('CSRF_TRUSTED_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173')

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = env_bool('SECURE_COOKIES', True)
    CSRF_COOKIE_SECURE = env_bool('SECURE_COOKIES', True)

# --------------------------------------------------------------------------
# SLMS business rules (report Sections 1.1, 1.7, 3.2)
# --------------------------------------------------------------------------
SLMS = {
    # Minutes a freshly issued entry QR stays valid (O3).
    'QR_VALID_MINUTES': int(os.getenv('SLMS_QR_VALID_MINUTES', '10')),
    # Safety net for forgotten exit scans: an active session is closed after this.
    'MAX_SESSION_HOURS': float(os.getenv('SLMS_MAX_SESSION_HOURS', '6')),
    # Library hours (24h HH:MM). No bookings outside them; open sessions are
    # released at closing time.
    'OPENING_TIME': os.getenv('SLMS_OPENING_TIME', '00:00'),
    'CLOSING_TIME': os.getenv('SLMS_CLOSING_TIME', '23:59'),
    # How often the scheduler sweeps for expired QR codes / sessions.
    'SWEEP_INTERVAL_SECONDS': int(os.getenv('SLMS_SWEEP_INTERVAL_SECONDS', '15')),
    # Rejected scans for the same student within the window that flag an anomaly.
    'ANOMALY_REJECTS': int(os.getenv('SLMS_ANOMALY_REJECTS', '3')),
    'ANOMALY_WINDOW_MINUTES': int(os.getenv('SLMS_ANOMALY_WINDOW_MINUTES', '60')),
    # Start APScheduler inside the web process (handy for `runserver`).
    # In production run `python manage.py run_scheduler` as its own process.
    'RUN_SCHEDULER_IN_PROCESS': env_bool('SLMS_RUN_SCHEDULER_IN_PROCESS', False),
    # Reminder before the entry QR expires, and before a session is auto-closed.
    'QR_REMINDER_MINUTES': int(os.getenv('SLMS_QR_REMINDER_MINUTES', '3')),
    'SESSION_WARNING_MINUTES': int(os.getenv('SLMS_SESSION_WARNING_MINUTES', '15')),
    # Occupancy forecast: retrain daily at this local hour; minimum history needed.
    'FORECAST_RETRAIN_HOUR': int(os.getenv('SLMS_FORECAST_RETRAIN_HOUR', '2')),
    'FORECAST_MIN_DAYS': int(os.getenv('SLMS_FORECAST_MIN_DAYS', '14')),
    'FORECAST_FIRST_HOUR': 7,
    'FORECAST_LAST_HOUR': 22,
}

# --------------------------------------------------------------------------
# AI features (OpenRouter). Without a key every feature still works using its
# rule-based fallback; the assistant then answers in "offline" mode.
# --------------------------------------------------------------------------
SLMS_AI = {
    'ENABLED': env_bool('SLMS_AI_ENABLED', True),
    'API_KEY': os.getenv('OPENROUTER_API_KEY', ''),
    'BASE_URL': os.getenv('OPENROUTER_BASE_URL', 'https://openrouter.ai/api/v1'),
    # Tried in order; free models are often rate-limited, so list several.
    'MODELS': env_list('OPENROUTER_MODELS', ','.join([
        'nvidia/nemotron-3.5-lightning:free',
        'baidu/ernie-5.5-flash-preview:free',
        'google/gemma-4-26b-a4b-it:free',
        'google/gemma-4-31b-it:free',
    ])),
    'REQUEST_TIMEOUT': float(os.getenv('OPENROUTER_REQUEST_TIMEOUT', '25')),
    'TOTAL_TIMEOUT': float(os.getenv('OPENROUTER_TOTAL_TIMEOUT', '45')),
}

# --------------------------------------------------------------------------
# Email + Web Push notifications
# --------------------------------------------------------------------------
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.getenv('EMAIL_HOST', 'localhost')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = env_bool('EMAIL_USE_TLS', True)
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'SLMS Library <no-reply@slms.local>')
SLMS_PUBLIC_URL = os.getenv('SLMS_PUBLIC_URL', 'http://localhost:5173')

# Generate with `python manage.py generate_vapid_keys`. In DEBUG, keys are
# created automatically in var/vapid.json if these are empty.
VAPID_PUBLIC_KEY = os.getenv('VAPID_PUBLIC_KEY', '')
VAPID_PRIVATE_KEY = os.getenv('VAPID_PRIVATE_KEY', '')
VAPID_SUBJECT = os.getenv('VAPID_SUBJECT', 'mailto:library@slms.local')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'loggers': {
        'slms': {'handlers': ['console'], 'level': os.getenv('SLMS_LOG_LEVEL', 'INFO')},
        'apscheduler': {'handlers': ['console'], 'level': 'WARNING'},
    },
}
