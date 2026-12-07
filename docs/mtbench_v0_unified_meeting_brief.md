# MTBench v0: Unified Issue Audit & Rebuild Status (Meeting Brief)

**Date:** 2026-12-02 · **Scope:** Original Hugging Face MTBench v0 (`7,573` pairs across 8 cells + upstream commit `394a9d27`) vs. Rebuilt Datasets (`*_tradingdays_mv`, `weather_clean*`) and current repo HEAD (`832d5b04`).  
**Sources Merged:** External MTBench v0 inventory (Issues `1–53`, 48 active + 5 removed) + Repository audits ([`finance_data_problems.md`](finance_data_problems.md), [`weather_data_problems.md`](weather_data_problems.md), [`pipeline_and_non_data_changes.md`](pipeline_and_non_data_changes.md)) as continuous Issues `54–68` (**63 active issues total**, all verified against local data and code).

---

## 1. Executive Summary (1-Minute Read)

All **63 active issues** across MTBench v0's data, preparation pipeline, prompts, and evaluation scripts are **verified and reproducible**. Together, they compromise benchmark validity across four dimensions: **target leakage**, **synthetic/corrupted time series**, **mismatched text/tickers**, and **silent scoring failures**.

- **28 issues are fixed** in our rebuilt datasets (`2,192` finance `_mv` pairs + `5,287` weather clean pairs) and HEAD prompt/trend fixes (`832d5b04`).
- **12 legacy pipeline issues are superseded** by the new rebuilders (`rebuild_finance_multivariate.py`, `recreate_*_real.py`) — `40 / 63` (`63.5%`) resolved or superseded overall.
- **23 issues remain open** — concentrated in **deferred evaluation scripts** (`14`), **QA/MCQA & text encoding** (`7`), plus raw news labels (`11`) and `hasrain` scope (`18`).

```mermaid
flowchart LR
    T["63 Verified Active Issues<br/>(48 External v0 + 15 Repo Audits)"] --> F["28 Fixed in Rebuild / HEAD<br/>(17 Finance + 10 Weather + 1 Prompt)"]
    T --> S["12 Superseded by Rebuild<br/>(Legacy Prep Pipeline 28-37, 66-67)"]
    T --> O["23 Still Open / Deferred"]
    O --> E["14 Eval & Prompt Bugs<br/>(Issues 39-52, 68)"]
    O --> Q["7 Shared & QA Issues<br/>(Issues 21, 24-27, 53, 65)"]
    O --> D["2 Data Design / Raw<br/>(Issues 11, 18)"]
```

| Track | Total Active | Fixed (Rebuild / HEAD) | Superseded (Legacy) | Still Open | Primary Remaining Work |
| --- | ---: | ---: | ---: | ---: | --- |
| **Finance Data** (`1–9, 11–12, 54–60`) | 18 | **17** | 0 | **1** (`11`) | Normalize malformed `news_labeled_20000` labels if reused |
| **Weather Data** (`13–19, 61–64`) | 11 | **10** | 0 | **1** (`18`) | Confirm whether `hasrain` is needed on long/QA |
| **Shared & QA** (`21, 24–27, 53, 65`) | 7 | **0** | 0 | **7** | Strip `U+FFFD` (`53`), rebuild Finance & Weather MCQA (`21, 25–27, 65`) |
| **Data Prep Pipeline** (`28–37, 66–67`) | 12 | **0** | **12** | **0** | Legacy scripts untouched; replaced by new rebuilders |
| **Prompts & Evaluation** (`38–52, 68`) | 15 | **1** (`38`) | 0 | **14** | Update `evaluation/` (target leak `39`, MSE drop `47`, parsers `45–52, 68`) |
| **Total** | **63** | **28** | **12** | **23** | **Focus meeting on Eval rewrite + QA rebuild + `U+FFFD`** |

---

## 2. Verification Corrections to the External Inventory

Independent verification on local MTBench v0 files confirmed all 48 external issues and uncovered **4 factual corrections** to note during the meeting:

1. **Issue 1 (Value vs. Timestamp Length Mismatch) is 39× worse than stated:** Count matches (`117/525` aligned long: `112` input, `74` output), but input mismatch reaches **1,173 extra values** (not `1–30`), and output reaches **256 extra values**. *(Fixed in rebuild: `0/2,192`.)*
2. **Issue 11 (`label_sentiment` is not clean):** Raw `news_labeled_20000` `label_sentiment` has **2 empty arrays** plus a comma-split bug (`'[1][a] Bullish: Optimistic outlook on a stock'`, `'sector'`, `'or market.'`). Aligned parquet pairs had `0` empty `label_type`/`label_time` rows (not `1`).
3. **Issue 19 (Impossible Raw Weather Values):** Beyond wind `439.1 m/s`, pressure `111.0 hPa`, and 24h precip `817.8 mm`, raw weather parquet also contains max temperature **`500.0 °C`** and max station pressure **`1,352.3 hPa`** (plus 4 `relative_humidity` values `102%–1,222%` in Issue `63`). *(Fixed in rebuild via `qc_bounds.py`.)*
4. **Issue 53 (`U+FFFD` Encoding Errors) is baked into Hub JSON & still present in `weather_clean`:** Stored literally as `\ufffd` ASCII escapes in `246` v0 weather files (`94/94/30/28`), so it is not a Windows artifact. Furthermore, `weather_clean/` currently still contains **`324`** files with `\ufffd` (`122/122/42/38`) and needs a strip/repair pass.

---

## 3. Headline Talking Points by Track (Top 5 Each)

### Track A: Finance Data (18 Issues — 17 Fixed in `*_tradingdays_mv`)

1. **In-Window Stock Splits — 7 Fake 50%–95% Crashes (`Issue 57`, Repo Audit) · ✅ Fixed**
   - Unadjusted prices created artificial single-bar collapses: `AMZN` (20:1), `TSLA` (3:1 inside the **target** window), `CSX` (3:1), `NEOG` (2:1), `NVDA` (4:1), `GME` (4:1).
   - *Fix:* Point-in-time split adjustment anchored strictly at `input_timestamps[-1]` (zero future leakage, preserves historical dollar scale matching news text).
2. **Non-English & Foreign-Exchange Ticker Collisions (`Issues 59–60`, Repo Audit) · ✅ Fixed**
   - **53/2,264** non-English articles (10 languages, incl. 3 multi-language duplicates) + **19** foreign companies paired with colliding US tickers (e.g., `TSXV:RIO` Rio2 mining paired with NYSE `RIO` Rio Tinto in `QAshort/69_RIO.json`; `TSX:WM` Wallbridge paired with NYSE `WM` Waste Management).
   - *Fix:* Filtered out (`53` non-EN, `19` FX-only) + attached point-in-time `composite_figi` (`94.5%` coverage).
3. **Target Leakage, Length Mismatches & 30-Min Drift (`Issues 1, 2, 4–6`, External + Repo) · ✅ Fixed**
   - `91` files have `output_timestamps[0] == published_utc`; `117/525` aligned long files have mismatched value/timestamp lengths (up to `1,173` values); calendar-day slicing gave `1–81` output bars; `[::12]` slicing on 78-bar days caused 30-min daily clock drift in `727/924` clean long windows.
   - *Fix:* Official XNYS RTH trading-day grids (`546/78` 5-min bars short, `210/49` native `:00` 1-hr bars long) with Option B causal anchoring (`input[-1] <= pub < output[0]`).
4. **Overnight Reaction Gap Dropped & Cold-Started Indicators (`Issues 12, 55–56`, Repo Audit) · ✅ Fixed**
   - `60.8%` of `aligned_short` articles were published off-hours, yet trend labels anchored to `output_window[0]` (dropping overnight jumps and mislabeling `156/750` short & `123/525` long). `out_macd[0]` was cold-started to `0.0` in 100% of files with `NaN` BB std.
   - *Fix:* Anchored `output_percentage_change` to `input_window[-1]` and warmed up `out_*` indicators over `input_window` (`0` NaNs).
5. **Thinly Traded Flatlines & Nearest-Neighbor Snapping (`Issues 3, 7, 54, 58`, External + Repo) · ✅ Fixed**
   - `237` files had repeated consecutive timestamps (`56` aligned short with 0 s mode); raw shards snapped `real_timestamp` up to `+3 min` forward and double-counted volume; `18/750` `aligned_short` had `>12` contiguous zero-trade 5-min bars (`RDI`: 53 bars / `92.1%` fill).
   - *Fix:* Causal forward-fill (`volume=0, transactions=0`), explicit `*_observed` masks, and `>12` contiguous fill drop.

![Contiguous Imputed Bars Histogram](../figures/finance/contiguous_ffill_histogram.png)

---

### Track B: Weather Data (11 Issues — 10 Fixed in `weather_clean*`)

1. **55.5%–57.6% Synthetic Linearly Interpolated Temperatures (`Issues 13–15, 61`, External + Repo) · ✅ Fixed**
   - Left-merging onto an exact `:00:00` grid discarded all hourly `:53` METAR readings, leaving `59.2%–62.9%` of forecast targets linearly interpolated, `338` constant/flat targets (`USW00012849_17.json`), `1` all-NaN target (`USW00013960_25.json`), and a calendar-day `.ffill()` overwrite bug (`USW00013904_2.json`).
   - *Fix:* Clock-hour binning around each station's dominant METAR minute + NOAA GHCNh gap patching (`0` constant targets, `0` NaN targets, `93.7%–96.2%` zero-gap completeness).
2. **Post-Event Temporal Leakage (`Issue 17`, External + Repo) · ✅ Fixed**
   - Input sliced the entire calendar day through `23:00` UTC, leaking hours **after** `END_TIMESTAMP` in `56.4%–57.6%` of windows (LST->UTC) or `94.3%–95.9%` (naive UTC).
   - *Fix:* Convert `END_TIMESTAMP` (LST) to `END_UTC` and enforce `input_timestamps[-1] <= END_UTC < output_timestamps[0]`.
3. **Timezone Mismatch Between Text & Timestamps (`Issues 16, 64`, External + Repo) · ✅ Fixed**
   - `91.2%` (`1,784/1,956`) of storm narratives cite local clock times (`EDT`/`EST`/`PST`), while timestamps are naive UTC (5–10 hour offset).
   - *Fix:* Retain canonical UTC + add `station_timezone` (IANA) and DST-aware `input_timestamps_local` / `output_timestamps_local`.
4. **95.5% Missing Precipitation & 11.5% Calm-Wind NaNs (`Issue 62`, Repo Audit) · ✅ Fixed**
   - Raw `precipitation_3_hour` was missing in `95.2%–95.9%` of hourly slots; `u_wind`/`v_wind` missing in `11.0%–11.9%` (`78.47%` caused by `wind_direction = NaN` during calm `wind_speed == 0` rows).
   - *Fix:* Replaced with NOAA GHCNh 1-hour precipitation (`2.24%–2.72%` missing) and exact zeroing of calm winds (`2.12%–2.22%` missing).
5. **Physically Impossible Sensor Values (`Issues 19, 63`, External + Repo) · ✅ Fixed**
   - Wind `439.1 m/s` (Mach 1.3), `RH = 1,222% / 122% / 108% / 102%`, pressure `111.0` & `1,352.3 hPa`, temperature `500.0 °C`.
   - *Fix:* Hard physical QC bounds (`qc_bounds.py`) applied before binning.

![Weather Missing-Hour Gap Length Histograms](../figures/weather/gap_length_histograms.png)

![Weather 5-Channel Missingness After Calm-Wind Fix](../figures/weather/multivariate_missing_boxplots_v2.png)

---

### Track C: Evaluation, Prompts & QA (22 Issues — 21 Still Open)

1. **Direct Target Leakage in All 6 Finance Forecast Prompts (`Issue 39`) · 🔴 Open**
   - [`evaluation/finance/value_prediction.py:99,111,123`](../evaluation/finance/value_prediction.py#L99) passes `pred_end_datetime=output_ts[-1]` (the **last ground-truth price/MACD/BB float**) directly into the prompt text!
2. **Silent Error Dropping & Inflated Forecast Scores (`Issues 46–47`) · 🔴 Open**
   - Per-sample `try/except` silently drops failed API/parse calls without reporting `n`. Worse, `value_prediction.py:182–219` drops samples with `MSE > 100` (`> 10` for MACD) from the mean while still counting them in `total_samples`.
3. **Broken Classification & MCQA Scorers (`Issues 45, 48–52, 68`) · 🔴 Open**
   - `calculate_acc` checks substring `ground_truth in predict` (`"increasing" in "not increasing"` → True).
   - `calculate_mcqa_acc` reads `predict.strip()[0]` (`"The answer is A"` → `"T"` → wrong; empty string → `IndexError`).
   - `calculate_mape` drops `0 °C` targets; `np.interp` stretches wrong-length forecasts; `trend_classification.py` checks `"timestamp_ms" in data` instead of `data["text"]` and misspells `'negtive'`.
4. **QA Answer Contradictions, Unparseable Options & Staleness (`Issues 21, 25–27, 65`) · 🔴 Open**
   - `24/1,373` weather MCQA questions lack `A)` markers (`9` short, `15` long — still present in `weather_clean`).
   - AI-audit screening flagged severe answer-vs-series contradictions (spot-checked on `QAlong`: `6161_TDS.json` keys "downward movement" while prices rise `+7.3%`; `7238_DLR.json` keys "minor recovery" while prices fall `-5.0%`).
   - Existing QA options also reference pre-rebuild interpolated/leaked windows (`Issue 65`).
5. **`U+FFFD` Encoding Corruption in Weather Narratives (`Issue 53`) · 🔴 Open**
   - `246` v0 weather files and `324` `weather_clean` files contain literal `\ufffd` replacement characters in `text` (mostly corrupted 3-byte UTF-8 curly apostrophes/dashes).

---

## 4. Meeting Decision Agenda (Open Items)

| # | Decision Needed | Related Issues | Concrete Options |
| --- | --- | --- | --- |
| **1** | **Evaluation rewrite scope** | `39–52, 66, 68` | Patch `evaluation/finance/` & `evaluation/weather/` in-place (fix `output_ts[-1]` leak, remove MSE>100 truncation, add `*_observed` masked scoring, fix parsers & `trend_classification.py`) vs. migrate to a unified harness. |
| **2** | **QA & MCQA regeneration** | `21, 24–27, 65` | Regenerate Finance & Weather MCQA from the clean rebuilt windows with deterministic numeric verification, or filter/audit existing QA pairs. |
| **3** | **Weather `U+FFFD` text cleanup** | `53` | Add a deterministic repair/strip pass in `recreate_univariate_real.py` & `recreate_multivariate_real.py` (map `\ufffd\ufffd\ufffd` before `s` -> `'` etc., or re-pull clean ASCII from NOAA Storm Events CSVs). |
| **4** | **Raw news labels & `hasrain`** | `11, 18` | Decide if `news_labeled_20000` malformed labels need normalization for any downstream task, and whether `hasrain` should be computed from 1h NOAA precip across all weather splits. |

---

## 5. Appendix: Complete Unified Issue Catalog (63 Active Issues)

**Status Legend:** `✅ Fixed (Rebuild)` = resolved in `*_tradingdays_mv` / `weather_clean*` · `✅ Fixed (HEAD)` = patched in commit `832d5b04` · `🟡 Superseded` = legacy script replaced by rebuilders · `🔴 Open` = unresolved / deferred.

### A. Finance Data (`1–9, 11–12, 54–60`)

| ID | Origin | Issue Summary | Verified Measurement / Example | Status |
| ---: | --- | --- | --- | --- |
| **1** | v0 | Different number of values vs. timestamps | `117/525` aligned long (`112` in by `1–1,173` values, `74` out by `1–256`) *(inv. said 1–30)* | ✅ Fixed (Rebuild: `0`) |
| **2** | v0 | Inclusive target boundary (`output[0] == pub`) | `91` files (`30` short, `20` long aligned; `20` short, `21` long QA) | ✅ Fixed (Rebuild: `0`) |
| **3** | v0 | Repeated consecutive timestamps (`diff == 0`) | `237` files (`182` short, `6` long aligned, `49` QA short); `56` short in-windows have 0 s mode | ✅ Fixed (Rebuild: `0`) |
| **4** | v0 | Uneven input spacing within one session | `1,421/2,282` uneven same-UTC-date input windows; `0` windows have all steps equal | ✅ Fixed (Rebuild: `0`) |
| **5** | v0 | Variable window lengths inside one cell | Aligned short: in `275–402`, out `1–81`; aligned long ts: in `114–144`, out `10–34` | ✅ Fixed (Rebuild: `546/78`, `210/49`) |
| **6** | v0 | Long windows mix `:00` and `:30` clock phases | `727/924` clean long windows (`322/408` aligned, `405/516` QA); `38.4%` days start at `:30` | ✅ Fixed (Rebuild: native `:00`) |
| **7** | v0 | Short stamps are trade times (`real_timestamp`), off-grid/stale | `15.6%` aligned / `7.7%` QA off 5-min boundary; `3.51%` / `0.30%` stale (`diff <= 0`) | ✅ Fixed (Rebuild) |
| **8** | v0 | Mixed JSON `int` and `float` in one window | `868/1,007` finance QA files (`453` short, `415` long) | ✅ Fixed (Rebuild: `0`) |
| **9** | v0 | No ticker column/key in aligned parquet or raw stock shards | `750 + 525` aligned rows lack ticker; `282` raw stock shards lack ticker column | ✅ Fixed (Rebuild + `composite_figi`) |
| **11** | v0 | Malformed LLM article labels in raw news | `label_time`: 1 empty, 1 `[`, 2 trailing commas, 5 dash variants; `label_type`: 1 empty; `label_sentiment`: **2 empty + comma-split bug** *(inv. said clean)* | 🔴 Open (raw news) |
| **12** | v0 | Technical indicator series hold `NaN` | `750/750` aligned short, `525/525` aligned long | ✅ Fixed (Rebuild: `0`) |
| **54** | Repo | Nearest-neighbor bar snapping: look-ahead & volume duplication | `shard_0` row 2: `real_timestamp` `+3 min` ahead of `timestamp`; `volume=1241, tx=12` copied 3× | ✅ Fixed (Rebuild) |
| **55** | Repo | Off-hours articles & overnight gap dropped from trend labels | `60.8%` aligned short / `55.0%` QA short off-hours; anchoring to `in[-1]` changes `156/750` short & `123/525` long labels | ✅ Fixed (Rebuild & HEAD) |
| **56** | Repo | Cold-started `out_macd` & `out_upper_bb` | `out_macd[0] == 0.0` in `100%` of aligned files (`create_pairs.py:228`) | ✅ Fixed (Rebuild) |
| **57** | Repo | 7 in-window stock splits (fake 50%–95% crashes) | `AMZN` (20:1), `TSLA` (3:1 in target), `CSX` (3:1), `NEOG` (2:1), `NVDA` (4:1), `GME` (4:1) | ✅ Fixed (Rebuild: `0` cliffs) |
| **58** | Repo | Thinly traded flatline instances (>12 contiguous 0-tx bars) | `18/750` `aligned_short` (`RDI` 53 bars / `92.1%` fill, `DLNG` 35, `NSPR` 32, `EDAP` 31) | ✅ Fixed (Rebuild: dropped) |
| **59** | Repo | Non-English articles & multi-language duplicates | `53/2,264` across 10 languages (`fr`: 33, `da`: 7, ...); 3 duplicate `(ticker, pub)` translations | ✅ Fixed (Rebuild: dropped) |
| **60** | Repo | Foreign-exchange ticker collisions (English articles) | `19` instances (`TSXV:RIO` -> NYSE `RIO`, `TSX:WM` -> NYSE `WM`, `TSX-V:MD` -> NYSE `MD`) | ✅ Fixed (Rebuild: dropped) |

### B. Weather Data (`13–19, 61–64`)

| ID | Origin | Issue Summary | Verified Measurement / Example | Status |
| ---: | --- | --- | --- | --- |
| **13** | v0 | Majority of hourly values are linear interpolation | `55.5%–57.6%` non-real (`59.2%–62.9%` in targets); `~60%` of `1,596,264` pts are exact linear midpoints | ✅ Fixed (Rebuild: `93.7–96.2%` 0-gap) |
| **14** | v0 | Constant (flat) weather forecast targets | `124` aligned short, `108` aligned long, `50` QA short, `56` QA long (`USW00012849_17.json`) | ✅ Fixed (Rebuild: `0`) |
| **15** | v0 | All-NaN weather target | `USW00013960_25.json` in QA short and long | ✅ Fixed (Rebuild: `0` NaN) |
| **16** | v0 | Naive UTC timestamps with no timezone metadata | Winter temperature peaks at `18:00–00:00` stored time (US local noon–4 PM) | ✅ Fixed (Rebuild) |
| **17** | v0 | Post-`END_TIMESTAMP` temporal leakage | `56.4%–57.6%` (LST->UTC) / `95.9%` (naive UTC) end at `23:00` past event `END` | ✅ Fixed (Rebuild: `0` leaks) |
| **18** | v0 | `hasrain` present only in short aligned files | `1,959/1,959` aligned short; `0` in long aligned, QA short, QA long | 🔴 Open (design decision) |
| **19** | v0 | Physically impossible raw weather values | Wind `439.1 m/s`, pressure `111.0` & **`1,352.3 hPa`**, temp **`500.0 °C`** *(precip `817.8 mm` extreme)* | ✅ Fixed (Rebuild: `qc_bounds.py`) |
| **61** | Repo | Calendar-day cutoff `.ffill()` overwrite bug | `USW00013904_2.json`: flat `16.0` / `22.8` overwrote 5 real next-day hours | ✅ Fixed (Rebuild) |
| **62** | Repo | Severe auxiliary channel missingness | `precip_3h` missing `95.2%–95.9%`; `u/v_wind` missing `11.0%–11.9%` (`78.5%` calm-wind `dir=NaN`) | ✅ Fixed (Rebuild: `2.2%` / `2.1%`) |
| **63** | Repo | 4 physically impossible `relative_humidity` spikes | `1,222.0%`, `122.0%`, `108.0%`, `102.0%` in processed windows | ✅ Fixed (Rebuild: `qc_bounds.py`) |
| **64** | Repo | Narratives explicitly cite local clock times vs. naive UTC | `1,784/1,956` (`91.2%`) contain `AM`/`PM`/`EDT`/`EST`/`CST`/`MST`/`PST` | ✅ Fixed (Rebuild: `*_local`) |

### C. Shared Data & QA (`21, 24–27, 53, 65`)

| ID | Origin | Issue Summary | Verified Measurement / Example | Status |
| ---: | --- | --- | --- | --- |
| **21** | v0 | Weather MCQA missing `A)` option markers | `24/1,373` weather (`9` short `A.`, `13` long `A.`, `2` long no options); `0/1,007` finance | 🔴 Open (`24` still in `weather_clean`) |
| **24** | v0 | Label/QA/report generation code not public | `create_correlation.py` & `create_mcqa.py` are `0` bytes; weather QA & synthetic report code missing | 🔴 Open (upstream gap) |
| **25** | v0 | Finance QA short: contradicted / ambiguous / no-fit answers *(AI judge)* | Screening: `40` contradicted, `56` multi-fit, `151` none-fit, `77` clean of `471` | 🔴 Open (needs QA rebuild) |
| **26** | v0 | Finance QA long: keyed option unsupported by prices *(AI judge)* | `76/495` `not_supported`; spot-checked `6161_TDS.json` & `7238_DLR.json` confirmed contradicted | 🔴 Open (needs QA rebuild) |
| **27** | v0 | Weather QA: contradicted / no-fit answers *(AI judge)* | Short: `139` contradicted, `503` none-fit / `645`; Long: `55` / `671` / `728` | 🔴 Open (needs QA rebuild) |
| **53** | v0 | `U+FFFD` encoding corruption in weather narratives | `246` v0 weather files (`94/94/30/28`), literal `\ufffd` in Hub JSON; `2` raw news bodies | 🔴 Open (**`324`** in `weather_clean`) |
| **65** | Repo | Weather QA answer staleness after window rebuild | Questions reference pre-rebuild interpolated/leaked date ranges & trends | 🔴 Open (needs QA rebuild) |

### D. Data Preparation Pipeline (`28–37, 66–67`)

| ID | Origin | Issue Summary | Code Location / Effect | Status |
| ---: | --- | --- | --- | --- |
| **28** | v0 | `read_folder_of_json` wrapper mismatch skips 100% of articles | `data_preparation/finance/utils.py:340` vs. `create_pairs.py:138` | 🟡 Superseded (Open in legacy) |
| **29** | v0 | Finance timestamps depend on machine local `TZ` | `utils.py:163,172` naive UTC passed to `.timestamp()` (lines `215,217`) | 🟡 Superseded by Rebuild |
| **30** | v0 | Finance sampler slices by row position (`[::interval/300]`) | `utils.py:197–212` (root cause of Issues `1, 4, 6, 7`) | 🟡 Superseded by Rebuild |
| **31** | v0 | `timedelta(months=size)` raises `TypeError` | `utils.py:186–187` | 🟡 Superseded (Open in legacy) |
| **32** | v0 | `convert_iso8601_to_datetime_and_timestamp` says ns, returns ms | `utils.py:346–364` (`* 1e3`) | 🟡 Superseded (Open in legacy) |
| **33** | v0 | `calculate_stock_trend` returns `float('nan')` label on NaN change | `utils.py:296–298` (`pd.cut`) | 🟡 Superseded by Rebuild |
| **34** | v0 | `global_idx` increments on failed tickers | `create_pairs.py:310–313` (gaps in file numbering) | 🟡 Superseded by Rebuild |
| **35** | v0 | `interpolate_temperature_data` anchors grid to first reading minute | `data_preparation/weather/create_pairs.py:93,100` (causes `13–15`) | 🟡 Superseded by Rebuild |
| **36** | v0 | `extract_temperature_data` slices calendar days up to UTC `END` date | `data_preparation/weather/create_pairs.py:37,44` (causes `17`) | 🟡 Superseded by Rebuild |
| **37** | v0 | Raw tables lack ticker/station IDs; raw-to-processed weather script missing | `create_pairs.py:127` expects `{station_id}_processed.json` | 🟡 Superseded by Rebuild |
| **66** | Repo | Zero Parquet support in original loaders | All original scripts hardcoded to `.json`; 4 HF datasets are `.parquet` | 🟡 Superseded (Open in legacy eval) |
| **67** | Repo | Missing `stations.csv` & weather runner shell script | `data_preparation/weather/create_pairs.py:187` | 🟡 Superseded by Rebuild |

### E. Prompts & Evaluation (`38–52, 68`)

| ID | Origin | Issue Summary | Code Location / Effect | Status |
| ---: | --- | --- | --- | --- |
| **38** | v0 | Finance trend prompt hardcoded `"1-hour intervals over the last month"` | Confirmed at `394a9d27`; fixed in HEAD `832d5b04` (`meta_prompt.py:241`) | ✅ Fixed (HEAD) |
| **39** | v0 | **Target leakage:** `pred_end_datetime=output_ts[-1]` in all 6 finance forecast prompts | `evaluation/finance/value_prediction.py:99,111,123` | 🔴 Open |
| **40** | v0 | Weather indicator `--out_days` parsed but unused (always day `[0]`) | `evaluation/weather/indicator_prediction.py:41`, `evaluation/utils.py:159` | 🔴 Open |
| **41** | v0 | Weather indicator GT rounded to 1 decimal, decoder checks 2 decimals | `evaluation/utils.py:161` vs. `evaluation/weather/meta_prompt.py:235` | 🔴 Open |
| **42** | v0 | `--in_days` / `--out_days` printed in prompt without slicing arrays | `evaluation/weather/indicator_prediction.py:86–93` | 🔴 Open |
| **43** | v0 | Weather MCQA prompt typo `between{start_datetime}` & hardcoded `1 hour` | `evaluation/weather/meta_prompt.py:212` | 🔴 Open |
| **45** | v0 | Rigid parsers (`re.fullmatch` fixed order; `parse_cls_response` raises on missing `^`) | `weather/meta_prompt.py:228`, `finance/meta_prompt.py:326–330` | 🔴 Open |
| **46** | v0 | Silent `try/except` skips samples without reporting subset size | `value_prediction.py:247`, `indicator_prediction.py:143` | 🔴 Open |
| **47** | v0 | Forecast means drop `MSE > 100` (`> 10` MACD) while `total_samples` counts them | `evaluation/finance/value_prediction.py:182–219,253` | 🔴 Open |
| **48** | v0 | Short/wrong-length forecasts stretched to target length via `np.interp` | `evaluation/finance/value_prediction.py:153–155` | 🔴 Open |
| **49** | v0 | `calculate_mape` masks out `y_true == 0` (ignores errors at `0 °C`) | `evaluation/utils.py:53–54` | 🔴 Open |
| **50** | v0 | `calculate_acc` uses substring `ground_truth in predict` (`"not increasing"` matches) | `evaluation/utils.py:59` | 🔴 Open |
| **51** | v0 | `calculate_mcqa_acc` reads `predict.strip()[0]` (`"The answer is A"` wrong; empty raises) | `evaluation/utils.py:115–116` | 🔴 Open |
| **52** | v0 | Empty run writes `NaN` or raises; malformed QA file crashes run | `value_prediction.py:254`, `indicator_prediction.py:154` | 🔴 Open |
| **68** | Repo | `trend_classification.py` checks `"timestamp_ms" in data` + `'negtive'` typo | `evaluation/finance/trend_classification.py:73,139–140` | 🔴 Open |

### Removed Issues (Retained for ID Traceability)
`10` (dataset card counts), `20` (50 vs. 49 stations — unused `RQC00668814`), `22` (short vs. long window overlap by design), `23` (single `train` split), `44` (legacy `ts_text`-only condition — fixed in fixed scoring mode).
