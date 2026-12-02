# Exploring the Original MTBench Weather Data

This document describes how we inspected and verified the structure, station mapping, timezones, observation cadence, and auxiliary channels of the original Hugging Face MTBench weather datasets.

## 1. Raw & Processed Dataset Inventory

| Dataset | Local Path | Format | Contents |
| --- | --- | --- | --- |
| Raw weather texts | `data/raw/weather/text/` | 50 JSON files (`news_{station_id}.json`) | NOAA Storm Events narratives (`BEGIN_TIMESTAMP`, `END_TIMESTAMP`, `NEWS`) |
| Raw weather time series | `data/raw/weather/timeseries/data/train-0000{0,1,2}-of-00003.parquet` | 3 Parquet shards (49 rows) | NOAA Integrated Surface Database (ISD) hourly/sub-hourly observations (2003–2024), 18 columns |
| Univariate aligned pairs | `data/processed/weather/aligned_in7days_out1days/` & `aligned_in14days_out3days/` | 1,959 JSONs each | 49 stations × ~40 events (`text`, `input_timestamps`, `input_window`, `output_timestamps`, `output_window`) |
| Univariate QA pairs | `data/processed/weather/QAshort/` (645) & `QAlong/` (728) | JSONs | Same fields plus `question` and `answer` |
| Multivariate aligned pairs | `data/processed/weather/aligned_in7days_out1days_multi/` & `aligned_in14days_out3days_multi/` | 2,000 JSONs each | 50 stations × 40 events; 6-channel dict in `input_window`/`output_window` |

### Raw Time-Series Columns (18 columns, 1 row = 1 station)
`DATE`, `temperature` (°C), `dew_point_temperature` (°C), `relative_humidity` (%), `station_level_pressure` (hPa), `sea_level_pressure` (hPa), `altimeter` (hPa), `wind_speed` (m/s), `wind_direction` (0–360°), `visibility` (km), and `precipitation_{3,6,9,12,15,18,21,24}_hour` (mm).

---

## 2. Mapping Raw Time Series to Weather Texts

The raw temperature Parquet shards (`49` rows) omit a `station_id` column, while `data/raw/weather/text/` contains `50` files (`news_RQC00668814.json` plus `49` `news_USW*.json` files).

1. **Station-set diff:** Extracting unique station prefixes from `data/processed/weather/aligned_in7days_out1days/*.json` showed `49` stations—the exact `49` `USW*` stations, with only `RQC00668814` (San Juan, PR) absent.
2. **Physical spot-check:** Row 0 had `station_level_pressure = 821.5 hPa` (high-altitude Denver, `USW00003017`), row 3 had Jan 1 temp `22.8°C` (Orlando, `USW00012815`), and row 4 had `24.4°C` (Miami, `USW00012839`)—matching sorted alphabetical order of the `49` `USW*` IDs.
3. **Full 49/49 verification:** Cross-checking row `i` (`0..48`) of the sorted Parquet shards against `data/processed/weather/aligned_in7days_out1days/{station_id}_*.json` matched **49 / 49 stations** (`0` mismatches).
4. **Text-to-event linkage:** After applying `remove_duplicate_sentences` from `data_preparation/weather/create_pairs.py`, **5,291 / 5,291 (100%)** univariate instances mapped uniquely (`1-to-1`, `0` ambiguous) to their exact `END_TIMESTAMP` in `data/raw/weather/text/news_{station_id}.json`.

---

## 3. Determining Timezones

We established three distinct timezone conventions across the original weather files:

1. **Raw NOAA ISD time series (`DATE`):** Recorded in **UTC**.
2. **Raw NOAA Storm Events `BEGIN_TIMESTAMP` / `END_TIMESTAMP`:** Recorded in **Local Standard Time (LST)** (fixed standard offset per station, no Daylight Saving Time: `EST=-5`, `CST=-6`, `MST=-7`, `PST=-8`, `HST=-10`).
3. **Human-written storm narratives (`text`) & `_multi` datasets:** Use **DST-aware local time**. Scanning all `1,956` narratives in `aligned_in7days_out1days` showed **91.2%** mention local clock times, with `EDT` appearing `1,448` times vs. `EST` `707` times (plus `CDT`, `PDT`, `MDT`).
4. **49-station verification:** Comparing winter and summer samples in `aligned_in7days_out1days_multi` against raw Parquet `DATE` confirmed exact UTC offsets (`MAE = 0.000`) for all 49 `USW*` stations, including non-DST stations (`USW00023183` Phoenix = always `UTC-7`; `USW00022521` Honolulu = always `UTC-10`).

---

## 4. NOAA Observation Cadence (METAR vs. Synoptic)

Inspecting all `12,895,981` raw `DATE` timestamps across the 49 stations revealed two overlapping NOAA ISD reporting streams:
- **Hourly METAR reports** (FAA/NWS [FMH-1 / ASOS](https://www.weather.gov/asos/)): routinely transmitted at `:51`–`:56` past the hour (`:53` = `4.66M`, `:51` = `2.41M`, `:54` = `844k`, `:52` = `839k` — **67.8%** of all rows).
- **3-hourly synoptic reports** ([WMO standard synoptic hours](https://community.wmo.int/en/activity-areas/global-observing-system-gos)): recorded simultaneously on fixed 3-hour UTC boundaries (`00, 03, 06, 09, 12, 15, 18, 21 UTC`; `:00` = `2.02M` rows ≈ `1/3` of hourly METAR counts).

---

## 5. Auxiliary Channels in Hugging Face `_multi` Datasets

Inspecting `MTBench_weather_aligned_pairs_short_multi` and `MTBench_weather_aligned_pairs_long_multi` (`2,000` JSONs each) showed that `input_window` and `output_window` are explicitly named 6-channel dictionaries:

`temperature`, `relative_humidity`, `visibility`, `precipitation_3_hour`, `u_wind`, `v_wind`

The remaining 11 raw meteorological columns (`dew_point_temperature`, pressures, `altimeter`, and `precipitation_{6..24}_hour`) are excluded.

---

## 6. Reproducing These Exploration Checks

Run from the repository root:

```bash
python data_preparation/weather/audits/audit_station_mapping_and_timezones.py
```
