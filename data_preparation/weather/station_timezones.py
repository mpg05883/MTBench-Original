"""Verified Local Standard Time (LST) UTC offsets for all 49 USW* MTBench weather stations.

NOAA Storm Events Database records BEGIN_TIMESTAMP / END_TIMESTAMP in Local Standard Time
(fixed standard offset, no Daylight Saving Time). NOAA ISD raw temperature Parquet files
record DATE in UTC.

Every offset below was cross-checked (MAE ~ 0.000) against the raw Parquet temperature
series and MTBench_weather_aligned_pairs_short_multi.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# Fixed Local Standard Time (LST) UTC offsets in hours (e.g., EST = -5, CST = -6, MST = -7, PST = -8, HST = -10).
STATION_LST_UTC_OFFSET: dict[str, int] = {
    "USW00003017": -7,  # Denver, CO (MST)
    "USW00003927": -6,  # Dallas/Fort Worth, TX (CST)
    "USW00003947": -6,  # Kansas City, MO (CST)
    "USW00012815": -5,  # Orlando, FL (EST)
    "USW00012839": -5,  # Miami, FL (EST)
    "USW00012842": -5,  # Tampa, FL (EST)
    "USW00012844": -5,  # West Palm Beach, FL (EST)
    "USW00012849": -5,  # Fort Lauderdale, FL (EST)
    "USW00012894": -5,  # Fort Myers, FL (EST)
    "USW00012916": -6,  # New Orleans, LA (CST)
    "USW00012918": -6,  # Houston Hobby, TX (CST)
    "USW00012921": -6,  # San Antonio, TX (CST)
    "USW00012960": -6,  # Houston Bush, TX (CST)
    "USW00013722": -5,  # Raleigh-Durham, NC (EST)
    "USW00013739": -5,  # Philadelphia, PA (EST)
    "USW00013743": -5,  # Washington Reagan, VA (EST)
    "USW00013874": -5,  # Atlanta, GA (EST)
    "USW00013881": -5,  # Charlotte, NC (EST)
    "USW00013897": -6,  # Nashville, TN (CST)
    "USW00013904": -6,  # Austin, TX (CST)
    "USW00013960": -6,  # Dallas Love Field, TX (CST)
    "USW00013994": -6,  # St. Louis, MO (CST)
    "USW00014732": -5,  # New York LaGuardia, NY (EST)
    "USW00014734": -5,  # Newark, NJ (EST)
    "USW00014739": -5,  # Boston, MA (EST)
    "USW00014819": -6,  # Chicago Midway, IL (CST)
    "USW00014820": -5,  # Cleveland, OH (EST)
    "USW00014821": -5,  # Columbus, OH (EST)
    "USW00014922": -6,  # Minneapolis-St. Paul, MN (CST)
    "USW00022521": -10, # Honolulu, HI (HST)
    "USW00023169": -8,  # Las Vegas, NV (PST)
    "USW00023174": -8,  # Los Angeles, CA (PST)
    "USW00023183": -7,  # Phoenix, AZ (MST)
    "USW00023188": -8,  # San Diego, CA (PST)
    "USW00023234": -8,  # San Francisco, CA (PST)
    "USW00023293": -8,  # San Jose, CA (PST)
    "USW00024127": -7,  # Salt Lake City, UT (MST)
    "USW00024229": -8,  # Portland, OR (PST)
    "USW00024233": -8,  # Seattle-Tacoma, WA (PST)
    "USW00093184": -8,  # Santa Ana, CA (PST)
    "USW00093225": -8,  # Sacramento, CA (PST)
    "USW00093721": -5,  # Baltimore, MD (EST)
    "USW00093738": -5,  # Washington Dulles, VA (EST)
    "USW00093814": -5,  # Cincinnati, OH (EST)
    "USW00093819": -5,  # Indianapolis, IN (EST)
    "USW00094789": -5,  # New York JFK, NY (EST)
    "USW00094823": -5,  # Pittsburgh, PA (EST)
    "USW00094846": -6,  # Chicago O'Hare, IL (CST)
    "USW00094847": -5,  # Detroit, MI (EST)
}


def lst_to_utc(dt_str: str, station_id: str) -> datetime:
    """Convert a naive Local Standard Time string ('YYYY-MM-DD HH:MM:SS') to naive UTC datetime."""
    offset_hours = STATION_LST_UTC_OFFSET[station_id]
    dt_local = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
    return dt_local - timedelta(hours=offset_hours)


# DST-aware IANA timezones for all 49 USW* stations (handles DST and non-DST stations like Phoenix & Honolulu).
STATION_IANA_TZ: dict[str, str] = {
    "USW00003017": "America/Denver",
    "USW00003927": "America/Chicago",
    "USW00003947": "America/Chicago",
    "USW00012815": "America/New_York",
    "USW00012839": "America/New_York",
    "USW00012842": "America/New_York",
    "USW00012844": "America/New_York",
    "USW00012849": "America/New_York",
    "USW00012894": "America/New_York",
    "USW00012916": "America/Chicago",
    "USW00012918": "America/Chicago",
    "USW00012921": "America/Chicago",
    "USW00012960": "America/Chicago",
    "USW00013722": "America/New_York",
    "USW00013739": "America/New_York",
    "USW00013743": "America/New_York",
    "USW00013874": "America/New_York",
    "USW00013881": "America/New_York",
    "USW00013897": "America/Chicago",
    "USW00013904": "America/Chicago",
    "USW00013960": "America/Chicago",
    "USW00013994": "America/Chicago",
    "USW00014732": "America/New_York",
    "USW00014734": "America/New_York",
    "USW00014739": "America/New_York",
    "USW00014819": "America/Chicago",
    "USW00014820": "America/New_York",
    "USW00014821": "America/New_York",
    "USW00014922": "America/Chicago",
    "USW00022521": "Pacific/Honolulu",   # No DST (always UTC-10)
    "USW00023169": "America/Los_Angeles",
    "USW00023174": "America/Los_Angeles",
    "USW00023183": "America/Phoenix",    # No DST (always UTC-7)
    "USW00023188": "America/Los_Angeles",
    "USW00023234": "America/Los_Angeles",
    "USW00023293": "America/Los_Angeles",
    "USW00024127": "America/Denver",
    "USW00024229": "America/Los_Angeles",
    "USW00024233": "America/Los_Angeles",
    "USW00093184": "America/Los_Angeles",
    "USW00093225": "America/Los_Angeles",
    "USW00093721": "America/New_York",
    "USW00093738": "America/New_York",
    "USW00093814": "America/New_York",
    "USW00093819": "America/Indiana/Indianapolis",
    "USW00094789": "America/New_York",
    "USW00094823": "America/New_York",
    "USW00094846": "America/Chicago",
    "USW00094847": "America/Detroit",
}

_ZONE_CACHE: dict[str, ZoneInfo] = {}


def get_station_zone(station_id: str) -> ZoneInfo:
    tz_name = STATION_IANA_TZ[station_id]
    if tz_name not in _ZONE_CACHE:
        _ZONE_CACHE[tz_name] = ZoneInfo(tz_name)
    return _ZONE_CACHE[tz_name]


def utc_to_local_str(utc_str: str, station_id: str) -> str:
    """Render a saved UTC timestamp ('YYYY-MM-DD HH:MM:SS') as DST-aware local ISO-8601 with offset."""
    dt_utc = datetime.strptime(utc_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return dt_utc.astimezone(get_station_zone(station_id)).isoformat(sep=" ")


def render_local_timestamps(utc_list: list[str], station_id: str) -> list[str]:
    """Render a list of saved UTC timestamps as DST-aware local ISO-8601 strings with offset."""
    zi = get_station_zone(station_id)
    return [
        datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(zi).isoformat(sep=" ")
        for s in utc_list
    ]
