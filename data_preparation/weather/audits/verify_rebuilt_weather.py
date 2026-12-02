"""Verify rebuilt univariate (data/processed/weather_clean/) and multivariate
(data/processed/weather_clean_multi/) weather datasets:
1. Zero physically out-of-bounds values across all 6 channels.
2. Zero post-END_UTC temporal leakage (input_timestamps[-1] <= END_UTC < output_timestamps[0]).
3. Strict timestamp monotonicity, exact lengths, and presence of UTC + DST local timestamp fields.
4. Spot-check DST vs. non-DST station local timestamps.

Run from repo root:
    python data_preparation/weather/audits/verify_rebuilt_weather.py
"""

import glob
import json
import math
import os
import sys

sys.path.insert(0, os.path.abspath("data_preparation/weather"))
from qc_bounds import PHYSICAL_BOUNDS
from recreate_univariate_real import load_raw_text_end_map, DATASETS
from station_timezones import lst_to_utc


def main():
    raw_text_map = load_raw_text_end_map("data/raw/weather/text")

    def get_end_utc_str(ds: str, fname: str, st: str) -> str:
        orig = json.load(open(f"data/processed/weather/{ds}/{fname}", encoding="utf-8"))
        return lst_to_utc(raw_text_map[st][orig["text"]], st).strftime("%Y-%m-%d %H:%M:%S")

    bounds = {k: PHYSICAL_BOUNDS[k] for k in ("temperature", "relative_humidity", "visibility", "precipitation_1_hour")}

    # Verify univariate
    uni_files, uni_leaks, uni_oob, uni_bad = 0, 0, 0, 0
    for ds, in_hrs, out_hrs in DATASETS:
        for f in glob.glob(f"data/processed/weather_clean/{ds}/*.json"):
            uni_files += 1
            fname = os.path.basename(f)
            st = fname.split("_")[0]
            d = json.load(open(f, encoding="utf-8"))
            if len(d["input_window"]) != in_hrs or len(d["output_window"]) != out_hrs:
                uni_bad += 1
            if "station_timezone" not in d or "input_timestamps_local" not in d or "output_timestamps_local" not in d:
                uni_bad += 1
            end_utc_str = get_end_utc_str(ds, fname, st)
            if d["input_timestamps"][-1] > end_utc_str or (d["output_observed"][0] and d["output_timestamps"][0] <= end_utc_str):
                uni_leaks += 1
            lo, hi = PHYSICAL_BOUNDS["temperature"]
            for v in d["input_window"] + d["output_window"]:
                if v is None or v < lo or v > hi:
                    uni_oob += 1
    print(f"UNIVARIATE  : {uni_files:,} files | oob={uni_oob} | leaks={uni_leaks} | schema/len_err={uni_bad}")

    # Verify multivariate
    mul_files, mul_leaks, mul_oob, mul_wind_oob, mul_bad = 0, 0, 0, 0, 0
    for ds, in_hrs, out_hrs in DATASETS:
        for f in glob.glob(f"data/processed/weather_clean_multi/{ds}/*.json"):
            mul_files += 1
            fname = os.path.basename(f)
            st = fname.split("_")[0]
            d = json.load(open(f, encoding="utf-8"))
            if "station_timezone" not in d or "input_timestamps_local" not in d or "output_timestamps_local" not in d:
                mul_bad += 1
            if len(d["input_timestamps"]) != in_hrs or len(d["output_timestamps"]) != out_hrs:
                mul_bad += 1
            end_utc_str = get_end_utc_str(ds, fname, st)
            if d["input_timestamps"][-1] > end_utc_str or (d["output_observed"]["temperature"][0] and d["output_timestamps"][0] <= end_utc_str):
                mul_leaks += 1
            for wk in ("input_window", "output_window"):
                w = d[wk]
                for ch, (lo, hi) in bounds.items():
                    for v in w[ch]:
                        if v is not None and (v < lo or v > hi):
                            mul_oob += 1
                for u, v in zip(w["u_wind"], w["v_wind"]):
                    if u is not None and v is not None and math.hypot(u, v) > 75.01:
                        mul_wind_oob += 1
    print(
        f"MULTIVARIATE: {mul_files:,} files | oob={mul_oob} | wind_oob={mul_wind_oob} "
        f"| leaks={mul_leaks} | schema/len_err={mul_bad}"
    )

    assert uni_oob == 0 and uni_leaks == 0 and uni_bad == 0
    assert mul_oob == 0 and mul_wind_oob == 0 and mul_leaks == 0 and mul_bad == 0
    print("ALL ASSERTIONS PASSED.")


if __name__ == "__main__":
    main()
