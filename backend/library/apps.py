import os
import sys

from django.apps import AppConfig
from django.conf import settings


class LibraryConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'library'
    verbose_name = 'Library — seats, bookings & scans'

    def ready(self):
        # Development convenience: run the expiry job inside `runserver`'s
        # reloaded child process only (avoids starting it twice).
        if (settings.SLMS.get('RUN_SCHEDULER_IN_PROCESS')
                and 'runserver' in sys.argv and os.environ.get('RUN_MAIN') == 'true'):
            from .scheduler import start_background

            start_background()
