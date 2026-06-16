from django.utils import timezone
from datetime import timedelta
from .models import Event, RecurrenceRule, EventParticipant
from django.db import transaction


def split_series(event: Event, effective_from, new_data: dict, user):
    """
    Split a recurring series at effective_from (datetime).
    - Update the original event's recurrence.until to the moment before effective_from
    - Create a new Event starting at effective_from with a new RecurrenceRule using new_data['recurrence'] if provided, otherwise copy the original rule but with dtstart=effective_from
    - Copy participants
    Returns the new Event
    """
    with transaction.atomic():
        if not hasattr(event, 'recurrence'):
            raise ValueError('Event is not recurring')
        old_rr = event.recurrence
        # set UNTIL on old recurrence to just before effective_from
        # subtract 1 second to avoid including the effective_from occurrence
        until_dt = effective_from - timedelta(seconds=1)
        old_rr.until = until_dt
        old_rr.save()

        # create new event
        new_event = Event.objects.create(
            organizer=event.organizer,
            title=new_data.get('title', event.title),
            description=new_data.get('description', event.description),
            location=new_data.get('location', event.location),
            start_time_utc=new_data.get('start_time_utc', event.start_time_utc),
            end_time_utc=new_data.get('end_time_utc', event.end_time_utc),
            timezone=new_data.get('timezone', event.timezone),
            is_recurring=True,
            status=new_data.get('status', event.status),
        )

        # recurrence for new event
        recurrence = new_data.get('recurrence')
        if recurrence:
            RecurrenceRule.objects.create(event=new_event, **recurrence)
        else:
            # copy old rrule but set dtstart to effective_from
            RecurrenceRule.objects.create(event=new_event, rrule=old_rr.rrule, dtstart=effective_from, until=old_rr.until, count=old_rr.count, exdates=old_rr.exdates)

        # copy participants
        participants = event.participants.all()
        for p in participants:
            EventParticipant.objects.create(event=new_event, user=p.user, email=p.email, status=p.status, role=p.role, invited_by=user)

        return new_event
