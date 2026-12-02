"""Verify all invariants on rebuilt short finance aligned and QA datasets."""

from __future__ import annotations

import glob
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trading_calendar import build_xnys_1h_grid, build_xnys_5m_grid


def has_nan(obj) -> bool:
    if isinstance(obj, float):
        return math.isnan(obj) or math.isinf(obj)
    if isinstance(obj, list):
        return any(has_nan(x) for x in obj)
    if isinstance(obj, dict):
        return any(has_nan(v) for v in obj.values())
    return False


def verify_dir(
    folder: str,
    is_qa: bool,
    grid_set: set[int],
    in_len: int = 546,
    out_len: int = 78,
    bar_seconds: int = 300,
) -> dict:
    files = sorted(glob.glob(f"{folder}/*.json"))
    assert len(files) > 0, f"No JSON files found in {folder}"
    rth_count = 0
    off_count = 0
    for f in files:
        d = json.load(open(f))
        in_ts = d["input_timestamps"]
        in_w = d["input_window"]
        out_ts = d["output_timestamps"]
        out_w = d["output_window"]

        assert len(in_ts) == in_len and len(in_w) == in_len, f"{f}: bad input len {len(in_ts)}/{len(in_w)}"
        assert len(out_ts) == out_len and len(out_w) == out_len, f"{f}: bad output len {len(out_ts)}/{len(out_w)}"
        assert all(int(t) % 300 == 0 and int(t) in grid_set for t in in_ts), f"{f}: non-XNYS input ts"
        assert all(int(t) % 300 == 0 and int(t) in grid_set for t in out_ts), f"{f}: non-XNYS output ts"
        assert all(in_ts[i] < in_ts[i + 1] for i in range(len(in_ts) - 1)), f"{f}: non-monotonic input ts"
        assert all(out_ts[i] < out_ts[i + 1] for i in range(len(out_ts) - 1)), f"{f}: non-monotonic output ts"

        pub_str = d["published_utc"] if is_qa else d["text"]["published_utc"]
        pub_s = int(datetime.strptime(pub_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        assert int(in_ts[-1]) <= pub_s < int(out_ts[0]), f"{f}: leakage in[-1]={in_ts[-1]} pub={pub_s} out[0]={out_ts[0]}"
        if d["meta"]["is_rth_bar"]:
            assert 0 <= pub_s - int(in_ts[-1]) < bar_seconds, f"{f}: RTH bar mismatch"
            rth_count += 1
        else:
            off_count += 1

        assert not has_nan(in_w) and not has_nan(out_w), f"{f}: NaN in prices"
        if not is_qa:
            assert not has_nan(d["trend"]), f"{f}: NaN in trend"
            assert not has_nan(d["technical"]), f"{f}: NaN in technical"
        else:
            assert "question" in d["MCQA"] and "answer" in d["MCQA"], f"{f}: missing MCQA fields"
            assert d.get("news_price_correlation"), f"{f}: missing news_price_correlation"

    return {"folder": folder, "files": len(files), "in_len": in_len, "out_len": out_len, "rth": rth_count, "off_hours": off_count}


def main() -> None:
    grid_5m = set(int(x) for x in build_xnys_5m_grid(date(2021, 3, 1), date(2023, 10, 1)))
    grid_1h = set(int(x) for x in build_xnys_1h_grid(date(2021, 2, 1), date(2023, 10, 15)))
    results = [
        verify_dir("data/processed/finance/aligned_in7tradingdays_out1tradingday", is_qa=False, grid_set=grid_5m, in_len=546, out_len=78, bar_seconds=300),
        verify_dir("data/processed/finance/QAshort_7tradingdays", is_qa=True, grid_set=grid_5m, in_len=546, out_len=78, bar_seconds=300),
    ]
    if Path("data/processed/finance/aligned_in30tradingdays_out7tradingdays").is_dir():
        results.append(verify_dir("data/processed/finance/aligned_in30tradingdays_out7tradingdays", is_qa=False, grid_set=grid_1h, in_len=210, out_len=49, bar_seconds=3600))
    if Path("data/processed/finance/QAlong_30tradingdays").is_dir():
        results.append(verify_dir("data/processed/finance/QAlong_30tradingdays", is_qa=True, grid_set=grid_1h, in_len=210, out_len=49, bar_seconds=3600))
    print("ALL INVARIANTS PASSED:")
    for r in results:
        print(" ", r)


if __name__ == "__main__":
    main()
