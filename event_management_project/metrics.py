from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from django.http import HttpResponse

# Metrics for precompute tasks
precompute_tasks_started = Counter('precompute_tasks_started_total', 'Number of precompute tasks started')
precompute_tasks_completed = Counter('precompute_tasks_completed_total', 'Number of precompute tasks completed')
precompute_tasks_failed = Counter('precompute_tasks_failed_total', 'Number of precompute tasks failed')
precompute_duration_seconds = Histogram('precompute_duration_seconds', 'Duration of precompute tasks in seconds')
precompute_created_counter = Counter('precompute_created_occurrences_total', 'Number of occurrences created by precompute tasks')


def metrics_view(request):
    data = generate_latest()
    return HttpResponse(data, content_type=CONTENT_TYPE_LATEST)
