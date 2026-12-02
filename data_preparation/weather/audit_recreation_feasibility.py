"""Phase 1 Feasibility Audit: Can univariate weather instances be recreated with 100% real
temperatures/timestamps, strict END_TIMESTAMP input cutoff, and UTC timezone alignment?

Run from repo root:
    python data_preparation/weather/audit_recreation_feasibility.py
"""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
import glob
import json
import math
import os
import re
import sys

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from station_timezones import STATION_LST_UTC_OFFSET, lst_to_utc


def remove_duplicate_sentences(paragraph: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", paragraph)
    seen = set()
    unique = []
    for s in sentences:
        if s not in seen:
            unique.append(s)
            seen.add(s)
    return " ".join(unique)


def load_raw_text_end_map(text_dir: str) -> dict[str, dict[str, str]]:
    """Map station_id -> {dedup_text: END_TIMESTAMP_LST}."""
    raw_map: dict[str, dict[str, str]] = {}
    for p in sorted(glob.glob(os.path.join(text_dir, "news_USW*.json"))):
        st = os.path.basename(p).replace("news_", "").replace(".json", "")
        with open(p, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        m: dict[str, str] = {}
        for i, n in enumerate(d["NEWS"]):
            m[remove_duplicate_sentences(n)] = d["END_TIMESTAMP"][i]
        raw_map[st] = m
    return raw_map


def load_raw_hourly_buckets(ts_dir: str, stations: list[str]):
    """For each station, index all non-NaN raw (DATE, temp) by clock-hour key 'YYYY-MM-DD HH'
    and determine the station's dominant METAR minute (e.g. 53 or 51).
    """
    buckets: dict[str, dict[datetime, list[tuple[datetime, float]]]] = {}
    dom_min: dict[str, int] = {}
    row_idx = 0
    for f in sorted(glob.glob(os.path.join(ts_dir, "data", "*.parquet"))):
        t = pq.read_table(f, columns=["DATE", "temperature"])
        for i in range(t.num_rows):
            st = stations[row_idx]
            row_idx += 1
            by_hour: dict[datetime, list[tuple[datetime, float]]] = defaultdict(list)
            min_counter: Counter[int] = Counter()
            for dt_s, tmp in zip(t["DATE"][i].as_py(), t["temperature"][i].as_py()):
                if tmp is None or math.isnan(tmp):
                    continue
                dt = datetime.strptime(dt_s, "%Y-%m-%d %H:%M:%S")
                hr = dt.replace(minute=0, second=0)
                by_hour[hr].append((dt, float(tmp)))
                if 45 <= dt.minute <= 59:
                    min_counter[dt.minute] += 1
            buckets[st] = by_hour
            dom_min[st] = min_counter.most_common(1)[0][0] if min_counter else 53
    return buckets, dom_min


def pick_obs_in_hour(
    obs_list: list[tuple[datetime, float]],
    preferred_min: int,
    max_dt: datetime | None = None,
    min_dt_exclusive: datetime | None = None,
) -> tuple[datetime, float] | None:
    """Select 1 real observation from a clock-hour bucket respecting boundary constraints."""
    cands = obs_list
    if max_dt is not None:
        cands = [x for x in cands if x[0] <= max_dt]
    if min_dt_exclusive is not None:
        cands = [x for x in cands if x[0] > min_dt_exclusive]
    if not cands:
        return None
    # Prefer reading closest to station's dominant METAR minute (e.g. :53)
    return min(cands, key=lambda x: (abs(x[0].minute - preferred_min), abs(x[0].second)))


def audit():
    stations = sorted(STATION_LST_UTC_OFFSET.keys())
    print(f"Loading raw text END_TIMESTAMPs for {len(stations)} stations...")
    raw_text_map = load_raw_text_end_map("data/raw/weather/text")

    print("Loading raw temperature Parquet shards into clock-hour buckets...")
    buckets, dom_min = load_raw_hourly_buckets("data/raw/weather/timeseries", stations)
    print(f"Indexed {len(buckets)} stations.")

    datasets = [
        ("aligned_in7days_out1days", 168, 24),
        ("aligned_in14days_out3days", 336, 72),
        ("QAshort", 168, 24),
        ("QAlong", 336, 72),
    ]

    for ds, in_hrs, out_hrs in datasets:
        files = sorted(glob.glob(f"data/processed/weather/{ds}/*.json"))
        total = len(files)
        perfect_both = 0
        perfect_in = 0
        perfect_out = 0
        gap_hist = Counter()  # total missing hourly bins across input+output
        orig_leaked = 0
        spacing_total = 0
        spacing_outside_55_65 = 0
        spacing_min_all = 1e9
        spacing_max_all = 0.0

        for f in files:
            st = os.path.basename(f).split("_")[0]
            with open(f, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            end_lst_str = raw_text_map[st][d["text"]]
            end_utc = lst_to_utc(end_lst_str, st)

            # Check original leakage (original input_timestamps are UTC)
            orig_in_last = datetime.strptime(d["input_timestamps"][-1], "%Y-%m-%d %H:%M:%S")
            if orig_in_last > end_utc:
                orig_leaked += 1

            st_buckets = buckets[st]
            pref = dom_min[st]
            end_hr = end_utc.replace(minute=0, second=0)

            # Determine last input clock hour strictly <= END_UTC:
            # Use end_hr if a real obs <= end_utc exists in end_hr, else end_hr - 1h.
            if pick_obs_in_hour(st_buckets.get(end_hr, []), pref, max_dt=end_utc) is not None:
                last_in_hr = end_hr
            else:
                last_in_hr = end_hr - timedelta(hours=1)

            in_pts = []
            in_missing = 0
            for k in range(in_hrs - 1, -1, -1):
                hr = last_in_hr - timedelta(hours=k)
                obs = pick_obs_in_hour(
                    st_buckets.get(hr, []), pref, max_dt=end_utc if hr == end_hr else None
                )
                if obs is None:
                    in_missing += 1
                else:
                    in_pts.append(obs)

            out_pts = []
            out_missing = 0
            for k in range(1, out_hrs + 1):
                hr = last_in_hr + timedelta(hours=k)
                obs = pick_obs_in_hour(
                    st_buckets.get(hr, []), pref, min_dt_exclusive=end_utc
                )
                if obs is None:
                    out_missing += 1
                else:
                    out_pts.append(obs)

            if in_missing == 0:
                perfect_in += 1
            if out_missing == 0:
                perfect_out += 1
            if in_missing == 0 and out_missing == 0:
                perfect_both += 1
                # Measure consecutive timestamp spacing on 100%-real instances
                for seq in (in_pts, out_pts):
                    for a, b in zip(seq, seq[1:]):
                        diff_m = (b[0] - a[0]).total_seconds() / 60.0
                        spacing_total += 1
                        if diff_m < 55.0 or diff_m > 65.0:
                            spacing_outside_55_65 += 1
                        if diff_m < spacing_min_all:
                            spacing_min_all = diff_m
                        if diff_m > spacing_max_all:
                            spacing_max_all = diff_m

            tot_gap = in_missing + out_missing
            if tot_gap == 0:
                gap_hist["0"] += 1
            elif tot_gap == 1:
                gap_hist["1"] += 1
            elif tot_gap <= 3:
                gap_hist["2-3"] += 1
            else:
                gap_hist["4+"] += 1

        print(f"\n=== {ds} (n={total}, in={in_hrs}h, out={out_hrs}h) ===")
        print(
            f"  100% real (0 gaps): {perfect_both}/{total} ({100*perfect_both/total:.2f}%) "
            f"[in_ok={perfect_in}/{total} ({100*perfect_in/total:.2f}%), "
            f"out_ok={perfect_out}/{total} ({100*perfect_out/total:.2f}%)]"
        )
        print(
            f"  Gap distribution  : 0={gap_hist['0']}, 1={gap_hist['1']}, "
            f"2-3={gap_hist['2-3']}, 4+={gap_hist['4+']}"
        )
        print(
            f"  Original leakage  : {orig_leaked}/{total} ({100*orig_leaked/total:.2f}%) had input_last > END_UTC"
        )
        if spacing_total:
            print(
                f"  Step spacing (0-gap): outside 55-65m = {spacing_outside_55_65:,}/{spacing_total:,} "
                f"({100*spacing_outside_55_65/spacing_total:.2f}%), min={spacing_min_all:.1f}m, max={spacing_max_all:.1f}m"
            )


if __name__ == "__main__":
    audit()
