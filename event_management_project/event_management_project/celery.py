from __future__ import annotations

import os

from celery import Celery


# Standard Celery application for this Django project. Keep this file
# package-local (inside the Django project package) so celery can be
# imported as 'event_management_project.celery' while management commands run.
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'event_management_project.settings')

app = Celery('event_management_project')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()
