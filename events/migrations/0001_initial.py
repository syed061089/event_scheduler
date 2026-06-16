# Generated manually: initial migration for Event and EventParticipant
from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings

class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Event',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=255)),
                ('description', models.TextField(blank=True)),
                ('location', models.CharField(blank=True, max_length=255, null=True)),
                ('start_time_utc', models.DateTimeField()),
                ('end_time_utc', models.DateTimeField()),
                ('timezone', models.CharField(max_length=64)),
                ('is_recurring', models.BooleanField(default=False)),
                ('status', models.CharField(choices=[('active','active'),('cancelled','cancelled'),('deleted','deleted')], default='active', max_length=16)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('organizer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='organized_events', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='EventParticipant',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.EmailField(max_length=254, null=True, blank=True)),
                ('status', models.CharField(choices=[('invited','invited'),('accepted','accepted'),('rejected','rejected'),('tentative','tentative')], default='invited', max_length=16)),
                ('role', models.CharField(choices=[('attendee','attendee'),('optional','optional')], default='attendee', max_length=16)),
                ('responded_at', models.DateTimeField(null=True, blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='participants', to='events.event')),
                ('invited_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('user', models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL, blank=True)),
            ],
            options={
                'unique_together': {('event','user','email')},
            },
        ),
    ]
