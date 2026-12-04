from django.core.management.base import BaseCommand

from library.vapid import generate_keys


class Command(BaseCommand):
    help = 'Generate a VAPID key pair for Web Push. Put the output in your .env file.'

    def handle(self, *args, **options):
        keys = generate_keys()
        self.stdout.write(f"VAPID_PUBLIC_KEY={keys['public']}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={keys['private']}")
