"""Phase 0 feasibility probe for recreating MTBench short finance datasets from Massive API."""

from __future__ import annotations

import glob
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import requests

from trading_calendar import build_xnys_5m_grid, causal_forward_fill_open, slice_trading_windows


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
        raise RuntimeError("Set MASSIVE_API_KEY (or POLYGON_API_KEY) in .env or environment first.")
    return key


def fetch_massive_5m(
    ticker: str,
    from_date: str,
    to_date: str,
    api_key: str,
    adjusted: bool = True,
) -> tuple[int, list[dict]]:
    """Fetch 5-minute aggregate bars from Massive REST API (handles pagination)."""
    url = f"https://api.massive.com/v2/aggs/ticker/{ticker}/range/5/minute/{from_date}/{to_date}"
    params = {
        "adjusted": "true" if adjusted else "false",
        "sort": "asc",
        "limit": 50000,
        "apiKey": api_key,
    }
    results: list[dict] = []
    status = 0
    while url:
        resp = requests.get(url, params=params, timeout=30)
        status = resp.status_code
        if status == 429:
            time.sleep(12)
            continue
        if status != 200:
            return status, []
        data = resp.json()
        results.extend(data.get("results", []))
        next_url = data.get("next_url")
        if next_url:
            url = next_url
            params = {"apiKey": api_key}
        else:
            url = None
    return status, results


def load_short_manifests() -> tuple[list[dict], list[dict]]:
    news = pq.read_table(
        "data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet",
        columns=["article_url", "tickers"],
    )
    url_to_tk = {
        u: tks[0]
        for u, tks in zip(news["article_url"].to_pylist(), news["tickers"].to_pylist())
        if u and tks
    }

    t_short = pq.read_table(glob.glob("data/processed/finance/aligned_in7days_out1days/data/*.parquet")[0])
    aligned = []
    for i in range(t_short.num_rows):
        txt = json.loads(t_short["text"][i].as_py())
        aligned.append({
            "id": i,
            "ticker": url_to_tk[txt["article_url"]],
            "published_utc": txt["published_utc"],
            "input_timestamps": t_short["input_timestamps"][i].as_py(),
            "input_window": t_short["input_window"][i].as_py(),
        })

    qa = []
    for f in sorted(glob.glob("data/processed/finance/QAshort/*.json")):
        d = json.load(open(f))
        tk = Path(f).stem.split("_")[1]
        qa.append({
            "id": Path(f).stem,
            "ticker": tk,
            "published_utc": d["published_utc"],
            "input_timestamps": d["input_timestamps"],
            "input_window": d["input_window"],
        })
    return aligned, qa


def main() -> None:
    api_key = get_api_key()
    grid_s = build_xnys_5m_grid(date(2021, 3, 1), date(2023, 10, 1))
    aligned, qa = load_short_manifests()
    all_tickers = sorted({r["ticker"] for r in aligned} | {r["ticker"] for r in qa})
    print(f"Manifest loaded: aligned_short={len(aligned)}, QAshort={len(qa)}, union_tickers={len(all_tickers)}")

    # 1. Verify XNYS calendar against SPY 5m bars across 2021-04-01..2023-09-15
    print("\n[1/3] Probing SPY to verify XNYS calendar & 2021-04 history depth...")
    st, spy_bars = fetch_massive_5m("SPY", "2021-04-01", "2021-04-15", api_key, adjusted=False)
    print(f"  SPY 2021-04-01..2021-04-15: HTTP {st}, bars={len(spy_bars)}")
    if spy_bars:
        first_dt = datetime.fromtimestamp(spy_bars[0]["t"] / 1000, tz=timezone.utc)
        print(f"  First SPY bar UTC: {first_dt.isoformat()}")

    # 2. Probe stratified instances: earliest dates, delisted (SPLK), post-2023 splits (NVDA/WMT/CMG/AVGO if present)
    probe_samples: list[tuple[str, dict]] = []
    earliest_qa = min(qa, key=lambda r: r["published_utc"])
    probe_samples.append(("earliest_QA", earliest_qa))
    earliest_al = min(aligned, key=lambda r: r["published_utc"])
    probe_samples.append(("earliest_aligned", earliest_al))

    for target_tk in ["SPLK", "NVDA", "AVGO", "WMT", "CMG", "RHI", "OC", "PPG"]:
        hit = next((r for r in qa if r["ticker"] == target_tk), None) or next(
            (r for r in aligned if r["ticker"] == target_tk), None
        )
        if hit and all(hit["ticker"] != s[1]["ticker"] for s in probe_samples):
            probe_samples.append((f"target_{target_tk}", hit))

    print(f"\n[2/3] Probing {len(probe_samples)} stratified instances (adjusted=True vs adjusted=False)...")
    report = []
    for label, rec in probe_samples:
        tk = rec["ticker"]
        pub_dt = datetime.strptime(rec["published_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        pub_s = int(pub_dt.timestamp())
        in_grid, out_grid, is_rth = slice_trading_windows(grid_s, pub_s, input_bars=546, output_bars=78)
        fetch_start = (datetime.fromtimestamp(int(in_grid[0]), tz=timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
        fetch_end = (datetime.fromtimestamp(int(out_grid[-1]), tz=timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%d")

        row_info = {"label": label, "ticker": tk, "published_utc": rec["published_utc"], "is_rth": is_rth}
        for adj in (False, True):
            status, bars = fetch_massive_5m(tk, fetch_start, fetch_end, api_key, adjusted=adj)
            ts_ms = [b["t"] for b in bars]
            opens = [b["o"] for b in bars]
            full_grid = np.concatenate([in_grid, out_grid])
            vals, filled, complete = causal_forward_fill_open(ts_ms, opens, full_grid)
            orig_med = float(np.median(rec["input_window"]))
            new_med = float(np.nanmedian(vals[:546])) if len(bars) else float("nan")
            rel_diff = abs(new_med - orig_med) / orig_med if orig_med and not np.isnan(new_med) else float("nan")
            key = "adj" if adj else "unadj"
            row_info[key] = {
                "http": status,
                "bars": len(bars),
                "complete": complete,
                "in_fill_pct": round(float(np.mean(filled[:546]) * 100), 1) if len(bars) else 100.0,
                "orig_med": round(orig_med, 4),
                "new_med": round(new_med, 4) if not np.isnan(new_med) else None,
                "rel_diff": round(rel_diff, 4) if not np.isnan(rel_diff) else None,
            }
        report.append(row_info)
        print(
            f"  {label:18s} {tk:5s} rth={str(is_rth):5s} | "
            f"unadj: http={row_info['unadj']['http']} bars={row_info['unadj']['bars']:4d} fill={row_info['unadj']['in_fill_pct']:4.1f}% rel_diff={row_info['unadj']['rel_diff']} | "
            f"adj: rel_diff={row_info['adj']['rel_diff']}"
        )

    out_path = Path("data/processed/finance/massive_phase0_probe.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2))
    print(f"\n[3/3] Saved probe report to {out_path}")


if __name__ == "__main__":
    main()
