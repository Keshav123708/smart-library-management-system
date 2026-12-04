"""Occupancy forecasting (report Section 5.4: "predictive occupancy forecasting").

Target: average utilisation (% of in-service seats occupied) of each zone for
each opening hour, built from checked-in booking intervals.

Features per (date, zone, hour):
    hour, weekday, zone, weekend flag, exam-period flag,
    lag_7d   – same zone/hour one week earlier,
    avg_4w   – mean of the same zone/weekday/hour over the previous four weeks.

Model: three scikit-learn HistGradientBoostingRegressors (10th, 50th and 90th
percentile) giving a point forecast and an 80% band. They are fitted on all
but the last two weeks; the second-to-last week calibrates the band (split
conformal: it is widened by the 80th percentile of calibration misses) and
the last week is an untouched test set, compared with a seasonal-average
baseline. The deployed model is then refit on everything. Metrics are
stored in ``ForecastModel`` and shown to admins.
"""
import logging
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone

from .models import Booking, ExamPeriod, ForecastModel, Zone

logger = logging.getLogger('slms.forecast')

HOLDOUT_DAYS = 7
FEATURES = ['hour', 'weekday', 'zone', 'weekend', 'exam', 'lag_7d', 'avg_4w']
CATEGORICAL = [False, True, True, False, False, False, False]
QUANTILES = {'low': 0.1, 'mid': 0.5, 'high': 0.9}


class NotEnoughData(Exception):
    pass


def hours():
    cfg = settings.SLMS
    return list(range(cfg['FORECAST_FIRST_HOUR'], cfg['FORECAST_LAST_HOUR'] + 1))


def _tz():
    return timezone.get_current_timezone()


def _day_start(day):
    return timezone.make_aware(datetime.combine(day, datetime.min.time()), _tz())


def zone_capacity():
    rows = Zone.objects.annotate(n=Count('seats', filter=Q(seats__is_active=True)))
    return {z.code: z.n for z in rows if z.n}


def hourly_utilisation(start_day, end_day, now=None):
    """{(date, zone, hour): utilisation %} for start_day ≤ date ≤ end_day.

    Each checked-in booking contributes the fraction of every hour it overlaps.
    """
    now = now or timezone.now()
    capacity = zone_capacity()
    start, end = _day_start(start_day), _day_start(end_day + timedelta(days=1))
    seat_hours = defaultdict(float)
    rows = (Booking.objects.filter(checked_in_at__isnull=False, checked_in_at__lt=end)
            .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=start))
            .values_list('seat__zone_id', 'checked_in_at', 'ended_at').iterator())
    for zone, begin, finish in rows:
        begin = max(timezone.localtime(begin), start)
        finish = min(timezone.localtime(finish or now), end)
        cursor = begin.replace(minute=0, second=0, microsecond=0)
        while cursor < finish:
            nxt = cursor + timedelta(hours=1)
            overlap = (min(finish, nxt) - max(begin, cursor)).total_seconds()
            if overlap > 0:
                seat_hours[(cursor.date(), zone, cursor.hour)] += overlap / 3600
            cursor = nxt
    result = {}
    day = start_day
    while day <= end_day:
        for zone, cap in capacity.items():
            for hour in hours():
                result[(day, zone, hour)] = min(100.0, 100.0 * seat_hours.get((day, zone, hour), 0.0) / cap)
        day += timedelta(days=1)
    return result


def exam_days(start_day, end_day):
    days = set()
    for period in ExamPeriod.objects.filter(start_date__lte=end_day, end_date__gte=start_day):
        d = max(period.start_date, start_day)
        while d <= min(period.end_date, end_day):
            days.add(d)
            d += timedelta(days=1)
    return days


def _features(day, zone, hour, zone_index, util, exams):
    lag = util.get((day - timedelta(days=7), zone, hour))
    history = [util.get((day - timedelta(days=7 * k), zone, hour)) for k in range(1, 5)]
    history = [v for v in history if v is not None]
    return [hour, day.weekday(), zone_index[zone], int(day.weekday() >= 5), int(day in exams),
            lag if lag is not None else math.nan,
            sum(history) / len(history) if history else math.nan]


def first_data_day():
    first = Booking.objects.filter(checked_in_at__isnull=False).order_by('checked_in_at').values_list(
        'checked_in_at', flat=True).first()
    return timezone.localtime(first).date() if first else None


def build_dataset(today=None):
    today = today or timezone.localdate()
    first = first_data_day()
    if first is None:
        raise NotEnoughData('No check-ins recorded yet.')
    last = today - timedelta(days=1)
    days = (last - first).days + 1
    if days < settings.SLMS['FORECAST_MIN_DAYS']:
        raise NotEnoughData(f'Only {days} day(s) of history; at least '
                            f'{settings.SLMS["FORECAST_MIN_DAYS"]} are needed.')
    util = hourly_utilisation(first, last)
    exams = exam_days(first, last)
    zones = sorted(zone_capacity())
    zone_index = {z: i for i, z in enumerate(zones)}
    rows, targets, keys = [], [], []
    start = first + timedelta(days=7)  # need at least one week of lag
    day = start
    while day <= last:
        for zone in zones:
            for hour in hours():
                rows.append(_features(day, zone, hour, zone_index, util, exams))
                targets.append(util[(day, zone, hour)])
                keys.append((day, zone, hour))
        day += timedelta(days=1)
    return rows, targets, keys, zones, (last - start).days + 1


def _fit(rows, targets):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingRegressor

    X, y = np.asarray(rows, dtype=float), np.asarray(targets, dtype=float)
    models = {}
    for name, q in QUANTILES.items():
        model = HistGradientBoostingRegressor(
            loss='quantile', quantile=q, max_iter=300, learning_rate=0.06, max_leaf_nodes=24,
            min_samples_leaf=12, l2_regularization=0.1, categorical_features=CATEGORICAL,
            random_state=316)
        models[name] = model.fit(X, y)
    return models


def train(today=None):
    """Train, evaluate on the last week, refit on everything, persist. Returns ForecastModel."""
    import joblib
    import numpy as np
    from sklearn.inspection import permutation_importance

    today = today or timezone.localdate()
    rows, targets, keys, zones, train_days = build_dataset(today)
    test_start = today - timedelta(days=HOLDOUT_DAYS)
    calib_start = test_start - timedelta(days=HOLDOUT_DAYS)
    train_idx = [i for i, k in enumerate(keys) if k[0] < calib_start]
    calib_idx = [i for i, k in enumerate(keys) if calib_start <= k[0] < test_start]
    test_idx = [i for i, k in enumerate(keys) if k[0] >= test_start]
    if len(train_idx) < 50 or not calib_idx or not test_idx:
        raise NotEnoughData('Not enough history before the calibration and test weeks.')

    X = np.asarray(rows, dtype=float)
    y = np.asarray(targets, dtype=float)
    models = _fit(X[train_idx], y[train_idx])
    widen = _conformal_margin(models, X[calib_idx], y[calib_idx])
    Xt, yt = X[test_idx], y[test_idx]
    pred = np.clip(models['mid'].predict(Xt), 0, 100)
    low = np.clip(models['low'].predict(Xt) - widen, 0, 100)
    high = np.clip(models['high'].predict(Xt) + widen, 0, 100)
    baseline = Xt[:, FEATURES.index('avg_4w')]
    baseline = np.where(np.isnan(baseline), float(np.mean(y[train_idx])), baseline)

    importance = permutation_importance(models['mid'], Xt, yt, n_repeats=5, random_state=316,
                                        scoring='neg_mean_absolute_error')
    total = float(np.clip(importance.importances_mean, 0, None).sum()) or 1.0
    ranked = {name: round(max(0.0, float(v)) / total, 3)
              for name, v in zip(FEATURES, importance.importances_mean)}

    final = _fit(X, y)  # refit on all data for deployment
    settings.VAR_DIR.joinpath('models').mkdir(parents=True, exist_ok=True)
    stamp = timezone.now().strftime('%Y%m%d-%H%M%S')
    path = settings.VAR_DIR / 'models' / f'forecast-{stamp}.joblib'
    joblib.dump({'models': final, 'zones': zones, 'features': FEATURES, 'widen': widen}, path)

    ForecastModel.objects.filter(is_active=True).update(is_active=False)
    record = ForecastModel.objects.create(
        algorithm='Gradient-boosted quantile regression with conformal band', file_path=str(path),
        training_days=train_days, samples=len(rows), holdout_days=HOLDOUT_DAYS,
        mae_pct=round(float(np.mean(np.abs(pred - yt))), 2),
        baseline_mae_pct=round(float(np.mean(np.abs(baseline - yt))), 2),
        within_10_pct=round(float(np.mean(np.abs(pred - yt) <= 10)) * 100, 1),
        interval_coverage=round(float(np.mean((yt >= low) & (yt <= high))) * 100, 1),
        feature_importance=dict(sorted(ranked.items(), key=lambda kv: -kv[1])),
    )
    _load_bundle.cache_clear()
    logger.info('Forecast model trained: MAE %.1f pts vs baseline %.1f pts', record.mae_pct,
                record.baseline_mae_pct)
    return record


def _conformal_margin(models, X, y, coverage=0.8):
    """Split-conformal widening so the band reaches the target coverage."""
    import numpy as np

    misses = np.maximum(models['low'].predict(X) - y, y - models['high'].predict(X))
    level = min(1.0, coverage * (1 + 1 / len(y)))
    return max(0.0, float(np.quantile(misses, level)))


@lru_cache(maxsize=2)
def _load_bundle(path):
    import joblib

    return joblib.load(path)


def active_model():
    return ForecastModel.objects.filter(is_active=True).first()


def forecast_day(day=None, now=None):
    """Forecast every zone/hour of ``day`` (today … today+6), with actuals for past hours."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    day = day or today
    if day < today - timedelta(days=30) or day > today + timedelta(days=6):
        raise ValueError('Forecasts are available from 30 days ago to 6 days ahead.')

    capacity = zone_capacity()
    zones = sorted(capacity)
    record = active_model()
    bundle = None
    if record and record.file_path:
        try:
            bundle = _load_bundle(record.file_path)
        except (OSError, EOFError, ValueError):
            logger.warning('Forecast model file missing: %s', record.file_path)
            bundle = None

    util = hourly_utilisation(day - timedelta(days=28), min(day, today), now=now)
    exams = exam_days(day, day)
    zone_index = {z: i for i, z in enumerate(bundle['zones'] if bundle else zones)}
    current_hour = timezone.localtime(now).hour if day == today else None

    out_zones = []
    names = dict(Zone.objects.values_list('code', 'name'))
    for zone in zones:
        rows = [_features(day, zone, h, zone_index, util, exams) if zone in zone_index else None
                for h in hours()]
        if bundle and all(rows):
            import numpy as np

            X = np.asarray(rows, dtype=float)
            mid = np.clip(bundle['models']['mid'].predict(X), 0, 100)
            widen = bundle.get('widen', 0.0)
            low = np.clip(bundle['models']['low'].predict(X) - widen, 0, 100)
            high = np.clip(bundle['models']['high'].predict(X) + widen, 0, 100)
            method = 'model'
        else:
            mid = [r[FEATURES.index('avg_4w')] if r and not math.isnan(r[6]) else 0.0 for r in rows]
            low, high, method = mid, mid, 'baseline'
        cap = capacity[zone]
        series = []
        for i, hour in enumerate(hours()):
            past = day < today or (day == today and hour < current_hour)
            point = {
                'hour': hour,
                'predicted_pct': round(float(mid[i]), 1),
                'low_pct': round(float(min(low[i], mid[i])), 1),
                'high_pct': round(float(max(high[i], mid[i])), 1),
                'predicted_seats': round(float(mid[i]) * cap / 100),
                'actual_pct': round(util[(day, zone, hour)], 1) if past else None,
            }
            series.append(point)
        upcoming = [p for p in series if current_hour is None or p['hour'] > current_hour]
        quietest = min(upcoming, key=lambda p: p['predicted_pct']) if upcoming else None
        busiest = max(series, key=lambda p: p['predicted_pct'])
        out_zones.append({'code': zone, 'name': names.get(zone, zone), 'capacity': cap, 'method': method,
                          'hours': series, 'quietest_upcoming': quietest, 'busiest': busiest})

    return {
        'date': day.isoformat(),
        'is_exam_day': day in exams,
        'current_hour': current_hour,
        'model': model_summary(record),
        'zones': out_zones,
    }


def model_summary(record=None):
    record = record if record is not None else active_model()
    if record is None:
        return None
    return {
        'trained_at': record.trained_at.isoformat(), 'algorithm': record.algorithm,
        'training_days': record.training_days, 'samples': record.samples,
        'holdout_days': record.holdout_days, 'mae_pct': record.mae_pct,
        'baseline_mae_pct': record.baseline_mae_pct, 'within_10_pct': record.within_10_pct,
        'interval_coverage': record.interval_coverage,
        'feature_importance': record.feature_importance,
    }


def train_if_due(today=None):
    """Scheduler job: retrain once a day (or now, if no model exists yet)."""
    today = today or timezone.localdate()
    record = active_model()
    if record and timezone.localtime(record.trained_at).date() == today:
        return None
    try:
        return train(today)
    except NotEnoughData as exc:
        logger.info('Forecast not trained: %s', exc)
        return None


def train_if_missing():
    """Scheduler start-up job: train once when no model exists yet."""
    if active_model() is None:
        return train_if_due()
    return None


def parse_day(value):
    if not value:
        return None
    return date.fromisoformat(value)
