try:
	# Importing the Celery app here is useful for autodiscovery when running
	# workers. Wrap in try/except so Django management commands (migrate/runserver)
	# can run even if the Celery import fails due to local environment issues.
	from .celery import app as celery_app
except Exception:
	celery_app = None

# expose celery app when available
__all__ = ('celery_app',)

