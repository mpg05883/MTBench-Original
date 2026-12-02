"""Phase 2: Recreate the 4 univariate weather datasets using 100% real temperatures and
timestamps, strict END_TIMESTAMP UTC boundaries, and in-memory NOAA GHCNh gap patching.

Outputs:
    data/processed/weather_clean/{aligned_in7days_out1days, aligned_in14days_out3days, QAshort, QAlong}/*.json
    data/processed/weather_clean/recreation_report.json

Run from repo root:
    python data_preparation/weather/recreate_univariate_real.py
"""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timedelta
import glob
import io
import json
import math
import os
import re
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

VALID_GHCNH_QC = {"", "0", "1", "4", "5", "9", "A", "C", "I", "M", "P", "R", "U"}
DATASETS = [
    ("aligned_in7days_out1days", 168, 24),
    ("aligned_in14days_out3days", 336, 72),
    ("QAshort", 168, 24),
    ("QAlong", 336, 72),
]
OUT_ROOT = "data/processed/weather_clean"


def remove_duplicate_sentences(paragraph: str) -> str:
    """Original MTBench deduplicator (kept for matching keys in data/processed/weather/)."""
    sentences = re.split(r"(?<=[.!?])\s+", paragraph)
    seen = set()
    unique = []
    for s in sentences:
        if s not in seen:
            unique.append(s)
            seen.add(s)
    return " ".join(unique)


def _dedup_section_sentences(section: str) -> str:
    cleaned = re.sub(r"\s+", " ", section).strip()
    if not cleaned:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    seen = set()
    unique = []
    for s in sentences:
        s_clean = s.strip()
        if s_clean and s_clean not in seen:
            unique.append(s_clean)
            seen.add(s_clean)
    return " ".join(unique)


def clean_weather_report_text(text: str) -> str:
    """Deduplicate Episode Narrative and Event Narrative sentences independently so
    section labels ('Episode Narrative:', 'Event Narrative:') never shield the first
    sentence from deduplication.
    """
    if "Episode Narrative:" not in text and "Event Narrative:" not in text:
        return _dedup_section_sentences(text)

    m_ep = re.search(r"Episode Narrative:(.*?)(?=Event Narrative:|$)", text, re.S)
    m_ev = re.search(r"Event Narrative:(.*)$", text, re.S)

    header = text.split("Episode Narrative:")[0].strip() if "Episode Narrative:" in text else text.split("Event Narrative:")[0].strip()
    parts = [re.sub(r"\s+", " ", header).strip()]

    if m_ep is not None:
        ep_clean = _dedup_section_sentences(m_ep.group(1))
        parts.append(f"Episode Narrative: {ep_clean}" if ep_clean else "Episode Narrative:")
    if m_ev is not None:
        ev_clean = _dedup_section_sentences(m_ev.group(1))
        parts.append(f"Event Narrative: {ev_clean}" if ev_clean else "Event Narrative:")

    return " ".join(parts)


def load_raw_text_end_map(text_dir: str) -> dict[str, dict[str, str]]:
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


def load_raw_hourly_buckets_fast(ts_dir: str, stations: list[str]):
    """Fast string-keyed clock-hour bucketing: buckets[st]['YYYY-MM-DD HH'] -> [(dt_str, min, sec, temp)]."""
    buckets: dict[str, dict[str, list[tuple[str, int, int, float]]]] = {}
    dom_min: dict[str, int] = {}
    row_idx = 0
    for f in sorted(glob.glob(os.path.join(ts_dir, "data", "*.parquet"))):
        t = pq.read_table(f, columns=["DATE", "temperature"])
        for i in range(t.num_rows):
            st = stations[row_idx]
            row_idx += 1
            by_hour: dict[str, list[tuple[str, int, int, float]]] = defaultdict(list)
            min_counter: Counter[int] = Counter()
            for dt_s, tmp in zip(t["DATE"][i].as_py(), t["temperature"][i].as_py()):
                val = validate_value("temperature", tmp)
                if val is None:
                    continue
                hr_key = dt_s[:13]  # 'YYYY-MM-DD HH'
                mm = int(dt_s[14:16])
                ss = int(dt_s[17:19])
                by_hour[hr_key].append((dt_s, mm, ss, val))
                if 45 <= mm <= 59:
                    min_counter[mm] += 1
            buckets[st] = by_hour
            dom_min[st] = min_counter.most_common(1)[0][0] if min_counter else 53
    return buckets, dom_min


def pick_obs_in_hour(
    obs_list: list[tuple[str, int, int, float]],
    preferred_min: int,
    max_dt_str: str | None = None,
    min_dt_str_exclusive: str | None = None,
) -> tuple[str, float] | None:
    """Select 1 real observation from a clock-hour bucket respecting string-comparable ISO boundaries."""
    if not obs_list:
        return None
    cands = obs_list
    if max_dt_str is not None:
        cands = [x for x in cands if x[0] <= max_dt_str]
    if min_dt_str_exclusive is not None:
        cands = [x for x in cands if x[0] > min_dt_str_exclusive]
    if not cands:
        return None
    best = min(cands, key=lambda x: (abs(x[1] - preferred_min), x[2]))
    return best[0], best[3]


def fetch_ghcnh_missing_hours(
    st: str, year: str, needed_hours: set[str]
) -> tuple[str, str, dict[str, list[tuple[str, int, int, float]]], str | None]:
    """Stream one NOAA GHCNh annual PSV in memory and extract only needed missing clock hours."""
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
            temp_s = row.get("temperature", "").strip()
            qc = row.get("temperature_Quality_Code", "").strip()
            if temp_s == "" or qc not in VALID_GHCNH_QC:
                continue
            try:
                val = float(temp_s)
            except ValueError:
                continue
            if math.isnan(val):
                continue
            dt_s = dt_iso[:19].replace("T", " ")
            hr_key = dt_s[:13]
            mm = int(dt_s[14:16])
            ss = int(dt_s[17:19])
            found[hr_key].append((dt_s, mm, ss, val))
        return st, year, dict(found), None
    except Exception as e:
        return st, year, {}, str(e)


def compute_window_hours(
    st_buckets: dict[str, list[tuple[str, int, int, float]]],
    pref: int,
    end_utc: datetime,
    in_hrs: int,
    out_hrs: int,
):
    end_utc_str = end_utc.strftime("%Y-%m-%d %H:%M:%S")
    end_hr = end_utc.replace(minute=0, second=0)
    end_hr_key = end_hr.strftime("%Y-%m-%d %H")
    if pick_obs_in_hour(st_buckets.get(end_hr_key, []), pref, max_dt_str=end_utc_str) is not None:
        last_in_hr = end_hr
    else:
        last_in_hr = end_hr - timedelta(hours=1)
    in_hours = [(last_in_hr - timedelta(hours=k)).strftime("%Y-%m-%d %H") for k in range(in_hrs - 1, -1, -1)]
    out_hours = [(last_in_hr + timedelta(hours=k)).strftime("%Y-%m-%d %H") for k in range(1, out_hrs + 1)]
    return end_utc_str, end_hr_key, in_hours, out_hours


def main():
    stations = sorted(STATION_LST_UTC_OFFSET.keys())
    print("Loading raw text END_TIMESTAMPs...")
    raw_text_map = load_raw_text_end_map("data/raw/weather/text")

    print("Loading raw temperature Parquet shards (fast string bucketing)...")
    buckets, dom_min = load_raw_hourly_buckets_fast("data/raw/weather/timeseries", stations)
    print(f"Indexed {len(buckets)} stations.")

    # Pass 1: Scan all 4 datasets to find unique (station, year) -> needed missing hours
    needed_by_st_yr: dict[tuple[str, str], set[str]] = defaultdict(set)
    cached_meta: dict[str, list[tuple[str, str, dict, datetime]]] = {}

    for ds, in_hrs, out_hrs in DATASETS:
        files = sorted(glob.glob(f"data/processed/weather/{ds}/*.json"))
        meta_list = []
        for f in files:
            st = os.path.basename(f).split("_")[0]
            with open(f, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            end_utc = lst_to_utc(raw_text_map[st][d["text"]], st)
            meta_list.append((f, st, d, end_utc))

            st_buckets = buckets[st]
            pref = dom_min[st]
            end_utc_str, end_hr_key, in_hours, out_hours = compute_window_hours(
                st_buckets, pref, end_utc, in_hrs, out_hrs
            )
            for hr_key in in_hours:
                if pick_obs_in_hour(
                    st_buckets.get(hr_key, []),
                    pref,
                    max_dt_str=end_utc_str if hr_key == end_hr_key else None,
                ) is None:
                    needed_by_st_yr[(st, hr_key[:4])].add(hr_key)
            for hr_key in out_hours:
                if pick_obs_in_hour(
                    st_buckets.get(hr_key, []),
                    pref,
                    min_dt_str_exclusive=end_utc_str,
                ) is None:
                    needed_by_st_yr[(st, hr_key[:4])].add(hr_key)
        cached_meta[ds] = meta_list

    total_missing_unique_hrs = sum(len(v) for v in needed_by_st_yr.values())
    print(
        f"Pass 1 done: {len(needed_by_st_yr)} unique (station, year) pairs "
        f"covering {total_missing_unique_hrs} unique missing clock hours to probe on NOAA GHCNh."
    )

    # Pass 2: Reuse existing patched_observations from recreation_report.json if available, else fetch from NOAA GHCNh
    report_path = os.path.join(OUT_ROOT, "recreation_report.json")
    patched_records: dict[str, dict[str, float]] = defaultdict(dict)
    noaa_errors = []
    patched_hour_count = 0

    if os.path.exists(report_path):
        with open(report_path, "r", encoding="utf-8") as fp:
            prev = json.load(fp)
        prev_patched = prev.get("patched_observations", {})
        for st, dt_map in prev_patched.items():
            seen_hrs = set()
            for dt_s, val in dt_map.items():
                hr_key = dt_s[:13]
                mm = int(dt_s[14:16])
                ss = int(dt_s[17:19])
                buckets[st][hr_key].append((dt_s, mm, ss, float(val)))
                patched_records[st][dt_s] = float(val)
                seen_hrs.add(hr_key)
            patched_hour_count += len(seen_hrs)
        print(f"Pass 2 done: reused {patched_hour_count} NOAA-patched hours from existing recreation_report.json.")
    else:
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = [
                ex.submit(fetch_ghcnh_missing_hours, st, yr, hrs)
                for (st, yr), hrs in sorted(needed_by_st_yr.items())
            ]
            for fut in as_completed(futs):
                st, yr, found_map, err = fut.result()
                if err:
                    noaa_errors.append({"station": st, "year": yr, "error": err})
                    continue
                for hr_key, obs_list in found_map.items():
                    if obs_list:
                        buckets[st][hr_key].extend(obs_list)
                        patched_hour_count += 1
                        for dt_s, _, _, val in obs_list:
                            patched_records[st][dt_s] = val
        print(
            f"Pass 2 done: recovered {patched_hour_count}/{total_missing_unique_hrs} unique missing hours "
            f"from NOAA GHCNh ({len(noaa_errors)} fetch errors)."
        )

    # Pass 3: Recreate ALL instances into data/processed/weather_clean/ (leaving remaining gaps as null)
    os.makedirs(OUT_ROOT, exist_ok=True)
    report = {
        "noaa_pairs_probed": len(needed_by_st_yr),
        "unique_missing_hours_probed": total_missing_unique_hrs,
        "unique_missing_hours_recovered": patched_hour_count,
        "noaa_errors": noaa_errors,
        "patched_observations": dict(patched_records),
        "datasets": {},
    }

    def extract_gap_runs(vals):
        runs, cur = [], 0
        for v in vals:
            if v is None:
                cur += 1
            elif cur > 0:
                runs.append(cur)
                cur = 0
        if cur > 0:
            runs.append(cur)
        return runs

    def interpolate_with_mask(ts_list: list[str], vals: list[float | None]):
        """Linear time interpolation within a single window, plus edge ffill/bfill if needed.
        Returns (filled_vals, observed_mask, n_missing, n_edge_padded).
        """
        obs_mask = [v is not None for v in vals]
        n_missing = sum(1 for ok in obs_mask if not ok)
        if n_missing == 0:
            return vals, obs_mask, 0, 0

        # Convert timestamps to epoch seconds for true time-weighted linear interpolation
        secs = [datetime.strptime(s, "%Y-%m-%d %H:%M:%S").timestamp() for s in ts_list]
        obs_idx = [i for i, ok in enumerate(obs_mask) if ok]
        if not obs_idx:
            return vals, obs_mask, n_missing, n_missing

        first_i, last_i = obs_idx[0], obs_idx[-1]
        out = list(vals)
        n_edge = 0
        # Edge padding (bfill before first_i, ffill after last_i)
        for i in range(0, first_i):
            out[i] = vals[first_i]
            n_edge += 1
        for i in range(last_i + 1, len(vals)):
            out[i] = vals[last_i]
            n_edge += 1
        # Interior linear time interpolation
        prev_i = first_i
        for nxt_i in obs_idx[1:]:
            if nxt_i - prev_i > 1:
                t0, v0 = secs[prev_i], vals[prev_i]
                t1, v1 = secs[nxt_i], vals[nxt_i]
                for i in range(prev_i + 1, nxt_i):
                    frac = (secs[i] - t0) / (t1 - t0) if t1 > t0 else 0.0
                    out[i] = round(v0 + frac * (v1 - v0), 4)
            prev_i = nxt_i
        return out, obs_mask, n_missing, n_edge

    # Optional: load NOAA-traced reports (Format A + provenance IDs) if built by trace_noaa_reports.py
    trace_map_path = os.path.join(OUT_ROOT, "noaa_trace_map.json")
    noaa_trace_instances: dict[str, dict] = {}
    if os.path.exists(trace_map_path):
        with open(trace_map_path, "r", encoding="utf-8") as fp:
            noaa_trace_instances = json.load(fp).get("instances", {})
        print(f"Loaded {len(noaa_trace_instances)} NOAA-traced reports from {trace_map_path}.")

    for ds, in_hrs, out_hrs in DATASETS:
        out_dir = os.path.join(OUT_ROOT, ds)
        os.makedirs(out_dir, exist_ok=True)
        complete_cnt = 0
        incomplete_files = []
        gap_runs_all = []
        used_noaa_patch_files = 0
        in_missing_total = 0
        out_missing_total = 0
        in_edge_total = 0
        out_edge_total = 0
        edge_files_cnt = 0

        for f, st, d, end_utc in cached_meta[ds]:
            st_buckets = buckets[st]
            pref = dom_min[st]
            end_utc_str, end_hr_key, in_hours, out_hours = compute_window_hours(
                st_buckets, pref, end_utc, in_hrs, out_hrs
            )

            in_ts, in_vals = [], []
            out_ts, out_vals = [], []
            missing = 0

            for hr_key in in_hours:
                res = pick_obs_in_hour(
                    st_buckets.get(hr_key, []),
                    pref,
                    max_dt_str=end_utc_str if hr_key == end_hr_key else None,
                )
                if res is None:
                    missing += 1
                    in_ts.append(f"{hr_key}:{pref:02d}:00")
                    in_vals.append(None)
                else:
                    in_ts.append(res[0])
                    in_vals.append(res[1])

            for hr_key in out_hours:
                res = pick_obs_in_hour(
                    st_buckets.get(hr_key, []),
                    pref,
                    min_dt_str_exclusive=end_utc_str,
                )
                if res is None:
                    missing += 1
                    out_ts.append(f"{hr_key}:{pref:02d}:00")
                    out_vals.append(None)
                else:
                    out_ts.append(res[0])
                    out_vals.append(res[1])

            fname = os.path.basename(f)
            if missing == 0:
                complete_cnt += 1
            else:
                runs = extract_gap_runs(in_vals) + extract_gap_runs(out_vals)
                gap_runs_all.extend(runs)
                incomplete_files.append({"file": fname, "missing_hours": missing, "gap_runs": runs})

            in_filled, in_obs, n_in_miss, n_in_edge = interpolate_with_mask(in_ts, in_vals)
            out_filled, out_obs, n_out_miss, n_out_edge = interpolate_with_mask(out_ts, out_vals)
            in_missing_total += n_in_miss
            out_missing_total += n_out_miss
            in_edge_total += n_in_edge
            out_edge_total += n_out_edge
            if n_in_edge + n_out_edge > 0:
                edge_files_cnt += 1

            out_file = os.path.join(out_dir, fname)
            if n_in_edge > len(in_obs) / 4 or n_out_edge > len(out_obs) / 4:
                if os.path.exists(out_file):
                    os.remove(out_file)
                continue

            # Write clean JSON: saved UTC timestamps + DST-aware local rendering + observed masks + NOAA-rebuilt text
            new_d = dict(d)
            if fname in noaa_trace_instances:
                entry = noaa_trace_instances[fname]
                new_d["text"] = entry["text"]
                new_d["noaa_traced"] = entry["noaa_traced"]
                new_d["noaa_source_files"] = entry["noaa_source_files"]
                new_d["noaa_episode_ids"] = entry["noaa_episode_ids"]
                new_d["noaa_event_ids"] = entry["noaa_event_ids"]
            elif "text" in new_d:
                new_d["text"] = clean_weather_report_text(new_d["text"])
            new_d["station_timezone"] = STATION_IANA_TZ[st]
            new_d["input_timestamps"] = in_ts
            new_d["input_timestamps_local"] = render_local_timestamps(in_ts, st)
            new_d["input_window"] = in_filled
            new_d["input_observed"] = in_obs
            new_d["output_timestamps"] = out_ts
            new_d["output_timestamps_local"] = render_local_timestamps(out_ts, st)
            new_d["output_window"] = out_filled
            new_d["output_observed"] = out_obs

            if any(ts in patched_records[st] for ts in in_ts) or any(
                ts in patched_records[st] for ts in out_ts
            ):
                used_noaa_patch_files += 1

            with open(out_file, "w", encoding="utf-8") as fp:
                json.dump(new_d, fp)

        total = len(cached_meta[ds])
        tot_miss = in_missing_total + out_missing_total
        gap_dist = dict(sorted(Counter(gap_runs_all).items()))
        report["datasets"][ds] = {
            "total": total,
            "written": total,
            "complete_0_missing": complete_cnt,
            "with_missing_values": len(incomplete_files),
            "complete_pct": round(100.0 * complete_cnt / total, 2),
            "files_patched_by_noaa": used_noaa_patch_files,
            "missing_points_input": in_missing_total,
            "missing_points_output": out_missing_total,
            "missing_share_input_pct": round(100.0 * in_missing_total / tot_miss, 2) if tot_miss else 0.0,
            "missing_share_output_pct": round(100.0 * out_missing_total / tot_miss, 2) if tot_miss else 0.0,
            "edge_padded_points_input": in_edge_total,
            "edge_padded_points_output": out_edge_total,
            "edge_padded_files": edge_files_cnt,
            "gap_length_distribution": gap_dist,
            "incomplete_files": incomplete_files,
        }
        print(
            f"  {ds:26s}: written={total}/{total}, miss_in={in_missing_total} ({100*in_missing_total/tot_miss:.1f}%), "
            f"miss_out={out_missing_total} ({100*out_missing_total/tot_miss:.1f}%), "
            f"edge_pts=(in:{in_edge_total}, out:{out_edge_total}) across {edge_files_cnt} files"
        )

    with open(report_path, "w", encoding="utf-8") as fp:
        json.dump(report, fp, indent=2)
    print(f"\nSaved report to {report_path}")


if __name__ == "__main__":
    main()
