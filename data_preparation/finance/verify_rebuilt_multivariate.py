"""Verify all invariants across the 4 rebuilt multivariate finance datasets."""

from __future__ import annotations

import glob
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from trading_calendar import build_xnys_1h_top_grid, build_xnys_5m_grid

CHANNELS = ["open", "high", "low", "close", "volume", "vwap", "transactions"]


def has_nan(obj) -> bool:
    if isinstance(obj, float):
        return math.isnan(obj) or math.isinf(obj)
    if isinstance(obj, list):
        return any(has_nan(x) for x in obj)
    if isinstance(obj, dict):
        return any(has_nan(v) for v in obj.values())
    return False


def max_false_run(obs: list[bool]) -> int:
    best = cur = 0
    for o in obs:
        if not o:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def verify_mv_dir(folder: str, is_qa: bool, grid_set: set[int], in_len: int, out_len: int, bar_seconds: int, max_contig_ffill: int | None = None) -> dict:
    files = sorted(glob.glob(f"{folder}/*.json"))
    assert len(files) > 0, f"No JSON files found in {folder}"
    zero_vol_bars = 0
    total_in_bars = 0
    for f in files:
        d = json.load(open(f))
        in_ts, out_ts = d["input_timestamps"], d["output_timestamps"]
        in_ch, out_ch = d["input_channels"], d["output_channels"]

        assert len(in_ts) == in_len and len(out_ts) == out_len
        assert all(int(t) in grid_set for t in in_ts) and all(int(t) in grid_set for t in out_ts)
        assert all(in_ts[i] < in_ts[i + 1] for i in range(in_len - 1))
        assert all(out_ts[i] < out_ts[i + 1] for i in range(out_len - 1))

        pub_str = d["published_utc"] if is_qa else d["text"]["published_utc"]
        pub_s = int(datetime.strptime(pub_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
        assert int(in_ts[-1]) <= pub_s < int(out_ts[0]), f"{f}: target leakage"
        if d["meta"]["is_rth_bar"]:
            assert 0 <= pub_s - int(in_ts[-1]) < bar_seconds

        for ch in CHANNELS:
            assert len(in_ch[ch]) == in_len and len(out_ch[ch]) == out_len
            assert not has_nan(in_ch[ch]) and not has_nan(out_ch[ch])
        assert in_ch["open"] == d["input_window"] and out_ch["open"] == d["output_window"]
        in_obs, out_obs = d["input_observed"], d["output_observed"]
        assert len(in_obs) == in_len and len(out_obs) == out_len
        assert all(isinstance(x, bool) for x in in_obs) and all(isinstance(x, bool) for x in out_obs)
        assert in_obs == [tx > 0 for tx in in_ch["transactions"]], f"{f}: input_observed mismatch"
        assert out_obs == [tx > 0 for tx in out_ch["transactions"]], f"{f}: output_observed mismatch"
        if max_contig_ffill is not None:
            r = max(max_false_run(in_obs), max_false_run(out_obs))
            assert r <= max_contig_ffill, f"{f}: max contiguous ffill {r} > {max_contig_ffill}"
        assert all(v >= 0 for v in in_ch["volume"]) and all(v >= 0 for v in out_ch["volume"])
        assert all(n >= 0 for n in in_ch["transactions"]) and all(n >= 0 for n in out_ch["transactions"])
        # Verify filled bars have 0 volume when transactions == 0
        for v, tx in zip(in_ch["volume"], in_ch["transactions"]):
            if tx == 0:
                assert v == 0.0, f"{f}: nonzero volume with 0 transactions"
                zero_vol_bars += 1
        total_in_bars += in_len

    return {
        "folder": folder,
        "files": len(files),
        "in_len": in_len,
        "out_len": out_len,
        "zero_tx_in_pct": round(zero_vol_bars / total_in_bars * 100, 2),
    }


def main() -> None:
    grid_5m = set(int(x) for x in build_xnys_5m_grid(date(2021, 3, 1), date(2023, 10, 1)))
    grid_1h = set(int(x) for x in build_xnys_1h_top_grid(date(2021, 2, 1), date(2023, 10, 15)))
    specs = [
        ("data/processed/finance/aligned_in7tradingdays_out1tradingday_mv", False, grid_5m, 546, 78, 300, 12),
        ("data/processed/finance/QAshort_7tradingdays_mv", True, grid_5m, 546, 78, 300, 12),
        ("data/processed/finance/aligned_in30tradingdays_out7tradingdays_mv", False, grid_1h, 210, 49, 3600, None),
        ("data/processed/finance/QAlong_30tradingdays_mv", True, grid_1h, 210, 49, 3600, None),
    ]
    print("ALL MULTIVARIATE INVARIANTS PASSED:")
    for args in specs:
        print(" ", verify_mv_dir(*args))


if __name__ == "__main__":
    main()
