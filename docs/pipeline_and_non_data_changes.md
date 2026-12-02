# Pipeline & Non-Data Changes

This document summarizes all code and infrastructure changes made outside the raw/processed dataset files during the weather dataset audit and rebuild.

---

## 1. Shared Utility Modules Added (`data_preparation/weather/`)

- **[`station_timezones.py`](../data_preparation/weather/station_timezones.py)**
  - `STATION_LST_UTC_OFFSET`: Verified fixed Local Standard Time (LST) UTC offsets for all 49 `USW*` stations (`EST=-5`, `CST=-6`, `MST=-7`, `PST=-8`, `HST=-10`).
  - `STATION_IANA_TZ`: Verified DST-aware IANA timezone names for all 49 `USW*` stations (including non-DST `America/Phoenix` and `Pacific/Honolulu`).
  - Helpers: `lst_to_utc()`, `get_station_zone()`, `utc_to_local_str()`, and `render_local_timestamps()` using Python's stdlib `zoneinfo.ZoneInfo`.
- **[`qc_bounds.py`](../data_preparation/weather/qc_bounds.py)**
  - `PHYSICAL_BOUNDS`: Hard physical validity ranges for `temperature`, `relative_humidity`, `visibility`, `wind_speed`, `wind_direction`, and `precipitation_1_hour`.
  - Helper: `validate_value(channel, value)` returning `None` for any `NaN`, infinite, or physically impossible reading.

## 2. Dataset Rebuild & Audit Scripts Added

- **[`audit_recreation_feasibility.py`](../data_preparation/weather/audit_recreation_feasibility.py)** — Phase 1 read-only feasibility audit measuring 0-gap real-observation coverage, original leakage, and step spacing.
- **[`recreate_univariate_real.py`](../data_preparation/weather/recreate_univariate_real.py)** — Builds `data/processed/weather_clean/` with NOAA GHCNh gap patching, physical QC, linear interpolation + `*_observed` masks, `>1/4` edge-padding filter, and UTC + DST local timestamps.
- **[`recreate_multivariate_real.py`](../data_preparation/weather/recreate_multivariate_real.py)** — Builds `data/processed/weather_clean_multi/` with all 6 channels (including 1-hour NOAA GHCNh precipitation), calm-wind exact zeroing, physical QC, tiered precipitation filling, `>1/4` edge-padding filter, and UTC + DST local timestamps.
- **Reproducible audit suite (`data_preparation/weather/audits/`):**
  - [`audit_station_mapping_and_timezones.py`](../data_preparation/weather/audits/audit_station_mapping_and_timezones.py)
  - [`audit_imputation_and_leakage.py`](../data_preparation/weather/audits/audit_imputation_and_leakage.py)
  - [`audit_outliers_and_channel_gaps.py`](../data_preparation/weather/audits/audit_outliers_and_channel_gaps.py)
  - [`verify_rebuilt_weather.py`](../data_preparation/weather/audits/verify_rebuilt_weather.py)

## 3. Evaluation Scripts (`evaluation/weather/`)

- **No changes were made to `evaluation/weather/`.** Per user preference, updating the weather evaluation scripts (e.g., to consume `*_observed` masks, `input_timestamps_local`, or rebuilt QA pairs) was deferred.

## 4. Concurrent Workspace Changes (Left Untouched)

Other files in the repository were modified/added concurrently outside this weather rebuild session (e.g., `clean_weather_report_text()` in `recreate_univariate_real.py`, `audit_llm_generated_reports.py`, `trace_noaa_reports.py`, and finance scripts/prompts). All such changes were preserved untouched, and `clean_weather_report_text()` was retained in both `recreate_univariate_real.py` and `recreate_multivariate_real.py`.

---

## Finance Pipeline & Non-Data Changes

### 1. Modified Existing Code

- **[`evaluation/finance/meta_prompt.py`](../evaluation/finance/meta_prompt.py)**
  - Updated all 6 finance prompt builders (`finance_mse_metaprompt_generation`, `finance_macd_metaprompt_generation`, `finance_bb_metaprompt_generation`, `finance_classification_metaprompt_generation`, `finance_correlation_metaprompt_generation`, and `finance_mcqa_metaprompt_generation`) to explicitly specify **last 7 trading days** (5-min RTH bars, excluding weekends and market holidays) for short-horizon data and **last 30 trading days** (1-hr RTH bars) for long-horizon data, and to state that news is published in or immediately after the final bar of the input window.
  - Fixed a pre-existing bug in `finance_classification_metaprompt_generation` where short-horizon prompts hardcoded `"1-hour intervals over the last month"`.
- **[`data_preparation/finance/utils.py`](../data_preparation/finance/utils.py)**
  - Updated `calculate_stock_trend()` ([line 277](../data_preparation/finance/utils.py#L277)) so `output_percentage_change` is anchored to `input_prices[-1]` (the last pre-news price) rather than `output_prices[0]`, capturing overnight post-news reactions.

### 2. New Finance Utilities, Rebuilders & Audits (`data_preparation/finance/`)

- **[`trading_calendar.py`](../data_preparation/finance/trading_calendar.py)** — Official 2021–2023 XNYS RTH 5-minute (`build_xnys_5m_grid`) and 1-hour (`build_xnys_1h_grid`, `build_xnys_1h_top_grid`) bar grids, Option B causal window slicing (`slice_trading_windows`), and strictly causal forward-fill (`causal_forward_fill_open`, `causal_forward_fill_multivariate`).
- **[`probe_massive_feasibility.py`](../data_preparation/finance/probe_massive_feasibility.py)** — Phase 0 Massive API probe for history depth, split-adjustment verification, and delisted ticker coverage.
- **[`rebuild_finance_multivariate.py`](../data_preparation/finance/rebuild_finance_multivariate.py)** — Primary end-to-end rebuilder for all 4 multivariate (7-channel OHLCV + `*_observed` masks + point-in-time split adjustment + `> 12` ffill, English-only, and US-exchange filters) datasets.
- **[`rebuild_finance_massive.py`](../data_preparation/finance/rebuild_finance_massive.py)** & **[`rebuild_finance_long_massive.py`](../data_preparation/finance/rebuild_finance_long_massive.py)** — Standalone univariate short & long rebuilders.
- **[`attach_composite_figi.py`](../data_preparation/finance/attach_composite_figi.py)** — Fetches point-in-time `composite_figi` via Massive `/v3/reference/tickers/{ticker}?date={pub_date}` and attaches it to all rebuilt finance JSONs.
- **Verification & audit scripts:**
  - [`audits/audit_original_hf_finance.py`](../data_preparation/finance/audits/audit_original_hf_finance.py) — Reproduces all original HF finance exploration findings and issue counts.
  - [`verify_rebuilt_finance.py`](../data_preparation/finance/verify_rebuilt_finance.py) & [`verify_rebuilt_multivariate.py`](../data_preparation/finance/verify_rebuilt_multivariate.py) — Assert all structural, temporal, causal, mask, and NaN invariants across rebuilt folders.

### 3. Untouched Evaluation Scripts & Known Pre-Existing Bugs (Deferred)

Per user request, all other files in `evaluation/finance/` (`value_prediction.py`, `trend_classification.py`, `mcqa.py`, `correlation_prediction.py`, `run_*.sh`) were left untouched for later updates. Known pre-existing issues to address when updating them:
- [`evaluation/finance/value_prediction.py`](../evaluation/finance/value_prediction.py#L99) (lines 99, 111, 123) passes `pred_end_datetime=output_ts[-1]` (a float price) instead of `output_timestamps[-1]`.
- [`evaluation/finance/trend_classification.py`](../evaluation/finance/trend_classification.py#L73) checks `"timestamp_ms" in data` instead of `data["text"]`, and uses `'negtive'` on lines 139–140.
- `evaluation/finance/run_*.sh` still point to the original `aligned_in*days` / `QA*` paths rather than the rebuilt `*_tradingdays_mv` folders.

### 4. Infrastructure & Download Notes

- Created `.env` (already in `.gitignore`) storing `MASSIVE_API_KEY` for all Massive API scripts.
- Hugging Face `snapshot_download` hit the 5,000 resolver requests / 5-min rate limit (`HTTP 429`) on datasets with thousands of individual JSON files; `git clone --depth 1` was used for non-LFS JSON repos.
