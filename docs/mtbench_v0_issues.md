# MTBench v0: Verified Issues (Organized by Category)

Lists **only the 63 verified issues** in MTBench v0 (`1–53` external inventory + `54–68` repo audits), grouped by **Data vs. Pipeline vs. Evaluation**.
- **Data issues (36)** include a **Toy example**, exact **Instance cited**, and **Real time-series tables** where applicable.
- **Pipeline & Evaluation issues (27)** include the **actual commented code snippet** showing the bug.
- Fixes and rebuild status are on a separate page: [mtbench_v0_fixes.md](mtbench_v0_fixes.md) / `docs/mtbench_v0_fixes.html`.

| Category | Issues | Critical (T1) | High (T2) |
| --- | ---: | ---: | ---: |
| **Finance Data** | 18 | 4 | 10 |
| **Weather Data** | 11 | 6 | 4 |
| **Shared & QA Data** | 7 | 4 | 0 |
| **Data Prep Pipeline** | 12 | 0 | 0 |
| **Evaluation & Prompts** | 15 | 1 | 5 |

## Finance Data (18 issues)

> Issues in the released finance price windows, timestamps, technical indicators, stock splits, news text, and ticker matching.

### Issue 2: Inclusive target boundary overlaps article publication `[T1 Critical · v0]`
- **What is wrong:** The first target bar has the exact same timestamp as published_utc (output_timestamps[0] == published_utc).
- **Verified scope:** 91 files (30 short, 20 long aligned; 20 short, 21 long QA) (`All 4 finance cells`)
- **Toy example:** Article published at 13:30:00. Target starts at 13:30:00 (`output_timestamps[0] == published_utc`), so the first target price is already known at publication time.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 2)`

### Issue 54: Nearest-neighbor bar snapping causes look-ahead & volume duplication `[T1 Critical · Repo]`
- **What is wrong:** Raw stock shards snapped missing 5-min marks to future 1-min bars (+3 min look-ahead) and copied volume/transactions verbatim across repeated slots.
- **Verified scope:** Raw stock_ohlcv shards (e.g. shard_0 row 2 idx 10489 & 18188–18190) (`data/raw/finance/stock_ohlcv`)
- **Toy example:** No trade happens at 10:05. Instead of carrying forward 10:00 with `volume=0`, the pipeline snaps to a *future* 10:08 bar (+3 min look-ahead) or copies `volume=1241` three times.
- **Instance cited:** `data/raw/finance/stock_ohlcv/shard_0.parquet (row 2, indices 10489 & 18188–18190)`

*Real time series: raw/finance/stock_ohlcv/shard_0.parquet row 2*

| mark | bar idx | grid timestamp | real_timestamp | volume / transactions | issue |
| --- | --- | --- | --- | --- | --- |
| **BAD** | 10489 | 2014-06-11 16:05:00 UTC | 2014-06-11 16:08:00 UTC | — | Look-ahead bias (+3 min future bar) |
|  | 18188 | 2014-10-30 17:05:00 UTC | 2014-10-30 17:06:00 UTC | volume=1241.0, transactions=12 | Original bar (O=24.03, C=24.025) |
| **BAD** | 18189 | 2014-10-30 17:10:00 UTC | 2014-10-30 17:06:00 UTC | volume=1241.0, transactions=12 | Volume & transactions double-counted |
| **BAD** | 18190 | 2014-10-30 17:15:00 UTC | 2014-10-30 17:06:00 UTC | volume=1241.0, transactions=12 | Volume & transactions triple-counted |

### Issue 57: 7 in-window stock splits create fake 50%–95% single-bar crashes `[T1 Critical · Repo]`
- **What is wrong:** Unadjusted stock prices contain 2:1 to 20:1 stock splits inside input/target windows (including TSLA 3:1 inside the target window).
- **Verified scope:** 7 instances (AMZN, TSLA, CSX, NEOG, NVDA, GME) (`aligned_short (1), aligned_long (4), QAlong (2)`)
- **Toy example:** A 20:1 stock split turns a flat $2,400 stock into $120 overnight. An unadjusted series shows a fake -95% single-bar crash with no real economic loss.
- **Instance cited:** `Unadjusted Massive bars matching aligned_in30days_out7days (TSLA 2022-08-17, AMZN 2022-06-10) & QAlong (NVDA 2021-08-18, GME 2022-08-19)`

### Issue 60: 19 foreign-exchange ticker collisions paired to wrong US stocks `[T1 Critical · Repo]`
- **What is wrong:** English press releases for TSX/TSXV/ASX/CSE/LSE companies were matched by ticker string to unrelated NYSE/NASDAQ stocks.
- **Verified scope:** 19 English instances (4 aligned_short, 1 QAshort, 5 aligned_long, 9 QAlong) (`All 4 finance cells`)
- **Toy example:** A Canadian mining company (`TSXV:RIO`, Rio2) publishes a financing release. The pipeline matches the symbol `RIO` to `NYSE:RIO` (Rio Tinto, ~$89/share).
- **Instance cited:** `data/processed/finance/QAshort/69_RIO.json`

### Issue 1: Window has different number of values than timestamps `[T2 High · v0]`
- **What is wrong:** Value filtering keeps every row whose timestamp appears in the sampled list, so duplicate timestamps inflate values far past timestamps.
- **Verified scope:** 117 / 525 aligned_long (112 in by 1–1,173 values, 74 out by 1–256; external inv. understated max as 30) (`finance/aligned_long`)
- **Toy example:** Sampled timestamps contain a duplicate: `[10:00, 10:00]`. The code runs `[v for t, v in zip(ts, vals) if t in sampled]` — matching both rows twice and bloating `values` far past `timestamps`.
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 408 vs. clean row 0)`

### Issue 3: Repeated consecutive timestamps (0 s step) `[T2 High · v0]`
- **What is wrong:** Two or more consecutive bars share the exact same timestamp; in 56 short windows, 0 s is the most common step.
- **Verified scope:** 237 files (182 aligned_short, 6 aligned_long, 49 QAshort); 56 short windows have 0 s mode (`All finance cells except QAlong`)
- **Toy example:** Five consecutive 5-minute bars all carry the exact same timestamp `13:39:00` and price `$2.90` (`step = 0 s`).
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 5, indices 0–5)`

### Issue 4: Uneven input spacing within one trading session `[T2 High · v0]`
- **What is wrong:** Consecutive in-session bars step by irregular intervals (e.g. 240 s or 360 s instead of 300 s); no finance window has uniform steps.
- **Verified scope:** 1,421 / 2,282 finance input windows; 0 / 2,282 have all steps equal (`All 4 finance cells`)
- **Toy example:** Instead of regular 300 s (5-min) steps, consecutive in-session bars step by `240 s`, `360 s`, `600 s`, `0 s` — breaking fixed-interval models.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 5; in-session steps 540 s, 2100 s)`

*Real time series: aligned_in7days_out1days row 5 (expected step: 300 s)*

| mark | idx | timestamp (UTC) | step | price |
| --- | --- | --- | --- | --- |
|  | 0 | 2022-04-21 13:30:00 | — | 2.89 |
| **BAD** | 1 | 2022-04-21 13:39:00 | 540 s | 2.9 |
| **BAD** | 2 | 2022-04-21 13:39:00 | 0 s | 2.9 |
| **BAD** | 3 | 2022-04-21 13:39:00 | 0 s | 2.9 |
| **BAD** | 4 | 2022-04-21 13:39:00 | 0 s | 2.9 |
| **BAD** | 5 | 2022-04-21 13:39:00 | 0 s | 2.9 |
| **BAD** | 6 | 2022-04-21 14:14:00 | 2100 s | 2.86 |
| **BAD** | 7 | 2022-04-21 14:14:00 | 0 s | 2.86 |

### Issue 5: Window lengths vary widely inside the same cell `[T2 High · v0]`
- **What is wrong:** Calendar-day slicing across weekends and holidays yields 26+ distinct lengths per cell, down to a 1-bar forecast target.
- **Verified scope:** Aligned short: in 275–402, out 1–81; aligned long ts: in 114–144, out 10–34 (`All 4 finance cells`)
- **Toy example:** Prompt assumes a fixed 1-day target, but calendar-day slicing across weekends/holidays produces `1` target bar in one file and `81` target bars in another.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 34: 1 target bar vs. row 124: 81 target bars)`

*Real time series: aligned_in7days_out1days row 34 (1 target bar) vs. row 124 (81 target bars)*

| mark | Row | in_len | out_len | output_timestamps (UTC) | output_window |
| --- | --- | --- | --- | --- | --- |
| **BAD** | row 34 (min target) | 353 | 1 | 2023-07-05 13:30:00 | 31.07 |
| **BAD** | row 124 (max target) | 389 | 81 | 2022-02-09 20:02:00 .. 2022-02-10 20:01:00 | 211.27 .. 210.32 |

### Issue 6: Long finance windows mix :00 and :30 clock phases `[T2 High · v0]`
- **What is wrong:** Position slicing [::12] on 78-bar trading days shifts hourly bars by 30 minutes every day.
- **Verified scope:** 727 / 924 clean long windows (322/408 aligned, 405/516 QA); 38.4% of days start at :30 (`finance/aligned_long, finance/QAlong`)
- **Toy example:** A US trading day has 78 five-minute bars. Slicing every 12th bar (`[::12]`) leaves `78 % 12 = 6` bars (30 min), so Day 1 lands on `:30` and Day 2 shifts to `:00`.
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 1)`

### Issue 7: Short timestamps are trade times (real_timestamp), off-grid & stale `[T2 High · v0]`
- **What is wrong:** Short stamps reflect raw trade times rather than bar boundaries, causing off-grid jitter and stale non-advancing timestamps.
- **Verified scope:** 15.6% aligned / 7.7% QA off 5-min grid; 3.51% / 0.30% stale (diff <= 0) (`finance/aligned_short, finance/QAshort`)
- **Toy example:** A bar labeled for the 10:05 slot actually stores a stale trade from 09:50 (`real_timestamp`), so timestamps drift off the 5-min grid or stop advancing.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 5; off-grid 13:39:00)`

*Real time series: aligned_in7days_out1days row 5 (off-grid & stale trade times)*

| mark | idx | timestamp (UTC) | price | grid check |
| --- | --- | --- | --- | --- |
|  | 0 | 2022-04-21 13:30:00 | 2.89 | on 5-min grid |
| **BAD** | 1 | 2022-04-21 13:39:00 | 2.9 | off-grid (+240 s) |
| **BAD** | 2 | 2022-04-21 13:39:00 | 2.9 | off-grid (+240 s) & stale |
| **BAD** | 3 | 2022-04-21 13:39:00 | 2.9 | off-grid (+240 s) & stale |
| **BAD** | 4 | 2022-04-21 13:39:00 | 2.9 | off-grid (+240 s) & stale |
| **BAD** | 5 | 2022-04-21 13:39:00 | 2.9 | off-grid (+240 s) & stale |

### Issue 55: Off-hours articles & overnight reaction gap dropped from trend labels `[T2 High · Repo]`
- **What is wrong:** 55%–61% of finance articles publish off-hours, yet output_percentage_change anchored to output[0] instead of input[-1], ignoring the overnight price jump.
- **Verified scope:** 60.8% aligned_short / 55.0% QAshort off-hours; re-anchoring flips 156/750 short & 123/525 long labels (`data_preparation/finance/utils.py:277`)
- **Toy example:** Company beats earnings at 17:00 ET (after-hours). Stock closes at `$100` (`input[-1]`) and opens next morning at `$112` (`output[0]`), then trades flat at `$112`. Original formula `(mean(output) - output[0]) / output[0]` = **0.0% (neutral)** — missing the +12% reaction!
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 651: in_last=$103.53, out_0=$109.21, old=+0.09% vs. true=+5.59%)`

*Real time series: aligned_in7days_out1days row 651 (overnight gap dropped)*

| mark | slot | timestamp (UTC) | price ($) | note |
| --- | --- | --- | --- | --- |
|  | input[-2] | 2023-02-08 20:50:00 | 103.35 | Pre-news trading |
|  | input[-1] | 2023-02-08 20:55:00 | 103.53 | Last pre-news close ($103.53) |
|  | NEWS | 2023-02-09T10:44:00Z | — | Published off-hours |
| **BAD** | output[0] | 2023-02-09 14:30:00 | 109.21 | Overnight jump to $109.21 (+5.49%) ignored by old anchor! |
| **BAD** | output[1] | 2023-02-09 14:35:00 | 109.41 | Old label: +0.09% (neutral) vs. true: +5.59% (>+4%) |

### Issue 56: Cold-started out_macd and out_upper_bb `[T2 High · Repo]`
- **What is wrong:** Technical indicators for output_window were computed from scratch at bar 0, forcing out_macd[0] == 0.0 in 100% of files.
- **Verified scope:** 100% of aligned finance files (750 short + 525 long) (`data_preparation/finance/create_pairs.py:228`)
- **Toy example:** Computing `MACD(output_window)` from scratch resets both EMAs to `output_window[0]`, forcing `out_macd[0] == 0.0` on every sample regardless of prior momentum.
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 0)`

### Issue 58: Thinly traded flatline instances (>12 contiguous zero-trade bars) `[T2 High · Repo]`
- **What is wrong:** Illiquid micro-caps had over an hour of consecutive zero-trade bars (led by RDI with 53 contiguous bars / 92.1% fill).
- **Verified scope:** 18 / 750 aligned_short instances (0 in QAshort / long) (`finance/aligned_short`)
- **Toy example:** An illiquid micro-cap (`RDI`) has zero trades for 53 consecutive 5-minute bars (4.4 hours), turning the series into a flat horizontal line.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 581, RDI — 53 contiguous 0-tx bars)`

*Real time series: aligned_in7days_out1days row 581 (RDI — 50 consecutive identical bars)*

| mark | idx | timestamp (UTC) | price ($) | status |
| --- | --- | --- | --- | --- |
| **BAD** | 340 | 2023-05-12 17:33:00 | 3.11 | flatline (zero trades) |
| **BAD** | 341 | 2023-05-12 17:33:00 | 3.11 | flatline (zero trades) |
| **BAD** | 342 | 2023-05-12 17:33:00 | 3.11 | flatline (zero trades) |
| **BAD** | 343 | 2023-05-12 17:33:00 | 3.11 | flatline (zero trades) |
| **BAD** | 344 | 2023-05-12 17:33:00 | 3.11 | flatline (zero trades) |
| **BAD** | 345 | 2023-05-12 17:33:00 | 3.11 | flatline (zero trades) |

### Issue 59: 53 non-English articles & 3 multi-language duplicate releases `[T2 High · Repo]`
- **What is wrong:** Dataset includes press releases in 10 non-English languages (fr, da, sv, de, es, zh, ja, lt, nl, it), including 3 translated duplicates of the same event.
- **Verified scope:** 53 / 2,264 finance pairs (21 aligned_short, 12 QAshort, 8 aligned_long, 12 QAlong) (`All 4 finance cells`)
- **Toy example:** An English benchmark prompt wraps a Spanish GlobeNewswire release (`"Mohawk Industries le invita a unirse..."`) and duplicates the same release in French and English.
- **Instance cited:** `data/processed/finance/aligned_in7days_out1days/data/train-00000-of-00001.parquet (row 63, Spanish GlobeNewswire)`

### Issue 8: Mixed JSON integers and floats in finance QA windows `[T3 Medium · v0]`
- **What is wrong:** Whole-number prices are stored as JSON ints (110) next to floats (110.17), printing inconsistently in prompts.
- **Verified scope:** 868 / 1,007 finance QA files (453 short, 415 long) (`finance/QAshort, finance/QAlong`)
- **Toy example:** One price list mixes JSON int `110` next to float `110.17`, so prompts render `110.24, 110.17, 110` inconsistently.
- **Instance cited:** `data/processed/finance/QAshort/1003_RHI.json (input_window indices 55–60)`

### Issue 11: Malformed LLM article labels in raw news_labeled_20000 `[T3 Medium · v0]`
- **What is wrong:** LLM-generated labels contain empty strings, a lone '[', trailing commas, dash variants, and a comma-split bug in label_sentiment.
- **Verified scope:** Raw news (20k): label_time (9 malformed), label_type (1 empty), label_sentiment (2 empty + 2 comma-split) (`data/raw/finance/news_labeled_20000`)
- **Toy example:** LLM label parser splits `"[1][a] Bullish: Optimistic outlook on a stock, sector, or market."` on commas, producing bogus labels `'sector'` and `'or market.'`.
- **Instance cited:** `data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet (row 8108)`

### Issue 12: Technical indicator series hold NaN `[T3 Medium · v0]`
- **What is wrong:** Rolling std at index 0 produces NaN in Bollinger Bands, which standard Parquet JSON rejects.
- **Verified scope:** 1,275 / 1,275 aligned finance files (750 short + 525 long) (`finance/aligned_short, finance/aligned_long`)
- **Toy example:** Standard deviation of 1 point is undefined (`NaN`), so `upper_bb[0]` and `lower_bb[0]` are `NaN` — breaking strict JSON parsers.
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 0)`

### Issue 9: Provenance gap: no ticker column in aligned parquet or raw stock shards `[T4 Low · v0]`
- **What is wrong:** Aligned parquet rows and raw stock_ohlcv shards omit ticker/symbol, preventing direct join back to the stock.
- **Verified scope:** 750 + 525 aligned rows; 282 raw stock shards (2,993 rows) (`finance/aligned_*, raw/finance/stock_ohlcv`)
- **Toy example:** An aligned parquet row has prices `[76.26, 80.74, ...]` and an article, but no `ticker` column — you cannot verify which stock the prices belong to without matching by price.
- **Instance cited:** `data/processed/finance/aligned_in30days_out7days/data/train-00000-of-00001.parquet (row 0 — no ticker column/key)`

*Real time series: aligned_in30days_out7days row 0 (no ticker attached)*

| mark | idx | timestamp (UTC) | price | ticker |
| --- | --- | --- | --- | --- |
| **BAD** | 0 | 2022-03-22 13:45:00 | 76.26 | (missing — no ticker column/key) |
| **BAD** | 1 | 2022-03-22 14:45:00 | 80.74 | (missing — no ticker column/key) |
| **BAD** | 2 | 2022-03-22 15:45:00 | 82.67 | (missing — no ticker column/key) |
| **BAD** | 3 | 2022-03-22 16:45:00 | 82.35 | (missing — no ticker column/key) |

## Weather Data (11 issues)

> Issues in the released weather temperature/multivariate series, synthetic interpolation, temporal leakage, timezones, and corrupt sensor values.

### Issue 13: 55.5%–57.6% of weather temperatures are synthetic linear interpolation `[T1 Critical · v0]`
- **What is wrong:** Left-merging onto an exact :00:00 hourly grid discarded all hourly :53 METAR readings, leaving ~60% of values linearly interpolated.
- **Verified scope:** 55.5%–57.6% overall (59.2%–62.9% in forecast targets) across 1,596,264 points (`All 4 weather cells`)
- **Toy example:** Raw station reports hourly at `:53` (`00:53, 01:53, 02:53`) plus 3-hourly synoptic reports at `:00`. Left-merging onto an exact `:00` grid drops all `:53` readings and draws straight lines between 3-hour points.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json`

### Issue 14: Constant (flatline) weather forecast targets `[T1 Critical · v0]`
- **What is wrong:** When a window starts on a rare minute, left-merge matches only 1 reading and ffill() repeats it across all forecast hours.
- **Verified scope:** 338 files: 124 aligned_short, 108 aligned_long, 50 QAshort, 56 QAlong (`All 4 weather cells (e.g. USW00012849_17.json)`)
- **Toy example:** First reading of the output day lands on an unusual minute (`:37`). No later reading lands on `:37`, so `ffill()` repeats `28.0 °C` across all 24 forecast hours.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00012849_17.json`

### Issue 15: Weather target with all NaN values `[T1 Critical · v0]`
- **What is wrong:** Every value in output_window is NaN, making forecasting and evaluation undefined.
- **Verified scope:** 2 files: USW00013960_25.json in QAshort and QAlong (`weather/QAshort, weather/QAlong`)
- **Toy example:** No observation lands on the starting minute (`:09`) in the output window, leaving all 24 target temperatures as `NaN`.
- **Instance cited:** `data/processed/weather/QAshort/USW00013960_25.json (and QAlong/USW00013960_25.json)`

### Issue 16: Weather timestamps are naive UTC with no timezone metadata `[T1 Critical · v0]`
- **What is wrong:** Timestamps have no timezone offset; winter diurnal peaks occur at 18:00–00:00 stored time (US local noon–4 PM), creating a 5–10 hour mismatch with local-time text.
- **Verified scope:** All 5,291 weather files (49 stations) (`All 4 weather cells`)
- **Toy example:** Report text says *"Severe thunderstorm struck at 2:00 PM EST."* Series timestamp says `19:00:00` (UTC, no timezone tag). A model aligns the storm 5 hours too late.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json`

*Real time series: weather/aligned_short/USW00003017_0.json (naive UTC vs. actual Denver MDT)*

| mark | stored timestamp (naive UTC) | actual local time | temp (°C) |
| --- | --- | --- | --- |
| **BAD** | 2013-09-09 00:00:00 | 18:00 MDT (UTC-6) | 30.0 |
| **BAD** | 2013-09-09 01:00:00 | 19:00 MDT (UTC-6) | 28.33 |
| **BAD** | 2013-09-09 02:00:00 | 20:00 MDT (UTC-6) | 26.67 |
| **BAD** | 2013-09-09 03:00:00 | 21:00 MDT (UTC-6) | 25.0 |
| **BAD** | 2013-09-09 04:00:00 | 22:00 MDT (UTC-6) | 23.13 |

### Issue 17: Post-event temporal leakage in weather input windows `[T1 Critical · v0]`
- **What is wrong:** Input slices the full calendar day through 23:00 UTC of the event END date, exposing hours after the event ended.
- **Verified scope:** 56.4%–57.6% of windows (LST→UTC) / 95.9% (naive UTC); 1,959/1,959 aligned short end at hour 23 (`All 4 weather cells`)
- **Toy example:** Storm ends at 06:30 PST (14:30 UTC). Because the code slices the entire calendar day through 23:00 UTC, the input series includes **8.5 hours after the storm ended**.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00023174_0.json`

### Issue 64: 91.2% of weather narratives explicitly cite local clock times `[T1 Critical · Repo]`
- **What is wrong:** Weather event reports reference AM/PM and US local timezones (EDT/EST/CST/MST/PST) that disagree with the naive UTC series by 5–10 hours.
- **Verified scope:** 1,784 / 1,956 weather narratives (91.2%) (`data/processed/weather/`)
- **Toy example:** 91.2% (`1,784/1,956`) of weather reports explicitly name local clock times (`AM/PM`, `EDT/EST/PST`) while all univariate timestamps are naive UTC.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json (cites '0100 mdt' / '2100 mdt')`

*Real time series vs. narrative: weather/aligned_short/USW00003017_0.json*

| mark | Narrative quote (local time) | Stored series timestamp (naive UTC) | Offset |
| --- | --- | --- | --- |
| **BAD** | 'peak flows occurred near 0100 mdt' | 2013-09-12 07:00:00 (no TZ tag) | 6-hour mismatch |
| **BAD** | 'and 2100 mdt on the 12th' | 2013-09-13 03:00:00 (next calendar day UTC!) | 6-hour mismatch |

### Issue 19: Physically impossible values in raw weather Parquet `[T2 High · v0]`
- **What is wrong:** Raw sensor table contains impossible extremes: wind 439.1 m/s (Mach 1.3), temperature 500.0 °C, and station pressure 111.0 & 1,352.3 hPa.
- **Verified scope:** Raw weather Parquet (49 stations; also 817.8 mm 24h precip, extreme but possible) (`data/raw/weather/timeseries/`)
- **Toy example:** Raw sensor table reports `wind_speed = 439.1 m/s` (Mach 1.3), `temperature = 500.0 °C` (hotter than Venus), and `pressure = 111.0 hPa`.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00012894_27.json (wind 439.1 m/s) & data/raw/weather/timeseries/data/*.parquet`

### Issue 61: Calendar-day cutoff .ffill() overwrite bug `[T2 High · Repo]`
- **What is wrong:** Late-starting output days spilled past midnight into the next calendar day; because raw data stopped at midnight, .ffill() overwrote 5 real hours with a flat constant.
- **Verified scope:** 5 verified overwrite cases (e.g. USW00013904_2.json flat 16.0 / 22.8) (`weather/aligned_short, weather/aligned_long`)
- **Toy example:** Output day starts late at `05:53`, so 24 hourly steps spill into `00:53–04:53` of the *next* day. Because the query cut off at midnight, `.ffill()` overwrites 5 real next-day hours with a flat `16.0 °C`.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00013904_2.json`

### Issue 62: Severe auxiliary channel missingness (95.5% precip, 11.5% wind) `[T2 High · Repo]`
- **What is wrong:** precipitation_3_hour is missing in 95.2%–95.9% of hourly slots; u/v_wind is missing in 11.0%–11.9% (78.5% caused by wind_direction=NaN when wind_speed==0).
- **Verified scope:** All 5,291 multivariate weather windows (`data/processed/weather/*_multi`)
- **Toy example:** When wind is calm (`wind_speed == 0.0`), the sensor logs `wind_direction = NaN`, which turns `u_wind` and `v_wind` into `NaN` instead of `0.0`. Meanwhile `precip_3h` is missing in 95.5% of hourly slots.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days_multi/USW00003017_0.json`

*Real multivariate time series: aligned_in7days_out1days_multi/USW00003017_0.json (first 6 hours)*

| timestamp | temperature | relative_humidity | visibility | precipitation_3_hour | u_wind |
| --- | --- | --- | --- | --- | --- |
| 2013-09-08 19:00:00 | 27.73 | 28.0 | 16.09 | 0.0 | 4.85 |
| 2013-09-08 20:00:00 | 26.94 | 28.58 | 16.09 | 0.0 | 2.58 |
| 2013-09-08 21:00:00 | 25.0 | 33.0 | 16.09 | 0.0 | -0.26 |
| 2013-09-08 22:00:00 | 23.45 | 41.52 | 16.09 | 0.0 | 0.61 |
| 2013-09-08 23:00:00 | 19.93 | 53.23 | 16.09 | 0.0 | -0.66 |
| 2013-09-09 00:00:00 | 19.4 | 55.0 | 16.09 | 0.0 | -2.25 |

### Issue 63: 4 physically impossible relative_humidity spikes in processed windows `[T2 High · Repo]`
- **What is wrong:** Processed weather windows contain relative humidity above 100% (up to 1,222.0%).
- **Verified scope:** 4 instances: 1,222%, 122%, 108%, 102% RH (`weather/aligned_short, weather/aligned_long`)
- **Toy example:** Processed weather windows contain `relative_humidity = 1,222.0%` (valid physical range is 0–100%).
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00094846_21.json (RH = 1,222.0%)`

### Issue 18: hasrain field exists only in weather short aligned files `[T4 Low · v0]`
- **What is wrong:** hasrain is present on all 1,959 short aligned files but absent from long aligned and both weather QA cells.
- **Verified scope:** 1,959 / 1,959 aligned_short; 0 in other 3 weather cells (`weather/aligned_in7days_out1days`)
- **Toy example:** `hasrain` exists on all 1,959 short aligned weather files, but disappears completely on long aligned and weather QA files.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json (has 'hasrain') vs. aligned_in14days_out3days/USW00003017_0.json (absent)`

*Real instance: hasrain present in short aligned, absent in long aligned*

| mark | File | output[0] timestamp | output[0] temp (°C) | hasrain |
| --- | --- | --- | --- | --- |
|  | aligned_in7days_out1days/USW00003017_0.json | 2013-09-16 00:00:00 | 13.3 | False |
| **BAD** | aligned_in14days_out3days/USW00003017_0.json | 2013-09-16 00:00:00 | 13.3 | (key absent) |

## Shared & QA Data (7 issues)

> Issues affecting both domains: MCQA question/key quality, unparseable options, missing generation code, and UTF-8 encoding corruption.

### Issue 25: Finance QA short: contradicted, ambiguous, or no-fit answers (AI judge) `[T1 Critical · v0]`
- **What is wrong:** AI-assisted audit flagged most short finance MCQA keys as contradicted, multi-fit, or unsupported by the series.
- **Verified scope:** Screening of 471: 40 contradicted, 56 multi-fit, 151 none-fit, 77 clean (`finance/QAshort`)
- **Toy example:** Short finance MCQA asks which statement matches the post-news price, but either multiple options fit, none fit, or the keyed option contradicts the series.
- **Instance cited:** `data/processed/finance/QAshort/1003_RHI.json (screening across 471 QAshort files)`

*Real time series: finance/QAshort/1003_RHI.json (key: C; output_window samples)*

| out idx | timestamp (UTC) | price ($) |
| --- | --- | --- |
| 0 | 2021-10-25 14:05:00 | 113.66 |
| 10 | 2021-10-25 14:55:00 | 114.845 |
| 20 | 2021-10-25 15:45:00 | 114.6 |
| 77 | 2021-10-26 14:00:00 | 111.87 |

### Issue 26: Finance QA long: keyed option contradicted by prices (AI judge + spot-checked) `[T1 Critical · v0]`
- **What is wrong:** Keyed answers in 'which is correct' questions directly contradict the output price trajectory (confirmed on 6161_TDS.json and 7238_DLR.json).
- **Verified scope:** 76 / 495 keyed options not_supported; 11 priority files (`finance/QAlong`)
- **Toy example:** Keyed option B says *"downward movement of TDS shares over the 7-day period"*, while the actual target series rises from `$19.00` to `$20.39` (+7.3%).
- **Instance cited:** `data/processed/finance/QAlong/6161_TDS.json (also QAlong/7238_DLR.json)`

### Issue 27: Weather QA: contradicted or unsupported answers (AI judge) `[T1 Critical · v0]`
- **What is wrong:** AI-assisted audit found most weather MCQA questions have contradicted keys or no demonstrably supported option.
- **Verified scope:** Short: 139 contradicted, 503 none-fit / 645; Long: 55 / 671 / 728 (`weather/QAshort, weather/QAlong`)
- **Toy example:** Weather MCQA asks about next-day temperature trends, but AI screening flags 503/645 short and 671/728 long questions as having no demonstrably supported option.
- **Instance cited:** `data/processed/weather/QAshort/USW00003017_19.json (screening across 645 QAshort & 728 QAlong files)`

*Real time series: weather/QAshort/USW00003017_19.json (key: D; output_window samples)*

| out idx | timestamp (UTC) | temp (°C) |
| --- | --- | --- |
| 0 | 2018-04-14 00:00:00 | 2.2 |
| 6 | 2018-04-14 06:00:00 | 0.0 |
| 12 | 2018-04-14 12:00:00 | -0.6 |
| 18 | 2018-04-14 18:00:00 | 9.4 |
| 23 | 2018-04-14 23:00:00 | 12.8 |

### Issue 65: Weather QA answer staleness after window rebuild `[T1 Critical · Repo]`
- **What is wrong:** Existing weather MCQA questions reference date ranges and temperature trends generated from the old interpolated, leaked windows.
- **Verified scope:** All 1,372 weather QA files (644 QAshort, 728 QAlong) (`weather_clean/QAshort, weather_clean/QAlong`)
- **Toy example:** After fixing the 57% interpolated/leaked weather windows, old MCQA options still describe the old synthetic/leaked temperature curves.
- **Instance cited:** `data/processed/weather/QAshort/USW00003017_25.json`

*Real time series shift: USW00003017_25.json (v0 leaked/interpolated vs. weather_clean)*

| mark | idx | v0 timestamp | v0 temp (°C) | clean timestamp | clean temp (°C) |
| --- | --- | --- | --- | --- | --- |
| **BAD** | 0 | 2018-06-20 00:00:00 | 21.1 | 2018-06-19 13:53:00 | 16.1 |
| **BAD** | 1 | 2018-06-20 01:00:00 | 15.6 | 2018-06-19 14:53:00 | 17.2 |
| **BAD** | 2 | 2018-06-20 02:00:00 | 14.75 | 2018-06-19 15:53:00 | 20.6 |
| **BAD** | 3 | 2018-06-20 03:00:00 | 13.9 | 2018-06-19 16:53:00 | 21.7 |
| **BAD** | 4 | 2018-06-20 04:00:00 | 13.9 | 2018-06-19 17:53:00 | 25.6 |

### Issue 21: 24 weather MCQA questions lack A) option markers `[T3 Medium · v0]`
- **What is wrong:** 22 weather MCQA questions use 'A.' instead of 'A)', and 2 long questions contain no options at all.
- **Verified scope:** 24 / 1,373 weather QA (9 short, 15 long); 0 / 1,007 finance QA (`weather/QAshort, weather/QAlong`)
- **Toy example:** Parser looks for `A)`, `B)`, `C)`, `D)`. 22 weather questions use `A.` periods instead, and 2 long questions omit options altogether.
- **Instance cited:** `data/processed/weather/QAshort/USW00012815_18.json`

### Issue 53: U+FFFD encoding corruption in weather narrative text `[T3 Medium · v0]`
- **What is wrong:** Non-ASCII punctuation (e.g. curly apostrophes) is stored literally as \ufffd escapes in the Hub JSON files (not a Windows artifact).
- **Verified scope:** 246 v0 weather files (94/94/30/28) + 2 raw finance news bodies; 324 files in weather_clean (`All 4 weather cells`)
- **Toy example:** A 3-byte UTF-8 curly apostrophe (`’`, bytes `E2 80 99`) was decoded with replacement byte-by-byte, turning `County’s` into `Countys` inside the raw JSON.
- **Instance cited:** `data/processed/weather/aligned_in7days_out1days/USW00003017_0.json`

### Issue 24: Generation code for QA, correlation, and synthetic weather reports is not public `[T4 Low · v0]`
- **What is wrong:** create_correlation.py and create_mcqa.py are 0 bytes; weather QA and synthetic report scripts are absent from the repo.
- **Verified scope:** All QA and correlation labels (`data_preparation/finance/create_correlation.py, create_mcqa.py`)
- **Toy example:** `create_mcqa.py` and `create_correlation.py` are literally 0-byte empty files, so nobody can inspect or rerun how QA labels were created.
- **Instance cited:** `data_preparation/finance/create_mcqa.py & data_preparation/finance/create_correlation.py (both 0 bytes)`

## Data Prep Pipeline (12 issues)

> Bugs in the original data-preparation scripts (`data_preparation/`) that caused the data defects or prevent reproducing the dataset.

### Issue 66: Zero Parquet support in original loaders `[T3 Medium · Repo]`
- **What is wrong:** All original data_preparation/ and evaluation/ scripts hardcode .json loading, while 4 Hugging Face datasets are served as .parquet.
- **Verified scope:** All original finance & weather loaders (`data_preparation/, evaluation/`)
- **Code (`evaluation/finance/value_prediction.py:53–55 (same pattern across all original loaders)`):**
```python
# Every original loader globs *.json, while 4 HF datasets are served as .parquet
for json_file in directory_path.glob("*.json"):   # <-- finds 0 files on HF Parquet folders
    with open(json_file, "r") as file:
        data = json.load(file)
```

### Issue 28: read_folder_of_json wrapper mismatch skips 100% of articles `[T4 Low · v0]`
- **What is wrong:** read_folder_of_json wraps each item in {file_name, data}, but create_pairs.py checks 'content' and 'tickers' on the wrapper.
- **Verified scope:** 100% of articles skipped when running legacy create_pairs.py (`data_preparation/finance/create_pairs.py:138, utils.py:340`)
- **Code (`data_preparation/finance/utils.py:340 & create_pairs.py:117,137–139`):**
```python
# utils.py:340 — wraps each article JSON inside {"file_name": ..., "data": ...}
json_data_list.append({"file_name": file_name, "data": json_data})

# create_pairs.py:137–139 — checks keys on the outer wrapper, never unwrapping news["data"]
for news in news_list:
    if "content" not in news or "tickers" not in news:
        continue   # <-- 100% of articles are skipped; script writes 0 pairs
```

### Issue 29: Finance timestamps depend on machine local timezone `[T4 Low · v0]`
- **What is wrong:** Naive UTC datetimes from utcfromtimestamp() are converted via .timestamp(), which interprets them as local machine time.
- **Verified scope:** All runs of legacy finance sampler (`data_preparation/finance/utils.py:163,172,215,217`)
- **Code (`data_preparation/finance/utils.py:163,172,215–217`):**
```python
# utcfromtimestamp() returns a NAIVE datetime (tzinfo=None) representing UTC
timestamps = [datetime.utcfromtimestamp(ts / 1000.0) for ts in timestamps_ms]
...
# .timestamp() on a naive datetime interprets it as LOCAL machine time!
return {
    "input_timestamps": [x.timestamp() for x in input_timestamps],   # <-- shifts by server TZ
    "output_timestamps": [x.timestamp() for x in output_timestamps], # <-- shifts by server TZ
}
```

### Issue 30: Finance sampler picks rows by position ([::interval/300]) `[T4 Low · v0]`
- **What is wrong:** Assumes dense 5-min rows without gaps; a single missing row shifts all subsequent bars (root cause of Issues 1, 4, 6, 7).
- **Verified scope:** Legacy finance sampler (`data_preparation/finance/utils.py:197–212`)
- **Code (`data_preparation/finance/utils.py:197–212`):**
```python
# Assumes dense 5-minute rows with zero gaps; slices by row index [::sample_every]
sample_every = int(to_timedelta(input_granularity, input_granularity_unit).total_seconds() / (5*60))
input_timestamps = [
    ts for ts in timestamps if input_window_start <= ts < input_window_end
][::sample_every]   # <-- 1 missing bar shifts all later bars (causes Issues 4, 6, 7)
input_values = [
    values[i] for i, ts in enumerate(timestamps) if ts in input_timestamps  # <-- duplicates inflate values (Issue 1)
]
```

### Issue 31: timedelta(months=size) raises TypeError `[T4 Low · v0]`
- **What is wrong:** Python's datetime.timedelta does not accept a 'months' keyword argument.
- **Verified scope:** Any legacy run using unit='months' (`data_preparation/finance/utils.py:186–187`)
- **Code (`data_preparation/finance/utils.py:186–187`):**
```python
elif unit == "weeks":
    return timedelta(weeks=size)
elif unit == "months":
    return timedelta(months=size)   # <-- TypeError: datetime.timedelta has no "months" arg
```

### Issue 32: convert_iso8601_to_datetime_and_timestamp says nanoseconds, returns milliseconds `[T4 Low · v0]`
- **What is wrong:** Docstring and variable name say timestamp_ns, but the code multiplies by 1e3 (milliseconds).
- **Verified scope:** Legacy helper function (`data_preparation/finance/utils.py:346–364`)
- **Code (`data_preparation/finance/utils.py:346–364`):**
```python
def convert_iso8601_to_datetime_and_timestamp(iso8601_string):
    """Convert an ISO 8601 string to a datetime object and a timestamp in nanoseconds."""
    dt = datetime.strptime(iso8601_string, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    # Variable & docstring claim nanoseconds (1e9), but multiplies by 1e3 (milliseconds)!
    timestamp_ns = int(dt.timestamp() * 1e3)   # <-- returns ms, not ns (off by 10^6)
    return dt, timestamp_ns
```

### Issue 33: calculate_stock_trend returns float NaN label on NaN percentage change `[T4 Low · v0]`
- **What is wrong:** pd.cut([nan], ...)[0] produces float('nan') instead of a string bin label.
- **Verified scope:** Legacy trend helper (`data_preparation/finance/utils.py:296–298`)
- **Code (`data_preparation/finance/utils.py:296–298`):**
```python
# When percentage_change is NaN, pd.cut(...) returns float("nan") instead of a string label
input_bin_label = pd.cut([input_percentage_change], bins=bins, labels=labels, include_lowest=True)[0]
output_bin_label = pd.cut([output_percentage_change], bins=bins, labels=labels, include_lowest=True)[0]
```

### Issue 34: Pair index global_idx increments on failed tickers `[T4 Low · v0]`
- **What is wrong:** Exception handler increments global_idx before continuing, creating gaps in output file numbering.
- **Verified scope:** Legacy create_pairs.py (`data_preparation/finance/create_pairs.py:310–313`)
- **Code (`data_preparation/finance/create_pairs.py:284,307–313`):**
```python
save_name = f"{global_idx}_{ticker_name}"
...
except Exception as e:
    print(f"⚠ Error processing {ticker_name}: {e}")
    global_idx += 1   # <-- increments even on failed tickers, leaving gaps in file IDs
    continue
```

### Issue 35: interpolate_temperature_data starts grid at minute of first reading `[T4 Low · v0]`
- **What is wrong:** pd.date_range(start=df.index.min(), freq='h') + left merge drops :53 METAR rows (root cause of Issues 13–15).
- **Verified scope:** Legacy weather create_pairs.py (`data_preparation/weather/create_pairs.py:93,100`)
- **Code (`data_preparation/weather/create_pairs.py:93–106`):**
```python
# Anchors the hourly grid to whatever minute the first row has (:00, :37, :09...)
full_hours = pd.date_range(start=df.index.min(), periods=hours, freq='h')
...
# Left-merge drops all hourly :53 METAR observations when grid starts on :00!
merged_data = full_day_df.merge(df, left_index=True, right_index=True, how="left")
merged_data['temperature'] = merged_data['temperature'].interpolate(method='time').ffill().bfill()
```

### Issue 36: extract_temperature_data slices full calendar days up to UTC END date `[T4 Low · v0]`
- **What is wrong:** DATE.dt.date <= target_date includes hours after event END (root cause of Issue 17).
- **Verified scope:** Legacy weather create_pairs.py (`data_preparation/weather/create_pairs.py:37,44`)
- **Code (`data_preparation/weather/create_pairs.py:37–45`):**
```python
# Strips the time component from END_TIMESTAMP, keeping only the calendar date
target_date = timestamp.date()
before_start = target_date - pd.Timedelta(days=previous_days-1)
# Slices through 23:59 of target_date — leaking hours AFTER the event ended (Issue 17)
mask_before = (numbers_data['DATE'].dt.date >= before_start) & (numbers_data['DATE'].dt.date <= target_date)
```

### Issue 37: Raw tables lack IDs and raw-to-processed weather script is missing `[T4 Low · v0]`
- **What is wrong:** Original pairs cannot be rebuilt from Hugging Face raw tables using the original code.
- **Verified scope:** Raw finance & weather tables (`data_preparation/weather/create_pairs.py:127`)
- **Code (`data_preparation/weather/create_pairs.py:126–127`):**
```python
news_data = pd.read_json(os.path.join(news_path, "news_" + station_id + ".json"))
# Expects per-station *_processed.json, but raw HF Parquet has no station_id & prep script is missing
numbers_data = pd.read_json(os.path.join(time_series_path, station_id + "_processed.json"))
```

### Issue 67: Missing stations.csv and weather runner shell script `[T4 Low · Repo]`
- **What is wrong:** create_pairs.py requires stations.csv (line 187), which is not included in the repository.
- **Verified scope:** data_preparation/weather/ (`data_preparation/weather/create_pairs.py:187`)
- **Code (`data_preparation/weather/create_pairs.py:181,187`):**
```python
parser.add_argument("--station_file", type=str, default="stations.csv")
...
# FileNotFoundError: stations.csv was never committed to data_preparation/weather/
id_list = pd.read_csv(args.station_file)["id"].tolist()
```

## Evaluation & Prompts (15 issues)

> Bugs in the prompt builders, response parsers, and scoring metrics (`evaluation/`) that leak targets, drop large errors, or mis-score answers.

### Issue 39: Target leakage in all 6 finance forecast prompts `[T1 Critical · v0]`
- **What is wrong:** Finance forecast prompts pass output_ts[-1] (the final ground-truth value) into pred_end_datetime instead of an end date.
- **Verified scope:** All 6 finance forecast cells (100% of prompts) (`evaluation/finance/value_prediction.py:99,111,123`)
- **Code (`evaluation/finance/value_prediction.py:94–127 (all 3 branches: macd, bb, time)`):**
```python
elif args.indicator == "time":
    output_ts = sample["output_window"]   # <-- list of ground-truth future prices
    designed_prompt = finance_mse_metaprompt_generation(
        start_datetime=datetime_list[0],
        end_datetime=datetime_list[-1],
        pred_end_datetime=output_ts[-1],  # <-- LEAKS final target value into prompt text!
    )
```

### Issue 38: Finance trend prompt hardcoded '1-hour intervals over the last month' `[T2 High · v0]`
- **What is wrong:** Short-horizon trend classification prompt claimed 1-hour monthly bars even when given 7 days of 5-minute bars.
- **Verified scope:** All finance_trend_short prompts in upstream v0 (394a9d27) (`evaluation/finance/meta_prompt.py`)
- **Code (`evaluation/finance/meta_prompt.py (upstream commit 394a9d27)`):**
```python
# Hardcoded for BOTH short (7 days of 5-min bars) and long (30 days of 1-hr bars) in v0!
- This data includes stock prices recorded at 1-hour intervals over the last month from {timestamps[0]} to {timestamps[-1]}.
```

### Issue 46: Silent try/except skips failed samples without reporting subset size `[T2 High · v0]`
- **What is wrong:** Failed API calls or parse errors are silently dropped from result_list; models are scored on different unreported subsets.
- **Verified scope:** All evaluation loops with per-sample try/except (`evaluation/finance/value_prediction.py:247, evaluation/weather/indicator_prediction.py:143`)
- **Code (`evaluation/finance/value_prediction.py:79,247–248 (same in indicator_prediction.py:143)`):**
```python
for idx, sample in enumerate(data_list):
    try:
        ... # API call + parse + score; appends to result_list only on success
    except Exception as e:
        print(f"Skipping {idx} due to error: {e}")   # <-- silently dropped; skipped count never saved
```

### Issue 47: Forecast means drop MSE > 100 (> 10 MACD) while total_samples counts them `[T2 High · v0]`
- **What is wrong:** Catastrophic forecast errors are excluded from cumulative MSE/MAE/RMSE/MAPE, yet total_samples still reports len(result_list).
- **Verified scope:** All finance forecast runs (`evaluation/finance/value_prediction.py:182–219,253`)
- **Code (`evaluation/finance/value_prediction.py:182–219,252–258`):**
```python
# Catastrophic misses (MSE > 100 for time/bb, > 10 for macd) are skipped before cumulative_mse.append()
if args.indicator == "time" and mse > 100:
    continue   # <-- large errors vanish from the mean!
...
summary = {
    "total_samples": len(result_list),   # <-- STILL counts the dropped high-MSE samples
    "mse": np.mean(cumulative_mse),
}
```

### Issue 50: Substring accuracy check scores 'not increasing' as 'increasing' `[T2 High · v0]`
- **What is wrong:** calculate_acc checks `ground_truth in predict`, causing negated or multi-label predictions to pass.
- **Verified scope:** All classification evaluations using calculate_acc (`evaluation/utils.py:59`)
- **Code (`evaluation/utils.py:57–59`):**
```python
def calculate_acc(result_list, regrouped_labels = None):
    if regrouped_labels is None:
        # Substring check: "increasing" in "not increasing" evaluates to True!
        correct_pred = sum(1 for result in result_list if result["ground_truth"] in result["predict"])
```

### Issue 51: MCQA accuracy reads only predict.strip()[0] `[T2 High · v0]`
- **What is wrong:** Replies like 'The answer is A' extract 'T' (marked wrong), and empty replies crash with IndexError.
- **Verified scope:** All MCQA evaluations (`evaluation/utils.py:115–116`)
- **Code (`evaluation/utils.py:111–118`):**
```python
def calculate_mcqa_acc(result_list):
    for result in result_list:
        predition = result["predict"].strip()
        predition = predition[0].upper()   # <-- "The answer is A" -> "T" (wrong); "" -> IndexError
        if predition == result["ground_truth"]:
```

### Issue 41: Weather indicator GT rounded to 1 decimal, decoder checks 2 decimals `[T3 Medium · v0]`
- **What is wrong:** get_temperature_diff_max_min rounds diff to 1 decimal, while decode_temperature_indicator checks equality at 2 decimals, rejecting valid replies.
- **Verified scope:** All weather indicator evaluations (`evaluation/utils.py:161 vs evaluation/weather/meta_prompt.py:235`)
- **Code (`evaluation/utils.py:161 vs evaluation/weather/meta_prompt.py:235–237`):**
```python
# evaluation/utils.py:161 — ground truth rounded to 1 decimal place
diff = round(daily_max - daily_min, 1)

# evaluation/weather/meta_prompt.py:235–237 — decoder checks equality at 2 decimals!
expected_diff = round(highest_temp - lowest_temp, 2)
if expected_diff != round(temp_diff, 2):   # <-- rejects replies that agree at 1 decimal
    raise ValueError(f"Inconsistent temperature difference. The output is: {output}")
```

### Issue 42: --in_days and --out_days printed in prompt without slicing arrays `[T3 Medium · v0]`
- **What is wrong:** CLI arguments change the prompt's stated day count without slicing input_window or output_window.
- **Verified scope:** All weather indicator/trend/forecast scripts (`evaluation/weather/indicator_prediction.py:86–93`)
- **Code (`evaluation/weather/indicator_prediction.py:86–93`):**
```python
designed_prompt = temperature_indicator_metaprompt_generation(
    text=sample["text"],
    past_temperatures=sample["input_window"],   # <-- full array passed unsliced
    past_days=args.in_days,                     # <-- prompt states args.in_days even if array differs
)
```

### Issue 43: Weather MCQA prompt typo 'between{start_datetime}' & hardcoded '1 hour' `[T3 Medium · v0]`
- **What is wrong:** Missing space before start_datetime and hardcoded 1-hour interval string in every weather MCQA prompt.
- **Verified scope:** 100% of weather MCQA prompts (`evaluation/weather/meta_prompt.py:212`)
- **Code (`evaluation/weather/meta_prompt.py:212`):**
```python
# Missing space after "between" -> prints "between2013-09-09", and hardcodes "1 hour"
query = f"{past_days}-day temperature time series between{start_datetime} to {end_datetime}, time interval is 1 hour:"
```

### Issue 45: Rigid response parsers reject valid alternative formats `[T3 Medium · v0]`
- **What is wrong:** Weather indicator decoder requires exact re.fullmatch field order; finance parse_cls_response raises IndexError if carets ^^^ are missing.
- **Verified scope:** Weather indicator & finance classification (`weather/meta_prompt.py:228, finance/meta_prompt.py:326–330`)
- **Code (`evaluation/weather/meta_prompt.py:226–230 & evaluation/finance/meta_prompt.py:326–330`):**
```python
# weather/meta_prompt.py:228 — rejects valid replies if field order differs
match = re.fullmatch(pattern, output)

# finance/meta_prompt.py:326–330 — raises IndexError on [-1] when reply omits ^ carets
def parse_cls_response(answer):
    try:
        return re.findall(r'\^\^\^(.*?)\^\^\^', answer)[-1]
    except:
        return re.findall(r'\^+(.*?)\^+', answer)[-1]   # <-- crashes if no ^ present
```

### Issue 48: Wrong-length forecasts stretched to target length via np.interp `[T3 Medium · v0]`
- **What is wrong:** A model outputting fewer or more points than requested is silently interpolated onto len(output_ts) and scored normally.
- **Verified scope:** All finance forecast evaluations (`evaluation/finance/value_prediction.py:153–155`)
- **Code (`evaluation/finance/value_prediction.py:151–155`):**
```python
predict_ts = parse_val_prediction_response(answer)
# Any wrong-length reply (e.g. 3 values for a 24-step horizon) is stretched to len(output_ts)
predict_ts = np.interp(
    np.linspace(0, 1, len(output_ts)), np.linspace(0, 1, len(predict_ts)), predict_ts
)
```

### Issue 49: calculate_mape masks out y_true == 0 (ignores errors at 0 °C) `[T3 Medium · v0]`
- **What is wrong:** Zero-valued targets are dropped to avoid division by zero, hiding errors at freezing point.
- **Verified scope:** Any evaluation calling calculate_mape (`evaluation/utils.py:53–54`)
- **Code (`evaluation/utils.py:49–54`):**
```python
def calculate_mape(y_true, y_pred):
    y_true, y_pred = np.array(y_true), np.array(y_pred)
    mask = y_true != 0   # <-- silently drops all 0.0 °C targets from MAPE
    return np.mean(np.abs((y_true[mask] - y_pred[mask]) / y_true[mask])) * 100
```

### Issue 52: Empty run writes NaN or raises; malformed QA file crashes whole run `[T3 Medium · v0]`
- **What is wrong:** np.mean([]) writes NaN and missing keys abort the entire script without saving partial results.
- **Verified scope:** All evaluation scripts (`value_prediction.py:254, indicator_prediction.py:154`)
- **Code (`evaluation/finance/value_prediction.py:254 & evaluation/weather/indicator_prediction.py:154`):**
```python
# If 0 samples succeed, np.mean([]) writes NaN (or result_list[-1] raises IndexError)
summary = {
    "total_samples": len(result_list),
    "mse": np.mean(cumulative_mse),   # <-- NaN on empty run; no failure record
}
```

### Issue 68: trend_classification.py checks wrong key for timestamp_ms & misspells 'negtive' `[T3 Medium · Repo]`
- **What is wrong:** Line 73 checks 'timestamp_ms' in top-level data instead of data['text']; lines 139–140 misspell 'negative' as 'negtive'.
- **Verified scope:** Finance trend classification script (`evaluation/finance/trend_classification.py:73,139–140`)
- **Code (`evaluation/finance/trend_classification.py:73,136–144`):**
```python
# Line 73: timestamp_ms lives inside data["text"], NOT top-level data -> always evaluates to None
"timestamp_ms": datetime.utcfromtimestamp(data.get("text").get("timestamp_ms", 0) / 1000) if "timestamp_ms" in data else None

# Lines 139–140: misspelled group name "negtive"
regrouped_labels={
    "<-4%": 'negtive',       # <-- typo ("negtive" instead of "negative")
    "-2% ~ -4%": 'negtive',
}
```

### Issue 40: Weather indicator --out_days argument is accepted but unused `[T4 Low · v0]`
- **What is wrong:** Target is always the first future day ([0]) by design, but the CLI still accepts --out_days without warning.
- **Verified scope:** evaluation/weather/indicator_prediction.py (`evaluation/weather/indicator_prediction.py:41, utils.py:159`)
- **Code (`evaluation/weather/indicator_prediction.py:41,86–93 & evaluation/utils.py:157–162`):**
```python
# indicator_prediction.py:41 — CLI accepts --out_days, but never passes it to prompt or scorer
parser.add_argument("--out_days", type=int, default=1, help="Output days")

# evaluation/utils.py:159–160 — always indexes [0] (first future day only)
daily_max = float(np.max(temperatures, axis=1)[0])   # <-- --out_days has zero effect
daily_min = float(np.min(temperatures, axis=1)[0])
```

*Removed IDs (not reused): `10`, `20`, `22`, `23`, `44`.*
