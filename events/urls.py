from rest_framework.routers import DefaultRouter
from .views import EventViewSet, EventParticipantViewSet
from django.urls import path, include

router = DefaultRouter()
router.register('events', EventViewSet, basename='event')
router.register('participants', EventParticipantViewSet, basename='participant')

urlpatterns = [
    path('', include(router.urls)),
]
