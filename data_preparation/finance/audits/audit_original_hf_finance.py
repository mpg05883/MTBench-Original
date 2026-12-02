"""Reproducible audit script for original Hugging Face MTBench finance datasets.

Reproduces all exploration findings and data-quality issues documented in:
- docs/finance_data_exploration.md
- docs/finance_data_problems.md

Usage:
    python data_preparation/finance/audits/audit_original_hf_finance.py --check all
    python data_preparation/finance/audits/audit_original_hf_finance.py --check schema
    python data_preparation/finance/audits/audit_original_hf_finance.py --check join
    python data_preparation/finance/audits/audit_original_hf_finance.py --check issues
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pyarrow.parquet as pq

ET = ZoneInfo("America/New_York")
REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "data_preparation" / "finance"))
from rebuild_finance_massive import detect_article_language, is_foreign_exchange_only


def check_schema(raw_stock_dir: Path | None) -> None:
    print("=== 1. SCHEMAS, UNIX TIMESTAMPS & NEAREST-NEIGHBOR SNAPPING ===")
    news_path = REPO_ROOT / "data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet"
    news = pq.read_table(news_path)
    print(f"Raw news ({news_path.name}): rows={news.num_rows}, cols={len(news.column_names)}")
    print("  columns:", news.column_names)

    for name, pat in [
        ("aligned_short", "data/processed/finance/aligned_in7days_out1days/data/*.parquet"),
        ("aligned_long", "data/processed/finance/aligned_in30days_out7days/data/*.parquet"),
    ]:
        f = glob.glob(str(REPO_ROOT / pat))[0]
        t = pq.read_table(f)
        print(f"Processed {name}: rows={t.num_rows}, cols={t.column_names}")

    for name, folder in [("QAshort", "data/processed/finance/QAshort"), ("QAlong", "data/processed/finance/QAlong")]:
        files = sorted(glob.glob(str(REPO_ROOT / folder / "*.json")))
        d0 = json.load(open(files[0]))
        print(f"Processed {name}: files={len(files)}, sample_keys={list(d0.keys())}")

    if raw_stock_dir and raw_stock_dir.is_dir():
        shards = sorted(raw_stock_dir.glob("shard_*.parquet"))
        print(f"\nRaw stock shards ({raw_stock_dir}): total_shards={len(shards)}")
        if shards:
            t0 = pq.read_table(shards[0])
            print(f"  shard_0 rows={t0.num_rows}, cols={t0.column_names}")
            print(f"  has ticker/symbol col: {'ticker' in t0.column_names or 'symbol' in t0.column_names}")
            ts0 = np.array(t0["timestamp"][0].as_py())
            rts0 = np.array(t0["real_timestamp"][0].as_py())
            dt0 = datetime.fromtimestamp(int(ts0[0]) / 1000, tz=timezone.utc)
            dt_end = datetime.fromtimestamp(int(ts0[-1]) / 1000, tz=timezone.utc)
            print(f"  row 0 len={len(ts0)}, start={ts0[0]} ({dt0.isoformat()}), end={ts0[-1]} ({dt_end.isoformat()})")
            print(f"  row 0 unique timestamp steps (first 5 ms): {np.unique(np.diff(ts0))[:5].tolist()}")
            print(f"  row 0 unique real_timestamp steps (first 5 ms): {np.unique(np.diff(rts0))[:5].tolist()}")

            # Verify nearest-neighbor snapping (look-ahead & verbatim OHLCV repetition) on row 2
            ts2 = np.array(t0["timestamp"][2].as_py())
            rts2 = np.array(t0["real_timestamp"][2].as_py())
            lookahead = np.where(rts2 > ts2)[0]
            rep = np.where(np.diff(rts2) == 0)[0] + 1
            print(f"  row 2: real_ts != ts count={int(np.sum(rts2 != ts2))}, look-ahead (real_ts > ts)={len(lookahead)}, repeated_real_ts={len(rep)}")
            if len(lookahead):
                j = int(lookahead[0])
                print(f"    look-ahead example idx {j}: ts={ts2[j]}, real_ts={rts2[j]}, delta_ms=+{rts2[j]-ts2[j]}")
            if len(rep):
                j = int(rep[0])
                prev_bar = [t0[c][2][j - 1].as_py() for c in ["open", "high", "low", "close", "volume", "transactions"]]
                curr_bar = [t0[c][2][j].as_py() for c in ["open", "high", "low", "close", "volume", "transactions"]]
                print(f"    verbatim repeat idx {j-1}->{j}: identical_OHLCV_tx={prev_bar == curr_bar} ({curr_bar})")
    else:
        print(f"\n[Skipped raw stock shard check: directory not found at {raw_stock_dir}]")


def check_join() -> None:
    print("\n=== 2. ARTICLE_URL JOIN, OVERLAP & DATE RANGES ===")
    news = pq.read_table(
        REPO_ROOT / "data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet",
        columns=["article_url", "tickers"],
    )
    url_to_tks = {u: tks for u, tks in zip(news["article_url"].to_pylist(), news["tickers"].to_pylist()) if u}

    short_keys = set()
    for name, pat in [
        ("aligned_short", "data/processed/finance/aligned_in7days_out1days/data/*.parquet"),
        ("aligned_long", "data/processed/finance/aligned_in30days_out7days/data/*.parquet"),
    ]:
        t = pq.read_table(glob.glob(str(REPO_ROOT / pat))[0], columns=["input_timestamps", "text"])
        matched = 0
        multi_tk = 0
        single_tks = set()
        min_in = min(t["input_timestamps"][i][0].as_py() for i in range(t.num_rows))
        pubs = []
        for i in range(t.num_rows):
            d = json.loads(t["text"][i].as_py())
            pubs.append(d["published_utc"])
            if name == "aligned_short":
                short_keys.add((d["published_utc"], d["content"][:80]))
            tks = url_to_tks.get(d["article_url"])
            if tks is not None:
                matched += 1
                if len(tks) == 1:
                    single_tks.add(tks[0])
                else:
                    multi_tk += 1
        print(
            f"{name:14s}: rows={t.num_rows}, url_matched={matched}/{t.num_rows}, "
            f"unique_single_tickers={len(single_tks)}, multi_ticker={multi_tk}, "
            f"earliest_in={datetime.fromtimestamp(min_in, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}, "
            f"pub_range={min(pubs)[:10]}..{max(pubs)[:10]}"
        )

    qa_short_keys = set()
    for name, folder in [("QAshort", "data/processed/finance/QAshort"), ("QAlong", "data/processed/finance/QAlong")]:
        files = sorted(glob.glob(str(REPO_ROOT / folder / "*.json")))
        min_in = min(json.load(open(f))["input_timestamps"][0] for f in files)
        pubs = []
        tks = set()
        for f in files:
            d = json.load(open(f))
            pubs.append(d["published_utc"])
            tks.add(Path(f).stem.split("_")[1])
            if name == "QAshort":
                qa_short_keys.add((d["published_utc"], d["text"][:80]))
        print(
            f"{name:14s}: files={len(files)}, unique_tickers={len(tks)}, "
            f"earliest_in={datetime.fromtimestamp(min_in, timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}, "
            f"pub_range={min(pubs)[:10]}..{max(pubs)[:10]}"
        )
    print(f"Overlap aligned_short vs QAshort: {len(short_keys & qa_short_keys)} / {len(qa_short_keys)}")


def check_issues() -> None:
    print("\n=== 3. ORIGINAL HF FINANCE DATA ISSUES ===")
    news = pq.read_table(
        REPO_ROOT / "data/raw/finance/news_labeled_20000/data/train-00000-of-00001.parquet",
        columns=["article_url", "tickers"],
    )
    url_to_tk = {u: tks[0] for u, tks in zip(news["article_url"].to_pylist(), news["tickers"].to_pylist()) if u and tks}

    def audit_rows(name: str, rows: list[dict], is_aligned: bool) -> None:
        in_lens = [len(r["in_ts"]) for r in rows]
        out_lens = [len(r["out_ts"]) for r in rows]
        rth = off = leaked = cold_macd0 = non_en = foreign_ex = 0
        langs = Counter()
        by_tk_pub = defaultdict(list)
        for r in rows:
            dt_utc = datetime.strptime(r["pub"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            dt_et = dt_utc.astimezone(ET)
            hm = dt_et.hour * 60 + dt_et.minute
            if dt_et.weekday() < 5 and 9 * 60 + 30 <= hm < 16 * 60:
                rth += 1
            else:
                off += 1
            if r["out_ts"] and dt_utc.timestamp() >= r["out_ts"][0]:
                leaked += 1
            if is_aligned and r.get("out_macd0") == 0.0:
                cold_macd0 += 1
            lang = detect_article_language(r["url"], r["content"])
            langs[lang] += 1
            if lang != "en":
                non_en += 1
            if lang == "en" and is_foreign_exchange_only(r["content"]):
                foreign_ex += 1
            by_tk_pub[(r["ticker"], r["pub"])].append(r["url"])

        dup_tk_pub = sum(len(v) - 1 for v in by_tk_pub.values() if len(v) > 1)
        print(f"--- {name} (n={len(rows)}) ---")
        print(f"  input_len: {min(in_lens)}..{max(in_lens)} ({len(set(in_lens))} unique) | output_len: {min(out_lens)}..{max(out_lens)} ({len(set(out_lens))} unique)")
        print(f"  RTH={rth}, off-hours/wknd={off} ({off/len(rows)*100:.1f}%) | target_leakage(pub>=out[0])={leaked}")
        if is_aligned:
            print(f"  cold-started out_macd[0]==0.0: {cold_macd0}/{len(rows)}")
        print(f"  non-English={non_en} ({ {k:v for k,v in langs.items() if k!='en'} }) | foreign_exchange_only(EN)={foreign_ex} | dup_(tk,pub)={dup_tk_pub}")

    for name, pat in [
        ("aligned_short", "data/processed/finance/aligned_in7days_out1days/data/*.parquet"),
        ("aligned_long", "data/processed/finance/aligned_in30days_out7days/data/*.parquet"),
    ]:
        t = pq.read_table(glob.glob(str(REPO_ROOT / pat))[0])
        rows = []
        for i in range(t.num_rows):
            txt = json.loads(t["text"][i].as_py())
            tech = json.loads(t["technical"][i].as_py())
            rows.append({
                "ticker": url_to_tk.get(txt["article_url"], "?"),
                "pub": txt["published_utc"],
                "url": txt["article_url"],
                "content": txt["content"],
                "in_ts": t["input_timestamps"][i].as_py(),
                "out_ts": t["output_timestamps"][i].as_py(),
                "out_macd0": tech["out_macd"][0] if tech.get("out_macd") else None,
            })
        audit_rows(name, rows, is_aligned=True)

    for name, folder in [("QAshort", "data/processed/finance/QAshort"), ("QAlong", "data/processed/finance/QAlong")]:
        rows = []
        for f in sorted(glob.glob(str(REPO_ROOT / folder / "*.json"))):
            d = json.load(open(f))
            rows.append({
                "ticker": Path(f).stem.split("_")[1],
                "pub": d["published_utc"],
                "url": d["article_url"],
                "content": d["text"],
                "in_ts": d["input_timestamps"],
                "out_ts": d["output_timestamps"],
            })
        audit_rows(name, rows, is_aligned=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproduce original HF MTBench finance exploration & issue audits.")
    parser.add_argument("--check", choices=["all", "schema", "join", "issues"], default="all")
    parser.add_argument("--raw_stock_dir", type=str, default=r"C:\Users\Mike\vscode\MTBench\data\raw\finance\stock_ohlcv")
    args = parser.parse_args()

    raw_dir = Path(args.raw_stock_dir) if args.raw_stock_dir else None
    if args.check in ("all", "schema"):
        check_schema(raw_dir)
    if args.check in ("all", "join"):
        check_join()
    if args.check in ("all", "issues"):
        check_issues()


if __name__ == "__main__":
    main()
