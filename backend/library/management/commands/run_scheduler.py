from apscheduler.schedulers.blocking import BlockingScheduler
from django.conf import settings
from django.core.management.base import BaseCommand

from library.scheduler import add_jobs


class Command(BaseCommand):
    help = 'Run the SLMS background scheduler (10-minute QR expiry and automatic seat release).'

    def handle(self, *args, **options):
        scheduler = add_jobs(BlockingScheduler(timezone=settings.TIME_ZONE))
        self.stdout.write(self.style.SUCCESS(
            f"SLMS scheduler running: sweep every {settings.SLMS['SWEEP_INTERVAL_SECONDS']}s, "
            'notification retries every 30s, forecast retrain daily. '
            'Press Ctrl+C to stop.'))
        try:
            scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            self.stdout.write('Scheduler stopped.')
