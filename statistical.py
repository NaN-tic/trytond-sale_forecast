"""Non-negative demand forecasts from closed, equally spaced periods."""
from math import ceil, sqrt
from statistics import median


def project(samples, horizon, period, validation=6):
    """Choose a model by rolling one-step error, then refit for the horizon."""
    def winters(seq, count):
        level = sum(seq[:period]) / period
        trend = (sum(seq[period:2 * period]) / period - level) / period
        seasonal = [q - level for q in seq[:period]]
        for i in range(period, len(seq)):
            j = i % period
            before = level
            level = .3 * (seq[i] - seasonal[j]) + .7 * (level + trend)
            trend = .1 * (level - before) + .9 * trend
            seasonal[j] = .2 * (seq[i] - level) + .8 * seasonal[j]
        return [max(0, level + trend * (i + 1) + seasonal[(len(seq) + i) % period])
            for i in range(count)]

    def arima(seq, count):
        # ARIMA(1,1,0) without drift. Bound the autoregressive coefficient.
        diffs = [b - a for a, b in zip(seq, seq[1:])]
        total = sum(d * d for d in diffs[:-1])
        rho = sum(a * b for a, b in zip(diffs, diffs[1:])) / total if total else 0
        rho = max(-.98, min(.98, rho))
        level, delta = seq[-1], diffs[-1]
        result = []
        for _ in range(count):
            delta *= rho
            level += delta
            result.append(max(0, level))
        return result

    def intermittent(seq, count, tsb=False):
        first = next((i for i, x in enumerate(seq) if x), None)
        if first is None:
            return [0.] * count
        size, interval, last = seq[first], first + 1, first
        probability = 1 / interval
        for i in range(first + 1, len(seq)):
            probability += .2 * (bool(seq[i]) - probability)
            if seq[i]:
                size += .2 * (seq[i] - size)
                interval += .2 * (i - last - interval)
                last = i
        return [size * (probability if tsb else 1 / interval)] * count

    def robust(seq, count):
        window = seq[-12:]
        center = median(window)
        deviation = median(abs(q - center) for q in window)
        ceiling = center + max(4.5 * deviation, center)
        return [sum(min(q, ceiling) for q in window) / len(window)] * count

    samples = [max(0., float(x)) for x in samples]
    if len(samples) < validation + 6:
        raise ValueError('Insufficient periods')
    models = {
        'mean': lambda seq, n: [sum(seq[-3:]) / 3] * n,
        'median': lambda seq, n: [median(seq[-6:])] * n,
        'ARIMA(1,1,0)': arima,
        }
    first = len(samples) - validation
    if samples[:first].count(0) >= first / 3:
        models['Croston'] = intermittent
        models['TSB'] = lambda seq, n: intermittent(seq, n, True)
    elif median(samples[:first]) > 0:
        models['Robust'] = robust
    # Flag exceptional peaks using only the preceding observations.
    peaks = []
    for i in range(12, len(samples)):
        window = samples[i - 12:i]
        center = median(window)
        if center and samples[i] > center + max(center, 4.5 * median(
                abs(x - center) for x in window)):
            peaks.append(i)
    if first >= period:
        models['season'] = lambda seq, n: [seq[-period + i % period] for i in range(n)]
    if first >= period * 2:
        models['Holt-Winters'] = winters
    # Hold the last four periods out of both fitting and model selection
    # for the independent score. Refit the operational model afterwards.
    audit = {}
    if first >= 10 and validation >= 6:
        cutoff = len(samples) - 4
        winner = min(models, key=lambda k: sum(abs(
            models[k](samples[:i], 1)[0] - samples[i])
            for i in range(first, cutoff)))
        predicted = models[winner](samples[:cutoff], 4)
        audit = dict(model=winner, mae=[sum(abs(a - b) for a, b in
            zip(predicted[:n], samples[cutoff:cutoff + n])) / n for n in (1, 2, 4)])
    residuals = {name: [fn(samples[:i], 1)[0] - samples[i]
            for i in range(first, len(samples))] for name, fn in models.items()}
    errors = {name: sum(map(abs, values)) for name, values in residuals.items()}
    best = min(errors, key=errors.get)
    volume = sum(samples[first:])
    residual = residuals[best]
    width = sorted(map(abs, residual))[ceil(.9 * validation) - 1]
    values = models[best](samples, horizon)
    return dict(peaks=peaks, audit=audit, model=best, values=values,
        low=[max(0., q - width * sqrt(i + 1)) for i, q in enumerate(values)],
        high=[q + width * sqrt(i + 1) for i, q in enumerate(values)],
        mae=errors[best] / validation, bias=sum(residual) / validation,
        wape=round(errors[best] * 100 / volume, 1) if volume else None,
        errors={k: round(v * 100 / volume, 1) for k, v in errors.items()} if volume else {},
        history=[a + b for a, b in zip(samples[first:], residual)])
