"""Rebuild MTBench short finance aligned and QA datasets from Massive 5-minute unadjusted bars.

Guarantees:
- Real Massive 5-minute unadjusted open prices (adjusted=false)
- Exact 5-minute bar start timestamps on the XNYS regular trading hours calendar
- Strictly causal forward-filling (no look-ahead, no backfill)
- Fixed input length = 546 RTH 5-min bars (last 7 trading days)
- Fixed output length = 78 RTH 5-min bars (next 1 trading day)
- Option B causal text anchoring: RTH texts fall inside input_timestamps[-1];
  off-hours/weekend texts snap to the immediately preceding RTH bar (zero target leakage)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import glob
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trading_calendar import build_xnys_5m_grid, causal_forward_fill_open, slice_trading_windows
from utils import (
    calculate_stock_trend,
    compute_bollinger_bands,
    compute_ema,
    compute_macd,
    compute_sma,
)

BINS = [-np.inf, -4, -2, 2, 4, np.inf]
LABELS = ["<-4%", "-2% ~ -4%", "-2% ~ +2%", "+2% ~ +4%", ">+4%"]

NEWS_SENTIMENT_MAP = {
    "[1][a] Bullish": "positive",
    "[1][b] Growth-Oriented": "positive",
    "[1][c] Upbeat Market Reaction": "positive",
    "[2][a] Balanced/Informational": "neutral",
    "[2][b] Mixed Outlook": "neutral",
    "[2][c] Speculative": "neutral",
    "[3][a] Bearish": "negative",
    "[3][b] Risk & Warning": "negative",
    "[3][c] Market Panic/Fear": "negative",
}
TS_SENTIMENT_MAP = {
    "<-4%": "negative",
    "-2% ~ -4%": "negative",
    "-2% ~ +2%": "neutral",
    "+2% ~ +4%": "positive",
    ">+4%": "positive",
}


def get_api_key() -> str:
    env_path = Path(".env")
    if env_path.is_file():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    key = os.environ.get("MASSIVE_API_KEY") or os.environ.get("POLYGON_API_KEY")
    if not key:
        raise RuntimeError("MASSIVE_API_KEY not found in .env or environment.")
    return key


def calc_technical(ts: list[float]) -> dict[str, list[float]]:
    macd, signal = compute_macd(ts)
    upper_bb, lower_bb = compute_bollinger_bands(ts)
    # Replace NaN std at index 0 of Bollinger Bands with first price so JSON has zero NaNs
    if upper_bb and np.isnan(upper_bb[0]):
        upper_bb[0] = ts[0]
    if lower_bb and np.isnan(lower_bb[0]):
        lower_bb[0] = ts[0]
    return {
        "sma_10": compute_sma(ts, 10),
        "sma_50": compute_sma(ts, 50),
        "sma_200": compute_sma(ts, 200),
        "ema_10": compute_ema(ts, 10),
        "ema_50": compute_ema(ts, 50),
        "ema_200": compute_ema(ts, 200),
        "macd": macd,
        "signal": signal,
        "upper_bb": upper_bb,
        "lower_bb": lower_bb,
    }


def fetch_massive_range(
    session: requests.Session,
    ticker: str,
    from_date: str,
    to_date: str,
    api_key: str,
    adjusted: bool = False,
) -> tuple[int, list[int], list[float]]:
    url = f"https://api.massive.com/v2/aggs/ticker/{ticker}/range/5/minute/{from_date}/{to_date}"
    params: dict | None = {
        "adjusted": "true" if adjusted else "false",
        "sort": "asc",
        "limit": 50000,
        "apiKey": api_key,
    }
    ts_list: list[int] = []
    open_list: list[float] = []
    status = 0
    retries = 0
    while url:
        try:
            resp = session.get(url, params=params, timeout=30)
            status = resp.status_code
        except requests.RequestException:
            retries += 1
            if retries > 5:
                return 0, [], []
            time.sleep(2 * retries)
            continue
        if status == 429:
            retries += 1
            if retries > 8:
                return 429, [], []
            time.sleep(10)
            continue
        if status >= 500:
            retries += 1
            if retries > 5:
                return status, [], []
            time.sleep(2 * retries)
            continue
        if status != 200:
            return status, [], []
        data = resp.json()
        for b in data.get("results", []):
            ts_list.append(int(b["t"]))
            open_list.append(float(b["o"]))
        next_url = data.get("next_url")
        if next_url:
            url = next_url
            params = {"apiKey": api_key}
        else:
            url = None
    return status, ts_list, open_list


def merge_ranges(ranges: list[tuple[date, date]], gap_days: int = 10) -> list[tuple[date, date]]:
    if not ranges:
        return []
    sr = sorted(ranges)
    merged = [sr[0]]
    for s, e in sr[1:]:
        ps, pe = merged[-1]
        if s <= pe + timedelta(days=gap_days):
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def fetch_and_cache_ticker(
    ticker: str,
    ranges: list[tuple[date, date]],
    cache_dir: Path,
    api_key: str,
) -> tuple[str, int, int]:
    cache_file = cache_dir / f"{ticker}.parquet"
    if cache_file.is_file():
        t = pq.read_table(cache_file, columns=["t"])
        return ticker, 200, t.num_rows

    session = requests.Session()
    all_t: list[int] = []
    all_o: list[float] = []
    last_status = 200
    for s, e in merge_ranges(ranges):
        st, ts_l, op_l = fetch_massive_range(session, ticker, s.isoformat(), e.isoformat(), api_key, adjusted=False)
        if st != 200:
            last_status = st
        all_t.extend(ts_l)
        all_o.extend(op_l)

    # Deduplicate & sort by timestamp
    if all_t:
        seen: dict[int, float] = {}
        for t_val, o_val in zip(all_t, all_o):
            seen[t_val] = o_val
        sorted_t = sorted(seen.keys())
        sorted_o = [seen[k] for k in sorted_t]
    else:
        sorted_t, sorted_o = [], []

    if last_status == 200:
        tbl = pa.table({"t": pa.array(sorted_t, type=pa.int64()), "o": pa.array(sorted_o, type=pa.float64())})
        pq.write_table(tbl, cache_file)
    return ticker, last_status, len(sorted_t)


def detect_article_language(url: str, text: str) -> str:
    """Detect article language from GlobeNewswire URL segment or Unicode/stopword heuristics."""
    m = re.search(r"/\d+/\d+/([a-z]{2}(?:-[a-z]+)?)/", url or "")
    if m:
        return m.group(1)
    if re.search(r"[\u4e00-\u9fff]", (text or "")[:500]):
        return "zh"
    low = " " + (text or "")[:600].lower() + " "
    if sum(low.count(w) for w in [" le ", " la ", " des ", " les ", " est ", " pour ", " dans "]) >= 5:
        return "fr"
    if sum(low.count(w) for w in [" el ", " la ", " los ", " las ", " para ", " con ", " del "]) >= 5:
        return "es"
    if sum(low.count(w) for w in [" der ", " die ", " das ", " und ", " für ", " mit "]) >= 5:
        return "de"
    return "en"


FOREIGN_EXCHANGE_RE = re.compile(r"\b(TSXV|TSX-V|TSX|CSE|ASX|LSE|AIM|Euronext|OMX|XETRA)\s*:", re.I)
US_EXCHANGE_RE = re.compile(r"\b(NYSE|NASDAQ|AMEX|NYSE American|NYSE Arca)\s*:", re.I)


def is_foreign_exchange_only(text: str) -> bool:
    head = (text or "")[:1500]
    return bool(FOREIGN_EXCHANGE_RE.search(head) and not US_EXCHANGE_RE.search(head))


def is_english_article(url: str, text: str) -> bool:
    return detect_article_language(url, text) == "en"


def audit_qa_dollars(question: str, in_w: list[float], out_w: list[float]) -> dict:
    prices = [float(m.replace(",", "")) for m in re.findall(r"\$([0-9]+(?:\.[0-9]+)?)", question)]
    if not prices:
        return {"dollar_mentions": 0, "in_range_count": 0}
    lo = min(min(in_w), min(out_w)) * 0.85
    hi = max(max(in_w), max(out_w)) * 1.15
    in_rng = sum(lo <= p <= hi for p in prices)
    return {"dollar_mentions": len(prices), "in_range_count": in_rng}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--cache_dir", type=str, default="data/raw/finance/massive_5m_cache")
    parser.add_argument("--aligned_out", type=str, default="data/processed/finance/aligned_in7tradingdays_out1tradingday")
    parser.add_argument("--qa_out", type=str, default="data/processed/finance/QAshort_7tradingdays")
    args = parser.parse_args()

    api_key = get_api_key()
    cache_dir = Path(args.cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    aligned_out = Path(args.aligned_out)
    qa_out = Path(args.qa_out)
    aligned_out.mkdir(parents=True, exist_ok=True)
    qa_out.mkdir(parents=True, exist_ok=True)

    grid_s = build_xnys_5m_grid(date(2021, 3, 1), date(2023, 10, 1))

    # Load ticker mapping from raw finance news
    news = pq.read_table(
        "data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet",
        columns=["article_url", "tickers"],
    )
    url_to_tk = {
        u: tks[0]
        for u, tks in zip(news["article_url"].to_pylist(), news["tickers"].to_pylist())
        if u and tks
    }

    # Load manifests
    t_short = pq.read_table(glob.glob("data/processed/finance/aligned_in7days_out1days/data/*.parquet")[0])
    aligned_items = []
    ticker_ranges: dict[str, list[tuple[date, date]]] = defaultdict(list)

    for i in range(t_short.num_rows):
        txt = json.loads(t_short["text"][i].as_py())
        tk = url_to_tk[txt["article_url"]]
        pub_s = int(datetime.strptime(txt["published_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        in_g, out_g, is_rth = slice_trading_windows(grid_s, pub_s, input_bars=546, output_bars=78)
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
    for f in sorted(glob.glob("data/processed/finance/QAshort/*.json")):
        d = json.load(open(f))
        fname = Path(f).name
        tk = Path(f).stem.split("_")[1]
        pub_s = int(datetime.strptime(d["published_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        in_g, out_g, is_rth = slice_trading_windows(grid_s, pub_s, input_bars=546, output_bars=78)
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

    print(f"Fetching/verifying Massive 5m bars for {len(ticker_ranges)} unique tickers ({args.workers} workers)...")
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

    # Helper to load cached ticker bars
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

    # Rebuild aligned_short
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

        in_w = [round(float(x), 6) for x in vals[:546]]
        out_w = [round(float(x), 6) for x in vals[546:]]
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
        t_out = {k: v[546:] for k, v in t_all.items()}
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

        in_fill_pct = float(np.mean(filled[:546]) * 100)
        out_fill_pct = float(np.mean(filled[546:]) * 100)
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
                "source": "massive_5m_unadjusted_causal_ffill",
            },
        }
        save_file = aligned_out / f"{item['idx']}_{tk}.json"
        save_file.write_text(json.dumps(out_obj))
        al_ok += 1

    # Rebuild QAshort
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

        in_w = [round(float(x), 6) for x in vals[:546]]
        out_w = [round(float(x), 6) for x in vals[546:]]
        in_ts = [float(x) for x in item["in_g"]]
        out_ts = [float(x) for x in item["out_g"]]
        in_fill_pct = float(np.mean(filled[:546]) * 100)
        out_fill_pct = float(np.mean(filled[546:]) * 100)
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
            "source": "massive_5m_unadjusted_causal_ffill",
        }
        (qa_out / item["fname"]).write_text(json.dumps(out_obj))
        qa_ok += 1

    report = {
        "unique_tickers": len(ticker_ranges),
        "fetch_errors": fetch_errors,
        "empty_tickers": empty_tickers,
        "aligned_short": {
            "total": len(aligned_items),
            "rebuilt": al_ok,
            "dropped": len(al_dropped),
            "median_in_fill_pct": round(float(np.median(al_fill_rates)), 2) if al_fill_rates else None,
            "p95_in_fill_pct": round(float(np.percentile(al_fill_rates, 95)), 2) if al_fill_rates else None,
            "dropped_samples": al_dropped[:20],
        },
        "QAshort": {
            "total": len(qa_items),
            "rebuilt": qa_ok,
            "dropped": len(qa_dropped),
            "median_in_fill_pct": round(float(np.median(qa_fill_rates)), 2) if qa_fill_rates else None,
            "p95_in_fill_pct": round(float(np.percentile(qa_fill_rates, 95)), 2) if qa_fill_rates else None,
            "qa_dollar_mentions_in_range": f"{qa_dollar_in_range}/{qa_dollar_total}",
            "dropped_samples": qa_dropped[:20],
        },
    }
    report_path = Path("data/processed/finance/rebuild_short_report.json")
    report_path.write_text(json.dumps(report, indent=2))
    print(f"\nRebuild complete! aligned_short={al_ok}/{len(aligned_items)}, QAshort={qa_ok}/{len(qa_items)}")
    print(f"Report saved to {report_path}")


if __name__ == "__main__":
    main()
