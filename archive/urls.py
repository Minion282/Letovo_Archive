from django.urls import path
from . import views

app_name = 'archive'
urlpatterns = [
    path('', views.home, name='home'),
    path('about/', views.about, name='about'),
    path('branding/logo/', views.logo, name='logo'),
    path('branding/favicon.svg', views.favicon, name='favicon'),
    path('divisions/<int:pk>/', views.division_detail, name='division_detail'),
    path('catalog/', views.catalog, name='catalog'),
    path('catalog/topics/', views.catalog_topics, name='catalog_topics'),
    path('manage/settings/', views.settings_view, name='settings'),
    path('manage/settings/organization/', views.organization_settings, name='organization_settings'),
    path('manage/settings/divisions/', views.division_settings, name='division_settings'),
    path('manage/settings/divisions/new/', views.division_edit, name='division_create'),
    path('manage/settings/divisions/<int:pk>/', views.division_edit, name='division_edit'),
    path('manage/settings/divisions/<int:pk>/code/', views.division_rotate_code, name='division_rotate_code'),
    path('manage/settings/divisions/<int:pk>/code/view/', views.division_code, name='division_code'),
    path('manage/settings/divisions/<int:pk>/reorder/', views.division_reorder, name='division_reorder'),
    path('manage/settings/divisions/<int:pk>/delete/', views.taxonomy_delete, {'kind': 'division'}, name='division_delete'),
    path('manage/settings/code/', views.rotate_code, name='rotate_code'),
    path('manage/classification/', views.classification, name='classification'),
    path('manage/classification/section/new/', views.section_edit, name='section_create'),
    path('manage/classification/section/<int:pk>/', views.section_edit, name='section_edit'),
    path('manage/classification/section/<int:pk>/titles/', views.section_work_titles, name='section_work_titles'),
    path('manage/classification/section/<int:pk>/delete/', views.taxonomy_delete, {'kind': 'category'}, name='section_delete'),
    path('manage/classification/section/<int:pk>/reorder/', views.section_reorder, name='section_reorder'),
    path('manage/classification/section/<int:pk>/topics/', views.bulk_topics, name='bulk_topics'),
    path('manage/classification/topic/new/', views.topic_edit, name='topic_create'),
    path('manage/classification/topic/<int:pk>/', views.topic_edit, name='topic_edit'),
    path('manage/classification/topic/<int:pk>/delete/', views.taxonomy_delete, {'kind': 'topic'}, name='topic_delete'),
    path('manage/classification/topic/<int:pk>/reorder/', views.topic_reorder, name='topic_reorder'),
]
