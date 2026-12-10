from django.db import OperationalError, ProgrammingError
from .models import ArchiveSettings, Division


def site_context(request):
    try:
        config = ArchiveSettings.objects.filter(pk=1).first()
        unread = 0
        if request.user.is_authenticated:
            from research.models import Notification
            unread = Notification.objects.filter(user=request.user, read_at__isnull=True).count()
        from accounts.scope import accessible_divisions, get_active_division
        from accounts.models import User
        curator = User.objects.filter(role='CURATOR', is_active=True).only('full_name', 'email').first()
        return {'archive_settings': config, 'unread_notifications_count': unread,
                'curator_contact': curator,
                'navigation_divisions': Division.objects.filter(is_deleted=False),
                'active_division': get_active_division(request),
                'current_division': Division.objects.filter(pk=request.resolver_match.kwargs.get('pk'), is_deleted=False).first() if request.resolver_match and request.resolver_match.app_name == 'archive' and request.resolver_match.url_name == 'division_detail' else None,
                'user_divisions': accessible_divisions(request.user) if request.user.is_authenticated else Division.objects.none()}
    except (OperationalError, ProgrammingError):
        return {'archive_settings': None, 'unread_notifications_count': 0}
