from rest_framework import viewsets, permissions, status
from .models import Event, EventParticipant
from .serializers import EventSerializer, EventParticipantSerializer
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Q
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from .serializers import RecurrenceRuleSerializer, EventExceptionSerializer
from .models import RecurrenceRule, EventException, EventOccurrence
from . import services
from .tasks import precompute_occurrences
from .cache_utils import get_calendar_cache, set_calendar_cache, invalidate_calendar_cache_for_user


class IsOrganizerOrReadOnly(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        return obj.organizer == request.user


class EventViewSet(viewsets.ModelViewSet):
    queryset = Event.objects.all().order_by('-start_time_utc')
    serializer_class = EventSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly, IsOrganizerOrReadOnly]
    def get_queryset(self):
        user = self.request.user
        if user.is_anonymous:
            return Event.objects.filter(is_recurring=False, status='active')
        # show events user organized or is a participant of
        qs = Event.objects.filter(Q(organizer=user) | Q(participants__user=user)).distinct()
        # filtering by query params: start, end, organizer_id
        start = self.request.query_params.get('start')
        end = self.request.query_params.get('end')
        organizer_id = self.request.query_params.get('organizer')
        participant_id = self.request.query_params.get('participant')
        if organizer_id:
            qs = qs.filter(organizer_id=organizer_id)
        if participant_id:
            qs = qs.filter(participants__user_id=participant_id)
        if start:
            try:
                sdt = parse_datetime(start)
                if sdt:
                    qs = qs.filter(end_time_utc__gte=sdt)
            except Exception:
                pass
        if end:
            try:
                edt = parse_datetime(end)
                if edt:
                    qs = qs.filter(start_time_utc__lte=edt)
            except Exception:
                pass
        return qs

    def list(self, request, *args, **kwargs):
        # Cached calendar view per user+range
        user = request.user
        start = request.query_params.get('start')
        end = request.query_params.get('end')
        tz = request.query_params.get('tz')
        if not user.is_anonymous:
            cached = get_calendar_cache(user.id, start, end, tz)
            if cached is not None:
                return Response(cached)

        resp = super().list(request, *args, **kwargs)
        if not user.is_anonymous:
            try:
                set_calendar_cache(user.id, start, end, tz, resp.data)
            except Exception:
                pass
        return resp

    def perform_create(self, serializer):
        organizer = self.request.user
        event = serializer.save(organizer=organizer)
        participants = self.request.data.get('participants') or []
        for p in participants:
            user = p.get('user') if isinstance(p, dict) else None
            email = p.get('email') if isinstance(p, dict) else None
            EventParticipant.objects.create(event=event, user_id=user, email=email, status=p.get('status', 'invited'), role=p.get('role', 'attendee'), invited_by=organizer)

        recurrence = self.request.data.get('recurrence')
        if recurrence:
            rr_serializer = RecurrenceRuleSerializer(data=recurrence)
            rr_serializer.is_valid(raise_exception=True)
            RecurrenceRule.objects.create(event=event, **rr_serializer.validated_data)
            precompute_occurrences.delay(event.id)

        # invalidate caches
        try:
            invalidate_calendar_cache_for_user(organizer.id)
            for p in event.participants.all():
                if p.user_id:
                    invalidate_calendar_cache_for_user(p.user_id)
        except Exception:
            pass

    def perform_update(self, serializer):
        event = serializer.save()
        participants = self.request.data.get('participants', None)
        if participants is not None:
            event.participants.all().delete()
            for p in participants:
                user = p.get('user') if isinstance(p, dict) else None
                email = p.get('email') if isinstance(p, dict) else None
                EventParticipant.objects.create(event=event, user_id=user, email=email, status=p.get('status', 'invited'), role=p.get('role', 'attendee'), invited_by=self.request.user)

        # handle recurrence edit scopes
        scope = self.request.query_params.get('scope')
        if scope == 'all':
            recurrence = self.request.data.get('recurrence')
            if recurrence:
                rr_serializer = RecurrenceRuleSerializer(data=recurrence)
                rr_serializer.is_valid(raise_exception=True)
                RecurrenceRule.objects.update_or_create(event=event, defaults=rr_serializer.validated_data)
                precompute_occurrences.delay(event.id)
        elif scope == 'single':
            occ_start = self.request.query_params.get('occurrence_start')
            if occ_start:
                dt = parse_datetime(occ_start)
                exception_data = {'event': event.id, 'original_start_utc': dt}
                for f in ['overridden_start_utc', 'overridden_end_utc', 'overridden_title', 'overridden_description', 'is_deleted']:
                    if f in self.request.data:
                        exception_data[f] = self.request.data.get(f)
                exception_data['created_by'] = self.request.user.id
                ex_serializer = EventExceptionSerializer(data=exception_data)
                ex_serializer.is_valid(raise_exception=True)
                ex = ex_serializer.save()
                EventOccurrence.objects.filter(event=event, start_utc=dt).delete()
                precompute_occurrences.delay(event.id)
        elif scope == 'future':
            effective_from = self.request.query_params.get('effective_from')
            if effective_from:
                ef_dt = parse_datetime(effective_from)
                new_event = services.split_series(event, ef_dt, self.request.data, self.request.user)
                precompute_occurrences.delay(event.id)
                precompute_occurrences.delay(new_event.id)

        # invalidate caches for organizer and participants
        try:
            invalidate_calendar_cache_for_user(event.organizer_id)
            for p in event.participants.all():
                if p.user_id:
                    invalidate_calendar_cache_for_user(p.user_id)
        except Exception:
            pass

    def perform_destroy(self, instance):
        org_id = instance.organizer_id
        instance.delete()
        try:
            invalidate_calendar_cache_for_user(org_id)
        except Exception:
            pass


class EventParticipantViewSet(viewsets.ModelViewSet):
    queryset = EventParticipant.objects.all()
    serializer_class = EventParticipantSerializer
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def get_queryset(self):
        user = self.request.user
        if user.is_anonymous:
            return EventParticipant.objects.none()
        return EventParticipant.objects.filter(user=user)

    @action(detail=False, methods=['post'], permission_classes=[permissions.AllowAny])
    def recurrence_preview(self, request):
        """Preview occurrences for a recurrence rule without saving.

        Body params:
        - rrule (string): RRULE text (required)
        - dtstart (ISO datetime, optional): start datetime in the event timezone; if omitted use now
        - timezone (IANA tz string, required)
        - max (int, optional): max occurrences to return (default 10, cap 100)
        """
        data = request.data
        rrule_text = data.get('rrule')
        timezone_str = data.get('timezone')
        dtstart = data.get('dtstart')
        max_n = int(data.get('max', 10))
        max_n = min(max_n, 100)

        if not rrule_text or not timezone_str:
            return Response({'detail': 'rrule and timezone are required'}, status=status.HTTP_400_BAD_REQUEST)

        # basic protection against very large rules
        if len(rrule_text) > 2000:
            return Response({'detail': 'rrule too long'}, status=status.HTTP_400_BAD_REQUEST)

        from django.utils.dateparse import parse_datetime
        import pytz
        now = timezone.now()

        if dtstart:
            dt = parse_datetime(dtstart)
            if dt is None:
                return Response({'detail': 'invalid dtstart'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            dt = now

        # choose a reasonable window to generate occurrences then slice to max_n
        from datetime import timedelta
        window_end = now + timedelta(days=365)  # generate up to 1 year, then cap

        try:
            from events.recurrence import expand_rrule
            occs = expand_rrule(rrule_text, dt, timezone_str, now, window_end)
            # return ISO formatted UTC datetimes up to max_n
            result = [o.astimezone(pytz.UTC).isoformat() for o in occs[:max_n]]
            return Response({'occurrences': result})
        except Exception as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
