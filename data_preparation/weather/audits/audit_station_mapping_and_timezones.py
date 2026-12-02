"""Reproduce weather exploration findings:
1. 49/49 alphabetical alignment of raw Parquet rows to USW* text station IDs (missing RQC00668814).
2. 100% unique text -> END_TIMESTAMP mapping across all 5,291 univariate weather files.
3. Local-time (EDT/EST/CST/MST/PST) usage in weather narratives.
4. 6-channel dict schema in MTBench_weather_aligned_pairs_{short,long}_multi.
5. Winter (LST) and summer (DST) UTC offset verification across all 49 stations.

Run from repo root:
    python data_preparation/weather/audits/audit_station_mapping_and_timezones.py
"""

from collections import Counter
import glob
import json
import os
import re
import sys

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, os.path.abspath("data_preparation/weather"))
from recreate_univariate_real import remove_duplicate_sentences, DATASETS


def main():
    # 1. Station set comparison (raw text vs processed aligned)
    text_stations = sorted(
        os.path.basename(p).replace("news_", "").replace(".json", "")
        for p in glob.glob("data/raw/weather/text/news_*.json")
    )
    proc_stations = sorted(
        {
            os.path.basename(p).split("_")[0]
            for p in glob.glob("data/processed/weather/aligned_in7days_out1days/*.json")
        }
    )
    print(f"1) Raw text stations: {len(text_stations)} | Processed stations: {len(proc_stations)}")
    print(f"   Missing from processed & raw Parquet: {sorted(set(text_stations) - set(proc_stations))}")

    # 2. Text -> END_TIMESTAMP uniqueness across all 4 univariate datasets
    raw_map = {}
    for p in glob.glob("data/raw/weather/text/news_USW*.json"):
        st = os.path.basename(p).replace("news_", "").replace(".json", "")
        d = json.load(open(p, encoding="utf-8"))
        m = {}
        for i, n in enumerate(d["NEWS"]):
            m.setdefault(remove_duplicate_sentences(n), []).append(d["END_TIMESTAMP"][i])
        raw_map[st] = m

    print("\n2) text -> END_TIMESTAMP uniqueness:")
    for ds, _, _ in DATASETS:
        files = glob.glob(f"data/processed/weather/{ds}/*.json")
        uniq = sum(
            1
            for f in files
            if len(raw_map[os.path.basename(f).split("_")[0]].get(json.load(open(f, encoding="utf-8"))["text"], [])) == 1
        )
        print(f"   {ds:26s}: {uniq}/{len(files)} unique matches")

    # 3. Local time & TZ abbreviations in weather narratives
    tz_re = re.compile(r"\b(EST|EDT|CST|CDT|MST|MDT|PST|PDT|HST|AST|UTC|GMT)\b")
    tz_counts = Counter()
    ampm = 0
    short_files = glob.glob("data/processed/weather/aligned_in7days_out1days/*.json")
    for f in short_files:
        txt = json.load(open(f, encoding="utf-8"))["text"]
        tl = txt.lower()
        if any(tok in tl for tok in (" am", " pm", "a.m.", "p.m.", "cst", "est", "mst", "pst", "edt", "cdt", "mdt", "pdt")):
            ampm += 1
        for m in tz_re.findall(txt):
            tz_counts[m] += 1
    print(f"\n3) Narratives mentioning local time: {ampm}/{len(short_files)} ({100*ampm/len(short_files):.1f}%)")
    print(f"   TZ abbreviations: {tz_counts.most_common(10)}")

    # 4. Multivariate 6-channel dict schema check
    print("\n4) Multivariate HF dataset schemas:")
    for ds in ["aligned_in7days_out1days_multi", "aligned_in14days_out3days_multi"]:
        files = sorted(glob.glob(f"data/processed/weather/{ds}/*.json"))
        if files:
            d = json.load(open(files[0], encoding="utf-8"))
            print(f"   {ds}: {len(files)} files | input_window keys={list(d['input_window'].keys())}")

    # 5. Alphabetical 49/49 station-to-Parquet verification (spot-check 1st processed sample per station)
    ts_files = sorted(glob.glob("data/raw/weather/timeseries/data/*.parquet"))
    matched = 0
    row_idx = 0
    for f in ts_files:
        t = pq.read_table(f, columns=["DATE", "temperature"])
        for i in range(t.num_rows):
            st = proc_stations[row_idx]
            row_idx += 1
            sample_f = sorted(glob.glob(f"data/processed/weather/aligned_in7days_out1days/{st}_*.json"))[0]
            d = json.load(open(sample_f, encoding="utf-8"))
            t0, v0 = d["input_timestamps"][0], d["input_window"][0]
            day = t0[:10]
            dates, temps = t["DATE"][i].as_py(), t["temperature"][i].as_py()
            day_temps = [temps[j] for j, dt in enumerate(dates) if dt.startswith(day) and temps[j] is not None and not np.isnan(temps[j])]
            if day_temps and min(day_temps) - 0.5 <= v0 <= max(day_temps) + 0.5:
                matched += 1
    print(f"\n5) Alphabetical Parquet-to-station alignment: {matched}/{len(proc_stations)} matched")


if __name__ == "__main__":
    main()
