from django.db import models
from django.conf import settings

class Event(models.Model):
    STATUS_CHOICES = (('active', 'active'), ('cancelled', 'cancelled'), ('deleted', 'deleted'))
    organizer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='organized_events')
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=255, blank=True, null=True)
    start_time_utc = models.DateTimeField()
    end_time_utc = models.DateTimeField()
    timezone = models.CharField(max_length=64)  # IANA tz name
    is_recurring = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='active')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.title} ({self.organizer})"

class EventParticipant(models.Model):
    STATUS_CHOICES = (('invited', 'invited'), ('accepted', 'accepted'), ('rejected', 'rejected'), ('tentative', 'tentative'))
    ROLE_CHOICES = (('attendee', 'attendee'), ('optional', 'optional'))
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='participants')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    email = models.EmailField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='invited')
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default='attendee')
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    responded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (('event', 'user', 'email'),)

    def __str__(self):
        return f"Participant {self.user or self.email} for {self.event}"


class RecurrenceRule(models.Model):
    event = models.OneToOneField(Event, on_delete=models.CASCADE, related_name='recurrence')
    rrule = models.TextField()   # RFC5545 RRULE textual form
    dtstart = models.DateTimeField()
    until = models.DateTimeField(null=True, blank=True)
    count = models.IntegerField(null=True, blank=True)
    exdates = models.JSONField(default=list, blank=True)

    def __str__(self):
        return f"Recurrence for {self.event_id}: {self.rrule}"


class EventException(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='exceptions')
    original_start_utc = models.DateTimeField()
    is_deleted = models.BooleanField(default=False)
    overridden_start_utc = models.DateTimeField(null=True, blank=True)
    overridden_end_utc = models.DateTimeField(null=True, blank=True)
    overridden_title = models.CharField(max_length=255, null=True, blank=True)
    overridden_description = models.TextField(null=True, blank=True)
    meta = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['event', 'original_start_utc'])]

    def __str__(self):
        return f"Exception for {self.event_id} at {self.original_start_utc}"


class EventOccurrence(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='occurrences')
    start_utc = models.DateTimeField(db_index=True)
    end_utc = models.DateTimeField()
    is_exception = models.BooleanField(default=False)
    original_start_utc = models.DateTimeField(null=True, blank=True)
    recurrence_index = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['start_utc']), models.Index(fields=['event', 'start_utc'])]

    def __str__(self):
        return f"Occurrence {self.event_id} @ {self.start_utc}"
