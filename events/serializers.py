from rest_framework import serializers
from .models import Event, EventParticipant
from django.contrib.auth import get_user_model

User = get_user_model()

class EventParticipantSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventParticipant
        fields = ['id', 'user', 'email', 'status', 'role', 'invited_by', 'responded_at']

class EventSerializer(serializers.ModelSerializer):
    participants = EventParticipantSerializer(many=True, required=False)
    organizer = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = Event
        fields = ['id', 'organizer', 'title', 'description', 'location', 'start_time_utc', 'end_time_utc', 'timezone', 'is_recurring', 'status', 'participants']

    def create(self, validated_data):
        # Organizer is set in the view's perform_create
        validated_data.pop('participants', None)
        return Event.objects.create(**validated_data)

    def update(self, instance, validated_data):
        participants_data = validated_data.pop('participants', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        # participants are handled in the view (simpler to manage invited_by and diffs there)
        return instance


class RecurrenceRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = getattr(__import__('events.models', fromlist=['RecurrenceRule']), 'RecurrenceRule')
        fields = ['id', 'rrule', 'dtstart', 'until', 'count', 'exdates']


class EventExceptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = getattr(__import__('events.models', fromlist=['EventException']), 'EventException')
        fields = ['id', 'event', 'original_start_utc', 'is_deleted', 'overridden_start_utc', 'overridden_end_utc', 'overridden_title', 'overridden_description', 'meta', 'created_by', 'created_at']
