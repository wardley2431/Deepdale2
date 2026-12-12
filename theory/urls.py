from django.urls import path
from . import views

app_name = 'theory'
urlpatterns = [
    path('', views.home, name='home'),
    path('questions/', views.question_list, name='question_list'),
    path('questions/create/', views.question_edit, name='question_create'),
    path('questions/<int:pk>/edit/', views.question_edit, name='question_edit'),
    path('tests/', views.test_list, name='test_list'),
    path('tests/create/', views.test_edit, name='test_create'),
    path('tests/<int:pk>/edit/', views.test_edit, name='test_edit'),
    path('assign/', views.assignment_create, name='assignment_create'),
    path('assignments/<int:pk>/', views.assignment_detail, name='assignment_detail'),
    path('assignments/<int:pk>/availability/', views.assignment_active, name='assignment_active'),
    path('assignments/<int:pk>/start/', views.attempt_start, name='attempt_start'),
    path('assignments/<int:pk>/release/', views.release, name='release'),
    path('attempts/', views.attempt_list, name='attempt_list'),
    path('attempts/<int:pk>/', views.attempt_detail, name='attempt_detail'),
    path('attempts/<int:pk>/edit/', views.attempt_edit, name='attempt_edit'),
    path('attempts/<int:pk>/submit/', views.attempt_submit, name='attempt_submit'),
]
