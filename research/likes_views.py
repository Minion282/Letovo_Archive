import json

from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.http import require_POST

from .likes import set_work_like


def reply(payload, *, status=200):
    response = JsonResponse(payload, status=status)
    response['Cache-Control'] = 'private, no-store, max-age=0'
    return response


@require_POST
def work_like(request, pk):
    if not request.user.is_authenticated:
        return reply({'error': 'Войдите, чтобы поставить лайк.', 'login_url': reverse('accounts:login') + '?next=' + reverse('research:public_detail', args=[pk])}, status=401)
    try:
        if request.content_type != 'application/json' or len(request.body) > 256:
            raise ValueError
        payload = json.loads(request.body)
        if not isinstance(payload, dict) or set(payload) != {'liked'} or type(payload['liked']) is not bool:
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return reply({'error': 'Некорректный запрос. Обновите страницу и попробуйте снова.'}, status=400)
    try:
        result = set_work_like(request.user, pk, payload['liked'])
    except PermissionDenied:
        return reply({'error': 'Учётная запись недоступна. Войдите снова.'}, status=403)
    return reply(result)

