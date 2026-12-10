"""Shared, bounded authentication throttling; proxy headers never identify clients."""
import hashlib
import hmac
import time
from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from .models import AuthBucket


@transaction.atomic
def consume(key, window, limit):
    AuthBucket.objects.get_or_create(key=key, defaults={'window': window})
    bucket = AuthBucket.objects.select_for_update().get(key=key)
    if bucket.window != window:
        bucket.window, bucket.attempts = window, 0
    if bucket.attempts >= limit:
        return False
    bucket.attempts += 1
    bucket.save(update_fields=['window', 'attempts'])
    return True


class AuthThrottleMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        enabled = getattr(settings, 'AUTH_THROTTLE_ENABLED', True)
        guarded = request.path.startswith(('/accounts/login/', '/accounts/setup/', '/accounts/register/', '/accounts/registration-plan/', '/accounts/divisions/join/'))
        if enabled and guarded and request.method == 'POST':
            seconds = settings.AUTH_THROTTLE_WINDOW
            now = int(time.time())
            window = now // seconds
            ip = request.META.get('REMOTE_ADDR', '')[:128]
            identity = str(request.POST.get('username') or request.POST.get('email') or '')[:254].strip().casefold()
            def digest(value):
                return hmac.new(settings.SECRET_KEY.encode(), ('auth-throttle-v1:' + value).encode(), hashlib.sha256).hexdigest()
            allowed = consume(digest('ip:' + ip), window, settings.AUTH_THROTTLE_IP_LIMIT)
            if allowed and identity:
                allowed = consume(digest('identity:' + ip + ':' + identity), window, settings.AUTH_THROTTLE_IDENTITY_LIMIT)
            # Expired windows cannot accumulate indefinitely under rotating clients.
            AuthBucket.objects.filter(window__lt=window - 1).delete()
            if not allowed:
                response = HttpResponse('Слишком много попыток. Подождите несколько минут и повторите запрос.', status=429, content_type='text/plain; charset=utf-8')
                response['Retry-After'] = str(seconds - now % seconds)
                response['Cache-Control'] = 'no-store'
                return response
        return self.get_response(request)
