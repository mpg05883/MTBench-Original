"""Hard physical quality-control bounds for raw NOAA weather channels.

Values outside these bounds are physically impossible sensor/parsing errors
(e.g., 439.1 m/s wind speed or 1222% relative humidity) and are rejected as None
before hourly bucketing/interpolation so they are cleanly replaced and marked
observed=False.
"""

import math

PHYSICAL_BOUNDS: dict[str, tuple[float, float]] = {
    "temperature": (-60.0, 60.0),          # deg C
    "relative_humidity": (0.0, 100.0),     # %
    "visibility": (0.0, 160.0),            # km
    "wind_speed": (0.0, 75.0),             # m/s (~168 mph)
    "wind_direction": (0.0, 360.0),        # degrees
    "precipitation_1_hour": (0.0, 300.0),  # mm/h
}


def validate_value(channel: str, value) -> float | None:
    """Return float(value) if valid and within physical bounds, else None."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    lo, hi = PHYSICAL_BOUNDS[channel]
    if v < lo or v > hi:
        return None
    return v
