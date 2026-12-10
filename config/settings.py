import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured
BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get('DEBUG', '0') == '1'
SECRET_KEY = os.environ.get('SECRET_KEY', '')
if not SECRET_KEY or (not DEBUG and len(SECRET_KEY) < 40):
    raise ImproperlyConfigured('Задайте SECRET_KEY длиной не менее 40 символов.')
ALLOWED_HOSTS = os.environ.get('ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver').split(',')
CSRF_TRUSTED_ORIGINS = [x for x in os.environ.get('CSRF_TRUSTED_ORIGINS', '').split(',') if x]
INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'accounts', 'archive', 'research', 'guard']
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware','whitenoise.middleware.WhiteNoiseMiddleware','django.contrib.sessions.middleware.SessionMiddleware','django.middleware.common.CommonMiddleware','django.middleware.csrf.CsrfViewMiddleware','django.contrib.auth.middleware.AuthenticationMiddleware','django.contrib.messages.middleware.MessageMiddleware','django.middleware.clickjacking.XFrameOptionsMiddleware','config.middleware.PrivateCacheMiddleware','guard.middleware.AuthThrottleMiddleware']
ROOT_URLCONF = 'config.urls'
TEMPLATES = [{'BACKEND':'django.template.backends.django.DjangoTemplates','DIRS':[BASE_DIR / 'templates'],'APP_DIRS':True,'OPTIONS':{'context_processors':['django.template.context_processors.request','django.contrib.auth.context_processors.auth','django.contrib.messages.context_processors.messages','archive.context_processors.site_context']}}]
WSGI_APPLICATION = 'config.wsgi.application'
DATABASES = {'default': {'ENGINE':'django.db.backends.postgresql','NAME':os.environ.get('POSTGRES_DB','ivr'),'USER':os.environ.get('POSTGRES_USER','ivr'),'PASSWORD':os.environ.get('POSTGRES_PASSWORD',''),'HOST':os.environ.get('POSTGRES_HOST','127.0.0.1'),'PORT':os.environ.get('POSTGRES_PORT','5432'),'CONN_MAX_AGE':0}}
if not DATABASES['default']['PASSWORD']:
    raise ImproperlyConfigured('Задайте POSTGRES_PASSWORD.')
AUTH_USER_MODEL = 'accounts.User'
AUTH_PASSWORD_VALIDATORS = [{'NAME':'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},{'NAME':'django.contrib.auth.password_validation.MinimumLengthValidator'},{'NAME':'django.contrib.auth.password_validation.CommonPasswordValidator'},{'NAME':'django.contrib.auth.password_validation.NumericPasswordValidator'}]
LANGUAGE_CODE = 'ru'
TIME_ZONE = 'Europe/Moscow'
USE_I18N = True
USE_TZ = True
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']
MEDIA_ROOT = Path(os.environ.get('PRIVATE_MEDIA_ROOT', str(BASE_DIR / 'private_media')))
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/accounts/dashboard/'
LOGOUT_REDIRECT_URL = '/'
SETUP_TOKEN = os.environ.get('SETUP_TOKEN','')
DEMO_MODE = os.environ.get('DEMO_MODE','0') == '1'
MAX_UPLOAD_BYTES = int(os.environ.get('MAX_UPLOAD_BYTES', str(25 * 1024 * 1024)))
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_BYTES + 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
HTTP_LOCAL = os.environ.get('HTTP_LOCAL','0') == '1'
SESSION_COOKIE_SECURE = not HTTP_LOCAL
CSRF_COOKIE_SECURE = not HTTP_LOCAL
SECURE_SSL_REDIRECT = not HTTP_LOCAL
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO','https')
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_HSTS_SECONDS = 0 if HTTP_LOCAL else 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = not HTTP_LOCAL
SECURE_HSTS_PRELOAD = not HTTP_LOCAL
X_FRAME_OPTIONS = 'DENY'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
RESEARCH_TITLE_MAX_LENGTH = min(int(os.environ.get('RESEARCH_TITLE_MAX_LENGTH','255')), 255)
RESEARCH_ABSTRACT_MAX_LENGTH = min(int(os.environ.get('RESEARCH_ABSTRACT_MAX_LENGTH','10000')), 10000)
MAX_KEYWORDS = int(os.environ.get('MAX_KEYWORDS','12'))
MAX_KEYWORD_LENGTH = int(os.environ.get('MAX_KEYWORD_LENGTH','50'))
CSRF_FAILURE_VIEW = 'config.views.csrf_failure'
LOGGING = {'version': 1, 'disable_existing_loggers': False, 'handlers': {'discard': {'class': 'logging.NullHandler'}}, 'loggers': {'pypdf': {'handlers': ['discard'], 'propagate': False}}}
RESEARCH_TITLE_MAX_LENGTH = max(1, RESEARCH_TITLE_MAX_LENGTH)
RESEARCH_ABSTRACT_MAX_LENGTH = max(1, RESEARCH_ABSTRACT_MAX_LENGTH)
MAX_KEYWORDS = max(1, min(MAX_KEYWORDS, 12))
MAX_KEYWORD_LENGTH = max(1, min(MAX_KEYWORD_LENGTH, 50))

AUTH_THROTTLE_ENABLED = os.environ.get("AUTH_THROTTLE_ENABLED", "0" if DEBUG else "1") == "1"
AUTH_THROTTLE_WINDOW = 600
AUTH_THROTTLE_IP_LIMIT = 120
AUTH_THROTTLE_IDENTITY_LIMIT = 12

# Count multipart file bytes before memory/disk buffering and format decoding.
FILE_UPLOAD_HANDLERS = [
    "guard.uploads.BoundedAggregateUploadHandler",
    "django.core.files.uploadhandler.MemoryFileUploadHandler",
    "django.core.files.uploadhandler.TemporaryFileUploadHandler",
]
DATA_UPLOAD_MAX_NUMBER_FILES = 4
