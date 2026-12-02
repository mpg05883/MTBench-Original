"""Rebuild MTBench long-horizon finance aligned and QA datasets from Massive 5-minute unadjusted bars.

Guarantees:
- Real Massive 5-minute unadjusted open prices (adjusted=false) sampled on the RTH 1-hour bar start grid
  (09:30, 10:30, 11:30, 12:30, 13:30, 14:30, 15:30 ET; 09:30-12:30 ET on early-close days)
- Strictly causal forward-filling from prior 5-minute bars (no look-ahead, no backfill)
- Fixed input length = 210 RTH 1-hour bars (last 30 trading days = 30 x 7 bars)
- Fixed output length = 49 RTH 1-hour bars (next 7 trading days = 7 x 7 bars)
- Option B causal text anchoring: RTH texts fall inside the final 1-hour input bar;
  off-hours/weekend texts snap to the immediately preceding RTH bar (zero target leakage)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import glob
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rebuild_finance_massive import (
    BINS,
    LABELS,
    NEWS_SENTIMENT_MAP,
    TS_SENTIMENT_MAP,
    audit_qa_dollars,
    calc_technical,
    fetch_and_cache_ticker,
    get_api_key,
    is_english_article,
    is_foreign_exchange_only,
)
from trading_calendar import build_xnys_1h_grid, causal_forward_fill_open, slice_trading_windows
from utils import calculate_stock_trend

INPUT_BARS = 210  # 30 trading days * 7 hourly RTH bars/day
OUTPUT_BARS = 49  # 7 trading days * 7 hourly RTH bars/day


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=10)
    parser.add_argument("--cache_dir", type=str, default="data/raw/finance/massive_5m_cache_long")
    parser.add_argument("--aligned_out", type=str, default="data/processed/finance/aligned_in30tradingdays_out7tradingdays")
    parser.add_argument("--qa_out", type=str, default="data/processed/finance/QAlong_30tradingdays")
    args = parser.parse_args()

    api_key = get_api_key()
    cache_dir = Path(args.cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    aligned_out = Path(args.aligned_out)
    qa_out = Path(args.qa_out)
    aligned_out.mkdir(parents=True, exist_ok=True)
    qa_out.mkdir(parents=True, exist_ok=True)

    # Start grid early enough for 30 trading days before 2021-04-23 (~2021-03-01)
    grid_s = build_xnys_1h_grid(date(2021, 2, 1), date(2023, 10, 15))

    news = pq.read_table(
        "data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet",
        columns=["article_url", "tickers"],
    )
    url_to_tk = {
        u: tks[0]
        for u, tks in zip(news["article_url"].to_pylist(), news["tickers"].to_pylist())
        if u and tks
    }

    t_long = pq.read_table(glob.glob("data/processed/finance/aligned_in30days_out7days/data/*.parquet")[0])
    aligned_items = []
    ticker_ranges: dict[str, list[tuple[date, date]]] = defaultdict(list)

    for i in range(t_long.num_rows):
        txt = json.loads(t_long["text"][i].as_py())
        tk = url_to_tk[txt["article_url"]]
        pub_s = int(datetime.strptime(txt["published_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        in_g, out_g, is_rth = slice_trading_windows(grid_s, pub_s, input_bars=INPUT_BARS, output_bars=OUTPUT_BARS, bar_seconds=3600)
        s_date = (datetime.fromtimestamp(int(in_g[0]), tz=timezone.utc) - timedelta(days=14)).date()
        e_date = (datetime.fromtimestamp(int(out_g[-1]), tz=timezone.utc) + timedelta(days=2)).date()
        ticker_ranges[tk].append((s_date, e_date))
        aligned_items.append({
            "idx": i,
            "ticker": tk,
            "text": txt,
            "pub_s": pub_s,
            "in_g": in_g,
            "out_g": out_g,
            "is_rth": is_rth,
        })

    qa_items = []
    for f in sorted(glob.glob("data/processed/finance/QAlong/*.json")):
        d = json.load(open(f))
        fname = Path(f).name
        tk = Path(f).stem.split("_")[1]
        pub_s = int(datetime.strptime(d["published_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        in_g, out_g, is_rth = slice_trading_windows(grid_s, pub_s, input_bars=INPUT_BARS, output_bars=OUTPUT_BARS, bar_seconds=3600)
        s_date = (datetime.fromtimestamp(int(in_g[0]), tz=timezone.utc) - timedelta(days=14)).date()
        e_date = (datetime.fromtimestamp(int(out_g[-1]), tz=timezone.utc) + timedelta(days=2)).date()
        ticker_ranges[tk].append((s_date, e_date))
        qa_items.append({
            "fname": fname,
            "ticker": tk,
            "orig": d,
            "pub_s": pub_s,
            "in_g": in_g,
            "out_g": out_g,
            "is_rth": is_rth,
        })

    print(f"Fetching/verifying Massive 5m bars for {len(ticker_ranges)} unique long-horizon tickers ({args.workers} workers)...")
    fetch_errors: dict[str, int] = {}
    empty_tickers: list[str] = []
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(fetch_and_cache_ticker, tk, rngs, cache_dir, api_key): tk
            for tk, rngs in ticker_ranges.items()
        }
        for fut in concurrent.futures.as_completed(futs):
            tk, st, nrows = fut.result()
            done += 1
            if st != 200:
                fetch_errors[tk] = st
            elif nrows == 0:
                empty_tickers.append(tk)
            if done % 100 == 0 or done == len(ticker_ranges):
                print(f"  Fetched {done}/{len(ticker_ranges)} tickers (errors={len(fetch_errors)}, empty={len(empty_tickers)})")

    bar_cache: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    def get_bars(tk: str) -> tuple[np.ndarray, np.ndarray]:
        if tk not in bar_cache:
            cf = cache_dir / f"{tk}.parquet"
            if not cf.is_file():
                bar_cache[tk] = (np.array([], dtype=np.int64), np.array([], dtype=np.float64))
            else:
                tbl = pq.read_table(cf)
                bar_cache[tk] = (tbl["t"].to_numpy(), tbl["o"].to_numpy())
        return bar_cache[tk]

    al_ok, al_dropped = 0, []
    al_fill_rates: list[float] = []
    for item in aligned_items:
        tk = item["ticker"]
        if not is_english_article(item["text"].get("article_url", ""), item["text"].get("content", "")):
            al_dropped.append({"idx": item["idx"], "ticker": tk, "published_utc": item["text"]["published_utc"], "reason": "non_english"})
            continue
        if is_foreign_exchange_only(item["text"].get("content", "")):
            al_dropped.append({"idx": item["idx"], "ticker": tk, "published_utc": item["text"]["published_utc"], "reason": "foreign_exchange_only"})
            continue
        ts_ms, opens = get_bars(tk)
        full_grid = np.concatenate([item["in_g"], item["out_g"]])
        vals, filled, complete = causal_forward_fill_open(ts_ms, opens, full_grid)
        if not complete:
            al_dropped.append({"idx": item["idx"], "ticker": tk, "published_utc": item["text"]["published_utc"], "reason": "incomplete_causal_bars"})
            continue

        in_w = [round(float(x), 6) for x in vals[:INPUT_BARS]]
        out_w = [round(float(x), 6) for x in vals[INPUT_BARS:]]
        in_ts = [float(x) for x in item["in_g"]]
        out_ts = [float(x) for x in item["out_g"]]

        res_trend = calculate_stock_trend(in_ts, in_w, out_ts, out_w, statistic="mean", bins=BINS, labels=LABELS)
        trend_dict = {
            "input_percentage_change": float(res_trend["input_percentage_change"]),
            "input_bin_label": str(res_trend["input_bin_label"]),
            "output_percentage_change": float(res_trend["output_percentage_change"]),
            "output_bin_label": str(res_trend["output_bin_label"]),
            "overall_percentage_change": float(res_trend["overall_percentage_change"]),
            "overall_bin_label": str(res_trend["overall_bin_label"]),
        }

        t_in = calc_technical(in_w)
        t_all = calc_technical(in_w + out_w)
        # Warm-start output indicators from input_window by slicing the tail of overall indicators
        t_out = {k: v[INPUT_BARS:] for k, v in t_all.items()}
        technical_dict = {}
        for prefix, td in [("in_", t_in), ("out_", t_out), ("overall_", t_all)]:
            for k, v in td.items():
                technical_dict[f"{prefix}{k}"] = v

        raw_sent = item["text"].get("label_sentiment", [])
        if isinstance(raw_sent, str):
            raw_sent = [raw_sent]
        news_sents = [NEWS_SENTIMENT_MAP[s] for s in raw_sent if s in NEWS_SENTIMENT_MAP]
        ts_sent = TS_SENTIMENT_MAP.get(trend_dict["output_bin_label"], "neutral")
        alignment = "consistent" if ts_sent in news_sents else "inconsistent"

        in_fill_pct = float(np.mean(filled[:INPUT_BARS]) * 100)
        out_fill_pct = float(np.mean(filled[INPUT_BARS:]) * 100)
        al_fill_rates.append(in_fill_pct)

        out_obj = {
            "input_timestamps": in_ts,
            "input_window": in_w,
            "output_timestamps": out_ts,
            "output_window": out_w,
            "text": item["text"],
            "trend": trend_dict,
            "technical": technical_dict,
            "alignment": alignment,
            "meta": {
                "ticker": tk,
                "is_rth_bar": item["is_rth"],
                "in_fill_pct": round(in_fill_pct, 2),
                "out_fill_pct": round(out_fill_pct, 2),
                "source": "massive_5m_unadjusted_causal_ffill_1h_rth",
            },
        }
        (aligned_out / f"{item['idx']}_{tk}.json").write_text(json.dumps(out_obj))
        al_ok += 1

    qa_ok, qa_dropped = 0, []
    qa_fill_rates: list[float] = []
    qa_dollar_total, qa_dollar_in_range = 0, 0
    for item in qa_items:
        tk = item["ticker"]
        if not is_english_article(item["orig"].get("article_url", ""), item["orig"].get("text", "")):
            qa_dropped.append({"fname": item["fname"], "ticker": tk, "published_utc": item["orig"]["published_utc"], "reason": "non_english"})
            continue
        if is_foreign_exchange_only(item["orig"].get("text", "")):
            qa_dropped.append({"fname": item["fname"], "ticker": tk, "published_utc": item["orig"]["published_utc"], "reason": "foreign_exchange_only"})
            continue
        ts_ms, opens = get_bars(tk)
        full_grid = np.concatenate([item["in_g"], item["out_g"]])
        vals, filled, complete = causal_forward_fill_open(ts_ms, opens, full_grid)
        if not complete:
            qa_dropped.append({"fname": item["fname"], "ticker": tk, "published_utc": item["orig"]["published_utc"], "reason": "incomplete_causal_bars"})
            continue

        in_w = [round(float(x), 6) for x in vals[:INPUT_BARS]]
        out_w = [round(float(x), 6) for x in vals[INPUT_BARS:]]
        in_ts = [float(x) for x in item["in_g"]]
        out_ts = [float(x) for x in item["out_g"]]
        in_fill_pct = float(np.mean(filled[:INPUT_BARS]) * 100)
        out_fill_pct = float(np.mean(filled[INPUT_BARS:]) * 100)
        qa_fill_rates.append(in_fill_pct)

        dollar_audit = audit_qa_dollars(item["orig"]["MCQA"]["question"], in_w, out_w)
        qa_dollar_total += dollar_audit["dollar_mentions"]
        qa_dollar_in_range += dollar_audit["in_range_count"]

        out_obj = dict(item["orig"])
        out_obj["input_timestamps"] = in_ts
        out_obj["input_window"] = in_w
        out_obj["output_timestamps"] = out_ts
        out_obj["output_window"] = out_w
        out_obj["meta"] = {
            "ticker": tk,
            "is_rth_bar": item["is_rth"],
            "in_fill_pct": round(in_fill_pct, 2),
            "out_fill_pct": round(out_fill_pct, 2),
            "qa_dollar_audit": dollar_audit,
            "source": "massive_5m_unadjusted_causal_ffill_1h_rth",
        }
        (qa_out / item["fname"]).write_text(json.dumps(out_obj))
        qa_ok += 1

    report = {
        "unique_tickers": len(ticker_ranges),
        "fetch_errors": fetch_errors,
        "empty_tickers": empty_tickers,
        "aligned_long": {
            "total": len(aligned_items),
            "rebuilt": al_ok,
            "dropped": len(al_dropped),
            "median_in_fill_pct": round(float(np.median(al_fill_rates)), 2) if al_fill_rates else None,
            "p95_in_fill_pct": round(float(np.percentile(al_fill_rates, 95)), 2) if al_fill_rates else None,
            "dropped_samples": al_dropped[:20],
        },
        "QAlong": {
            "total": len(qa_items),
            "rebuilt": qa_ok,
            "dropped": len(qa_dropped),
            "median_in_fill_pct": round(float(np.median(qa_fill_rates)), 2) if qa_fill_rates else None,
            "p95_in_fill_pct": round(float(np.percentile(qa_fill_rates, 95)), 2) if qa_fill_rates else None,
            "qa_dollar_mentions_in_range": f"{qa_dollar_in_range}/{qa_dollar_total}",
            "dropped_samples": qa_dropped[:20],
        },
    }
    report_path = Path("data/processed/finance/rebuild_long_report.json")
    report_path.write_text(json.dumps(report, indent=2))
    print(f"\nLong rebuild complete! aligned_long={al_ok}/{len(aligned_items)}, QAlong={qa_ok}/{len(qa_items)}")
    print(f"Report saved to {report_path}")


if __name__ == "__main__":
    main()
