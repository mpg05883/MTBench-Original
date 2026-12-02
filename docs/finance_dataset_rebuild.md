# Finance Dataset Rebuild (Massive API — Univariate & Multivariate)

This document describes how we rebuilt all 4 MTBench finance datasets (short & long aligned + QA, in both univariate and 7-channel multivariate form), the design choices and rationales behind each decision, final counts, and exact commands to reproduce the rebuild end-to-end.

---

## 1. Design Choices & Rationales

| Decision | Choice Implemented | Rationale |
| --- | --- | --- |
| **Data source** | Massive (Polygon.io) REST API (`10-yr Developer` tier), cached per ticker under `data/raw/finance/massive_*_cache/` | Original raw `stock_ohlcv` lacked ticker IDs and used nearest-neighbor snapping. Phase 0 proved Massive covers `2021-03`–`2023-09` (including delisted tickers like `SPLK`) with `0` errors across all `701` short and `595` long tickers. |
| **Trading-day calendar** | Official 2021–2023 XNYS (NYSE) RTH calendar ([`trading_calendar.py`](../data_preparation/finance/trading_calendar.py)) skipping weekends, holidays, and accounting for 13:00 ET early closes | Eliminates variable calendar-day window lengths (`275–402` in / `1–81` out) so every model sees identical trading-day horizons. |
| **Fixed window lengths & bar grids** | **Short:** `546` in / `78` out 5-min RTH bars (`7` / `1` trading days; `09:30–15:55` ET). **Long:** `210` in / `49` out native Massive 1-hr RTH bars (`30` / `7` trading days; `09:00–15:00` ET `:00` starts). | Counting exact trading-session bars guarantees 100% uniform lengths across holidays/early closes. Using Massive's native `:00` ET 1-hr bars for long eliminated the 30-min daily drift and yielded `0.0%` median & P95 fill (`0.000%` imputed in `QAlong_mv`). |
| **Causal text anchoring (Option B)** | RTH articles anchor inside the final input bar (`input[-1] <= pub < input[-1] + bar_sec`); off-hours/weekend/holiday articles snap to the immediately preceding RTH bar (`< pub`). | Preserves off-hours articles (~55–61% of the benchmark) while strictly guaranteeing **0 target leakage** (`input[-1] <= pub < output[0]`) and never exposing next-trading-day prices in `input_window`. |
| **Causal forward-fill & `*_observed` masks** | Price channels (`open`, `high`, `low`, `close`, `vwap`) strictly forward-fill from the latest prior bar (`<= g`, never look-ahead/backfill); `volume = 0`, `transactions = 0` on imputed bars; boolean `input_observed` / `output_observed` stored per bar. | Prevents volume/transaction double-counting and look-ahead bias, and lets models explicitly distinguish observed vs. imputed bars. |
| **Point-in-time split adjustment** | Fetch both `adjusted=true` and `adjusted=false`; compute `c = unadj_open[in_end] / adj_open[in_end]` strictly at `input_timestamps[-1]`; multiply all 5 price channels by `c`, divide `volume` by `c`, leave `transactions` unchanged. | Eliminates all **7** in-window split cliffs (`AMZN`, `TSLA`, `CSX`, `NEOG`, `NVDA`, `GME` -> `0` cliffs remaining) with **zero future leakage** (anchored at `in_end`, not `out_end`) while keeping 2021–2023 historical dollar scales matching news text and `MCQA.question`. |
| **Warm-started technicals & pre-news return anchor** | `out_*` MACD/BB/SMA/EMA slice `overall_*[in_bars:]`; `output_percentage_change` anchors to `input_window[-1]` ([`utils.py:277`](../data_preparation/finance/utils.py#L277)). | Aligns indicator warm-up with the exact input window the model sees (`out_macd[0] != 0` in 100% of files) and captures overnight post-news reactions. |
| **Contiguous ffill drop (`> 12` bars, short)** | Drop short-horizon instances with `> 12` contiguous forward-filled 5-min bars (> 1 hr of zero trading). | Removes `18` illiquid flatline micro-caps in `aligned_short` (`RDI` 53 bars / 92.1% fill, `DLNG`, `NSPR`, etc.) while dropping **0** `QAshort` instances and keeping `97.6%` of `aligned_short`. |
| **English-only & US-exchange filters** | Drop `53` non-English articles (10 languages, including 3 multi-language GlobeNewswire duplicates) and `19` foreign-exchange-only ticker collisions (`TSX:`/`TSXV:`/`ASX:` without US exchange). | Ensures English-only evaluation and removes mismatched foreign companies paired with colliding US ticker symbols. |
| **Point-in-time `composite_figi`** | Attached via Massive `/v3/reference/tickers/{ticker}?date={pub_date}` ([`attach_composite_figi.py`](../data_preparation/finance/attach_composite_figi.py)) into `composite_figi` and `meta.composite_figi`. | Provides a persistent security identifier across `2,071 / 2,192` (`94.5%`) instances (`121` `null`s are foreign-domiciled NYSE/NASDAQ stocks/ADRs like `ACN`, `ASML`, `AON`, `BG`). |

### Contiguous Imputed-Bar Distribution

![Contiguous Imputed Bars Histogram](../figures/finance/contiguous_ffill_histogram.png)

---

## 2. Final Rebuilt Datasets (Verified)

All 4 multivariate folders also retain `input_window` / `output_window` (`== input_channels["open"]` / `output_channels["open"]`) for full univariate backward compatibility.

| Dataset (Univariate & `_mv`) | Original | Final Count | Dropped (`>12 ffill` / `non-EN` / `FX-only`) | Grid & Lengths | Zero-Tx In % (`_mv`) | Valid `composite_figi` |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| `aligned_in7tradingdays_out1tradingday` (`_mv`) | 750 | **707** | `18 / 21 / 4` | 5-min RTH (`546` / `78`) | `2.95%` | `669` (`94.6%`) |
| `QAshort_7tradingdays` (`_mv`) | 491 | **478** | `0 / 12 / 1` | 5-min RTH (`546` / `78`) | `0.68%` | `451` (`94.4%`) |
| `aligned_in30tradingdays_out7tradingdays` (`_mv`) | 525 | **512** | `0 / 8 / 5` | 1-hr RTH (`210` / `49`) | `0.15%` | `483` (`94.3%`) |
| `QAlong_30tradingdays` (`_mv`) | 516 | **495** | `0 / 12 / 9` | 1-hr RTH (`210` / `49`) | `0.00%` | `468` (`94.5%`) |
| **Total** | **2,282** | **2,192** | **`18 / 53 / 19`** | — | — | **`2,071` (`94.5%`)** |

---

## 3. End-to-End Reproduction Commands

1. **Configure API key** in `.env` (gitignored):
   ```bash
   MASSIVE_API_KEY=<your_massive_developer_api_key>
   ```
2. **(Optional) Phase 0 API probe** (10 stratified tickers, ~20 sec):
   ```bash
   python data_preparation/finance/probe_massive_feasibility.py
   ```
3. **Primary rebuild — all 4 multivariate datasets** (includes `input_window`/`output_window`, point-in-time split adjustment, `input_observed`/`output_observed`, `> 12` ffill filter, English-only, and US-exchange filters; ~2–3 min with 10 workers):
   ```bash
   python data_preparation/finance/rebuild_finance_multivariate.py --workers 10
   ```
4. **(Optional) Standalone univariate-only rebuilds:**
   ```bash
   python data_preparation/finance/rebuild_finance_massive.py --workers 10
   python data_preparation/finance/rebuild_finance_long_massive.py --workers 10
   ```
5. **Attach point-in-time `composite_figi`** across all rebuilt folders (~1 min):
   ```bash
   python data_preparation/finance/attach_composite_figi.py
   ```
6. **Verify all invariants** (lengths, XNYS timestamps, zero target leakage, zero NaNs, `*_observed` masks, `<= 12` contiguous ffill):
   ```bash
   python data_preparation/finance/verify_rebuilt_multivariate.py
   python data_preparation/finance/verify_rebuilt_finance.py
   ```
