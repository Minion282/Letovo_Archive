from django.urls import path
from . import views
app_name = 'accounts'
urlpatterns = [
    path('setup/', views.curator_register, name='curator_register'),
    path('register/', views.register_choice, name='register_choice'),
    path('register/connect/', views.connect_choice, name='connect_choice'),
    path('register/connect/<str:role>/', views.connect, name='connect'),
    path('register/<str:role>/', views.register, name='register'),
    path('login/', views.AccountLoginView.as_view(), name='login'),
    path('logout/', views.AccountLogoutView.as_view(), name='logout'),
    path('password/', views.AccountPasswordChangeView.as_view(), name='password_change'),
    path('divisions/', views.choose_division, name='choose_division'),
    path('divisions/join/', views.join_division, name='join_division'),
    path('profile/', views.profile, name='profile'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('divisions/<int:division_id>/moderator-request/', views.moderator_request, name='moderator_request'),
    path('users/', views.users, name='users'),
    path('users/moderators/reset/', views.moderator_reset, name='moderator_reset'),
    path('users/<int:pk>/', views.user_detail, name='user_detail'),
    path('users/<int:pk>/application/', views.application, name='application'),
    path('users/<int:pk>/assignment/', views.assignment, name='assignment'),
    path('users/<int:pk>/active/confirm/', views.active_confirmation, name='active_confirmation'),
    path('users/<int:pk>/active/', views.toggle_active, name='toggle_active'),
]
