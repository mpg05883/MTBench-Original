# MTBench v0: Fixes & Rebuild Status

Companion to the Issues list (`mtbench_v0_issues.md` / `mtbench_v0_issues.html`). Tracks how each of the **63 verified issues** maps to our rebuilt datasets (`*_tradingdays_mv`, `weather_clean*`) and repo HEAD (`832d5b04`).

| Bucket | Count | Share | Coverage |
| --- | ---: | ---: | --- |
| **Fixed in Rebuild / HEAD** | 28 | 44.4% | 17 finance data, 10 weather data, 1 prompt (`#38`) |
| **Superseded Legacy Pipeline** | 12 | 19.0% | 12 legacy `data_preparation/` bugs replaced by rebuilders |
| **Still Open / Deferred** | 23 | 36.5% | 14 eval scripts, 7 QA/text (incl. `U+FFFD`), 2 data (`#11`, `#18`) |

## Still Open / Deferred (23 issues)

| ID | Tier | Domain | Issue | Next Step |
| ---: | --- | --- | --- | --- |
| **#39** | T1 | Eval | Target leakage in all 6 finance forecast prompts | Replace output_ts[-1] with formatted output_timestamps[-1] in value_prediction.py. |
| **#25** | T1 | Shared/QA | Finance QA short: contradicted, ambiguous, or no-fit answers (AI judge) | Deferred — requires QA regeneration or human/deterministic re-verification on rebuilt windows. |
| **#26** | T1 | Shared/QA | Finance QA long: keyed option contradicted by prices (AI judge + spot-checked) | Deferred — requires QA regeneration on rebuilt windows. |
| **#27** | T1 | Shared/QA | Weather QA: contradicted or unsupported answers (AI judge) | Deferred — requires weather QA rebuild from clean windows. |
| **#65** | T1 | Shared/QA | Weather QA answer staleness after window rebuild | Deferred — regenerate QA after finalizing evaluation spec. |
| **#46** | T2 | Eval | Silent try/except skips failed samples without reporting subset size | Deferred — log failed samples explicitly and report attempted vs. scored counts. |
| **#47** | T2 | Eval | Forecast means drop MSE > 100 (> 10 MACD) while total_samples counts them | Deferred — remove silent MSE threshold filtering or report clipped/unclipped metrics separately. |
| **#50** | T2 | Eval | Substring accuracy check scores 'not increasing' as 'increasing' | Deferred — switch to exact normalized label matching. |
| **#51** | T2 | Eval | MCQA accuracy reads only predict.strip()[0] | Deferred — parse explicit option letters with safe empty-reply handling. |
| **#21** | T3 | Shared/QA | 24 weather MCQA questions lack A) option markers | Still 24 files in weather_clean; fix during QA rebuild or normalize markers. |
| **#53** | T3 | Shared/QA | U+FFFD encoding corruption in weather narrative text | Add deterministic UTF-8/punctuation cleanup pass to recreate_*_real.py. |
| **#11** | T3 | Finance | Malformed LLM article labels in raw news_labeled_20000 | Normalize raw news labels if reused in downstream classification tasks. |
| **#41** | T3 | Eval | Weather indicator GT rounded to 1 decimal, decoder checks 2 decimals | Deferred — align rounding tolerance in decoder. |
| **#42** | T3 | Eval | --in_days and --out_days printed in prompt without slicing arrays | Deferred — derive day counts directly from actual array lengths. |
| **#43** | T3 | Eval | Weather MCQA prompt typo 'between{start_datetime}' & hardcoded '1 hour' | Deferred — fix spacing and pass actual granularity. |
| **#45** | T3 | Eval | Rigid response parsers reject valid alternative formats | Deferred — make parsers order-independent and null-safe. |
| **#48** | T3 | Eval | Wrong-length forecasts stretched to target length via np.interp | Deferred — log length mismatches explicitly instead of silent stretching. |
| **#49** | T3 | Eval | calculate_mape masks out y_true == 0 (ignores errors at 0 °C) | Deferred — use sMAPE or report zero-target errors separately. |
| **#52** | T3 | Eval | Empty run writes NaN or raises; malformed QA file crashes whole run | Deferred — add empty-run guards and per-file error recording. |
| **#68** | T3 | Eval | trend_classification.py checks wrong key for timestamp_ms & misspells 'negtive' | Deferred — fix key path and spelling when updating evaluation/finance/. |
| **#18** | T4 | Weather | hasrain field exists only in weather short aligned files | Design decision: compute hasrain from 1h NOAA precip across all weather splits or keep short-only. |
| **#24** | T4 | Shared/QA | Generation code for QA, correlation, and synthetic weather reports is not public | Upstream repo gap — any QA regeneration will require writing new open generators. |
| **#40** | T4 | Eval | Weather indicator --out_days argument is accepted but unused | Deferred — remove unused flag or assert out_days == 1. |

## Fixed in Rebuild / HEAD (28 issues)

| ID | Tier | Domain | Issue | How It Was Fixed |
| ---: | --- | --- | --- | --- |
| **#17** | T1 | Weather | Post-event temporal leakage in weather input windows | Converted END_TIMESTAMP (LST) → END_UTC and enforced input[-1] <= END_UTC < output[0] in weather_clean*. |
| **#16** | T1 | Weather | Weather timestamps are naive UTC with no timezone metadata | Kept canonical UTC and added station_timezone (IANA) + DST-aware input/output_timestamps_local. |
| **#64** | T1 | Weather | 91.2% of weather narratives explicitly cite local clock times | Added DST-aware local timestamp arrays matching narrative clock times in weather_clean*. |
| **#2** | T1 | Finance | Inclusive target boundary overlaps article publication | Option B causal anchoring guarantees input[-1] <= pub < output[0] (0 leaks in *_tradingdays_mv). |
| **#57** | T1 | Finance | 7 in-window stock splits create fake 50%–95% single-bar crashes | Point-in-time split adjustment anchored strictly at input_timestamps[-1] (0 split cliffs, 0 future leakage). |
| **#60** | T1 | Finance | 19 foreign-exchange ticker collisions paired to wrong US stocks | Filtered out foreign-exchange-only releases and attached point-in-time composite_figi (94.5% coverage). |
| **#13** | T1 | Weather | 55.5%–57.6% of weather temperatures are synthetic linear interpolation | Clock-hour binning around each station's dominant METAR minute + NOAA GHCNh patching (93.7%–96.2% 0-gap). |
| **#14** | T1 | Weather | Constant (flatline) weather forecast targets | Eliminated by clock-hour binning + >1/4 edge-padding filter (0 constant targets in weather_clean). |
| **#15** | T1 | Weather | Weather target with all NaN values | Recovered real observations in weather_clean (0 NaN targets remaining). |
| **#54** | T1 | Finance | Nearest-neighbor bar snapping causes look-ahead & volume duplication | Rebuilt from Massive API with strictly causal forward-fill (volume=0, transactions=0 on imputed bars). |
| **#1** | T2 | Finance | Window has different number of values than timestamps | Rebuilt on exact XNYS bar grids (0 mismatches across 2,192 files). |
| **#4** | T2 | Finance | Uneven input spacing within one trading session | Official 5-min and 1-hr XNYS RTH grids in *_tradingdays_mv. |
| **#5** | T2 | Finance | Window lengths vary widely inside the same cell | Fixed trading-day bar counts: 546/78 (short) and 210/49 (long). |
| **#6** | T2 | Finance | Long finance windows mix :00 and :30 clock phases | Native Massive :00 ET 1-hr RTH bars (0% clock drift). |
| **#3** | T2 | Finance | Repeated consecutive timestamps (0 s step) | Eliminated by strictly monotonic XNYS RTH grids (0 duplicates). |
| **#7** | T2 | Finance | Short timestamps are trade times (real_timestamp), off-grid & stale | Aligned to canonical 5-min bar start times with input/output_observed masks. |
| **#55** | T2 | Finance | Off-hours articles & overnight reaction gap dropped from trend labels | Anchored output_percentage_change to input_prices[-1] in HEAD and rebuilt datasets. |
| **#56** | T2 | Finance | Cold-started out_macd and out_upper_bb | Sliced out_* indicators from overall_*[in_bars:] so indicators warm up over input_window. |
| **#58** | T2 | Finance | Thinly traded flatline instances (>12 contiguous zero-trade bars) | Dropped >12 contiguous ffill instances in rebuilt short datasets. |
| **#59** | T2 | Finance | 53 non-English articles & 3 multi-language duplicate releases | Dropped all 53 non-English articles in *_tradingdays_mv. |
| **#61** | T2 | Weather | Calendar-day cutoff .ffill() overwrite bug | Window slicing now fetches exact [END_UTC, END_UTC + horizon] range in weather_clean*. |
| **#62** | T2 | Weather | Severe auxiliary channel missingness (95.5% precip, 11.5% wind) | Replaced with NOAA GHCNh 1h precip (2.24%–2.72% missing) + exact calm-wind zeroing (2.12%–2.22% missing). |
| **#19** | T2 | Weather | Physically impossible values in raw weather Parquet | Hard physical QC bounds (qc_bounds.py) reject impossible values before binning. |
| **#63** | T2 | Weather | 4 physically impossible relative_humidity spikes in processed windows | Filtered by qc_bounds.py (RH valid range [0, 100]) in weather_clean*. |
| **#38** | T2 | Eval | Finance trend prompt hardcoded '1-hour intervals over the last month' | Patched in HEAD (832d5b04) to distinguish 7-trading-day 5-min vs 30-trading-day 1-hr windows. |
| **#12** | T3 | Finance | Technical indicator series hold NaN | 0 NaNs across all 2,192 rebuilt finance files. |
| **#8** | T3 | Finance | Mixed JSON integers and floats in finance QA windows | All prices stored as consistent floats (0 mixed files in *_tradingdays_mv). |
| **#9** | T4 | Finance | Provenance gap: no ticker column in aligned parquet or raw stock shards | Rebuilt JSONs include explicit ticker + point-in-time composite_figi (94.5% coverage). |

## Superseded Legacy Pipeline (12 issues)

| ID | Tier | Domain | Issue | Replacement |
| ---: | --- | --- | --- | --- |
| **#66** | T3 | Pipeline | Zero Parquet support in original loaders | New rebuilders read Parquet directly and output clean JSON; legacy eval scripts still expect JSON. |
| **#28** | T4 | Pipeline | read_folder_of_json wrapper mismatch skips 100% of articles | Legacy script replaced by rebuild_finance_multivariate.py. |
| **#29** | T4 | Pipeline | Finance timestamps depend on machine local timezone | Rebuilders use explicit UTC / America/New_York tz-aware timestamps. |
| **#30** | T4 | Pipeline | Finance sampler picks rows by position ([::interval/300]) | Replaced by XNYS RTH calendar grid alignment in trading_calendar.py. |
| **#31** | T4 | Pipeline | timedelta(months=size) raises TypeError | Legacy script replaced by rebuild_finance_multivariate.py. |
| **#32** | T4 | Pipeline | convert_iso8601_to_datetime_and_timestamp says nanoseconds, returns milliseconds | Not used by new rebuilders. |
| **#33** | T4 | Pipeline | calculate_stock_trend returns float NaN label on NaN percentage change | Rebuilt datasets guarantee 0 NaN prices/returns. |
| **#34** | T4 | Pipeline | Pair index global_idx increments on failed tickers | Replaced by rebuild_finance_multivariate.py. |
| **#35** | T4 | Pipeline | interpolate_temperature_data starts grid at minute of first reading | Replaced by clock-hour METAR binning in recreate_*_real.py. |
| **#36** | T4 | Pipeline | extract_temperature_data slices full calendar days up to UTC END date | Replaced by exact END_UTC boundary slicing in recreate_*_real.py. |
| **#37** | T4 | Pipeline | Raw tables lack IDs and raw-to-processed weather script is missing | Replaced by Massive API + NOAA GHCNh rebuilders. |
| **#67** | T4 | Pipeline | Missing stations.csv and weather runner shell script | Station list and timezones are now embedded in station_timezones.py. |
