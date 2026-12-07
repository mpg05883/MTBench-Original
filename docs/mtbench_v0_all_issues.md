# MTBench v0: Complete Unified Issue Catalog (63 Verified Issues)

Combines all **48 active issues** from the external MTBench v0 inventory (`1–53`, verified against local Hugging Face files and upstream commit `394a9d27`) with **15 new issues** discovered in this repository (`54–68`), organized by **Data vs. Pipeline vs. Evaluation**.

> [!NOTE]
> **Fixes & rebuild status** are intentionally kept separate in [mtbench_v0_fixes.md](file:///c:/Users/Mike/vscode/MTBench-Original/docs/mtbench_v0_fixes.md) / [mtbench_v0_fixes.html](file:///c:/Users/Mike/vscode/MTBench-Original/docs/mtbench_v0_fixes.html) so this artifact focuses purely on the issues.

## Overview by Category & Source

| Category | Total | External v0 (`1–53`) | New in This Repo (`54–68`) | Critical (`T1`) | High (`T2`) |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Finance Data** | 18 | 11 | 7 | 4 | 10 |
| **Weather Data** | 11 | 7 | 4 | 6 | 4 |
| **Shared & QA Data** | 7 | 6 | 1 | 4 | 0 |
| **Data Prep Pipeline** | 12 | 10 | 2 | 0 | 0 |
| **Evaluation & Prompts** | 15 | 14 | 1 | 1 | 5 |
| **Total** | **63** | **48** | **15** | **15** | **19** |

### 4 Verification Corrections to the External Inventory
- **Issue 1:** Max input mismatch is **1,173 values** (not 30) and max output mismatch is **256 values**.
- **Issue 11:** Raw `label_sentiment` is **not clean** — it has 2 empty arrays plus a comma-split bug (`'sector'`, `'or market.'`).
- **Issue 19:** Beyond wind `439.1 m/s` and pressure `111.0 hPa`, raw weather data also has max temperature **`500.0 °C`** and max station pressure **`1,352.3 hPa`**.
- **Issue 53:** `\ufffd` is stored literally as an ASCII escape inside the Hub JSON files (not a Windows artifact), and `324` files in `weather_clean/` still contain it.

---

## 1. Finance Data (18 issues: 11 external + 7 new)

### Issue 2: Inclusive target boundary overlaps article publication `[T1 Critical · External v0]`
- **What is wrong:** First target bar has the exact same timestamp as `published_utc` (`output_timestamps[0] == published_utc`).
- **Verified scope:** `91` files (`30` short, `20` long aligned; `20` short, `21` long QA).
- **Toy example:** Article published at `13:30:00`. Target starts at `13:30:00`, so the first target price is already known at publication time.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 2)`

### Issue 54: Nearest-neighbor bar snapping causes look-ahead & volume duplication `[T1 Critical · New in Repo]`
- **What is wrong:** Raw stock shards snapped missing 5-min marks to future 1-min bars (`+3 min` look-ahead) and copied volume/transactions verbatim across repeated slots.
- **Verified scope:** Raw `stock_ohlcv` shards (`shard_0.parquet` row 2, indices `10489` & `18188–18190`).
- **Instance cited:** `data/raw/finance/stock_ohlcv/shard_0.parquet (row 2)`

| mark | bar idx | grid timestamp | real_timestamp | volume / transactions | issue |
| --- | --- | --- | --- | --- | --- |
| **BAD** | 10489 | 2014-06-11 16:05:00 UTC | 2014-06-11 16:08:00 UTC | — | Look-ahead bias (+3 min future bar) |
|  | 18188 | 2014-10-30 17:05:00 UTC | 2014-10-30 17:06:00 UTC | volume=1241.0, transactions=12 | Original bar (O=24.03, C=24.025) |
| **BAD** | 18189 | 2014-10-30 17:10:00 UTC | 2014-10-30 17:06:00 UTC | volume=1241.0, transactions=12 | Volume & transactions double-counted |
| **BAD** | 18190 | 2014-10-30 17:15:00 UTC | 2014-10-30 17:06:00 UTC | volume=1241.0, transactions=12 | Volume & transactions triple-counted |

### Issue 57: 7 in-window stock splits create fake 50%–95% single-bar crashes `[T1 Critical · New in Repo]`
- **What is wrong:** Unadjusted prices contain 2:1 to 20:1 stock splits inside input/target windows (including `TSLA` 3:1 inside the target window).
- **Verified scope:** `7` instances (`AMZN` 20:1, `TSLA` 3:1, `CSX` 3:1, `NEOG` 2:1, `NVDA` 4:1, `GME` 4:1).
- **Toy example:** A 20:1 split turns a flat \$2,400 stock into \$120 overnight — a fake `-95%` crash with no economic loss.
- **Instance cited:** `Unadjusted Massive bars matching aligned_in30days_out7days (TSLA 2022-08-17, AMZN 2022-06-10) & QAlong (NVDA 2021-08-18, GME 2022-08-19)`

### Issue 60: 19 foreign-exchange ticker collisions paired to wrong US stocks `[T1 Critical · New in Repo]`
- **What is wrong:** English press releases for `TSX:`/`TSXV:`/`ASX:`/`CSE:`/`LSE:` companies were matched by ticker string to unrelated US NYSE/NASDAQ stocks.
- **Verified scope:** `19` English instances (`4` aligned_short, `1` QAshort, `5` aligned_long, `9` QAlong).
- **Toy example:** Canadian miner `TSXV:RIO` (Rio2) is paired with `NYSE:RIO` (Rio Tinto, ~\$89/share).
- **Instance cited:** `data/processed/finance/QAshort/69_RIO.json`

### Issue 1: Window has different number of values than timestamps `[T2 High · External v0]`
- **What is wrong:** Value filtering keeps every row whose timestamp appears in the sampled list, so duplicate timestamps bloat `values` far past `timestamps`.
- **Verified scope:** `117 / 525` aligned_long (`112` input by `1–1,173` values, `74` output by `1–256`; external inventory understated max as `30`).
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 408: 130 in-ts vs 1,303 in-vals; 33 out-ts vs 289 out-vals)`

### Issue 3: Repeated consecutive timestamps (0 s step) `[T2 High · External v0]`
- **What is wrong:** Two or more consecutive bars share the exact same timestamp; in `56` short windows, `0 s` is the mode step.
- **Verified scope:** `237` files (`182` aligned_short, `6` aligned_long, `49` QAshort).
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 5, indices 0–5)`

### Issue 4: Uneven input spacing within one trading session `[T2 High · External v0]`
- **What is wrong:** Consecutive in-session bars step by irregular intervals (`540 s`, `2100 s`, `0 s` instead of `300 s`); `0` finance windows have uniform steps.
- **Verified scope:** `1,421 / 2,282` finance input windows; `0 / 2,282` have all steps equal.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 5)`

| mark | idx | timestamp (UTC) | step | price |
| --- | --- | --- | --- | --- |
|  | 0 | 2022-04-21 13:30:00 | — | 2.89 |
| **BAD** | 1 | 2022-04-21 13:39:00 | 540 s | 2.9 |
| **BAD** | 2 | 2022-04-21 13:39:00 | 0 s | 2.9 |
| **BAD** | 6 | 2022-04-21 14:14:00 | 2100 s | 2.86 |

### Issue 5: Window lengths vary widely inside the same cell `[T2 High · External v0]`
- **What is wrong:** Calendar-day slicing across weekends/holidays yields 26+ distinct lengths per cell, down to a 1-bar target.
- **Verified scope:** Aligned short: in `275–402`, out `1–81`; aligned long ts: in `114–144`, out `10–34`.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 34: 1 target bar vs. row 124: 81 target bars)`

### Issue 6: Long finance windows mix :00 and :30 clock phases `[T2 High · External v0]`
- **What is wrong:** Position slicing `[::12]` on 78-bar trading days shifts hourly bars by 30 minutes every day (`78 % 12 = 6`).
- **Verified scope:** `727 / 924` clean long windows (`322/408` aligned, `405/516` QA); `38.4%` of days start at `:30`.
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 1)`

### Issue 7: Short timestamps are trade times (`real_timestamp`), off-grid & stale `[T2 High · External v0]`
- **What is wrong:** Short stamps reflect raw trade times rather than bar boundaries, causing off-grid jitter and stale non-advancing timestamps.
- **Verified scope:** `15.6%` aligned / `7.7%` QA off 5-min grid; `3.51%` / `0.30%` stale (`diff <= 0`).
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 5; off-grid 13:39:00)`

### Issue 55: Off-hours articles & overnight reaction gap dropped from trend labels `[T2 High · New in Repo]`
- **What is wrong:** `55%–61%` of finance articles publish off-hours, yet `output_percentage_change` anchored to `output[0]` instead of `input[-1]`, ignoring the overnight jump.
- **Verified scope:** `60.8%` aligned_short / `55.0%` QAshort off-hours; re-anchoring flips `156/750` short & `123/525` long bin labels.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 651)`

| mark | slot | timestamp (UTC) | price (\$) | note |
| --- | --- | --- | --- | --- |
|  | input[-1] | 2023-02-08 20:55:00 | 103.53 | Last pre-news close |
|  | NEWS | 2023-02-09T10:44:00Z | — | Published off-hours |
| **BAD** | output[0] | 2023-02-09 14:30:00 | 109.21 | Overnight jump (+5.49%) ignored by old anchor |
| **BAD** | output[1] | 2023-02-09 14:35:00 | 109.41 | Old label: `+0.09%` (neutral) vs. true: `+5.59%` (`>+4%`) |

### Issue 56: Cold-started `out_macd` and `out_upper_bb` `[T2 High · New in Repo]`
- **What is wrong:** Technical indicators for `output_window` were computed from scratch at bar 0, forcing `out_macd[0] == 0.0` in 100% of files.
- **Verified scope:** `100%` of aligned finance files (`750` short + `525` long).
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 0)`

### Issue 58: Thinly traded flatline instances (>12 contiguous zero-trade bars) `[T2 High · New in Repo]`
- **What is wrong:** Illiquid micro-caps had over an hour of consecutive zero-trade bars (led by `RDI` with `53` contiguous bars / `92.1%` fill).
- **Verified scope:** `18 / 750` `aligned_short` instances (`0` in QAshort / long).
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 581, RDI)`

### Issue 59: 53 non-English articles & 3 multi-language duplicate releases `[T2 High · New in Repo]`
- **What is wrong:** Dataset includes press releases in 10 non-English languages (`fr`, `da`, `sv`, `de`, `es`, `zh`, `ja`, `lt`, `nl`, `it`), including 3 translated duplicates of the same event.
- **Verified scope:** `53 / 2,264` finance pairs (`21` aligned_short, `12` QAshort, `8` aligned_long, `12` QAlong).
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 63, Spanish GlobeNewswire)`

### Issue 8: Mixed JSON integers and floats in finance QA windows `[T3 Medium · External v0]`
- **What is wrong:** Whole-number prices are stored as JSON `int` (`110`) next to `float` (`110.17`), printing inconsistently in prompts.
- **Verified scope:** `868 / 1,007` finance QA files (`453` short, `415` long).
- **Instance cited:** `data/processed/finance/QAshort/1003_RHI.json (input_window indices 55–60)`

### Issue 11: Malformed LLM article labels in raw `news_labeled_20000` `[T3 Medium · External v0]`
- **What is wrong:** LLM-generated labels contain empty strings, a lone `'['`, trailing commas, dash variants, and a comma-split bug in `label_sentiment` (`'sector'`, `'or market.'`).
- **Verified scope:** Raw news (`20,000` rows): `label_time` (`9` malformed), `label_type` (`1` empty), `label_sentiment` (`2` empty + `2` comma-split).
- **Instance cited:** `data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet (row 8108)`

### Issue 12: Technical indicator series hold `NaN` `[T3 Medium · External v0]`
- **What is wrong:** Rolling std at index 0 produces `NaN` in Bollinger Bands, which strict Parquet JSON rejects.
- **Verified scope:** `1,275 / 1,275` aligned finance files (`750` short + `525` long).
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 0)`

### Issue 9: Provenance gap — no ticker column in aligned parquet or raw stock shards `[T4 Low · External v0]`
- **What is wrong:** Aligned parquet rows and raw `stock_ohlcv` shards omit `ticker`/`symbol`, preventing direct join back to the stock.
- **Verified scope:** `750 + 525` aligned rows; `282` raw stock shards (`2,993` rows).
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 0)`

---

## 2. Weather Data (11 issues: 7 external + 4 new)

### Issue 13: 55.5%–57.6% of weather temperatures are synthetic linear interpolation `[T1 Critical · External v0]`
- **What is wrong:** Left-merging onto an exact `:00:00` hourly grid discarded all hourly `:53` METAR readings, leaving ~60% of values linearly interpolated.
- **Verified scope:** `55.5%–57.6%` overall (`59.2%–62.9%` in forecast targets) across `1,596,264` points.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json` (`30.0 → 28.333 → 26.667 → 25.0 °C`)

### Issue 14: Constant (flatline) weather forecast targets `[T1 Critical · External v0]`
- **What is wrong:** When a window starts on a rare minute (`:37`), left-merge matches only 1 reading and `ffill()` repeats it across all forecast hours.
- **Verified scope:** `338` files (`124` aligned_short, `108` aligned_long, `50` QAshort, `56` QAlong).
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00012849_17.json` (all 24 target hours = `28.0 °C`)

### Issue 15: Weather target with all `NaN` values `[T1 Critical · External v0]`
- **What is wrong:** Every value in `output_window` is `NaN`, making forecasting and evaluation undefined.
- **Verified scope:** `2` files (`USW00013960_25.json` in `QAshort` and `QAlong`).
- **Instance cited:** `data/processed/weather/QAshort/USW00013960_25.json`

### Issue 16: Weather timestamps are naive UTC with no timezone metadata `[T1 Critical · External v0]`
- **What is wrong:** Timestamps have no timezone offset; winter diurnal peaks occur at `18:00–00:00` stored time (US local noon–4 PM), creating a 5–10 hour mismatch with local-time text.
- **Verified scope:** All `5,291` weather files (`49` stations).
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json`

| mark | stored timestamp (naive UTC) | actual local time | temp (°C) |
| --- | --- | --- | --- |
| **BAD** | 2013-09-09 00:00:00 | 18:00 MDT (UTC-6) | 30.0 |
| **BAD** | 2013-09-09 01:00:00 | 19:00 MDT (UTC-6) | 28.33 |
| **BAD** | 2013-09-09 03:00:00 | 21:00 MDT (UTC-6) | 25.0 |

### Issue 17: Post-event temporal leakage in weather input windows `[T1 Critical · External v0]`
- **What is wrong:** Input slices the full calendar day through `23:00` UTC of the event `END` date, exposing hours after the event ended.
- **Verified scope:** `56.4%–57.6%` of windows (`LST→UTC`) / `95.9%` (`naive UTC`); `1,959/1,959` aligned short end at hour `23`.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00023174_0.json` (`END = 06:30 PST = 14:30 UTC`, input runs through `23:00 UTC` — `+8.5 h` leak)

### Issue 64: 91.2% of weather narratives explicitly cite local clock times `[T1 Critical · New in Repo]`
- **What is wrong:** Weather event reports reference `AM/PM` and US local timezones (`EDT/EST/CST/MST/PST`) that disagree with the naive UTC series by 5–10 hours.
- **Verified scope:** `1,784 / 1,956` weather narratives (`91.2%`).
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json` (`'0100 mdt'` / `'2100 mdt'`)

### Issue 19: Physically impossible values in raw weather Parquet `[T2 High · External v0]`
- **What is wrong:** Raw sensor table contains impossible extremes: wind `439.1 m/s` (Mach 1.3), temperature `500.0 °C`, and station pressure `111.0` & `1,352.3 hPa`.
- **Verified scope:** Raw weather Parquet (`49` stations; also `817.8 mm` 24h precip, extreme but possible).
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00012894_27.json` & `data/raw/weather/timeseries/data/*.parquet`

### Issue 61: Calendar-day cutoff `.ffill()` overwrite bug `[T2 High · New in Repo]`
- **What is wrong:** Late-starting output days (`05:53`) spilled past midnight into the next calendar day; because raw data stopped at midnight, `.ffill()` overwrote 5 real hours with a flat constant (`16.0` / `22.8`).
- **Verified scope:** `5` verified overwrite cases.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00013904_2.json`

### Issue 62: Severe auxiliary channel missingness (95.5% precip, 11.5% wind) `[T2 High · New in Repo]`
- **What is wrong:** `precipitation_3_hour` is missing in `95.2%–95.9%` of hourly slots; `u/v_wind` is missing in `11.0%–11.9%` (`78.5%` caused by `wind_direction=NaN` on calm `wind_speed==0` rows).
- **Verified scope:** All `5,291` multivariate weather windows.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days_multi/USW00003017_0.json`

### Issue 63: 4 physically impossible `relative_humidity` spikes in processed windows `[T2 High · New in Repo]`
- **What is wrong:** Processed weather windows contain relative humidity above `100%` (`1,222.0%`, `122.0%`, `108.0%`, `102.0%`).
- **Verified scope:** `4` instances across `aligned_short` and `aligned_long`.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00094846_21.json (RH = 1,222.0%)`

### Issue 18: `hasrain` field exists only in weather short aligned files `[T4 Low · External v0]`
- **What is wrong:** `hasrain` is present on all `1,959` short aligned files but absent from long aligned and both weather QA cells.
- **Verified scope:** `1,959 / 1,959` aligned_short; `0` in other 3 weather cells.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json` vs. `aligned_in14days_out3days/USW00003017_0.json`

---

## 3. Shared & QA Data (7 issues: 6 external + 1 new)

> [!NOTE]
> **Revisit after dataset rebuild:** All QA items in this section (`#21`, `#24`, `#25`, `#26`, `#27`, `#65`) are deferred to be revisited after rebuilding the dataset.

### Issue 25: Finance QA short — contradicted, ambiguous, or no-fit answers *(AI judge)* `[T1 Critical · External v0 · Revisit After Rebuild]`
- **What is wrong:** AI-assisted audit flagged most short finance MCQA keys as contradicted, multi-fit, or unsupported by the series.
- **Verified scope:** Screening of `471`: `40` contradicted, `56` multi-fit, `151` none-fit, `77` clean.
- **Instance cited:** `data/processed/finance/QAshort/1003_RHI.json`

### Issue 26: Finance QA long — keyed option contradicted by prices *(AI judge + spot-checked)* `[T1 Critical · External v0 · Revisit After Rebuild]`
- **What is wrong:** Keyed answers directly contradict the output price trajectory (`6161_TDS.json` keys "downward movement" while price rises \$19.00 → \$20.39, `+7.3%`; `7238_DLR.json` keys "minor recovery" while price drops `-5.0%`).
- **Verified scope:** `76 / 495` keyed options `not_supported`; `11` priority files.
- **Instance cited:** `data/processed/finance/QAlong/6161_TDS.json` (and `QAlong/7238_DLR.json`)

### Issue 27: Weather QA — contradicted or unsupported answers *(AI judge)* `[T1 Critical · External v0 · Revisit After Rebuild]`
- **What is wrong:** AI-assisted audit found most weather MCQA questions have contradicted keys or no demonstrably supported option.
- **Verified scope:** Short: `139` contradicted, `503` none-fit / `645`; Long: `55` / `671` / `728`.
- **Instance cited:** `data/processed/weather/QAshort/USW00003017_19.json`

### Issue 65: Weather QA answer staleness after window rebuild `[T1 Critical · New in Repo · Revisit After Rebuild]`
- **What is wrong:** Existing weather MCQA questions reference date ranges and temperature trends generated from the old interpolated, leaked windows.
- **Verified scope:** All `1,372` weather QA files (`644` QAshort, `728` QAlong).
- **Instance cited:** `data/processed/weather/QAshort/USW00003017_25.json`

| mark | idx | v0 timestamp | v0 temp (°C) | clean timestamp | clean temp (°C) |
| --- | --- | --- | --- | --- | --- |
| **BAD** | 0 | 2018-06-20 00:00:00 | 21.1 | 2018-06-19 13:53:00 | 16.1 |
| **BAD** | 2 | 2018-06-20 02:00:00 | 14.75 | 2018-06-19 15:53:00 | 20.6 |
| **BAD** | 4 | 2018-06-20 04:00:00 | 13.9 | 2018-06-19 17:53:00 | 25.6 |

### Issue 21: 24 weather MCQA questions lack `A)` option markers `[T3 Medium · External v0 · Revisit After Rebuild]`
- **What is wrong:** `22` weather MCQA questions use `A.` periods instead of `A)`, and `2` long questions omit options altogether.
- **Verified scope:** `24 / 1,373` weather QA (`9` short, `15` long); `0 / 1,007` finance QA. Still `24` in `weather_clean`.
- **Instance cited:** `data/processed/weather/QAshort/USW00012815_18.json`

### Issue 53: `U+FFFD` encoding corruption in weather narrative text `[T3 Medium · External v0]`
- **What is wrong:** Non-ASCII punctuation (e.g. 3-byte UTF-8 curly apostrophes) is stored literally as `\ufffd` escapes in the Hub JSON files.
- **Verified scope:** `246` v0 weather files (`94/94/30/28`) + `2` raw finance news bodies; `324` files in `weather_clean`.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json`

### Issue 24: Generation code for QA, correlation, and synthetic weather reports is not public `[T4 Low · External v0 · Revisit After Rebuild]`
- **What is wrong:** `create_correlation.py` and `create_mcqa.py` are `0` bytes; weather QA and synthetic report scripts are absent from the repo.
- **Verified scope:** All QA and correlation labels.
- **Instance cited:** `data_preparation/finance/create_mcqa.py` & `create_correlation.py`

---

## 4. Data Prep Pipeline (12 issues: 10 external + 2 new)

### Issue 66: Zero Parquet support in original loaders `[T3 Medium · New in Repo]`
- **Where:** `data_preparation/`, `evaluation/` (e.g. `evaluation/finance/value_prediction.py:53–55`)
```python
# Every original loader globs *.json, while 4 HF datasets are served as .parquet
for json_file in directory_path.glob("*.json"):   # <-- finds 0 files on HF Parquet folders
    with open(json_file, "r") as file:
        data = json.load(file)
```

### Issue 28: `read_folder_of_json` wrapper mismatch skips 100% of articles `[T4 Low · External v0]`
- **Where:** `data_preparation/finance/utils.py:340` & `create_pairs.py:137–139`
```python
json_data_list.append({"file_name": file_name, "data": json_data})  # wraps inside "data"
for news in news_list:
    if "content" not in news or "tickers" not in news:
        continue   # <-- 100% of articles skipped; script writes 0 pairs
```

### Issue 29: Finance timestamps depend on machine local timezone `[T4 Low · External v0]`
- **Where:** `data_preparation/finance/utils.py:163,172,215–217`
```python
timestamps = [datetime.utcfromtimestamp(ts / 1000.0) for ts in timestamps_ms]  # naive UTC
return {
    "input_timestamps": [x.timestamp() for x in input_timestamps],   # <-- reads naive UTC as local TZ!
    "output_timestamps": [x.timestamp() for x in output_timestamps], # <-- shifts by server TZ
}
```

### Issue 30: Finance sampler picks rows by position (`[::interval/300]`) `[T4 Low · External v0]`
- **Where:** `data_preparation/finance/utils.py:197–212`
```python
sample_every = int(to_timedelta(input_granularity, input_granularity_unit).total_seconds() / (5*60))
input_timestamps = [ts for ts in timestamps if input_window_start <= ts < input_window_end][::sample_every]  # <-- 1 missing bar shifts all later bars
input_values = [values[i] for i, ts in enumerate(timestamps) if ts in input_timestamps]  # <-- duplicates inflate values (Issue 1)
```

### Issue 31: `timedelta(months=size)` raises `TypeError` `[T4 Low · External v0]`
- **Where:** `data_preparation/finance/utils.py:186–187`
```python
elif unit == "months":
    return timedelta(months=size)   # <-- TypeError: timedelta has no "months" keyword arg
```

### Issue 32: `convert_iso8601_to_datetime_and_timestamp` says nanoseconds, returns milliseconds `[T4 Low · External v0]`
- **Where:** `data_preparation/finance/utils.py:346–364`
```python
timestamp_ns = int(dt.timestamp() * 1e3)   # <-- returns ms, not ns (off by 10^6)
```

### Issue 33: `calculate_stock_trend` returns `float('nan')` label on NaN change `[T4 Low · External v0]`
- **Where:** `data_preparation/finance/utils.py:296–298`
```python
output_bin_label = pd.cut([output_percentage_change], bins=bins, labels=labels, include_lowest=True)[0]  # <-- float('nan') on NaN input
```

### Issue 34: Pair index `global_idx` increments on failed tickers `[T4 Low · External v0]`
- **Where:** `data_preparation/finance/create_pairs.py:310–313`
```python
except Exception as e:
    global_idx += 1   # <-- increments even on failed tickers, leaving gaps in file IDs
    continue
```

### Issue 35: `interpolate_temperature_data` starts grid at minute of first reading `[T4 Low · External v0]`
- **Where:** `data_preparation/weather/create_pairs.py:93–106`
```python
full_hours = pd.date_range(start=df.index.min(), periods=hours, freq='h')  # <-- anchors to :00, :37, :09
merged_data = full_day_df.merge(df, left_index=True, right_index=True, how="left")  # <-- drops :53 METAR rows (Issues 13–15)
```

### Issue 36: `extract_temperature_data` slices full calendar days up to UTC `END` date `[T4 Low · External v0]`
- **Where:** `data_preparation/weather/create_pairs.py:37–45`
```python
target_date = timestamp.date()  # <-- strips time of day
mask_before = (numbers_data['DATE'].dt.date >= before_start) & (numbers_data['DATE'].dt.date <= target_date)  # <-- leaks hours after END (Issue 17)
```

### Issue 37: Raw tables lack IDs and raw-to-processed weather script is missing `[T4 Low · External v0]`
- **Where:** `data_preparation/weather/create_pairs.py:126–127`
```python
numbers_data = pd.read_json(os.path.join(time_series_path, station_id + "_processed.json"))  # <-- raw HF Parquet has no station_id & prep script is missing
```

### Issue 67: Missing `stations.csv` and weather runner shell script `[T4 Low · New in Repo]`
- **Where:** `data_preparation/weather/create_pairs.py:181,187`
```python
id_list = pd.read_csv(args.station_file)["id"].tolist()  # <-- FileNotFoundError: stations.csv not in repo
```

---

## 5. Evaluation & Prompts (15 issues: 14 external + 1 new)

### Issue 39: Target leakage in all 6 finance forecast prompts `[T1 Critical · External v0]`
- **Where:** `evaluation/finance/value_prediction.py:94–127` (all 3 branches: `macd`, `bb`, `time`)
```python
output_ts = sample["output_window"]
designed_prompt = finance_mse_metaprompt_generation(
    start_datetime=datetime_list[0],
    end_datetime=datetime_list[-1],
    pred_end_datetime=output_ts[-1],  # <-- LEAKS final ground-truth target value into prompt text!
)
```

### Issue 38: Finance trend prompt hardcoded `"1-hour intervals over the last month"` `[T2 High · External v0]`
- **Where:** `evaluation/finance/meta_prompt.py` (upstream `394a9d27`; patched in HEAD `832d5b04`)
```python
# Hardcoded for BOTH short (7 days of 5-min bars) and long (30 days of 1-hr bars) in v0
- This data includes stock prices recorded at 1-hour intervals over the last month from {timestamps[0]} to {timestamps[-1]}.
```

### Issue 46: Silent `try/except` skips failed samples without reporting subset size `[T2 High · External v0]`
- **Where:** `evaluation/finance/value_prediction.py:247`, `evaluation/weather/indicator_prediction.py:143`
```python
except Exception as e:
    print(f"Skipping {idx} due to error: {e}")   # <-- silently dropped; skipped count never saved
```

### Issue 47: Forecast means drop `MSE > 100` (`> 10` MACD) while `total_samples` counts them `[T2 High · External v0]`
- **Where:** `evaluation/finance/value_prediction.py:182–219,252–258`
```python
if args.indicator == "time" and mse > 100:
    continue   # <-- catastrophic errors vanish from cumulative_mse!
summary = {"total_samples": len(result_list), "mse": np.mean(cumulative_mse)}  # <-- still counts dropped samples
```

### Issue 50: Substring accuracy check scores `"not increasing"` as `"increasing"` `[T2 High · External v0]`
- **Where:** `evaluation/utils.py:57–59`
```python
correct_pred = sum(1 for result in result_list if result["ground_truth"] in result["predict"])  # <-- "increasing" in "not increasing" == True
```

### Issue 51: MCQA accuracy reads only `predict.strip()[0]` `[T2 High · External v0]`
- **Where:** `evaluation/utils.py:111–118`
```python
predition = result["predict"].strip()[0].upper()   # <-- "The answer is A" -> "T" (wrong); "" -> IndexError
```

### Issue 41: Weather indicator GT rounded to 1 decimal, decoder checks 2 decimals `[T3 Medium · External v0]`
- **Where:** `evaluation/utils.py:161` vs. `evaluation/weather/meta_prompt.py:235–237`
```python
diff = round(daily_max - daily_min, 1)            # GT rounded to 1 decimal
if round(highest_temp - lowest_temp, 2) != round(temp_diff, 2):  # <-- decoder checks 2 decimals
    raise ValueError(...)
```

### Issue 42: `--in_days` and `--out_days` printed in prompt without slicing arrays `[T3 Medium · External v0]`
- **Where:** `evaluation/weather/indicator_prediction.py:86–93`
```python
past_temperatures=sample["input_window"],  # <-- full array passed unsliced
past_days=args.in_days,                    # <-- prompt states args.in_days even if array differs
```

### Issue 43: Weather MCQA prompt typo `between{start_datetime}` & hardcoded `1 hour` `[T3 Medium · External v0]`
- **Where:** `evaluation/weather/meta_prompt.py:212`
```python
query = f"{past_days}-day temperature time series between{start_datetime} to {end_datetime}, time interval is 1 hour:"
```

### Issue 45: Rigid response parsers reject valid alternative formats `[T3 Medium · External v0]`
- **Where:** `evaluation/weather/meta_prompt.py:228`, `evaluation/finance/meta_prompt.py:326–330`
```python
match = re.fullmatch(pattern, output)                       # <-- fails if field order differs
return re.findall(r'\^+(.*?)\^+', answer)[-1]               # <-- IndexError if no ^ carets
```

### Issue 48: Wrong-length forecasts stretched to target length via `np.interp` `[Open Decision · External v0]`
- **Status:** Open design decision — not yet confirmed as an issue; revisit and decide whether to keep interpolation or penalize/reject wrong-length forecasts.
- **Where:** `evaluation/finance/value_prediction.py:151–155`
```python
predict_ts = np.interp(np.linspace(0, 1, len(output_ts)), np.linspace(0, 1, len(predict_ts)), predict_ts)
```

### Issue 49: `calculate_mape` masks out `y_true == 0` (ignores errors at `0 °C`) `[T3 Medium · External v0]`
- **Where:** `evaluation/utils.py:49–54`
```python
mask = y_true != 0   # <-- silently drops all 0.0 °C targets from MAPE
return np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100
```

### Issue 52: Empty run writes `NaN` or raises; malformed QA file crashes whole run `[T3 Medium · External v0]`
- **Where:** `evaluation/finance/value_prediction.py:254`, `evaluation/weather/indicator_prediction.py:154`
```python
summary = {"total_samples": len(result_list), "mse": np.mean(cumulative_mse)}  # <-- NaN on empty run
```

### Issue 68: `trend_classification.py` checks wrong key for `timestamp_ms` & misspells `'negtive'` `[T3 Medium · New in Repo]`
- **Where:** `evaluation/finance/trend_classification.py:73,139–140`
```python
"timestamp_ms": datetime.utcfromtimestamp(...) if "timestamp_ms" in data else None  # <-- lives in data["text"], not data
regrouped_labels = {"<-4%": 'negtive', "-2% ~ -4%": 'negtive', ...}                 # <-- typo ("negtive")
```

### Issue 40: Weather indicator `--out_days` argument is accepted but unused `[T4 Low · External v0]`
- **Where:** `evaluation/weather/indicator_prediction.py:41`, `evaluation/utils.py:159–160`
```python
parser.add_argument("--out_days", type=int, default=1)
daily_max = float(np.max(temperatures, axis=1)[0])   # <-- always indexes day [0]; --out_days unused
```

---

## 6. Resolution Status Across Both Repos (`MTBench` vs. `MTBench-Original`)

Compares what is solved in **`MTBench`** (`c:\Users\Mike\vscode\MTBench`, using `v2` builders + `--prep-mode fixed` + `--scoring-mode fixed`) vs. **`MTBench-Original`** (`c:\Users\Mike\vscode\MTBench-Original`, using `*_tradingdays_mv`, `weather_clean*`, and HEAD `832d5b04`).

Together, the two repos already solve **`56 / 63` (`88.9%`)** of all verified issues.

| Resolution Bucket | Count | Issue IDs | Summary |
| --- | ---: | --- | --- |
| **Solved in BOTH repos** | **29** | `1, 2, 3, 4, 6, 8, 9, 12, 14, 15, 16, 17, 19, 28–38, 56, 61, 63, 66, 67` | Core data windows, boundaries, weather QC, warm-started technicals, and legacy prep pipeline (`28–37, 66–67` superseded here / fixed in `MTBench`). |
| **Solved here, partial in `MTBench`** | **5** | `5, 7, 13, 54, 64` | Fixed input lengths (`#5`), stale/look-ahead bar removal (`#7, #54`), zero-gap NOAA weather patching (`#13`), and explicit local-time arrays (`#64`). |
| **Solved ONLY here (`MTBench-Original`)** | **6** | `55, 57, 58, 59, 60, 62` | Pre-news overnight return anchor (`#55`), point-in-time split adjustment (`#57`), flatline micro-cap filter (`#58`), English-only filter (`#59`), US-exchange filter (`#60`), 1h NOAA precip + calm-wind zeroing (`#62`). |
| **Solved ONLY in `MTBench` (other repo)** | **16** | `11, 18, 39, 40, 41, 42, 43, 45, 46, 47, 49, 50, 51, 52, 53, 68` | Raw news label normalization (`#11`), `hasrain` removed in v2 (`#18`), `U+FFFD` text cleaning (`#53`), and all **13** remaining eval/prompt fixes (`#39–43, #45–47, #49–52, #68`). |
| **Deferred / Open Decisions (Both Repos)** | **7** | `21, 24, 25, 26, 27, 65` *(QA — revisit after dataset rebuild)* · `48` *(open decision — revisit whether to keep `np.interp`)* | All 6 QA items are to be revisited after rebuilding the dataset; `#48` is an open design decision (not confirmed as an issue yet). |

### Repo-by-Repo Totals (`63` Active Issues)

| Repository | Fully Solved / Superseded | Partially Solved | Not Solved |
| --- | ---: | ---: | ---: |
| **`MTBench` (`v2` + fixed prep/scoring)** | **45** *(71.4%)* | **5** *(7.9%)* | **13** *(20.6%)* |
| **`MTBench-Original` (rebuilt data + HEAD)** | **40** *(28 fixed + 12 superseded, 63.5%)* | **0** | **23** *(36.5%)* |

---

*Removed IDs from external inventory (retained for ID traceability, not reused): `10` (dataset card counts), `20` (50 vs. 49 stations), `22` (short/long overlap by design), `23` (single `train` split), `44` (legacy `ts_text`-only condition).*
