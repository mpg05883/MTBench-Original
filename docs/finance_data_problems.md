# Finance Data Problems Identified (Original Hugging Face MTBench)

This document catalogs every problem we identified in the original Hugging Face MTBench finance datasets and data-preparation code, how each was discovered, exact counts, concrete original samples, and commands to reproduce each finding.

> **Reproduce all issue checks in this document:**
> ```bash
> python data_preparation/finance/audits/audit_original_hf_finance.py --check all
> ```

---

## 1. Missing & Broken Data Preparation Code

- **Empty QA / correlation generators:** [`create_correlation.py`](../data_preparation/finance/create_correlation.py) and [`create_mcqa.py`](../data_preparation/finance/create_mcqa.py) are **0 bytes**—no code exists in the repo to generate `news_price_correlation` or `MCQA.question`/`MCQA.answer`.
- **0-output bug in `create_pairs.py`:** [`utils.py:340`](../data_preparation/finance/utils.py#L340) (`read_folder_of_json`) wraps each JSON in `{"file_name": ..., "data": ...}`, but [`create_pairs.py:137-139`](../data_preparation/finance/create_pairs.py#L137-L139) checks `"content" not in news` without unwrapping `news["data"]`, skipping 100% of articles.
- **Zero Parquet support:** Every loader in `data_preparation/` and `evaluation/` is hardcoded to `.json`, whereas Hugging Face serves `news_labeled_20000`, `stock_ohlcv`, `aligned_in7days_out1days`, and `aligned_in30days_out7days` as `.parquet`.

---

## 2. Missing Ticker Identifiers in Raw Stock Shards

- **Discovery:** Inspecting `stock_ohlcv/shard_0.parquet` schema and Parquet footer metadata (`audit_original_hf_finance.py --check schema`).
- **Problem:** None of the 282 Parquet shards contain a `ticker` or `symbol` column or mapping file, making it impossible to join the 2,993 raw stock rows to `news_labeled_20000` by `{ticker_name}.json` as [`create_pairs.py:123-148`](../data_preparation/finance/create_pairs.py#L123-L148) expects.

---

## 3. Nearest-Neighbor Bar Snapping (Look-Ahead & Volume Duplication)

- **Discovery:** Comparing `timestamp` vs. `real_timestamp` and inspecting repeated bars in `stock_ohlcv/shard_0.parquet` (`audit_original_hf_finance.py --check schema`).
- **Problem:**
  1. **Look-ahead bias:** When no trade occurred on a 5-minute grid mark, `real_timestamp` was sometimes snapped to a **future** 1-minute bar (e.g., `shard_0.parquet` row 2 index `10489`: `real_timestamp` is `+3 minutes` ahead of `timestamp`).
  2. **Volume/transaction double-counting:** Carried-forward bars copied `open`, `high`, `low`, `close`, `volume`, and `transactions` verbatim across consecutive grid slots (e.g., row 2 indices `18188–18190` repeat `volume=1241.0, transactions=12` three times).

---

## 4. Target-Window Text Leakage (`published_utc >= output_timestamps[0]`)

- **Discovery:** Comparing `published_utc` against `input_timestamps[-1]` and `output_timestamps[0]` across all 4 processed datasets (`audit_original_hf_finance.py --check issues`).
- **Cause:** [`utils.py:199-209`](../data_preparation/finance/utils.py#L199-L209) used `ts < event_timestamp` for input and `ts >= event_timestamp` for output, so articles published at/after the first output bar leaked into the target window.
- **Counts:** `30 / 750` (`aligned_short`), `20 / 491` (`QAshort`), `20 / 525` (`aligned_long`), `21 / 516` (`QAlong`).

---

## 5. Variable Window Lengths & Long-Horizon 30-Minute Daily Drift

- **Discovery:** Measuring `len(input_window)` / `len(output_window)` and printing Eastern Time bar timestamps (`audit_original_hf_finance.py --check issues`).
- **Problems:**
  - Calendar-day slicing across weekends/holidays produced **26** distinct input lengths (`275–402`) and **40** distinct output lengths (**down to `1` bar!**) in `aligned_short`, and input lengths `114–144` (`27` unique) / output `10–34` (`11` unique) in `aligned_long`.
  - Slicing every 12th 5-min bar (`[::12]`) on 78-bar trading days (`78 % 12 = 6`) caused `aligned_long` and `QAlong` hourly timestamps to drift by 30 minutes every trading day (e.g., `09:45 → 10:15` on the next day).

---

## 6. Off-Hours Articles & Overnight Reaction Gap Dropped from Trend Labels

- **Discovery:** Converting `published_utc` to `America/New_York` and checking [`utils.py:277`](../data_preparation/finance/utils.py#L277).
- **Problem:** **60.8%** of `aligned_short` (`456/750`) and **55.0%** of `QAshort` (`270/491`) were published pre-market, after-hours, or on weekends. Yet `utils.py` originally computed `output_percentage_change = (mean(output_window) - output_window[0]) / output_window[0]`, completely ignoring the overnight price jump between `input_window[-1]` and `output_window[0]`. Anchoring to `input_window[-1]` changed `output_bin_label` on **156 / 750** short and **123 / 525** long instances.

---

## 7. Cold-Started `out_macd` & `out_upper_bb`

- **Discovery:** Inspecting [`create_pairs.py:228`](../data_preparation/finance/create_pairs.py#L228) and `out_macd[0]` in `aligned_in7days_out1days` / `aligned_in30days_out7days` (`audit_original_hf_finance.py --check issues`).
- **Problem:** `calculate_technical_indicators(output_window)` cold-started MACD and Bollinger Bands at bar 0 of `output_window` (forcing `out_macd[0] == 0.0` in **100%** of instances and `NaN` rolling std at index 0) instead of warming up over `input_window`.

---

## 8. In-Window Stock Splits (7 Fake 50%–95% Single-Bar Crashes)

- **Discovery:** Scanning consecutive bar ratios (`ratio < 0.55` or `ratio > 1.9`) on unadjusted Massive bars matching the original instances.
- **Affected instances (7 total):**
  - `aligned_short` (1): `AMZN` `2022-06-10` (20:1 split, `ratio = 0.051`).
  - `aligned_long` (4): `AMZN` `2022-06-10` (20:1), `TSLA` `2022-08-17` (3:1 split inside the **target** window, `ratio = 0.339`), `CSX` `2021-08-06` (3:1, `0.340`), `NEOG` `2021-07-13` (2:1, `0.504`).
  - `QAlong` (2): `NVDA` `2021-08-18` (4:1, `0.250`), `GME` `2022-08-19` (4:1, `0.246`).

---

## 9. Thinly Traded / Flatline Instances in Short Aligned Data

- **Discovery:** Measuring max contiguous forward-filled 5-minute runs (`transactions == 0`) across rebuilt short data.
- **Problem:** **18 / 750** `aligned_short` instances had **> 12 contiguous forward-filled 5-min bars** (> 1 hour of zero trading), led by `RDI` (`53` contiguous bars, `92.1%` total fill), `DLNG` (`35`), `NSPR` (`32`), and `EDAP` (`31`). (`QAshort`, `aligned_long`, and `QAlong` had `0` instances exceeding 12 contiguous bars.)

---

## 10. Non-English Articles (53 / 2,264) & Multi-Language Duplicates

- **Discovery:** Parsing GlobeNewswire URL language segments (`/\d+/\d+/([a-z-]+)/`) plus Unicode/stopword heuristics (`audit_original_hf_finance.py --check issues`).
- **Counts:** **53** non-English articles across 10 languages (`fr`: 33, `da`: 7, `sv`: 3, `de`: 2, `es`: 2, `zh-hans`: 1, `zh-hant`: 1, `ja`: 1, `lt`: 1, `nl`: 1, `it`: 1)—`21` in `aligned_short`, `12` in `QAshort`, `8` in `aligned_long`, `12` in `QAlong`.
- **Multi-language duplicates:** All 3 duplicate `(ticker, published_utc)` pairs in `aligned_short` were translations of the exact same GlobeNewswire release (`EDF` EN+FR `/2565289/0/en/` vs `/fr/`, `MHK` ZH+ES `/2417967/0/zh-hans/` vs `/es/`, `MD` EN+FR `2609602` vs `2609600`).

---

## 11. Foreign-Exchange Ticker Collisions (19 English Articles)

- **Discovery:** Scanning the first 1,500 chars of English articles for foreign exchange prefixes (`TSX:`, `TSXV:`, `TSX-V:`, `ASX:`, `CSE:`, `LSE:`, etc.) with no US exchange mention (`NYSE:`, `NASDAQ:`, `AMEX:`).
- **Counts:** **19** instances (`4` `aligned_short`, `1` `QAshort`, `5` `aligned_long`, `9` `QAlong`) where a foreign company's press release was mismatched to a US stock sharing the same symbol—e.g.:
  - [`data/processed/finance/QAshort/69_RIO.json`](../data/processed/finance/QAshort/69_RIO.json) (`TSXV:RIO` Rio2 mining paired with NYSE `RIO` Rio Tinto).
  - [`data/processed/finance/QAlong/1362_WM.json`](../data/processed/finance/QAlong/1362_WM.json) (`TSX:WM` Wallbridge Mining paired with NYSE `WM` Waste Management).
  - [`data/processed/finance/QAlong/14390_MD.json`](../data/processed/finance/QAlong/14390_MD.json) (`TSX-V:MD` Midland Exploration paired with NYSE `MD` Pediatrix).

---

## 12. Checked & Confirmed Non-Issues

- **0 OHLC violations** (`low <= min(o, c) <= max(o, c) <= high`), **0 boilerplate/empty texts**, and **0 malformed QA/correlation labels** (`A/B/C/D` and 5-class correlation strings).
- **Zacks templated articles (`0` true duplicates):** 8 QA groups shared a 300-char Zacks intro template (e.g., [`1003_RHI.json`](../data/processed/finance/QAshort/1003_RHI.json) vs. [`7978_CASY.json`](../data/processed/finance/QAshort/7978_CASY.json)), but every entry had a distinct URL, date, and/or ticker and was preserved.
