from .settings import *
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
DATABASES['default']['TEST'] = {'NAME': os.environ.get('TEST_DATABASE_NAME','test_ivr')}

# Older workflow fixtures predate mandatory card covers; dedicated V1.8 tests enable this policy.
REQUIRE_CARD_IMAGE = False
