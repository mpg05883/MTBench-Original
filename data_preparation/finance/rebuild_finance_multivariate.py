"""Rebuild multivariate (7-channel OHLCV) short (5-min) and long (1-hour) finance aligned & QA datasets from Massive.

Channels: open, high, low, close, volume, vwap, transactions
- Price channels (open, high, low, close, vwap): strictly causal forward-fill from last prior bar
- Activity channels (volume, transactions): 0 on missing/forward-filled bars
- Short: Massive 5-min bars on XNYS 5-min RTH grid (546 input / 78 output)
- Long: Massive native 1-hour bars on XNYS 1-hour RTH grid (210 input / 49 output)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import glob
import json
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
from rebuild_finance_massive import (
    BINS,
    LABELS,
    NEWS_SENTIMENT_MAP,
    TS_SENTIMENT_MAP,
    audit_qa_dollars,
    calc_technical,
    get_api_key,
    is_english_article,
    is_foreign_exchange_only,
    merge_ranges,
)
from trading_calendar import (
    build_xnys_1h_top_grid,
    build_xnys_5m_grid,
    causal_forward_fill_multivariate,
    slice_trading_windows,
)
from utils import calculate_stock_trend


def fetch_massive_mv_range(
    session: requests.Session,
    ticker: str,
    multiplier: int,
    timespan: str,
    from_date: str,
    to_date: str,
    api_key: str,
    adjusted: bool = False,
) -> tuple[int, list[dict]]:
    url = f"https://api.massive.com/v2/aggs/ticker/{ticker}/range/{multiplier}/{timespan}/{from_date}/{to_date}"
    params: dict | None = {
        "adjusted": "true" if adjusted else "false",
        "sort": "asc",
        "limit": 50000,
        "apiKey": api_key,
    }
    rows: list[dict] = []
    status = 0
    retries = 0
    while url:
        try:
            resp = session.get(url, params=params, timeout=30)
            status = resp.status_code
        except requests.RequestException:
            retries += 1
            if retries > 5:
                return 0, []
            time.sleep(2 * retries)
            continue
        if status == 429:
            retries += 1
            if retries > 8:
                return 429, []
            time.sleep(10)
            continue
        if status >= 500:
            retries += 1
            if retries > 5:
                return status, []
            time.sleep(2 * retries)
            continue
        if status != 200:
            return status, []
        data = resp.json()
        rows.extend(data.get("results", []))
        next_url = data.get("next_url")
        if next_url:
            url = next_url
            params = {"apiKey": api_key}
        else:
            url = None
    return status, rows


def fetch_and_cache_mv_ticker(
    ticker: str,
    ranges: list[tuple[date, date]],
    multiplier: int,
    timespan: str,
    cache_dir: Path,
    api_key: str,
    adjusted: bool = False,
) -> tuple[str, int, int]:
    cache_file = cache_dir / f"{ticker}.parquet"
    if cache_file.is_file():
        t = pq.read_table(cache_file, columns=["t"])
        return ticker, 200, t.num_rows

    session = requests.Session()
    by_t: dict[int, dict] = {}
    last_status = 200
    for s, e in merge_ranges(ranges):
        st, bars = fetch_massive_mv_range(session, ticker, multiplier, timespan, s.isoformat(), e.isoformat(), api_key, adjusted=adjusted)
        if st != 200:
            last_status = st
        for b in bars:
            by_t[int(b["t"])] = b

    sorted_ts = sorted(by_t.keys())
    if last_status == 200:
        tbl = pa.table({
            "t": pa.array(sorted_ts, type=pa.int64()),
            "open": pa.array([float(by_t[k]["o"]) for k in sorted_ts], type=pa.float64()),
            "high": pa.array([float(by_t[k]["h"]) for k in sorted_ts], type=pa.float64()),
            "low": pa.array([float(by_t[k]["l"]) for k in sorted_ts], type=pa.float64()),
            "close": pa.array([float(by_t[k]["c"]) for k in sorted_ts], type=pa.float64()),
            "volume": pa.array([float(by_t[k].get("v", 0.0)) for k in sorted_ts], type=pa.float64()),
            "vwap": pa.array(
                [float(by_t[k]["vw"]) if by_t[k].get("vw") is not None else float("nan") for k in sorted_ts],
                type=pa.float64(),
            ),
            "transactions": pa.array([int(by_t[k].get("n", 0)) for k in sorted_ts], type=pa.int64()),
        })
        pq.write_table(tbl, cache_file)
    return ticker, last_status, len(sorted_ts)


def max_false_run(mask: np.ndarray) -> int:
    best = cur = 0
    for x in mask:
        if x:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def apply_point_in_time_split_adjustment(
    adj_chs: dict[str, np.ndarray],
    unadj_chs: dict[str, np.ndarray],
    in_bars: int,
) -> tuple[dict[str, np.ndarray], float]:
    """Rescale adjusted=true bars to the exact point-in-time dollar scale at input_timestamps[-1].

    c = unadjusted_open[in_bars - 1] / adjusted_open[in_bars - 1]
    - Price channels (open, high, low, close, vwap): multiplied by c
    - Volume: divided by c (0.0 stays 0.0 on forward-filled bars)
    - Transactions: unchanged
    """
    anchor_unadj = float(unadj_chs["open"][in_bars - 1])
    anchor_adj = float(adj_chs["open"][in_bars - 1])
    c = anchor_unadj / anchor_adj if anchor_adj > 0 else 1.0
    rescaled: dict[str, np.ndarray] = {}
    for k in ["open", "high", "low", "close", "vwap"]:
        rescaled[k] = adj_chs[k] * c
    rescaled["volume"] = adj_chs["volume"] / c
    rescaled["transactions"] = adj_chs["transactions"]
    return rescaled, c


def rebuild_horizon(
    horizon: str,
    aligned_parquet_glob: str,
    qa_folder: str,
    aligned_out_dir: str,
    qa_out_dir: str,
    cache_dir: Path,
    adj_cache_dir: Path,
    grid_s: np.ndarray,
    in_bars: int,
    out_bars: int,
    bar_seconds: int,
    multiplier: int,
    timespan: str,
    url_to_tk: dict[str, str],
    api_key: str,
    workers: int,
    max_contig_ffill: int | None = None,
) -> dict:
    cache_dir.mkdir(parents=True, exist_ok=True)
    adj_cache_dir.mkdir(parents=True, exist_ok=True)
    aligned_out = Path(aligned_out_dir)
    qa_out = Path(qa_out_dir)
    aligned_out.mkdir(parents=True, exist_ok=True)
    qa_out.mkdir(parents=True, exist_ok=True)

    t_al = pq.read_table(glob.glob(aligned_parquet_glob)[0])
    aligned_items = []
    ticker_ranges: dict[str, list[tuple[date, date]]] = defaultdict(list)

    for i in range(t_al.num_rows):
        txt = json.loads(t_al["text"][i].as_py())
        tk = url_to_tk[txt["article_url"]]
        pub_s = int(datetime.strptime(txt["published_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        in_g, out_g, is_rth = slice_trading_windows(grid_s, pub_s, input_bars=in_bars, output_bars=out_bars, bar_seconds=bar_seconds)
        s_date = (datetime.fromtimestamp(int(in_g[0]), tz=timezone.utc) - timedelta(days=14)).date()
        e_date = (datetime.fromtimestamp(int(out_g[-1]), tz=timezone.utc) + timedelta(days=2)).date()
        ticker_ranges[tk].append((s_date, e_date))
        aligned_items.append({"idx": i, "ticker": tk, "text": txt, "pub_s": pub_s, "in_g": in_g, "out_g": out_g, "is_rth": is_rth})

    qa_items = []
    for f in sorted(glob.glob(f"{qa_folder}/*.json")):
        d = json.load(open(f))
        fname = Path(f).name
        tk = Path(f).stem.split("_")[1]
        pub_s = int(datetime.strptime(d["published_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        in_g, out_g, is_rth = slice_trading_windows(grid_s, pub_s, input_bars=in_bars, output_bars=out_bars, bar_seconds=bar_seconds)
        s_date = (datetime.fromtimestamp(int(in_g[0]), tz=timezone.utc) - timedelta(days=14)).date()
        e_date = (datetime.fromtimestamp(int(out_g[-1]), tz=timezone.utc) + timedelta(days=2)).date()
        ticker_ranges[tk].append((s_date, e_date))
        qa_items.append({"fname": fname, "ticker": tk, "orig": d, "pub_s": pub_s, "in_g": in_g, "out_g": out_g, "is_rth": is_rth})

    print(f"\n[{horizon}] Fetching Massive {multiplier} {timespan} OHLCV (unadj + adj) for {len(ticker_ranges)} tickers ({workers} workers)...")
    fetch_errors: dict[str, int] = {}
    empty_tickers: list[str] = []
    for adj_flag, cdir in [(False, cache_dir), (True, adj_cache_dir)]:
        tag = "adj" if adj_flag else "unadj"
        done = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {
                ex.submit(fetch_and_cache_mv_ticker, tk, rngs, multiplier, timespan, cdir, api_key, adj_flag): tk
                for tk, rngs in ticker_ranges.items()
            }
            for fut in concurrent.futures.as_completed(futs):
                tk, st, nrows = fut.result()
                done += 1
                if st != 200:
                    fetch_errors[f"{tk}_{tag}"] = st
                elif nrows == 0:
                    empty_tickers.append(f"{tk}_{tag}")
                if done % 100 == 0 or done == len(ticker_ranges):
                    print(f"  [{horizon}:{tag}] {done}/{len(ticker_ranges)} tickers (errors={len(fetch_errors)}, empty={len(empty_tickers)})")

    bar_cache: dict[tuple[str, bool], tuple[np.ndarray, dict[str, np.ndarray]]] = {}

    def get_bars(tk: str, adj: bool):
        key = (tk, adj)
        if key not in bar_cache:
            cf = (adj_cache_dir if adj else cache_dir) / f"{tk}.parquet"
            if not cf.is_file():
                bar_cache[key] = (np.array([], dtype=np.int64), {})
            else:
                tbl = pq.read_table(cf)
                bar_cache[key] = (
                    tbl["t"].to_numpy(),
                    {c: tbl[c].to_numpy() for c in ["open", "high", "low", "close", "volume", "vwap", "transactions"]},
                )
        return bar_cache[key]

    def fmt_channels(ch_map: dict[str, np.ndarray], start: int, end: int) -> dict[str, list]:
        res = {}
        for k in ["open", "high", "low", "close", "volume", "vwap"]:
            res[k] = [round(float(x), 6) for x in ch_map[k][start:end]]
        res["transactions"] = [int(x) for x in ch_map["transactions"][start:end]]
        return res

    # Build aligned
    al_ok, al_dropped, al_fills = 0, [], []
    al_split_adjusted = 0
    for item in aligned_items:
        tk = item["ticker"]
        if not is_english_article(item["text"].get("article_url", ""), item["text"].get("content", "")):
            al_dropped.append({"idx": item["idx"], "ticker": tk, "published_utc": item["text"]["published_utc"], "reason": "non_english"})
            continue
        if is_foreign_exchange_only(item["text"].get("content", "")):
            al_dropped.append({"idx": item["idx"], "ticker": tk, "published_utc": item["text"]["published_utc"], "reason": "foreign_exchange_only"})
            continue
        ts_u, chs_u = get_bars(tk, False)
        ts_a, chs_a = get_bars(tk, True)
        full_grid = np.concatenate([item["in_g"], item["out_g"]])
        unadj_chs, _, comp_u = causal_forward_fill_multivariate(ts_u, chs_u, full_grid)
        adj_chs, filled_mask, comp_a = causal_forward_fill_multivariate(ts_a, chs_a, full_grid)
        max_run = max(max_false_run(filled_mask[:in_bars]), max_false_run(filled_mask[in_bars:]))
        if not (comp_u and comp_a) or (max_contig_ffill is not None and max_run > max_contig_ffill):
            al_dropped.append({"idx": item["idx"], "ticker": tk, "published_utc": item["text"]["published_utc"], "max_contig_ffill": max_run})
            continue

        filled_chs, split_c = apply_point_in_time_split_adjustment(adj_chs, unadj_chs, in_bars)
        if abs(split_c - 1.0) > 1e-3:
            al_split_adjusted += 1

        in_ch = fmt_channels(filled_chs, 0, in_bars)
        out_ch = fmt_channels(filled_chs, in_bars, in_bars + out_bars)
        in_w, out_w = in_ch["open"], out_ch["open"]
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
        t_in, t_all = calc_technical(in_w), calc_technical(in_w + out_w)
        t_out = {k: v[in_bars:] for k, v in t_all.items()}
        technical_dict = {f"{p}{k}": v for p, td in [("in_", t_in), ("out_", t_out), ("overall_", t_all)] for k, v in td.items()}

        raw_sent = item["text"].get("label_sentiment", [])
        if isinstance(raw_sent, str):
            raw_sent = [raw_sent]
        news_sents = [NEWS_SENTIMENT_MAP[s] for s in raw_sent if s in NEWS_SENTIMENT_MAP]
        ts_sent = TS_SENTIMENT_MAP.get(trend_dict["output_bin_label"], "neutral")
        alignment = "consistent" if ts_sent in news_sents else "inconsistent"

        in_fill_pct = float(np.mean(filled_mask[:in_bars]) * 100)
        out_fill_pct = float(np.mean(filled_mask[in_bars:]) * 100)
        al_fills.append(in_fill_pct)

        out_obj = {
            "input_timestamps": in_ts,
            "input_window": in_w,
            "input_channels": in_ch,
            "input_observed": [bool(not x) for x in filled_mask[:in_bars]],
            "output_timestamps": out_ts,
            "output_window": out_w,
            "output_channels": out_ch,
            "output_observed": [bool(not x) for x in filled_mask[in_bars:]],
            "text": item["text"],
            "trend": trend_dict,
            "technical": technical_dict,
            "alignment": alignment,
            "meta": {
                "ticker": tk,
                "is_rth_bar": item["is_rth"],
                "in_fill_pct": round(in_fill_pct, 2),
                "out_fill_pct": round(out_fill_pct, 2),
                "channels": ["open", "high", "low", "close", "volume", "vwap", "transactions"],
                "split_factor_c": round(float(split_c), 8),
                "source": f"massive_{multiplier}{timespan[0]}_pit_split_adj_causal_ffill_mv",
            },
        }
        (aligned_out / f"{item['idx']}_{tk}.json").write_text(json.dumps(out_obj))
        al_ok += 1

    # Build QA
    qa_ok, qa_dropped, qa_fills = 0, [], []
    qa_d_tot, qa_d_ok = 0, 0
    qa_split_adjusted = 0
    for item in qa_items:
        tk = item["ticker"]
        if not is_english_article(item["orig"].get("article_url", ""), item["orig"].get("text", "")):
            qa_dropped.append({"fname": item["fname"], "ticker": tk, "published_utc": item["orig"]["published_utc"], "reason": "non_english"})
            continue
        if is_foreign_exchange_only(item["orig"].get("text", "")):
            qa_dropped.append({"fname": item["fname"], "ticker": tk, "published_utc": item["orig"]["published_utc"], "reason": "foreign_exchange_only"})
            continue
        ts_u, chs_u = get_bars(tk, False)
        ts_a, chs_a = get_bars(tk, True)
        full_grid = np.concatenate([item["in_g"], item["out_g"]])
        unadj_chs, _, comp_u = causal_forward_fill_multivariate(ts_u, chs_u, full_grid)
        adj_chs, filled_mask, comp_a = causal_forward_fill_multivariate(ts_a, chs_a, full_grid)
        max_run = max(max_false_run(filled_mask[:in_bars]), max_false_run(filled_mask[in_bars:]))
        if not (comp_u and comp_a) or (max_contig_ffill is not None and max_run > max_contig_ffill):
            qa_dropped.append({"fname": item["fname"], "ticker": tk, "published_utc": item["orig"]["published_utc"], "max_contig_ffill": max_run})
            continue

        filled_chs, split_c = apply_point_in_time_split_adjustment(adj_chs, unadj_chs, in_bars)
        if abs(split_c - 1.0) > 1e-3:
            qa_split_adjusted += 1

        in_ch = fmt_channels(filled_chs, 0, in_bars)
        out_ch = fmt_channels(filled_chs, in_bars, in_bars + out_bars)
        in_w, out_w = in_ch["open"], out_ch["open"]
        in_ts = [float(x) for x in item["in_g"]]
        out_ts = [float(x) for x in item["out_g"]]
        in_fill_pct = float(np.mean(filled_mask[:in_bars]) * 100)
        out_fill_pct = float(np.mean(filled_mask[in_bars:]) * 100)
        qa_fills.append(in_fill_pct)

        da = audit_qa_dollars(item["orig"]["MCQA"]["question"], in_w, out_w)
        qa_d_tot += da["dollar_mentions"]
        qa_d_ok += da["in_range_count"]

        out_obj = dict(item["orig"])
        out_obj["input_timestamps"] = in_ts
        out_obj["input_window"] = in_w
        out_obj["input_channels"] = in_ch
        out_obj["input_observed"] = [bool(not x) for x in filled_mask[:in_bars]]
        out_obj["output_timestamps"] = out_ts
        out_obj["output_window"] = out_w
        out_obj["output_channels"] = out_ch
        out_obj["output_observed"] = [bool(not x) for x in filled_mask[in_bars:]]
        out_obj["meta"] = {
            "ticker": tk,
            "is_rth_bar": item["is_rth"],
            "in_fill_pct": round(in_fill_pct, 2),
            "out_fill_pct": round(out_fill_pct, 2),
            "channels": ["open", "high", "low", "close", "volume", "vwap", "transactions"],
            "split_factor_c": round(float(split_c), 8),
            "qa_dollar_audit": da,
            "source": f"massive_{multiplier}{timespan[0]}_pit_split_adj_causal_ffill_mv",
        }
        (qa_out / item["fname"]).write_text(json.dumps(out_obj))
        qa_ok += 1

    print(f"  [{horizon}] Done: aligned={al_ok}/{len(aligned_items)} (split_adj={al_split_adjusted}), QA={qa_ok}/{len(qa_items)} (split_adj={qa_split_adjusted})")
    return {
        "unique_tickers": len(ticker_ranges),
        "fetch_errors": fetch_errors,
        "empty_tickers": empty_tickers,
        "aligned": {
            "total": len(aligned_items),
            "rebuilt": al_ok,
            "dropped": len(al_dropped),
            "split_adjusted_count": al_split_adjusted,
            "median_in_fill_pct": round(float(np.median(al_fills)), 2) if al_fills else None,
            "p95_in_fill_pct": round(float(np.percentile(al_fills, 95)), 2) if al_fills else None,
        },
        "QA": {
            "total": len(qa_items),
            "rebuilt": qa_ok,
            "dropped": len(qa_dropped),
            "split_adjusted_count": qa_split_adjusted,
            "median_in_fill_pct": round(float(np.median(qa_fills)), 2) if qa_fills else None,
            "p95_in_fill_pct": round(float(np.percentile(qa_fills, 95)), 2) if qa_fills else None,
            "qa_dollar_mentions_in_range": f"{qa_d_ok}/{qa_d_tot}",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()

    api_key = get_api_key()
    news = pq.read_table(
        "data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet",
        columns=["article_url", "tickers"],
    )
    url_to_tk = {u: tks[0] for u, tks in zip(news["article_url"].to_pylist(), news["tickers"].to_pylist()) if u and tks}

    grid_5m = build_xnys_5m_grid(date(2021, 3, 1), date(2023, 10, 1))
    grid_1h = build_xnys_1h_top_grid(date(2021, 2, 1), date(2023, 10, 15))

    rep_short = rebuild_horizon(
        horizon="short_5m_mv",
        aligned_parquet_glob="data/processed/finance/aligned_in7days_out1days/data/*.parquet",
        qa_folder="data/processed/finance/QAshort",
        aligned_out_dir="data/processed/finance/aligned_in7tradingdays_out1tradingday_mv",
        qa_out_dir="data/processed/finance/QAshort_7tradingdays_mv",
        cache_dir=Path("data/raw/finance/massive_5m_mv_cache"),
        adj_cache_dir=Path("data/raw/finance/massive_5m_mv_adj_cache"),
        grid_s=grid_5m,
        in_bars=546,
        out_bars=78,
        bar_seconds=300,
        multiplier=5,
        timespan="minute",
        url_to_tk=url_to_tk,
        api_key=api_key,
        workers=args.workers,
        max_contig_ffill=12,
    )

    rep_long = rebuild_horizon(
        horizon="long_1h_mv",
        aligned_parquet_glob="data/processed/finance/aligned_in30days_out7days/data/*.parquet",
        qa_folder="data/processed/finance/QAlong",
        aligned_out_dir="data/processed/finance/aligned_in30tradingdays_out7tradingdays_mv",
        qa_out_dir="data/processed/finance/QAlong_30tradingdays_mv",
        cache_dir=Path("data/raw/finance/massive_1h_mv_cache"),
        adj_cache_dir=Path("data/raw/finance/massive_1h_mv_adj_cache"),
        grid_s=grid_1h,
        in_bars=210,
        out_bars=49,
        bar_seconds=3600,
        multiplier=1,
        timespan="hour",
        url_to_tk=url_to_tk,
        api_key=api_key,
        workers=args.workers,
        max_contig_ffill=None,
    )

    report = {"short_5m_mv": rep_short, "long_1h_mv": rep_long}
    rp = Path("data/processed/finance/rebuild_multivariate_report.json")
    rp.write_text(json.dumps(report, indent=2))
    print(f"\nMultivariate rebuild complete! Report saved to {rp}")


if __name__ == "__main__":
    main()
