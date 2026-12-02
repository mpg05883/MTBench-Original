"""Reproduce weather imputation, calendar-cutoff bug, and temporal-leakage findings
on the original Hugging Face univariate weather datasets:
1. Raw temperature NaN rate and minute-ending distribution across all 49 stations.
2. Exact counts & percentages of observed vs. linearly interpolated vs. edge-filled points
   (with :00 vs. :53 anchor-minute breakdown).
3. The 5 calendar-day cutoff .ffill() discrepancies in USW00013904_2.json.
4. Original post-END_UTC temporal leakage rate.

Run from repo root:
    python data_preparation/weather/audits/audit_imputation_and_leakage.py
"""

from collections import Counter, defaultdict
from datetime import datetime
import glob
import json
import math
import os
import sys

import pyarrow.parquet as pq

sys.path.insert(0, os.path.abspath("data_preparation/weather"))
from station_timezones import STATION_LST_UTC_OFFSET, lst_to_utc
from recreate_univariate_real import load_raw_text_end_map, DATASETS


def main():
    stations = sorted(STATION_LST_UTC_OFFSET.keys())
    raw_text_map = load_raw_text_end_map("data/raw/weather/text")

    # 1. Index raw non-NaN timestamps + compute raw NaN rate & minute distribution
    valid_obs = {}
    min_counter = Counter()
    total_raw_pts, nan_raw_pts = 0, 0
    row_idx = 0
    for f in sorted(glob.glob("data/raw/weather/timeseries/data/*.parquet")):
        t = pq.read_table(f, columns=["DATE", "temperature"])
        for i in range(t.num_rows):
            st = stations[row_idx]
            row_idx += 1
            obs = {}
            for dt_s, tmp in zip(t["DATE"][i].as_py(), t["temperature"][i].as_py()):
                total_raw_pts += 1
                min_counter[int(dt_s[14:16])] += 1
                if tmp is None or math.isnan(tmp):
                    nan_raw_pts += 1
                else:
                    obs[dt_s] = float(tmp)
            valid_obs[st] = obs

    print(f"1) Raw timeseries (49 stations): total={total_raw_pts:,}, NaN={nan_raw_pts:,} ({100*nan_raw_pts/total_raw_pts:.3f}%)")
    print(f"   Top 5 raw minute endings: {min_counter.most_common(5)}")

    # 2-4. Imputation, anchor-minute split, calendar-cutoff discrepancies, and leakage
    print("\n2) Imputation & leakage across original HF univariate weather datasets:")
    for ds, _, _ in DATASETS:
        files = sorted(glob.glob(f"data/processed/weather/{ds}/*.json"))
        stats = {w: {"obs": 0, "interp": 0, "edge": 0, "total": 0} for w in ("input", "output")}
        by_min = defaultdict(lambda: {"obs": 0, "interp": 0, "edge": 0, "total": 0})
        leaked = 0
        discrepancies = []

        for f in files:
            st = os.path.basename(f).split("_")[0]
            obs = valid_obs[st]
            d = json.load(open(f, encoding="utf-8"))
            end_utc = lst_to_utc(raw_text_map[st][d["text"]], st)
            if datetime.strptime(d["input_timestamps"][-1], "%Y-%m-%d %H:%M:%S") > end_utc:
                leaked += 1

            for w, tk, vk in [("input", "input_timestamps", "input_window"), ("output", "output_timestamps", "output_window")]:
                ts_list, v_list = d[tk], d[vk]
                if not ts_list:
                    continue
                am = ts_list[0][14:16]
                bucket = ":00" if am == "00" else (":53" if am == "53" else "other")
                obs_idx = [idx for idx, ts in enumerate(ts_list) if ts in obs]
                first_o = obs_idx[0] if obs_idx else None
                last_o = obs_idx[-1] if obs_idx else None
                for idx, (ts, val) in enumerate(zip(ts_list, v_list)):
                    stats[w]["total"] += 1
                    by_min[bucket]["total"] += 1
                    if ts in obs:
                        stats[w]["obs"] += 1
                        by_min[bucket]["obs"] += 1
                        if abs(val - obs[ts]) > 1e-3:
                            discrepancies.append((os.path.basename(f), w, idx, ts, val, obs[ts]))
                    elif first_o is not None and first_o < idx < last_o:
                        stats[w]["interp"] += 1
                        by_min[bucket]["interp"] += 1
                    else:
                        stats[w]["edge"] += 1
                        by_min[bucket]["edge"] += 1

        tot = {k: stats["input"][k] + stats["output"][k] for k in ("obs", "interp", "edge", "total")}
        n = tot["total"]
        non_real = tot["interp"] + tot["edge"]
        out_n = stats["output"]["total"]
        out_nr = stats["output"]["interp"] + stats["output"]["edge"]
        print(
            f"   {ds:26s}: non_real={100*non_real/n:5.2f}% (out={100*out_nr/out_n:5.2f}%) "
            f"| leaked={leaked}/{len(files)} ({100*leaked/len(files):5.2f}%) "
            f"| cutoff_bugs={len(discrepancies)}"
        )
        for b in (":00", ":53"):
            s = by_min[b]
            if s["total"]:
                print(f"      anchor {b}: obs={100*s['obs']/s['total']:5.2f}%, interp={100*s['interp']/s['total']:5.2f}%, edge={100*s['edge']/s['total']:5.2f}%")
        for item in discrepancies:
            print(f"      cutoff bug: {item[0]} [{item[1]}[{item[2]}]] {item[3]} proc={item[4]} raw={item[5]}")


if __name__ == "__main__":
    main()
