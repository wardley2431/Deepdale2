from django.urls import path
from . import views

app_name = 'wsg'
urlpatterns = [
    path('', views.home, name='home'),
    path('generate/', views.generate, name='generate'),
    path('captures/<uuid:pk>/review/', views.review_capture, name='review_capture'),
    path('captures/<uuid:pk>/<str:kind>/', views.artifact_download, name='artifact_download'),
    path('tasks/<int:task_id>/<str:kind>/', views.task_download, name='task_download'),
    path('mappings/', views.mappings, name='mappings'),
    path('mappings/<str:mode>/', views.mappings, name='mapping_edit'),
]
