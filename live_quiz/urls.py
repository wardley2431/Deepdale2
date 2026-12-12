from django.urls import path

from . import views

app_name = 'live_quiz'

urlpatterns = [
    path('', views.launch, name='launch'),
    path('host/', views.host_page, name='host'),
    path('trainee/', views.trainee_page, name='trainee'),
    path('api/', views.api_root, name='api_root'),
    path('api/quizzes', views.quizzes, name='quizzes'),
    path('api/quizzes/<str:quiz_id>', views.quiz_detail, name='quiz_detail'),
    path('api/sessions', views.sessions, name='sessions'),
    path('api/sessions/pin/<str:pin>', views.session_pin, name='pin'),
    path('api/sessions/<str:session_id>', views.session_detail, name='session_detail'),
    path('api/sessions/<str:session_id>/<str:action>', views.session_action, name='session_action'),
    path('api/join', views.join, name='join'),
]
