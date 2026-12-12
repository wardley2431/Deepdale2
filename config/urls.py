from django.contrib import admin
from django.urls import include, path
from django.db import connection
from django.http import JsonResponse

def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        return JsonResponse({'status': 'healthy'})
    except Exception:
        return JsonResponse({'status': 'unavailable'}, status=503)

urlpatterns = [path('health/', health, name='health'), path('technical-admin/', admin.site.urls), path('accounts/', include('accounts.urls')),
               path('live/', include('live_quiz.urls')),
               path('theory/', include('theory.urls')),
               path('wsg/', include('wsg.urls')),
               path('', include('training.urls'))]
