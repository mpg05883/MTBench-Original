# Missing components in the data preparation pipeline

What is missing to rebuild the original MTBench instances (finance and weather) from the raw Hugging Face data. Checked against the upstream repo at commit `394a9d27` ("update HF link", same as `upstream/mainline`), before any fork changes. At that commit `data_preparation/` contains only `finance/{create_pairs.py, utils.py, create_mcqa.py, create_correlation.py, run_create_*.sh}` and `weather/create_pairs.py`.

Raw data checked: `C:\Users\Mike\vscode\MTBench\data\raw\finance` and `...\raw\weather`. The processed reference output is in `C:\Users\Mike\vscode\MTBench\data\hf\mtbench`. Nothing was run; findings come from reading the code and the file schemas.

## Status by instance set

| Instance set | Can be rebuilt from raw? | Blocked by |
|---|---|---|
| finance `aligned_in7days_out1days` | No | 1, 2, 5 |
| finance `aligned_in30days_out7days` | No | 1, 2, 5, 6 |
| finance `QAshort` / `QAlong` | No | 1, 2, 3, 4 |
| weather `aligned_in7days_out1days` / `aligned_in14days_out3days` | No | 7, 8 |
| weather `QAshort` / `QAlong` | No | 7, 8, 9 |
| multivariate version of any set | No | 10 |

## Finance

1. **Stock loader with ticker IDs.** `raw/finance/stock_ohlcv` has 282 parquet shards (2,813 rows), one row per ticker's full 5-minute history, but no ticker column. `create_pairs.py` finds a stock by `<ts_folder>/<TICKER>.json`. You need code that assigns each row a ticker and writes or serves one series per ticker.
   - Files: `data_preparation/finance/create_pairs.py` (lines 123–125, 147–150), `data_preparation/finance/run_create_pairs.sh` (`IN_TS_FOLDER`)

2. **News loader.** `raw/finance/news_articles` is a single parquet file (20,000 rows; `published_utc` is a timestamp type). `create_pairs.py` uses `read_folder_of_json` and `convert_iso8601_to_datetime_and_timestamp`, which expect a folder of JSON files and ISO strings. The labels (`label_type`, `label_time`, `label_sentiment`) are already present, so no labelling code is needed.
   - Files: `data_preparation/finance/create_pairs.py` (lines 117, 151–153), `data_preparation/finance/utils.py` (`read_folder_of_json`, `convert_iso8601_to_datetime_and_timestamp`), `data_preparation/finance/run_create_pairs.sh` (`IN_TEXT_FOLDER`)

3. **MCQA generation.** `create_mcqa.py` is empty (0 bytes); `run_create_mcqa.sh` is the single line `python create_mcqa.py`. Nothing writes the `MCQA = {question, answer}` field read by `evaluation/finance/mcqa.py`. The paper generates questions with an LLM; that prompt and code are not in the repo.
   - Files: `data_preparation/finance/create_mcqa.py`, `data_preparation/finance/run_create_mcqa.sh`

4. **Correlation labels.** `create_correlation.py` is empty (0 bytes); `run_create_correlation.sh` is the single line `python create_correlation.py`. Nothing writes `news_price_correlation` (e.g. `"Strong Positive Correlation"`), which `evaluation/finance/correlation_prediction.py` reads, or the top-level `timestamp_ms`, `published_utc` and `article_url` fields that the QA files carry.
   - Files: `data_preparation/finance/create_correlation.py`, `data_preparation/finance/run_create_correlation.sh`

5. **Output layout.** The run script writes to `pair_in_7days_5minutes_out_1days_5minutes/<idx>_<TICKER>.json` plus a `visualization/` PNG per sample. Evaluation expects `aligned_in7days_out1days/*.json`. Nothing writes the parquet form shipped on HF (with `text`, `trend`, `technical` and `alignment` as JSON strings).
   - Files: `data_preparation/finance/run_create_pairs.sh` (`SAVE_FOLDER`), `data_preparation/finance/create_pairs.py` (lines 106, 284–305)

6. **Long-setting run config.** There is no run script for 30 days @ 1 h in → 7 days out; the existing one only covers 7 days @ 5 min → 1 day.
   - Files: `data_preparation/finance/run_create_pairs.sh`

## Weather

7. **Raw-to-input conversion.** `create_pairs.py` reads three inputs:
   - `news_<station>.json`: matches `raw/weather/event_reports` (50 files).
   - `<station>_processed.json` with `DATE`, `temperature`: nothing produces this. `raw/weather/temperature` is 49 parquet rows, one GHCNh series per station, with **no station column**. A recovered map exists in `MTBench/data/intermediate/weather_temperature/v2/station_rows.parquet` (49 stations; `RQC00668814` has reports but no series), but nothing in this repo uses it.
   - `stations.csv` with an `id` column: nothing produces this.

   The script defaults (`news_data`, `time_series_data`, `stations.csv`) also don't match the download paths.
   - Files: `data_preparation/weather/create_pairs.py` (lines 126–127, 179–181, 187)

8. **Output layout and fields.** The script writes `QA/<before>_<after>/<top>/<station>/<i>.json`, but the released and evaluated layout is the flat `<station>_<k>.json`. It never writes `hasrain`, which the released short set has.
   - Files: `data_preparation/weather/create_pairs.py` (lines 119–124, 163–172)

9. **Weather MCQA generation.** No script builds the original `QAshort`/`QAlong` fields (`question` with embedded `A)…D)` options, plus a letter `answer`), and there is no weather QA code of any kind in `data_preparation/weather/`.
   - Files: none; a new script is needed under `data_preparation/weather/`

## Multivariate versions of the tasks

10. **No multivariate data or tasks.** Every task uses a single series, and no upstream code builds or evaluates a multivariate version of any of them.
    - **Finance:** only `open` is read. The raw bars also have `high`, `low`, `close`, `volume`, `vwap` and `transactions`, but nothing uses them.
      - Files: `data_preparation/finance/create_pairs.py` (lines 160–173, 300)
    - **Weather:** only `temperature` is read. The raw GHCNh rows also have dew point, relative humidity, station and sea-level pressure, wind speed and direction, visibility, altimeter, and 3–24 h precipitation, but nothing uses them.
      - Files: `data_preparation/weather/create_pairs.py` (lines 24–53, 69–108, 163–170)
    - **Evaluation:** every prompt and metric takes one list (`prices` or `temperatures`), so a multivariate sample would also need new prompt builders and metrics.
      - Files: `evaluation/finance/meta_prompt.py`, `evaluation/weather/meta_prompt.py`, `evaluation/utils.py` (`compute_temperature_trend`, `get_temperature_diff_max_min`)

    Multivariate code exists only outside upstream:
    - **The fork's `mainline`:** the NOAA weather QA path adds an `extra_series` dict and puts it into the MCQA prompt. That covers QA only, for NOAA data only.
      - Files: `data_preparation/weather/noaa_qa_to_mtbench.py`, `evaluation/weather/mcqa.py`, `evaluation/weather/meta_prompt.py`
    - **The sibling `MTBench` repo:** its v2 weather records have 12 input channels (temperature plus 11 GHCNh variables), with temperature still the only target. It's not confirmed whether its v2 finance records use more than one price channel, or whether its evaluation uses the extra channels.
      - Files: `docs/data/v2.md` ("Other features") in that repo
