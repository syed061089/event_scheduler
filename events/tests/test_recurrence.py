from django.test import TestCase
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import datetime, timedelta
from ..models import Event, RecurrenceRule
from ..recurrence import expand_rrule

User = get_user_model()

class RecurrenceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='alice2', password='pass')

    def test_weekly_recurrence_expansion(self):
        # Event weekly on Monday at 10:00 in America/Los_Angeles
        tzname = 'America/Los_Angeles'
        local_start = datetime(2026, 6, 14, 10, 0, 0)  # June 14, 2026 is a Sunday; we'll use next day
        event = Event.objects.create(organizer=self.user, title='Weekly', start_time_utc=timezone.now(), end_time_utc=timezone.now()+timedelta(hours=1), timezone=tzname, is_recurring=True)
        rr = RecurrenceRule.objects.create(event=event, rrule='FREQ=WEEKLY;BYDAY=MO;INTERVAL=1', dtstart=local_start)

        start_range = timezone.now()
        end_range = start_range + timedelta(days=30)
        occs = expand_rrule(rr.rrule, rr.dtstart, event.timezone, start_range, end_range)
        # at least one occurrence expected within 30 days
        self.assertTrue(len(occs) >= 1)
