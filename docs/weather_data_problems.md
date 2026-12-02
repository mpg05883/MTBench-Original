# Problems Identified in the Original Hugging Face MTBench Weather Data

This document catalogs every data and pipeline defect identified in the original MTBench weather datasets, how each was discovered, a concrete sample from the original data proving the issue, and the command to reproduce each check.

---

## 1. Missing `station_id` Column & Missing 50th Station
- **What we found:** `data/raw/weather/timeseries/data/train-0000{0,1,2}-of-00003.parquet` has `49` rows with `18` weather columns and **no `station_id` column or metadata**. The 50th text station (`RQC00668814`, San Juan, PR) is missing from both the raw temperature Parquet and the processed univariate datasets.
- **How we discovered it:** Inspecting the Parquet schema with `pyarrow.parquet` and diffing the 50 filenames in `data/raw/weather/text/` against `data/processed/weather/aligned_in7days_out1days/`.
- **Original sample:** [`data/raw/weather/text/news_RQC00668814.json`](../data/raw/weather/text/news_RQC00668814.json) (has event reports, but no matching station in `aligned_in7days_out1days/`).

## 2. Missing Data-Preparation Components
- **What we found:** `data_preparation/weather/` lacks `stations.csv` (required by `create_pairs.py` line 187), lacks a runner shell script, and has **no weather MCQA generation script** (despite its name, `generate_QA_data` in [`data_preparation/weather/create_pairs.py`](../data_preparation/weather/create_pairs.py) only produces aligned pairs without `question`/`answer` fields).
- **How we discovered it:** Auditing `data_preparation/weather/` against the inputs required by `evaluation/weather/mcqa.py`.

## 3. 55.5%–57.6% Non-Real Temperatures (59.2%–62.9% in Forecast Targets)
- **What we found:** Over half of all temperature values in the original univariate datasets are linearly interpolated or edge-filled (`ffill`/`bfill`), not real observations:
  - `aligned_in7days_out1days`: **57.39%** non-real (**60.43%** in `output_window`)
  - `aligned_in14days_out3days`: **57.57%** non-real (**60.79%** in `output_window`)
  - `QAshort`: **55.51%** non-real (**59.19%** in `output_window`)
  - `QAlong`: **57.29%** non-real (**62.86%** in `output_window`)
- **How we discovered it:** Tracing [`create_pairs.py`](../data_preparation/weather/create_pairs.py) lines 93–106 showed that `full_day_df.merge(df, how="left")` onto an exact `:00:00` hourly grid **discards all hourly `:53` METAR rows**, keeping only 3-hourly `:00:00` synoptic reports (`25.5%–26.1%` real) and linearly interpolating the rest. By contrast, windows that happened to start on `:53` were `99.6%–99.7%` real.
- **Original sample:** [`data/processed/weather/aligned_in7days_out1days/USW00003017_0.json`](../data/processed/weather/aligned_in7days_out1days/USW00003017_0.json) — at `2013-09-09 01:00:00` and `02:00:00`, the file has `28.333°C` and `26.667°C` (straight line between `00:00 = 30.0°C` and `03:00 = 25.0°C`), ignoring the real raw `:53` readings (`27.8°C` and `27.2°C`).

## 4. Calendar-Day Cutoff `.ffill()` Overwrite Bug
- **What we found:** When a station's first observation of the output day started late (e.g., `05:53` instead of `00:53`), `pd.date_range(start=df.index.min(), periods=hours, freq='h')` spilled past midnight into the next calendar day. Because `mask_after <= after_end` cut off raw data at midnight, `.ffill()` repeated the last pre-midnight temperature across 5 real next-day hours.
- **How we discovered it:** Running exact-value validation between processed timestamps and raw Parquet readings flagged `5` mismatches where processed values were flat constants (`16.0` / `22.8`) despite real raw readings (`21.0..17.0` / `20.6..17.2`).
- **Original samples:**
  - [`data/processed/weather/aligned_in7days_out1days/USW00013904_2.json`](../data/processed/weather/aligned_in7days_out1days/USW00013904_2.json) (`output_window[19..23]`: flat `16.0` on `2015-11-02 00:53..04:53`).
  - [`data/processed/weather/aligned_in14days_out3days/USW00013904_2.json`](../data/processed/weather/aligned_in14days_out3days/USW00013904_2.json) (`output_window[67..71]`: flat `22.8` on `2015-11-04 00:53..04:53`).

## 5. Post-`END_TIMESTAMP` Temporal Leakage (56.4%–57.6% of Instances)
- **What we found:** `mask_before <= target_date` in `create_pairs.py` slices the input window through `23:00` of the event's end date, leaking hours **after** `END_TIMESTAMP` (converted to UTC) into `input_window` in `57.53%` (`aligned_short`), `57.63%` (`aligned_long`), `56.43%` (`QAshort`), and `56.59%` (`QAlong`) of instances.
- **How we discovered it:** Comparing `input_timestamps[-1]` (UTC) against each instance's `END_TIMESTAMP` converted from station LST to UTC.
- **Original sample:** [`data/processed/weather/aligned_in7days_out1days/USW00023174_0.json`](../data/processed/weather/aligned_in7days_out1days/USW00023174_0.json) (`END_TIMESTAMP = 2023-08-21 06:30 PST = 14:30 UTC`, while `input_timestamps[-1] = 2023-08-21 23:00:00` — leaking 8.5 hours past event end).

## 6. Text vs. Timestamp Timezone Mismatch (91.2% of Files)
- **What we found:** `1,784 / 1,956` (`91.2%`) of weather narratives reference local clock times (`AM`/`PM`, `EDT`, `EST`, `CST`, `MST`, `PST`), while univariate `input_timestamps`/`output_timestamps` are naive UTC strings with no timezone indicator.
- **How we discovered it:** Scanning narrative text for clock/timezone tokens and comparing against `input_timestamps` and `_multi` offsets.
- **Original sample:** [`data/processed/weather/aligned_in7days_out1days/USW00003017_0.json`](../data/processed/weather/aligned_in7days_out1days/USW00003017_0.json).

## 7. Severe Auxiliary Channel Missingness in Raw Data
- **What we found:**
  - `precipitation_3_hour` is missing in **95.2%–95.9%** of hourly slots (only reported on 3-hourly/wet intervals).
  - `u_wind` / `v_wind` are missing in **11.0%–11.9%** of hourly slots—verified on `4.45M` raw rows (`shard 0`) to be **78.47%** caused by `wind_direction = NaN` during calm (`wind_speed == 0.0`) observations (`95.20%` of calm rows have `wind_direction = NaN`).
- **How we discovered it:** Measuring per-channel missingness across all `5,291` event windows and cross-tabulating `wind_direction = NaN` against `wind_speed == 0.0`.
- **Original sample:** [`data/processed/weather/aligned_in7days_out1days_multi/USW00003017_0.json`](../data/processed/weather/aligned_in7days_out1days_multi/USW00003017_0.json).

## 8. Five Physically Impossible Raw Sensor Values
- **What we found:** Scanning all `1.59M` points across the 4 datasets against physical bounds uncovered 5 corrupt sensor readings:
  - `wind_speed = 439.1 m/s` (982 mph / Mach 1.3) in [`data/processed/weather/aligned_in7days_out1days/USW00012894_27.json`](../data/processed/weather/aligned_in7days_out1days/USW00012894_27.json) (`2023-08-19 18:53:00`)
  - `relative_humidity = 1222.0%` in [`data/processed/weather/aligned_in7days_out1days/USW00094846_21.json`](../data/processed/weather/aligned_in7days_out1days/USW00094846_21.json) (`2023-04-05 12:51:00`)
  - `relative_humidity = 122.0%` in [`data/processed/weather/aligned_in7days_out1days/USW00094789_34.json`](../data/processed/weather/aligned_in7days_out1days/USW00094789_34.json) (`2019-07-16 01:51:00`)
  - `relative_humidity = 108.0%` in [`data/processed/weather/aligned_in14days_out3days/USW00094823_20.json`](../data/processed/weather/aligned_in14days_out3days/USW00094823_20.json) (`2017-04-18 07:51:00`)
  - `relative_humidity = 102.0%` in [`data/processed/weather/aligned_in7days_out1days/USW00013904_8.json`](../data/processed/weather/aligned_in7days_out1days/USW00013904_8.json) (`2010-09-08 12:53:00`)
- **How we discovered it:** Automated physical-bounds audit across all 6 channels.

## 9. Potential `QAshort` / `QAlong` Answer Staleness
- **What we found:** Existing multiple-choice questions reference specific date ranges and expected trends generated from the old interpolated, leakage-affected windows (deferred for a future QA rebuild).
- **Original sample:** [`data/processed/weather/QAshort/USW00003017_25.json`](../data/processed/weather/QAshort/USW00003017_25.json).

---

## Reproducing All Problem Audits

Run from the repository root:

```bash
python data_preparation/weather/audits/audit_imputation_and_leakage.py
python data_preparation/weather/audits/audit_outliers_and_channel_gaps.py
```
