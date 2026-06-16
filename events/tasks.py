from celery import shared_task
from django.utils import timezone
from datetime import timedelta
from .models import Event, EventOccurrence
from .recurrence import expand_rrule
import time
from django.db import transaction

try:
    from event_management_project.metrics import precompute_tasks_started, precompute_tasks_completed, precompute_tasks_failed, precompute_duration_seconds, precompute_created_counter
except Exception:
    precompute_tasks_started = precompute_tasks_completed = precompute_tasks_failed = None
    precompute_duration_seconds = None
    precompute_created_counter = None


def _precompute_for_event(event, now, window_end):
    # Only process recurring events
    if not event.is_recurring or not hasattr(event, 'recurrence'):
        return {'status': 'skipped', 'reason': 'not recurring'}

    # delete existing occurrences in window for this event
    EventOccurrence.objects.filter(event=event, start_utc__gte=now, start_utc__lte=window_end).delete()

    # expand recurrence rule
    rr = event.recurrence
    occ_starts = expand_rrule(rr.rrule, rr.dtstart, event.timezone, now, window_end)

    objs = []
    duration = event.end_time_utc - event.start_time_utc
    for idx, start in enumerate(occ_starts):
        end = start + duration
        objs.append(EventOccurrence(event=event, start_utc=start, end_utc=end, is_exception=False, recurrence_index=idx, original_start_utc=None))

    if objs:
        EventOccurrence.objects.bulk_create(objs)
    return {'status': 'ok', 'created': len(objs)}


@shared_task(bind=True)
def precompute_occurrences(self, event_id, months=12):
    if precompute_tasks_started:
        precompute_tasks_started.inc()
    start_time = time.time()
    try:
        event = Event.objects.get(pk=event_id)
    except Event.DoesNotExist:
        if precompute_tasks_failed:
            precompute_tasks_failed.inc()
        return {'status': 'not_found'}

    now = timezone.now()
    window_end = now + timedelta(days=30 * months)

    try:
        with transaction.atomic():
            res = _precompute_for_event(event, now, window_end)
        if precompute_tasks_completed and precompute_duration_seconds:
            precompute_tasks_completed.inc()
            precompute_duration_seconds.observe(time.time() - start_time)
        if precompute_created_counter and res.get('created'):
            precompute_created_counter.inc(res.get('created'))
        return res
    except Exception as e:
        if precompute_tasks_failed:
            precompute_tasks_failed.inc()
        raise


@shared_task(bind=True)
def precompute_occurrences_batch(self, event_ids, months=12):
    """Batch precompute for a list of event ids."""
    results = {}
    now = timezone.now()
    window_end = now + timedelta(days=30 * months)
    for eid in event_ids:
        try:
            event = Event.objects.get(pk=eid)
        except Event.DoesNotExist:
            results[eid] = {'status': 'not_found'}
            continue
        try:
            with transaction.atomic():
                res = _precompute_for_event(event, now, window_end)
            results[eid] = res
        except Exception as e:
            results[eid] = {'status': 'error', 'error': str(e)}
    return results
