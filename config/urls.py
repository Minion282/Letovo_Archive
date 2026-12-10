from django.urls import include, path
from django.http import JsonResponse
urlpatterns = [path('health/', lambda request: JsonResponse({'status':'ok'}), name='health'),path('accounts/', include('accounts.urls')),path('research/', include('research.urls')),path('', include('archive.urls'))]
