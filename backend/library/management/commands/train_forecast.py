from django.core.management.base import BaseCommand, CommandError

from library import forecast


class Command(BaseCommand):
    help = 'Train the occupancy forecast model on booking history and report its accuracy.'

    def handle(self, *args, **options):
        try:
            record = forecast.train()
        except forecast.NotEnoughData as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f'Trained {record.algorithm} on {record.training_days} days ({record.samples} zone-hours).'))
        self.stdout.write(
            f'Holdout ({record.holdout_days} days): MAE {record.mae_pct} pts '
            f'(4-week average baseline {record.baseline_mae_pct} pts), '
            f'{record.within_10_pct}% of hours within ±10 pts, '
            f'80% band covered {record.interval_coverage}% of actuals.')
        top = ', '.join(f'{k} {v:.0%}' for k, v in list(record.feature_importance.items())[:4])
        self.stdout.write(f'Most useful features: {top}')
