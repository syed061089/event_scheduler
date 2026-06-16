from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from . import metrics
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('events.urls')),
    # OpenAPI schema and docs
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
    path('metrics/', metrics.metrics_view),
    # Redirect root URL to the API docs (useful during development)
    path('', RedirectView.as_view(pattern_name='swagger-ui', permanent=False)),
]
