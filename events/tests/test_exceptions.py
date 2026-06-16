from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import datetime, timedelta
from ..models import Event, RecurrenceRule, EventException
from ..services import split_series

User = get_user_model()


class ExceptionAndSplitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='charlie', password='pass')
        tzname = 'UTC'
        start = timezone.now()
        end = start + timedelta(hours=1)
        self.event = Event.objects.create(organizer=self.user, title='Series', start_time_utc=start, end_time_utc=end, timezone=tzname, is_recurring=True)
        self.rr = RecurrenceRule.objects.create(event=self.event, rrule='FREQ=DAILY;INTERVAL=1', dtstart=start)

    def test_create_single_exception(self):
        occ = timezone.now() + timedelta(days=2)
        ex = EventException.objects.create(event=self.event, original_start_utc=occ, is_deleted=True, created_by=self.user)
        self.assertTrue(EventException.objects.filter(event=self.event, original_start_utc=occ).exists())

    def test_split_series(self):
        effective_from = timezone.now() + timedelta(days=10)
        new_event = split_series(self.event, effective_from, {}, self.user)
        self.assertNotEqual(new_event.id, self.event.id)
        # original recurrence until should be set
        self.event.recurrence.refresh_from_db()
        self.assertIsNotNone(self.event.recurrence.until)