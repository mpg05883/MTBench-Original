"""NYSE (XNYS) 5-minute regular trading hours (RTH) calendar and causal forward-fill utilities."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
import numpy as np

ET = ZoneInfo("America/New_York")

# Official NYSE (XNYS) full-day closures (2021-2023)
XNYS_HOLIDAYS: set[date] = {
    # 2021
    date(2021, 1, 1),   # New Year's Day
    date(2021, 1, 18),  # MLK Day
    date(2021, 2, 15),  # Presidents' Day
    date(2021, 4, 2),   # Good Friday
    date(2021, 5, 31),  # Memorial Day
    date(2021, 7, 5),   # Independence Day (observed)
    date(2021, 9, 6),   # Labor Day
    date(2021, 11, 25), # Thanksgiving
    date(2021, 12, 24), # Christmas (observed)
    # 2022
    date(2022, 1, 17),  # MLK Day
    date(2022, 2, 21),  # Presidents' Day
    date(2022, 4, 15),  # Good Friday
    date(2022, 5, 30),  # Memorial Day
    date(2022, 6, 20),  # Juneteenth (observed)
    date(2022, 7, 4),   # Independence Day
    date(2022, 9, 5),   # Labor Day
    date(2022, 11, 24), # Thanksgiving
    date(2022, 12, 26), # Christmas (observed)
    # 2023
    date(2023, 1, 2),   # New Year's Day (observed)
    date(2023, 1, 16),  # MLK Day
    date(2023, 2, 20),  # Presidents' Day
    date(2023, 4, 7),   # Good Friday
    date(2023, 5, 29),  # Memorial Day
    date(2023, 6, 19),  # Juneteenth
    date(2023, 7, 4),   # Independence Day
    date(2023, 9, 4),   # Labor Day
    date(2023, 11, 23), # Thanksgiving
    date(2023, 12, 25), # Christmas
}

# Official NYSE early-close sessions (09:30-13:00 ET -> 42 five-minute bars, last bar starts at 12:55 ET)
XNYS_EARLY_CLOSES: set[date] = {
    date(2021, 11, 26), # Day after Thanksgiving
    date(2022, 11, 25), # Day after Thanksgiving
    date(2023, 7, 3),   # Day before Independence Day
    date(2023, 11, 24), # Day after Thanksgiving
}


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in XNYS_HOLIDAYS


def build_xnys_5m_grid(start_date: date, end_date: date) -> np.ndarray:
    """Return sorted UTC Unix timestamps (seconds, int64) of all XNYS RTH 5-minute bar start times."""
    bars: list[int] = []
    cur = start_date
    while cur <= end_date:
        if is_trading_day(cur):
            close_time = time(13, 0) if cur in XNYS_EARLY_CLOSES else time(16, 0)
            dt_open = datetime.combine(cur, time(9, 30), tzinfo=ET)
            dt_close = datetime.combine(cur, close_time, tzinfo=ET)
            ts = int(dt_open.astimezone(timezone.utc).timestamp())
            ts_end = int(dt_close.astimezone(timezone.utc).timestamp())
            while ts < ts_end:
                bars.append(ts)
                ts += 300
        cur += timedelta(days=1)
    return np.array(bars, dtype=np.int64)


def build_xnys_1h_grid(start_date: date, end_date: date) -> np.ndarray:
    """Return sorted UTC Unix timestamps (seconds, int64) of all XNYS RTH 1-hour bar start times.

    Regular session (09:30-16:00 ET): 7 bars starting at 09:30, 10:30, 11:30, 12:30, 13:30, 14:30, 15:30 ET.
    Early-close session (09:30-13:00 ET): 4 bars starting at 09:30, 10:30, 11:30, 12:30 ET.
    """
    bars: list[int] = []
    cur = start_date
    while cur <= end_date:
        if is_trading_day(cur):
            close_time = time(13, 0) if cur in XNYS_EARLY_CLOSES else time(16, 0)
            dt_open = datetime.combine(cur, time(9, 30), tzinfo=ET)
            dt_close = datetime.combine(cur, close_time, tzinfo=ET)
            ts = int(dt_open.astimezone(timezone.utc).timestamp())
            ts_end = int(dt_close.astimezone(timezone.utc).timestamp())
            while ts < ts_end:
                bars.append(ts)
                ts += 3600
        cur += timedelta(days=1)
    return np.array(bars, dtype=np.int64)


def build_xnys_1h_top_grid(start_date: date, end_date: date) -> np.ndarray:
    """Return sorted UTC Unix timestamps (seconds, int64) of Massive native 1-hour RTH bars.

    Massive 1-hour aggregates start at top-of-hour (:00 ET):
    - Regular session (09:30-16:00 ET): 7 bars starting at 09:00, 10:00, 11:00, 12:00, 13:00, 14:00, 15:00 ET.
    - Early-close session (09:30-13:00 ET): 4 bars starting at 09:00, 10:00, 11:00, 12:00 ET.
    """
    bars: list[int] = []
    cur = start_date
    while cur <= end_date:
        if is_trading_day(cur):
            close_time = time(13, 0) if cur in XNYS_EARLY_CLOSES else time(16, 0)
            dt_open = datetime.combine(cur, time(9, 0), tzinfo=ET)
            dt_close = datetime.combine(cur, close_time, tzinfo=ET)
            ts = int(dt_open.astimezone(timezone.utc).timestamp())
            ts_end = int(dt_close.astimezone(timezone.utc).timestamp())
            while ts < ts_end:
                bars.append(ts)
                ts += 3600
        cur += timedelta(days=1)
    return np.array(bars, dtype=np.int64)


def causal_forward_fill_multivariate(
    bar_ts_ms: np.ndarray,
    channels: dict[str, np.ndarray],
    target_grid_s: np.ndarray,
) -> tuple[dict[str, np.ndarray], np.ndarray, bool]:
    """Map Massive OHLCV bars onto target_grid_s using strictly causal forward-fill.

    - Price channels (open, high, low, close, vwap): carry forward most recent bar with ts_s <= g.
    - Activity channels (volume, transactions): exact value when ts_s == g, else 0.
    """
    n = len(target_grid_s)
    price_keys = ["open", "high", "low", "close", "vwap"]
    if len(bar_ts_ms) == 0:
        empty = {k: np.full(n, np.nan, dtype=np.float64) for k in price_keys}
        empty["volume"] = np.zeros(n, dtype=np.float64)
        empty["transactions"] = np.zeros(n, dtype=np.int64)
        return empty, np.ones(n, dtype=bool), False

    ts_s = np.asarray(bar_ts_ms, dtype=np.int64) // 1000
    if len(ts_s) > 1 and np.any(np.diff(ts_s) < 0):
        order = np.argsort(ts_s)
        ts_s = ts_s[order]
        channels = {k: np.asarray(v)[order] for k, v in channels.items()}
    else:
        channels = {k: np.asarray(v) for k, v in channels.items()}

    idx = np.searchsorted(ts_s, target_grid_s, side="right") - 1
    valid = idx >= 0
    is_exact = np.zeros(n, dtype=bool)
    is_exact[valid] = ts_s[idx[valid]] == target_grid_s[valid]
    is_filled = ~is_exact

    out: dict[str, np.ndarray] = {}
    for k in price_keys:
        arr = np.full(n, np.nan, dtype=np.float64)
        src = channels[k].astype(np.float64)
        # If any traded bar has NaN vwap, causally ffill src before indexing
        if np.any(np.isnan(src)):
            for i in range(len(src)):
                if np.isnan(src[i]):
                    src[i] = src[i - 1] if i > 0 and not np.isnan(src[i - 1]) else channels["open"][i]
        arr[valid] = src[idx[valid]]
        out[k] = arr

    vol = np.zeros(n, dtype=np.float64)
    vol[is_exact] = channels["volume"].astype(np.float64)[idx[is_exact]]
    out["volume"] = vol

    tx = np.zeros(n, dtype=np.int64)
    tx[is_exact] = channels["transactions"].astype(np.int64)[idx[is_exact]]
    out["transactions"] = tx

    complete = bool(np.all(valid) and all(not np.any(np.isnan(out[k])) for k in price_keys))
    return out, is_filled, complete


def slice_trading_windows(
    grid_s: np.ndarray,
    published_utc_s: int,
    input_bars: int = 546,
    output_bars: int = 78,
    bar_seconds: int = 300,
) -> tuple[np.ndarray, np.ndarray, bool]:
    """Slice fixed-length input and output RTH bar grids using Option B causal anchoring.

    - If published during RTH, anchor_bar is the bar containing published_utc so the text occurs
      inside the final bar of the input window: anchor_bar <= published_utc < anchor_bar + bar_seconds.
    - If published off-hours / weekend / holiday, anchor_bar is the immediately preceding RTH
      bar (< published_utc), so no next-trading-day bar enters the input window.
    - Target window starts strictly at anchor_idx + 1, guaranteeing output_grid[0] > published_utc.
    """
    anchor_idx = int(np.searchsorted(grid_s, published_utc_s, side="right")) - 1
    if anchor_idx < input_bars - 1:
        raise ValueError(f"Insufficient history before {published_utc_s} (anchor_idx={anchor_idx})")
    if anchor_idx + output_bars >= len(grid_s):
        raise ValueError(f"Insufficient future bars after {published_utc_s} (anchor_idx={anchor_idx})")

    input_grid = grid_s[anchor_idx - input_bars + 1 : anchor_idx + 1]
    output_grid = grid_s[anchor_idx + 1 : anchor_idx + 1 + output_bars]
    is_rth_bar = bool(0 <= (published_utc_s - int(input_grid[-1])) < bar_seconds)

    assert len(input_grid) == input_bars
    assert len(output_grid) == output_bars
    assert int(input_grid[-1]) <= published_utc_s < int(output_grid[0])
    return input_grid, output_grid, is_rth_bar


def causal_forward_fill_open(
    bar_ts_ms: list[int] | np.ndarray,
    bar_open: list[float] | np.ndarray,
    target_grid_s: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, bool]:
    """Map Massive 5-minute bars onto target_grid_s using strictly causal forward-filling.

    For each grid bar start time g in target_grid_s:
    - Uses the bar whose start time == g if present.
    - Otherwise carries forward the most recent bar with start time < g (strictly causal).
    - Never looks ahead (never uses any bar with start time > g) and never backfills.

    Returns:
        values: float64 array of length len(target_grid_s)
        is_filled: bool array (True where forward-filled rather than directly traded at g)
        complete: True iff every slot in target_grid_s had a valid causal value (no leading NaNs)
    """
    if len(bar_ts_ms) == 0:
        return np.full(len(target_grid_s), np.nan, dtype=np.float64), np.ones(len(target_grid_s), dtype=bool), False

    ts_s = np.asarray(bar_ts_ms, dtype=np.int64) // 1000
    opens = np.asarray(bar_open, dtype=np.float64)

    # Ensure ascending order
    if len(ts_s) > 1 and np.any(np.diff(ts_s) < 0):
        order = np.argsort(ts_s)
        ts_s = ts_s[order]
        opens = opens[order]

    # For each grid timestamp g, find largest index i with ts_s[i] <= g
    idx = np.searchsorted(ts_s, target_grid_s, side="right") - 1
    valid = idx >= 0
    values = np.full(len(target_grid_s), np.nan, dtype=np.float64)
    values[valid] = opens[idx[valid]]

    is_exact = np.zeros(len(target_grid_s), dtype=bool)
    is_exact[valid] = ts_s[idx[valid]] == target_grid_s[valid]
    is_filled = ~is_exact

    complete = bool(np.all(valid) and not np.any(np.isnan(values)))
    return values, is_filled, complete
