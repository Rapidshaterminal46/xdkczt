# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from app.domain.models import ClosedKline
from app.domain.trading import IndicatorSnapshot


class IndicatorError(ValueError):
    pass


def ema(values: list[Decimal], period: int) -> Decimal:
    if len(values) < period:
        raise IndicatorError(f"EMA{period} requires at least {period} values")
    multiplier = Decimal("2") / Decimal(period + 1)
    result = sum(values[:period], Decimal("0")) / Decimal(period)
    for value in values[period:]:
        result = (value - result) * multiplier + result
    return result


def wilder_atr(klines: list[ClosedKline], period: int = 14) -> Decimal:
    if len(klines) < period + 1:
        raise IndicatorError(f"ATR{period} requires at least {period + 1} bars")
    true_ranges: list[Decimal] = []
    for previous, current in zip(klines, klines[1:], strict=False):
        true_ranges.append(
            max(
                current.high - current.low,
                abs(current.high - previous.close),
                abs(current.low - previous.close),
            )
        )
    result = sum(true_ranges[:period], Decimal("0")) / Decimal(period)
    for value in true_ranges[period:]:
        result = (result * Decimal(period - 1) + value) / Decimal(period)
    return result


def _confirmed_swing(klines: list[ClosedKline], *, low: bool) -> Decimal:
    candidates = klines[-24:-1]
    for index in range(len(candidates) - 3, 1, -1):
        current = candidates[index]
        left = candidates[index - 2 : index]
        right = candidates[index + 1 : index + 3]
        if len(right) < 2:
            continue
        value = current.low if low else current.high
        neighbors = [item.low if low else item.high for item in (*left, *right)]
        if (low and all(value < item for item in neighbors)) or (
            not low and all(value > item for item in neighbors)
        ):
            return value
    fallback = klines[-11:-1]
    return min(item.low for item in fallback) if low else max(item.high for item in fallback)


def calculate_indicators(
    klines_1h: list[ClosedKline],
    klines_4h: list[ClosedKline],
) -> IndicatorSnapshot:
    if len(klines_1h) < 100 or len(klines_4h) < 200:
        raise IndicatorError("Indicator warm-up is incomplete")
    signal = klines_1h[-1]
    previous_20 = klines_1h[-21:-1]
    closes_1h = [item.close for item in klines_1h]
    closes_4h = [item.close for item in klines_4h]
    volume_sma = sum((item.volume for item in previous_20), Decimal("0")) / Decimal("20")
    middle = sum(closes_1h[-20:], Decimal("0")) / Decimal("20")
    variance = sum(((value - middle) ** 2 for value in closes_1h[-20:]), Decimal("0")) / Decimal(
        "20"
    )
    deviation = variance.sqrt()
    macd_values: list[Decimal] = []
    for end in range(35, len(closes_1h) + 1):
        sample = closes_1h[:end]
        macd_values.append(ema(sample, 12) - ema(sample, 26))
    macd_value = macd_values[-1]
    macd_signal = ema(macd_values, 9)
    return IndicatorSnapshot(
        calculated_at=datetime.now(UTC),
        signal_close_time=signal.close_time,
        close_1h=signal.close,
        close_4h=closes_4h[-1],
        ema50_4h=ema(closes_4h, 50),
        ema200_4h=ema(closes_4h, 200),
        donchian_high_20=max(item.high for item in previous_20),
        donchian_low_20=min(item.low for item in previous_20),
        atr14_1h=wilder_atr(klines_1h, 14),
        volume_sma_20=volume_sma,
        volume_ratio=signal.volume / volume_sma if volume_sma else Decimal("0"),
        recent_swing_low=_confirmed_swing(klines_1h, low=True),
        recent_swing_high=_confirmed_swing(klines_1h, low=False),
        macd=macd_value,
        macd_signal=macd_signal,
        bollinger_upper=middle + Decimal("2") * deviation,
        bollinger_middle=middle,
        bollinger_lower=middle - Decimal("2") * deviation,
    )
