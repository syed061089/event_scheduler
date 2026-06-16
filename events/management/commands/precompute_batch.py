from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta
from events.models import Event
from events.tasks import precompute_occurrences_batch

class Command(BaseCommand):
    help = 'Enqueue batch precompute for events updated in the last N days'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=7, help='Lookback days for updated events')
        parser.add_argument('--chunk-size', type=int, default=50, help='Number of events per batch task')

    def handle(self, *args, **options):
        days = options['days']
        chunk_size = options['chunk_size']
        cutoff = timezone.now() - timedelta(days=days)
        qs = Event.objects.filter(updated_at__gte=cutoff)
        ids = list(qs.values_list('id', flat=True))
        total = len(ids)
        self.stdout.write(f'Found {total} events updated in last {days} days')
        # chunk and enqueue
        for i in range(0, total, chunk_size):
            chunk = ids[i:i+chunk_size]
            precompute_occurrences_batch.delay(chunk)
            self.stdout.write(f'Enqueued batch for {len(chunk)} events')
        self.stdout.write('Done')
