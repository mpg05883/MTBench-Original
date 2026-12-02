"""Reproduce weather outlier and auxiliary-channel missingness findings:
1. Calm-wind check: fraction of wind_direction=NaN rows where wind_speed==0.0 (shard 0).
2. Physically impossible values in raw NOAA Parquet (relative_humidity > 100%, wind_speed > 75 m/s).
3. Missing-value rates per channel across raw Parquet vs. rebuilt weather_clean_multi/.

Run from repo root:
    python data_preparation/weather/audits/audit_outliers_and_channel_gaps.py
"""

import glob
import json
import math
import os
import sys

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, os.path.abspath("data_preparation/weather"))
from qc_bounds import PHYSICAL_BOUNDS, validate_value
from station_timezones import STATION_LST_UTC_OFFSET


def main():
    # 1. Calm wind vs wind_direction=NaN on shard 0
    t0 = pq.read_table(
        "data/raw/weather/timeseries/data/train-00000-of-00003.parquet",
        columns=["wind_speed", "wind_direction"],
    )
    ws = np.concatenate([np.array(t0["wind_speed"][i].as_py(), dtype=float) for i in range(t0.num_rows)])
    wd = np.concatenate([np.array(t0["wind_direction"][i].as_py(), dtype=float) for i in range(t0.num_rows)])
    wd_nan = np.isnan(wd)
    ws_zero = ws == 0.0
    print(f"1) Shard 0 calm-wind analysis ({len(ws):,} rows):")
    print(f"   wind_direction=NaN: {wd_nan.sum():,} ({100*wd_nan.mean():.2f}%)")
    print(f"   of wd=NaN, wind_speed==0: {(wd_nan & ws_zero).sum():,} ({100*(wd_nan & ws_zero).sum()/wd_nan.sum():.2f}%)")
    print(f"   of wind_speed==0, wd=NaN: {100*(wd_nan & ws_zero).sum()/ws_zero.sum():.2f}%")

    # 2. Scan all 49 raw stations for impossible values against PHYSICAL_BOUNDS
    stations = sorted(STATION_LST_UTC_OFFSET.keys())
    cols = ["temperature", "relative_humidity", "visibility", "wind_speed", "wind_direction"]
    oob_counts = {c: 0 for c in cols}
    examples = {c: [] for c in cols}
    row_idx = 0
    for f in sorted(glob.glob("data/raw/weather/timeseries/data/*.parquet")):
        t = pq.read_table(f, columns=["DATE"] + cols)
        for i in range(t.num_rows):
            st = stations[row_idx]
            row_idx += 1
            dates = t["DATE"][i].as_py()
            for c in cols:
                vals = t[c][i].as_py()
                for dt_s, v in zip(dates, vals):
                    if v is not None and not math.isnan(v) and validate_value(c, v) is None:
                        oob_counts[c] += 1
                        if len(examples[c]) < 5:
                            examples[c].append((st, dt_s, round(float(v), 2)))

    print("\n2) Impossible values across all 49 raw Parquet stations:")
    for c in cols:
        print(f"   {c:20s} bounds={PHYSICAL_BOUNDS[c]}: {oob_counts[c]:,} hits | sample={examples[c][:3]}")

    # 3. Summary from weather_clean_multi/recreation_report.json
    rep_path = "data/processed/weather_clean_multi/recreation_report.json"
    if os.path.exists(rep_path):
        rep = json.load(open(rep_path, encoding="utf-8"))
        print(f"\n3) Rebuilt weather_clean_multi report ({rep['rejected_outliers_count']} rejected raw readings in needed hours):")
        for ds, info in rep["datasets"].items():
            print(
                f"   {ds:26s}: remaining={info['remaining']}/{info['total']}, "
                f"dropped={len(info['dropped_gt_quarter_padded'])}, "
                f"precip_null_files={info['precip_1h_files_still_with_nulls']} ({info['precip_1h_null_points_remaining']:,} pts)"
            )


if __name__ == "__main__":
    main()
