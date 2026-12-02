# Finance Data Exploration (Original Hugging Face MTBench)

This document records how we explored and verified the structure, schemas, timestamps, channels, and linkages of the original Hugging Face MTBench finance datasets (both raw and processed).

> **Reproduce all checks in this document:**
> ```bash
> python data_preparation/finance/audits/audit_original_hf_finance.py --check schema
> python data_preparation/finance/audits/audit_original_hf_finance.py --check join
> ```
> *(Pass `--raw_stock_dir <path>` to include the raw `stock_ohlcv` Parquet shard checks; defaults to `C:\Users\Mike\vscode\MTBench\data\raw\finance\stock_ohlcv`.)*

---

## 1. Repository & Dataset Inventory

| HF Dataset | Local Path | Format | Rows / Files | Date Span |
| --- | --- | --- | ---: | --- |
| `MTBench_finance_news` (raw) | `data/raw/finance/news_labeled_20000/` | 1 Parquet | 20,000 rows | `2021-04` – `2023-09` |
| `MTBench_finance_stock` (raw) | `stock_ohlcv/shard_*.parquet` | 282 Parquets | ~2,993 stocks (`191,010` bars each) | `2013-11-25` – `2023-09-01` |
| `MTBench_finance_aligned_pairs_short` | `data/processed/finance/aligned_in7days_out1days/` | 1 Parquet | 750 rows | `2021-04-21` – `2023-09-01` |
| `MTBench_finance_aligned_pairs_long` | `data/processed/finance/aligned_in30days_out7days/` | 1 Parquet | 525 rows | `2021-03-29` – `2023-08-31` |
| `MTBench_finance_QA_short` | `data/processed/finance/QAshort/` | Individual `.json` | 491 files | `2021-04-14` – `2023-09-01` |
| `MTBench_finance_QA_long` | `data/processed/finance/QAlong/` | Individual `.json` | 516 files | `2021-03-25` – `2023-09-01` |

- **Date-range audit:** Although raw `stock_ohlcv` spans `2,459` trading dates (`2013-11-25` to `2023-09-01`, with `759` trading dates before `2016-11-30`), **0** dates in any of the 4 processed datasets occur before `2016-11-30` (earliest `input_timestamps[0]` across all 4 datasets is `2021-03-25 13:30:00 UTC` in `QAlong`).

---

## 2. Schemas & Auxiliary Channels Used

### Raw Finance News (`news_labeled_20000` — 16 columns)
`id`, `title`, `author`, `description`, `content` (**used**), `article_url` (**used**), `amp_url`, `image_url`, `published_utc` (`timestamp[ms]`, **used**), `publisher` (struct), `tickers` (`list<string>`, **used**), `keywords`, `raw_response`, `label_type` (**used**), `label_time` (**used**), `label_sentiment` (**used**).

### Raw Finance Stock (`stock_ohlcv/shard_*.parquet` — 10 columns)
| Column | Type | Meaning | Used by Original `create_pairs.py`? |
| --- | --- | --- | --- |
| `timestamp` | `list<int64>` | Shared 5-min market-hours grid (Unix ms) | No |
| `real_timestamp` | `list<int64>` | Source 1-min bar timestamp (Unix ms) | **Yes** ([`create_pairs.py:161`](../data_preparation/finance/create_pairs.py#L161)) |
| `open` | `list<double>` | Bar opening price (USD) | **Yes** ([`create_pairs.py:162`](../data_preparation/finance/create_pairs.py#L162)) |
| `high`, `low`, `close` | `list<double>` | Bar HLC prices | No |
| `volume` | `list<double>` | Shares traded in bar | No |
| `vwap` | `list<double>` | Volume-Weighted Average Price | No |
| `transactions` | `list<int64>` | Number of trades in bar | No |
| `otc` | `list<double>` | Polygon.io OTC market flag (mostly `None`) | No |

**How we determined which auxiliary channels were used:** Direct code inspection of [`create_pairs.py`](../data_preparation/finance/create_pairs.py#L160-L162) (`sample_a_stock_pair_flexible_units_given_event(ts["real_timestamp"], ts["open"], ...)`), confirmed by checking the processed `aligned_*` Parquet and `QA*` JSON schemas—only univariate `open` prices appear in `input_window` and `output_window`.

---

## 3. How We Determined Timestamps Are Unix Milliseconds

1. **Raw integer values in `shard_0.parquet`:** Values are 13-digit `int64` integers starting at `1385389800000`, `1385390100000`, `1385390400000`.
   - `1385389800000 / 1000` = **`2013-11-25 14:30:00 UTC`** (`09:30:00 EST`, exact NYSE market open), matching the README's 2013–2023 range.
   - Consecutive steps differ by `300,000` (`300 s` = 5 minutes).
2. **Code verification:**
   - [`utils.py:163`](../data_preparation/finance/utils.py#L163): `datetime.utcfromtimestamp(ts / 1000.0)`
   - [`create_pairs.py:299`](../data_preparation/finance/create_pairs.py#L299): `datetime.fromtimestamp(x / 1000.0)`
   - [`utils.py:362`](../data_preparation/finance/utils.py#L362): converts ISO-8601 `published_utc` via `int(dt.timestamp() * 1e3)` and compares directly against `ts["real_timestamp"]`.
   - Note that processed `input_timestamps` / `output_timestamps` are converted to Unix **seconds** (`float`, via `x.timestamp()` in [`utils.py:215`](../data_preparation/finance/utils.py#L215)).

---

## 4. How We Determined `timestamp` vs. `real_timestamp` & Nearest-Neighbor Snapping

Running `audit_original_hf_finance.py --check schema` on `shard_0.parquet` (rows 0–2) revealed:
- **`timestamp` = shared 5-minute market-hours grid:** Every stock row has the exact same length (`191,010`) and exact same step sizes: `300,000 ms` (5 min intraday), `63,300,000 ms` (17h 35m overnight), `149,700,000 ms` (holiday), `232,500,000 ms` (weekend)—matching the original default folder name `stock_ts_aligned_10years` in [`create_pairs.py:84`](../data_preparation/finance/create_pairs.py#L84).
- **`real_timestamp` = actual source 1-minute bar timestamp:** Its step sizes include `0`, `60,000`, `120,000`, `180,000`, `240,000 ms` (0–4 min), and illiquid stocks have far more offsets (`row 2`: `39,213` vs. `row 1`: `396`).
- **Proof of nearest-neighbor snapping (not causal forward-fill):**
  - **Future look-ahead:** On `shard_0.parquet` row 2 index `10489`, `timestamp = 1402502700000` while `real_timestamp = 1402502880000` (**+180,000 ms = 3 minutes in the future**).
  - **Verbatim OHLCV + volume duplication:** On row 2 indices `18188 → 18189 → 18190`, `timestamp` advances by 5 minutes each slot while `real_timestamp` (`1414688760000`) and all OHLCV + `transactions` values (`24.03 / 24.03 / 24.01 / 24.025`, `volume=1241.0`, `transactions=12`) repeat identically.

---

## 5. Linking Aligned Pairs to Raw News & Price Adjustment Discovery

1. **`article_url` 1-to-1 join:** `aligned_in7days_out1days` (`750/750`) and `aligned_in30days_out7days` (`525/525`) omit a `ticker` column, but **100%** of their `text.article_url` values join to `news_labeled_20000`, and **every matched article has exactly 1 ticker** (`0` multi-ticker ambiguities).
2. **Zero overlap between `aligned_short` and `QAshort`:** Checking `(published_utc, content[:80])` showed `0 / 491` overlap—the two sets are completely disjoint (union = `701` unique tickers).
3. **Unadjusted historical prices (`adjusted=false`):** Probing 10 stratified tickers via [`probe_massive_feasibility.py`](../data_preparation/finance/probe_massive_feasibility.py) showed Massive `adjusted=false` matched original MTBench medians within `0.1%–1.2%` even on post-2023 split stocks (`NVDA` `1.1%` unadj vs. `89.9%` adj; `AVGO` `0.3%` vs. `90.0%`; `WMT` `0.1%` vs. `66.6%`; `CMG` `0.7%` vs. `98.0%`), and confirmed delisted tickers like `SPLK` ([`10095_SPLK.json`](../data/processed/finance/QAshort/10095_SPLK.json)) still return full historical bars on Massive.
