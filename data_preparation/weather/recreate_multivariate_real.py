"""Recreate multivariate versions of all 4 weather datasets using real raw NOAA
observations, hard physical QC bounds, strict END_UTC input cutoffs, saved UTC
timestamps + DST-aware local rendering, calm-wind exact zeroing, linear time
interpolation + per-channel observed masks for the 5 continuous channels, and
1-hour precipitation from NOAA GHCNh (with tiered 1-3h 0.0-fill / >=4h null).

Run from repo root:
    python data_preparation/weather/recreate_multivariate_real.py [--refetch-noaa]
"""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timedelta
import glob
import io
import json
import math
import os
import sys
import urllib.request

import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from station_timezones import (
    STATION_IANA_TZ,
    STATION_LST_UTC_OFFSET,
    lst_to_utc,
    render_local_timestamps,
)
from qc_bounds import validate_value
from recreate_univariate_real import (
    clean_weather_report_text,
    load_raw_text_end_map,
    DATASETS,
    VALID_GHCNH_QC,
)

OUT_ROOT = "data/processed/weather_clean_multi"
INTERP_CHANNELS = [
    "temperature",
    "relative_humidity",
    "visibility",
    "u_wind",
    "v_wind",
]
ALL_CHANNELS = INTERP_CHANNELS + ["precipitation_1_hour"]
RAW_COLS = [
    "DATE",
    "temperature",
    "relative_humidity",
    "visibility",
    "wind_speed",
    "wind_direction",
]


def edge_pad_count(obs_mask: list[bool]) -> int:
    if not any(obs_mask):
        return len(obs_mask)
    lead = 0
    for v in obs_mask:
        if not v:
            lead += 1
        else:
            break
    trail = 0
    for v in reversed(obs_mask):
        if not v:
            trail += 1
        else:
            break
    return lead + trail


def interpolate_with_mask(ts_list: list[str], vals: list[float | None]):
    obs_mask = [v is not None for v in vals]
    n_missing = sum(1 for ok in obs_mask if not ok)
    if n_missing == 0:
        return vals, obs_mask, 0
    obs_idx = [i for i, ok in enumerate(obs_mask) if ok]
    if not obs_idx:
        return vals, obs_mask, n_missing
    secs = [datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timestamp() for s in ts_list]
    first_i, last_i = obs_idx[0], obs_idx[-1]
    out = list(vals)
    for i in range(0, first_i):
        out[i] = vals[first_i]
    for i in range(last_i + 1, len(vals)):
        out[i] = vals[last_i]
    prev_i = first_i
    for nxt_i in obs_idx[1:]:
        if nxt_i - prev_i > 1:
            t0, v0 = secs[prev_i], vals[prev_i]
            t1, v1 = secs[nxt_i], vals[nxt_i]
            for i in range(prev_i + 1, nxt_i):
                frac = (secs[i] - t0) / (t1 - t0) if t1 > t0 else 0.0
                out[i] = round(v0 + frac * (v1 - v0), 4)
        prev_i = nxt_i
    return out, obs_mask, n_missing


def apply_tiered_precip(vals: list[float | None]) -> list[float | None]:
    """Fill 1-3h contiguous None runs with 0.0; leave >=4h contiguous None runs as None."""
    out = list(vals)
    n = len(out)
    i = 0
    while i < n:
        if out[i] is None:
            j = i
            while j < n and out[j] is None:
                j += 1
            if (j - i) <= 3:
                for k in range(i, j):
                    out[k] = 0.0
            i = j
        else:
            i += 1
    return out


def fetch_ghcnh_precip_1h(
    st: str, year: str, needed_hours: set[str]
) -> tuple[str, str, dict[str, list[tuple[str, int, int, float]]], str | None]:
    url = (
        f"https://www.ncei.noaa.gov/oa/global-historical-climatology-network/"
        f"hourly/access/by-year/{year}/psv/GHCNh_{st}_{year}.psv"
    )
    needed_iso = {h.replace(" ", "T") for h in needed_hours}
    found: dict[str, list[tuple[str, int, int, float]]] = defaultdict(list)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            text = resp.read().decode("utf-8", errors="ignore")
        reader = csv.DictReader(io.StringIO(text), delimiter="|")
        for row in reader:
            dt_iso = row.get("DATE", "")
            if len(dt_iso) < 19:
                continue
            hr_iso = dt_iso[:13]
            if hr_iso not in needed_iso:
                continue
            p_s = row.get("precipitation", "").strip()
            qc = row.get("precipitation_Quality_Code", "").strip()
            if p_s == "" or qc not in VALID_GHCNH_QC:
                continue
            val = validate_value("precipitation_1_hour", p_s)
            if val is None:
                continue
            dt_s = dt_iso[:19].replace("T", " ")
            hr_key = dt_s[:13]
            found[hr_key].append((dt_s, int(dt_s[14:16]), int(dt_s[17:19]), round(val, 4)))
        return st, year, dict(found), None
    except Exception as e:
        return st, year, {}, str(e)


def load_cached_precip_from_existing() -> dict[str, dict[str, list[tuple[str, int, int, float]]]]:
    """Reuse already-fetched observed precipitation_1_hour values from data/processed/weather_clean_multi/."""
    precip_buckets: dict[str, dict[str, list[tuple[str, int, int, float]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    seen: dict[str, set[str]] = defaultdict(set)
    for ds, _, _ in DATASETS:
        for f in glob.glob(f"{OUT_ROOT}/{ds}/*.json"):
            st = os.path.basename(f).split("_")[0]
            with open(f, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            if "precipitation_1_hour" not in d.get("input_window", {}):
                continue
            for tk, wk, ok in [
                ("input_timestamps", "input_window", "input_observed"),
                ("output_timestamps", "output_window", "output_observed"),
            ]:
                for ts_s, val, is_obs in zip(
                    d[tk], d[wk]["precipitation_1_hour"], d[ok]["precipitation_1_hour"]
                ):
                    if not is_obs or val is None:
                        continue
                    v = validate_value("precipitation_1_hour", val)
                    if v is None or ts_s in seen[st]:
                        continue
                    seen[st].add(ts_s)
                    precip_buckets[st][ts_s[:13]].append(
                        (ts_s, int(ts_s[14:16]), int(ts_s[17:19]), round(v, 4))
                    )
    return precip_buckets


def select_hour_multivariate(
    obs_list: list[tuple[str, int, int, dict[str, float | None]]],
    precip_list: list[tuple[str, int, int, float]],
    preferred_min: int,
    max_dt_str: str | None = None,
    min_dt_str_exclusive: str | None = None,
) -> tuple[str | None, dict[str, float | None]]:
    cands = obs_list
    p_cands = precip_list
    if max_dt_str is not None:
        cands = [x for x in cands if x[0] <= max_dt_str]
        p_cands = [x for x in p_cands if x[0] <= max_dt_str]
    if min_dt_str_exclusive is not None:
        cands = [x for x in cands if x[0] > min_dt_str_exclusive]
        p_cands = [x for x in p_cands if x[0] > min_dt_str_exclusive]

    vals = {c: None for c in ALL_CHANNELS}
    ts_str = None
    anchor_mm, anchor_ss = preferred_min, 0

    if cands:
        with_temp = [x for x in cands if x[3]["temperature"] is not None]
        pool = with_temp if with_temp else cands
        anchor = min(pool, key=lambda x: (abs(x[1] - preferred_min), x[2]))
        ts_str = anchor[0]
        anchor_mm, anchor_ss = anchor[1], anchor[2]
        for c in INTERP_CHANNELS:
            vals[c] = anchor[3][c]
            if vals[c] is None:
                c_cands = [x for x in cands if x[3][c] is not None]
                if c_cands:
                    best_c = min(c_cands, key=lambda x: (abs(x[1] - anchor_mm), abs(x[2] - anchor_ss)))
                    vals[c] = best_c[3][c]

    if p_cands:
        best_p = min(p_cands, key=lambda x: (abs(x[1] - anchor_mm), abs(x[2] - anchor_ss)))
        vals["precipitation_1_hour"] = best_p[3]
        if ts_str is None:
            ts_str = best_p[0]

    return ts_str, vals


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--refetch-noaa", action="store_true", help="Re-stream all NOAA GHCNh 1h precip files")
    args = parser.parse_args()

    stations = sorted(STATION_LST_UTC_OFFSET.keys())
    raw_text_map = load_raw_text_end_map("data/raw/weather/text")

    needed_hours_by_st: dict[str, set[str]] = defaultdict(set)
    needed_by_st_yr: dict[tuple[str, str], set[str]] = defaultdict(set)
    cached_meta: dict[str, list[tuple[str, str, dict, datetime]]] = {}

    for ds, in_hrs, out_hrs in DATASETS:
        files = sorted(glob.glob(f"data/processed/weather/{ds}/*.json"))
        mlist = []
        for f in files:
            st = os.path.basename(f).split("_")[0]
            with open(f, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            end_utc = lst_to_utc(raw_text_map[st][d["text"]], st)
            mlist.append((f, st, d, end_utc))
            end_hr = end_utc.replace(minute=0, second=0)
            for k in range(-in_hrs - 1, out_hrs + 2):
                hr_k = (end_hr + timedelta(hours=k)).strftime("%Y-%m-%d %H")
                needed_hours_by_st[st].add(hr_k)
                needed_by_st_yr[(st, hr_k[:4])].add(hr_k)
        cached_meta[ds] = mlist

    print("1) Loading local raw Parquet with physical QC bounds & calm-wind fix...")
    buckets: dict[str, dict[str, list[tuple[str, int, int, dict[str, float | None]]]]] = {}
    dom_min: dict[str, int] = {}
    rejected_outliers: list[dict] = []
    row_idx = 0

    for f in sorted(glob.glob("data/raw/weather/timeseries/data/*.parquet")):
        t = pq.read_table(f, columns=RAW_COLS)
        for i in range(t.num_rows):
            st = stations[row_idx]
            row_idx += 1
            needed = needed_hours_by_st[st]
            by_hr = defaultdict(list)
            mc = Counter()
            dates = t["DATE"][i].as_py()
            temps = t["temperature"][i].as_py()
            rhs = t["relative_humidity"][i].as_py()
            viss = t["visibility"][i].as_py()
            wss = t["wind_speed"][i].as_py()
            wds = t["wind_direction"][i].as_py()

            for dt_s, tmp, rh, vis, ws, wd in zip(dates, temps, rhs, viss, wss, wds):
                hr_key = dt_s[:13]
                if hr_key not in needed:
                    continue
                mm = int(dt_s[14:16])
                ss = int(dt_s[17:19])

                # Apply hard physical QC bounds and record rejected impossible readings
                t_val = validate_value("temperature", tmp)
                if tmp is not None and not math.isnan(tmp) and t_val is None:
                    rejected_outliers.append({"station": st, "ts": dt_s, "channel": "temperature", "raw": float(tmp)})

                rh_val = validate_value("relative_humidity", rh)
                if rh is not None and not math.isnan(rh) and rh_val is None:
                    rejected_outliers.append({"station": st, "ts": dt_s, "channel": "relative_humidity", "raw": float(rh)})

                vis_val = validate_value("visibility", vis)
                if vis is not None and not math.isnan(vis) and vis_val is None:
                    rejected_outliers.append({"station": st, "ts": dt_s, "channel": "visibility", "raw": float(vis)})

                ws_val = validate_value("wind_speed", ws)
                if ws is not None and not math.isnan(ws) and ws_val is None:
                    rejected_outliers.append({"station": st, "ts": dt_s, "channel": "wind_speed", "raw": float(ws)})

                wd_val = validate_value("wind_direction", wd)
                if wd is not None and not math.isnan(wd) and wd_val is None:
                    rejected_outliers.append({"station": st, "ts": dt_s, "channel": "wind_direction", "raw": float(wd)})

                if t_val is not None and 45 <= mm <= 59:
                    mc[mm] += 1

                if ws_val is not None and ws_val == 0.0:
                    u_val, v_val = 0.0, 0.0
                elif ws_val is not None and wd_val is not None:
                    rad = math.radians(wd_val)
                    u_val = round(-ws_val * math.sin(rad), 4)
                    v_val = round(-ws_val * math.cos(rad), 4)
                else:
                    u_val, v_val = None, None

                by_hr[hr_key].append(
                    (
                        dt_s,
                        mm,
                        ss,
                        {
                            "temperature": round(t_val, 4) if t_val is not None else None,
                            "relative_humidity": round(rh_val, 4) if rh_val is not None else None,
                            "visibility": round(vis_val, 4) if vis_val is not None else None,
                            "u_wind": u_val,
                            "v_wind": v_val,
                        },
                    )
                )
            buckets[st] = by_hr
            dom_min[st] = mc.most_common(1)[0][0] if mc else 53

    print(f"   Rejected {len(rejected_outliers)} impossible raw sensor readings.")

    # 2) Load cached 1-hour precipitation unless --refetch-noaa is set
    noaa_errors = []
    if not args.refetch_noaa and os.path.exists(os.path.join(OUT_ROOT, "recreation_report.json")):
        print("2) Reusing cached NOAA GHCNh 1-hour precipitation from existing weather_clean_multi/...")
        precip_buckets = load_cached_precip_from_existing()
    else:
        print(f"2) Streaming 1-hour precipitation from NOAA GHCNh ({len(needed_by_st_yr)} pairs)...")
        precip_buckets = defaultdict(lambda: defaultdict(list))
        with ThreadPoolExecutor(max_workers=16) as ex:
            futs = [
                ex.submit(fetch_ghcnh_precip_1h, st, yr, hrs)
                for (st, yr), hrs in sorted(needed_by_st_yr.items())
            ]
            for fut in as_completed(futs):
                st, yr, found_map, err = fut.result()
                if err:
                    noaa_errors.append({"station": st, "year": yr, "error": err})
                else:
                    for hr_key, plist in found_map.items():
                        precip_buckets[st][hr_key].extend(plist)

    print("3) Writing clean multivariate JSONs (UTC saved + DST local rendered + QC + filters)...")
    os.makedirs(OUT_ROOT, exist_ok=True)
    report = {
        "channels": ALL_CHANNELS,
        "rejected_outliers_count": len(rejected_outliers),
        "rejected_outliers": rejected_outliers,
        "noaa_precip_errors": noaa_errors,
        "datasets": {},
    }

    for ds, in_hrs, out_hrs in DATASETS:
        out_dir = os.path.join(OUT_ROOT, ds)
        os.makedirs(out_dir, exist_ok=True)
        dropped = []
        still_has_null = 0
        null_pts = 0

        for f, st, d, end_utc in cached_meta[ds]:
            st_b = buckets[st]
            st_p = precip_buckets[st]
            pref = dom_min[st]
            end_utc_str = end_utc.strftime("%Y-%m-%d %H:%M:%S")
            end_hr = end_utc.replace(minute=0, second=0)
            end_hr_key = end_hr.strftime("%Y-%m-%d %H")

            ts_chk, v_chk = select_hour_multivariate(
                st_b.get(end_hr_key, []), st_p.get(end_hr_key, []), pref, max_dt_str=end_utc_str
            )
            last_in_hr = end_hr if (ts_chk is not None and v_chk["temperature"] is not None) else end_hr - timedelta(hours=1)

            in_hours = [
                (last_in_hr - timedelta(hours=k)).strftime("%Y-%m-%d %H")
                for k in range(in_hrs - 1, -1, -1)
            ]
            out_hours = [
                (last_in_hr + timedelta(hours=k)).strftime("%Y-%m-%d %H")
                for k in range(1, out_hrs + 1)
            ]

            in_ts, in_raw = [], {c: [] for c in ALL_CHANNELS}
            for hr_key in in_hours:
                ts_s, vals = select_hour_multivariate(
                    st_b.get(hr_key, []),
                    st_p.get(hr_key, []),
                    pref,
                    max_dt_str=end_utc_str if hr_key == end_hr_key else None,
                )
                in_ts.append(ts_s if ts_s is not None else f"{hr_key}:{pref:02d}:00")
                for c in ALL_CHANNELS:
                    in_raw[c].append(vals[c])

            out_ts, out_raw = [], {c: [] for c in ALL_CHANNELS}
            for hr_key in out_hours:
                ts_s, vals = select_hour_multivariate(
                    st_b.get(hr_key, []),
                    st_p.get(hr_key, []),
                    pref,
                    min_dt_str_exclusive=end_utc_str,
                )
                out_ts.append(ts_s if ts_s is not None else f"{hr_key}:{pref:02d}:00")
                for c in ALL_CHANNELS:
                    out_raw[c].append(vals[c])

            in_win, in_obs = {}, {}
            out_win, out_obs = {}, {}
            for c in INTERP_CHANNELS:
                in_f, in_m, _ = interpolate_with_mask(in_ts, in_raw[c])
                out_f, out_m, _ = interpolate_with_mask(out_ts, out_raw[c])
                in_win[c], in_obs[c] = in_f, in_m
                out_win[c], out_obs[c] = out_f, out_m

            fname = os.path.basename(f)
            out_file = os.path.join(out_dir, fname)
            in_pad = edge_pad_count(in_obs["temperature"])
            out_pad = edge_pad_count(out_obs["temperature"])
            if in_pad > len(in_obs["temperature"]) / 4 or out_pad > len(out_obs["temperature"]) / 4:
                if os.path.exists(out_file):
                    os.remove(out_file)
                dropped.append({"file": fname, "in_pad": in_pad, "out_pad": out_pad})
                continue

            # Tiered precipitation_1_hour rule (1-3h -> 0.0, >=4h -> null)
            in_obs["precipitation_1_hour"] = [v is not None for v in in_raw["precipitation_1_hour"]]
            out_obs["precipitation_1_hour"] = [v is not None for v in out_raw["precipitation_1_hour"]]
            in_win["precipitation_1_hour"] = apply_tiered_precip(in_raw["precipitation_1_hour"])
            out_win["precipitation_1_hour"] = apply_tiered_precip(out_raw["precipitation_1_hour"])

            n_null = sum(1 for v in in_win["precipitation_1_hour"] if v is None) + sum(
                1 for v in out_win["precipitation_1_hour"] if v is None
            )
            if n_null > 0:
                still_has_null += 1
                null_pts += n_null

            new_d = dict(d)
            if "text" in new_d:
                new_d["text"] = clean_weather_report_text(new_d["text"])
            new_d["station_timezone"] = STATION_IANA_TZ[st]
            new_d["input_timestamps"] = in_ts
            new_d["input_timestamps_local"] = render_local_timestamps(in_ts, st)
            new_d["input_window"] = in_win
            new_d["input_observed"] = in_obs
            new_d["output_timestamps"] = out_ts
            new_d["output_timestamps_local"] = render_local_timestamps(out_ts, st)
            new_d["output_window"] = out_win
            new_d["output_observed"] = out_obs

            with open(out_file, "w", encoding="utf-8") as fp:
                json.dump(new_d, fp)

        remaining = len(cached_meta[ds]) - len(dropped)
        report["datasets"][ds] = {
            "total": len(cached_meta[ds]),
            "remaining": remaining,
            "dropped_gt_quarter_padded": dropped,
            "precip_1h_files_still_with_nulls": still_has_null,
            "precip_1h_null_points_remaining": null_pts,
        }
        print(
            f"  {ds:26s}: remaining={remaining}/{len(cached_meta[ds])}, dropped={len(dropped)}, "
            f"precip_null_files={still_has_null} ({100*still_has_null/remaining:.2f}%)"
        )

    report_path = os.path.join(OUT_ROOT, "recreation_report.json")
    with open(report_path, "w", encoding="utf-8") as fp:
        json.dump(report, fp, indent=2)
    print(f"Saved report to {report_path}")


if __name__ == "__main__":
    main()
