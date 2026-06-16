from django.test import TestCase
from django.contrib.auth import get_user_model
from ..models import Event, EventParticipant
from django.utils import timezone
from datetime import timedelta

User = get_user_model()

class EventModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='alice', password='pass')

    def test_create_event_and_participant(self):
        start = timezone.now()
        end = start + timedelta(hours=1)
        event = Event.objects.create(organizer=self.user, title='Test', start_time_utc=start, end_time_utc=end, timezone='UTC')
        participant = EventParticipant.objects.create(event=event, email='bob@example.com')
        self.assertEqual(event.participants.count(), 1)
        self.assertEqual(str(event), f"{event.title} ({event.organizer})")
