"""Migration: add recurrence models

"""
from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings


class Migration(migrations.Migration):

    dependencies = [
        ('events', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='RecurrenceRule',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('rrule', models.TextField()),
                ('dtstart', models.DateTimeField()),
                ('until', models.DateTimeField(blank=True, null=True)),
                ('count', models.IntegerField(blank=True, null=True)),
                ('exdates', models.JSONField(default=list, blank=True)),
                ('event', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='recurrence', to='events.event')),
            ],
        ),
        migrations.CreateModel(
            name='EventException',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('original_start_utc', models.DateTimeField()),
                ('is_deleted', models.BooleanField(default=False)),
                ('overridden_start_utc', models.DateTimeField(blank=True, null=True)),
                ('overridden_end_utc', models.DateTimeField(blank=True, null=True)),
                ('overridden_title', models.CharField(blank=True, max_length=255, null=True)),
                ('overridden_description', models.TextField(blank=True, null=True)),
                ('meta', models.JSONField(default=dict, blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('created_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='exceptions', to='events.event')),
            ],
        ),
        migrations.CreateModel(
            name='EventOccurrence',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('start_utc', models.DateTimeField(db_index=True)),
                ('end_utc', models.DateTimeField()),
                ('is_exception', models.BooleanField(default=False)),
                ('original_start_utc', models.DateTimeField(blank=True, null=True)),
                ('recurrence_index', models.IntegerField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='occurrences', to='events.event')),
            ],
        ),
        migrations.AddIndex(
            model_name='eventexception',
            index=models.Index(fields=['event', 'original_start_utc'], name='events_excep_event_orig_1a2b3c_idx'),
        ),
        migrations.AddIndex(
            model_name='eventoccurrence',
            index=models.Index(fields=['start_utc'], name='events_occ_start_1a2b3c_idx'),
        ),
        migrations.AddIndex(
            model_name='eventoccurrence',
            index=models.Index(fields=['event', 'start_utc'], name='events_occ_event_start_1a2b3c_idx'),
        ),
    ]
