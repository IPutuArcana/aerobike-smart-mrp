"""Monthly demand forecast: Prophet versus three baselines (Week 5).

Backtest keeps time order: train on the first N-6 months, test on the last 6.
The model with the lowest test MAPE is refit on all months and used for D_next.
Its test RMSE becomes the monthly sigma that feeds safety stock.
If even the best model is above FORECAST_MAPE_LIMIT the result is flagged and the
pipeline keeps the previous reorder parameters (proposal slide 12).
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Sequence

from aerobike.config import BACKTEST_MONTHS, FORECAST_MAPE_LIMIT

log = logging.getLogger(__name__)

Series = Sequence[tuple[date, float]]
STATUS_OK = "OK"
STATUS_HIGH_ERROR = "HIGH_ERROR"


@dataclass(frozen=True)
class Metrics:
    mape: float
    mae: float
    rmse: float


@dataclass(frozen=True)
class ForecastResult:
    code: str
    model: str
    month: date
    forecast: float
    sigma: float
    status: str
    metrics: dict[str, Metrics] = field(default_factory=dict)
    n_train: int = 0
    n_test: int = 0


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def score(actual: Sequence[float], pred: Sequence[float]) -> Metrics:
    if len(actual) != len(pred) or not actual:
        raise ValueError("actual and predicted must be non-empty and equal length")
    errors = [a - p for a, p in zip(actual, pred)]
    mape = sum(abs(e) / a for e, a in zip(errors, actual) if a) / max(1, sum(1 for a in actual if a))
    mae = sum(abs(e) for e in errors) / len(errors)
    rmse = math.sqrt(sum(e * e for e in errors) / len(errors))
    return Metrics(round(mape, 4), round(mae, 2), round(rmse, 2))


# ---- baselines: each takes the training series and a horizon ----
def naive(train: Series, horizon: int) -> list[float]:
    return [train[-1][1]] * horizon


def moving_average_3(train: Series, horizon: int) -> list[float]:
    window = [v for _, v in train[-3:]]
    return [sum(window) / len(window)] * horizon


def seasonal_naive(train: Series, horizon: int) -> list[float]:
    if len(train) < 12:
        return naive(train, horizon)
    by_month = {d: v for d, v in train}
    last = train[-1][0]
    out = []
    for h in range(1, horizon + 1):
        target = add_months(last, h)
        out.append(by_month.get(add_months(target, -12), train[-1][1]))
    return out


def prophet_forecast(train: Series, horizon: int) -> list[float]:
    """Fit Meta Prophet on monthly data. Raises ImportError if not installed."""
    logging.getLogger("prophet.plot").setLevel(logging.CRITICAL)   # optional plotly import
    logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
    logging.getLogger("prophet").setLevel(logging.WARNING)
    import pandas as pd
    from prophet import Prophet

    df = pd.DataFrame({"ds": [pd.Timestamp(d) for d, _ in train],
                       "y": [v for _, v in train]})
    model = Prophet(yearly_seasonality=True, weekly_seasonality=False,
                    daily_seasonality=False, seasonality_mode="multiplicative")
    model.fit(df)
    future = model.make_future_dataframe(periods=horizon, freq="MS")
    pred = model.predict(future).tail(horizon)["yhat"].tolist()
    return [max(0.0, float(v)) for v in pred]


MODELS: dict[str, Callable[[Series, int], list[float]]] = {
    "prophet": prophet_forecast,
    "naive": naive,
    "moving_average_3": moving_average_3,
    "seasonal_naive": seasonal_naive,
}


def forecast_item(code: str, series: Series,
                  models: dict[str, Callable[[Series, int], list[float]]] | None = None,
                  test_months: int = BACKTEST_MONTHS) -> ForecastResult:
    """Backtest every model, pick the best by MAPE, forecast the next month."""
    models = models or MODELS
    series = sorted(series)
    if len(series) < test_months + 12:
        raise ValueError(f"{code}: need at least {test_months + 12} months, got {len(series)}")
    train, test = series[:-test_months], series[-test_months:]
    actual = [v for _, v in test]
    metrics: dict[str, Metrics] = {}
    for name, fn in models.items():
        try:
            metrics[name] = score(actual, fn(train, test_months))
        except ImportError:
            log.warning("%s: model %s not installed, skipped", code, name)
        except Exception as exc:  # a failing model must not stop the others
            log.warning("%s: model %s failed: %s", code, name, exc)
    if not metrics:
        raise RuntimeError(f"{code}: no forecast model could run")
    best = min(metrics, key=lambda n: (metrics[n].mape, n != "prophet"))
    next_value = models[best](series, 1)[0]
    status = STATUS_OK if metrics[best].mape <= FORECAST_MAPE_LIMIT else STATUS_HIGH_ERROR
    return ForecastResult(
        code=code, model=best, month=add_months(series[-1][0], 1),
        forecast=round(next_value, 1), sigma=metrics[best].rmse, status=status,
        metrics=metrics, n_train=len(train), n_test=len(test),
    )
