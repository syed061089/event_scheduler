from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0002_recurrence'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='event',
            index=models.Index(fields=['organizer'], name='events_event_organizer_idx'),
        ),
        migrations.AddIndex(
            model_name='event',
            index=models.Index(fields=['start_time_utc'], name='events_event_start_idx'),
        ),
        migrations.AddIndex(
            model_name='event',
            index=models.Index(fields=['organizer', 'start_time_utc'], name='events_event_org_start_idx'),
        ),
        migrations.AddIndex(
            model_name='eventparticipant',
            index=models.Index(fields=['user'], name='events_participant_user_idx'),
        ),
    ]
