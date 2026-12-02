"""Trace all rebuilt weather_clean instances back to their original NOAA Storm Events
EPISODE_ID and EVENT_ID records in data/raw/weather/noaa_storm_events/*.csv.gz, and
reconstruct Format A weather reports directly from the official NOAA CSVs.

Usage:
    python data_preparation/weather/trace_noaa_reports.py
    python data_preparation/weather/trace_noaa_reports.py --apply-weather-clean
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta
from difflib import SequenceMatcher
import glob
import gzip
import json
import os
import re
import sys

NOAA_CACHE_DIR = "data/raw/weather/noaa_storm_events"
WEATHER_CLEAN_DIR = "data/processed/weather_clean"
TRACE_MAP_PATH = os.path.join(WEATHER_CLEAN_DIR, "noaa_trace_map.json")
SPLITS = [
    "aligned_in7days_out1days",
    "aligned_in14days_out3days",
    "QAshort",
    "QAlong",
]

# Station -> allowed NOAA STATE names (primary state + immediate border states + adjacent marine zones)
STATION_ALLOWED_STATES: dict[str, set[str]] = {
    "USW00003017": {"COLORADO", "WYOMING"},
    "USW00003927": {"TEXAS", "OKLAHOMA"},
    "USW00003947": {"MISSOURI", "KANSAS"},
    "USW00012815": {"FLORIDA", "ATLANTIC SOUTH", "GULF OF MEXICO"},
    "USW00012839": {"FLORIDA", "ATLANTIC SOUTH", "GULF OF MEXICO"},
    "USW00012842": {"FLORIDA", "GULF OF MEXICO", "ATLANTIC SOUTH"},
    "USW00012844": {"FLORIDA", "ATLANTIC SOUTH"},
    "USW00012849": {"FLORIDA", "ATLANTIC SOUTH"},
    "USW00012894": {"FLORIDA", "GULF OF MEXICO"},
    "USW00012916": {"LOUISIANA", "MISSISSIPPI", "GULF OF MEXICO"},
    "USW00012918": {"TEXAS", "GULF OF MEXICO"},
    "USW00012921": {"TEXAS"},
    "USW00012960": {"TEXAS", "GULF OF MEXICO"},
    "USW00013722": {"NORTH CAROLINA"},
    "USW00013739": {"PENNSYLVANIA", "NEW JERSEY", "DELAWARE", "MARYLAND", "ATLANTIC NORTH"},
    "USW00013743": {"VIRGINIA", "MARYLAND", "DISTRICT OF COLUMBIA", "WEST VIRGINIA", "ATLANTIC NORTH"},
    "USW00013874": {"GEORGIA", "ALABAMA"},
    "USW00013881": {"NORTH CAROLINA", "SOUTH CAROLINA"},
    "USW00013897": {"TENNESSEE", "KENTUCKY"},
    "USW00013904": {"TEXAS"},
    "USW00013960": {"TEXAS", "OKLAHOMA"},
    "USW00013994": {"MISSOURI", "ILLINOIS"},
    "USW00014732": {"NEW YORK", "NEW JERSEY", "CONNECTICUT", "ATLANTIC NORTH"},
    "USW00014734": {"NEW JERSEY", "NEW YORK", "PENNSYLVANIA", "CONNECTICUT", "ATLANTIC NORTH"},
    "USW00014739": {"MASSACHUSETTS", "NEW HAMPSHIRE", "RHODE ISLAND", "ATLANTIC NORTH"},
    "USW00014819": {"ILLINOIS", "INDIANA", "WISCONSIN", "LAKE MICHIGAN"},
    "USW00014820": {"OHIO", "LAKE ERIE"},
    "USW00014821": {"OHIO"},
    "USW00014922": {"MINNESOTA", "WISCONSIN"},
    "USW00022521": {"HAWAII", "HAWAII WATERS"},
    "USW00023169": {"NEVADA", "ARIZONA", "CALIFORNIA"},
    "USW00023174": {"CALIFORNIA", "E PACIFIC"},
    "USW00023183": {"ARIZONA"},
    "USW00023188": {"CALIFORNIA", "E PACIFIC"},
    "USW00023234": {"CALIFORNIA", "E PACIFIC"},
    "USW00023293": {"CALIFORNIA", "E PACIFIC"},
    "USW00024127": {"UTAH"},
    "USW00024229": {"OREGON", "WASHINGTON"},
    "USW00024233": {"WASHINGTON", "E PACIFIC"},
    "USW00093184": {"CALIFORNIA", "E PACIFIC"},
    "USW00093225": {"CALIFORNIA"},
    "USW00093721": {"MARYLAND", "VIRGINIA", "DISTRICT OF COLUMBIA", "PENNSYLVANIA", "DELAWARE", "ATLANTIC NORTH"},
    "USW00093738": {"VIRGINIA", "MARYLAND", "DISTRICT OF COLUMBIA", "WEST VIRGINIA"},
    "USW00093814": {"OHIO", "KENTUCKY", "INDIANA"},
    "USW00093819": {"INDIANA"},
    "USW00094789": {"NEW YORK", "NEW JERSEY", "CONNECTICUT", "ATLANTIC NORTH"},
    "USW00094823": {"PENNSYLVANIA", "OHIO", "WEST VIRGINIA"},
    "USW00094846": {"ILLINOIS", "INDIANA", "WISCONSIN", "LAKE MICHIGAN"},
    "USW00094847": {"MICHIGAN", "OHIO", "LAKE ERIE", "LAKE ST CLAIR"},
}

HEADER_PARSE_RE = re.compile(
    r"^The following events were reported: (.+?)\. "
    r"These occurred near station ([A-Z0-9]+), approximately ([\d.]+) km away, "
    r"between (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) and (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\."
)


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def norm_alnum(s: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def split_sentences(s: str) -> list[str]:
    c = norm_ws(s)
    if not c:
        return []
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", c) if x.strip()]


def parse_noaa_dt(dt_s: str) -> datetime | None:
    if not dt_s:
        return None
    try:
        return datetime.strptime(dt_s.strip(), "%d-%b-%y %H:%M:%S")
    except ValueError:
        return None


def parse_damage(val: str) -> float:
    if not val:
        return 0.0
    s = val.strip().upper()
    if not s:
        return 0.0
    mult = 1.0
    if s.endswith("K"):
        mult = 1e3
        s = s[:-1]
    elif s.endswith("M"):
        mult = 1e6
        s = s[:-1]
    elif s.endswith("B"):
        mult = 1e9
        s = s[:-1]
    elif s.endswith("H"):
        mult = 1e2
        s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return 0.0


def parse_int(val: str) -> int:
    try:
        return int(val.strip()) if val and val.strip() else 0
    except ValueError:
        return 0


def parse_float(val: str) -> float | None:
    try:
        return float(val.strip()) if val and val.strip() else None
    except ValueError:
        return None


def parse_hf_report(text: str) -> dict:
    m = HEADER_PARSE_RE.match(text)
    if not m:
        raise ValueError(f"Header does not match expected pattern: {text[:150]!r}")
    ev_types = {x.strip() for x in m.group(1).split(",")}
    station = m.group(2)
    dist_km = m.group(3)
    begin_ts = m.group(4)
    end_ts = m.group(5)
    m_ep = re.search(r"Episode Narrative:(.*?)(?=Event Narrative:|$)", text, re.S)
    m_ev = re.search(r"Event Narrative:(.*)$", text, re.S)
    ep = norm_ws(m_ep.group(1)) if m_ep else ""
    ev = norm_ws(m_ev.group(1)) if m_ev else ""
    return {
        "station": station,
        "dist_km": dist_km,
        "event_types": ev_types,
        "begin_ts": begin_ts,
        "end_ts": end_ts,
        "begin_dt": datetime.strptime(begin_ts, "%Y-%m-%d %H:%M:%S"),
        "end_dt": datetime.strptime(end_ts, "%Y-%m-%d %H:%M:%S"),
        "begin_year": int(begin_ts[:4]),
        "end_year": int(end_ts[:4]),
        "ep": ep,
        "ev": ev,
        "ep_sents": set(split_sentences(ep)),
        "ev_sents": set(split_sentences(ev)),
        "ep_alnum_sents": {norm_alnum(s) for s in split_sentences(ep) if norm_alnum(s)},
        "ev_alnum_sents": {norm_alnum(s) for s in split_sentences(ev) if norm_alnum(s)},
    }


def _dedup_ordered(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for x in items:
        if x and x not in seen:
            out.append(x)
            seen.add(x)
    return out


def build_format_a_text(station: str, dist_km: str, rows: list[dict]) -> str:
    """Reconstruct MTBench Format A report directly from matched official NOAA CSV rows.

    - Header values (event types, time bounds, hail/wind/flood cause, injuries/deaths,
      property/crop damage) are computed directly from the matched NOAA rows.
    - Episode Narrative includes exactly 1 copy per unique EPISODE_ID (chronological).
    - Event Narrative includes exactly 1 copy per unique EVENT_ID (chronological).
    """
    rows_sorted = sorted(
        rows,
        key=lambda r: (r["begin_dt"] or datetime.min, int(r["event_id"]) if r["event_id"].isdigit() else 0),
    )

    event_types = sorted({r["event_type"] for r in rows_sorted if r["event_type"]})
    begin_dts = [r["begin_dt"] for r in rows_sorted if r["begin_dt"] is not None]
    end_dts = [r["end_dt"] for r in rows_sorted if r["end_dt"] is not None]
    b_str = min(begin_dts).strftime("%Y-%m-%d %H:%M:%S")
    e_str = max(end_dts).strftime("%Y-%m-%d %H:%M:%S")

    parts = [
        f"The following events were reported: {', '.join(event_types)}.",
        f"These occurred near station {station}, approximately {dist_km} km away, between {b_str} and {e_str}.",
    ]

    # Hailstones
    hail_vals = [r["magnitude"] for r in rows_sorted if r["event_type"] == "Hail" and r["magnitude"] is not None]
    if hail_vals:
        parts.append(f"The events included records with hailstones measuring {max(hail_vals)} inches.")

    # Wind gusts
    wind_vals = [
        (r["magnitude"], r["magnitude_type"])
        for r in rows_sorted
        if r["magnitude"] is not None and r["event_type"] != "Hail" and r["magnitude_type"]
    ]
    if wind_vals:
        max_w, w_type = max(wind_vals, key=lambda x: x[0])
        kind = "measured" if w_type.startswith("M") else "estimated"
        parts.append(f"The events included records with {kind} wind speeds up to {max_w} knots.")

    # Flood causes
    flood_causes = sorted({r["flood_cause"] for r in rows_sorted if r["flood_cause"]})
    if flood_causes:
        parts.append(f"The flood was caused by {', '.join(flood_causes)}.")

    # Injuries & fatalities
    injuries = sum(r["injuries"] for r in rows_sorted)
    deaths = sum(r["deaths"] for r in rows_sorted)
    if injuries == 0 and deaths == 0:
        parts.append("Thankfully, no injuries or fatalities were reported.")
    else:
        parts.append(f"The events resulted in {injuries} injuries and {deaths} fatalities.")

    # Property & crop damage
    prop_dmg = sum(r["damage_property"] for r in rows_sorted)
    crop_dmg = sum(r["damage_crops"] for r in rows_sorted)
    if prop_dmg == 0.0 and crop_dmg == 0.0:
        parts.append("No significant property or crop damage was reported.")
    else:
        parts.append(f"The events caused property damage valued at {prop_dmg} and crop damage of {crop_dmg}.")

    # Episode narratives: 1 per unique EPISODE_ID (in chronological order), then sentence-dedup
    seen_ep_ids: set[str] = set()
    ep_sents_all: list[str] = []
    for r in rows_sorted:
        ep_id = r["episode_id"]
        if ep_id and ep_id in seen_ep_ids:
            continue
        if ep_id:
            seen_ep_ids.add(ep_id)
        if r["episode_narrative"]:
            ep_sents_all.extend(split_sentences(r["episode_narrative"]))
    ep_clean = " ".join(_dedup_ordered(ep_sents_all))

    # Event narratives: 1 per unique EVENT_ID (in chronological order), then sentence-dedup
    seen_ev_ids: set[str] = set()
    ev_sents_all: list[str] = []
    for r in rows_sorted:
        ev_id = r["event_id"]
        if ev_id and ev_id in seen_ev_ids:
            continue
        if ev_id:
            seen_ev_ids.add(ev_id)
        if r["event_narrative"]:
            ev_sents_all.extend(split_sentences(r["event_narrative"]))
    ev_clean = " ".join(_dedup_ordered(ev_sents_all))

    parts.append(f"Episode Narrative: {ep_clean}" if ep_clean else "Episode Narrative:")
    parts.append(f"Event Narrative: {ev_clean}" if ev_clean else "Event Narrative:")
    return " ".join(parts)


def load_noaa_year_rows(year: int, cache_dir: str) -> tuple[str, list[dict]]:
    paths = sorted(glob.glob(os.path.join(cache_dir, f"StormEvents_details-ftp_v1.0_d{year}_c*.csv.gz")))
    if not paths:
        raise FileNotFoundError(f"No NOAA CSV.gz for year {year} in {cache_dir}")
    path = paths[-1]
    fname = os.path.basename(path)
    rows: list[dict] = []
    with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as fp:
        for raw in csv.DictReader(fp):
            b_dt = parse_noaa_dt(raw.get("BEGIN_DATE_TIME", ""))
            e_dt = parse_noaa_dt(raw.get("END_DATE_TIME", ""))
            ep_n = norm_ws(raw.get("EPISODE_NARRATIVE", ""))
            ev_n = norm_ws(raw.get("EVENT_NARRATIVE", ""))
            rows.append(
                {
                    "source_file": fname,
                    "episode_id": raw.get("EPISODE_ID", "").strip(),
                    "event_id": raw.get("EVENT_ID", "").strip(),
                    "state": raw.get("STATE", "").strip().upper(),
                    "event_type": raw.get("EVENT_TYPE", "").strip(),
                    "begin_dt": b_dt,
                    "end_dt": e_dt,
                    "injuries": parse_int(raw.get("INJURIES_DIRECT", "")) + parse_int(raw.get("INJURIES_INDIRECT", "")),
                    "deaths": parse_int(raw.get("DEATHS_DIRECT", "")) + parse_int(raw.get("DEATHS_INDIRECT", "")),
                    "damage_property": parse_damage(raw.get("DAMAGE_PROPERTY", "")),
                    "damage_crops": parse_damage(raw.get("DAMAGE_CROPS", "")),
                    "magnitude": parse_float(raw.get("MAGNITUDE", "")),
                    "magnitude_type": raw.get("MAGNITUDE_TYPE", "").strip(),
                    "flood_cause": raw.get("FLOOD_CAUSE", "").strip(),
                    "episode_narrative": ep_n,
                    "event_narrative": ev_n,
                }
            )
    return fname, rows


def match_rows_for_report(parsed: dict, candidate_rows: list[dict]) -> list[dict]:
    """Strict composite-key matching:
    1. Station's allowed states (primary + immediate border states + marine zones)
    2. EVENT_TYPE in report's event_types
    3. Exact time window overlap (with 1-hour padding)
    4. Narrative match against the report's Episode/Event narrative (exact sentence/substring,
       with SequenceMatcher >= 0.72 fallback for minor NCEI post-2024 edits)
    """
    allowed_states = STATION_ALLOWED_STATES.get(parsed["station"])
    b_lo = parsed["begin_dt"] - timedelta(hours=1)
    e_hi = parsed["end_dt"] + timedelta(hours=1)
    ev_types = parsed["event_types"]

    # Step 1-3: Spatial + event-type + temporal pre-filter
    narrow = []
    for r in candidate_rows:
        if allowed_states and r["state"] not in allowed_states:
            continue
        if r["event_type"] not in ev_types:
            continue
        if r["begin_dt"] is None or r["end_dt"] is None:
            continue
        if r["begin_dt"] > e_hi or r["end_dt"] < b_lo:
            continue
        narrow.append(r)

    if not narrow:
        return []

    rep_ep_alnum = norm_alnum(parsed["ep"])
    rep_ev_alnum = norm_alnum(parsed["ev"])
    rep_ep_sents = parsed["ep_alnum_sents"]
    rep_ev_sents = parsed["ev_alnum_sents"]

    matched: list[dict] = []
    for r in narrow:
        if "ep_alnum" not in r:
            r["ep_alnum_sents"] = {norm_alnum(s) for s in split_sentences(r["episode_narrative"]) if norm_alnum(s)}
            r["ev_alnum_sents"] = {norm_alnum(s) for s in split_sentences(r["event_narrative"]) if norm_alnum(s)}
            r["ep_alnum"] = norm_alnum(r["episode_narrative"])
            r["ev_alnum"] = norm_alnum(r["event_narrative"])
        ok = False
        # Exact sentence intersection or full-narrative containment
        if r["ep_alnum_sents"] and (r["ep_alnum_sents"] & rep_ep_sents):
            ok = True
        elif r["ev_alnum_sents"] and (r["ev_alnum_sents"] & rep_ev_sents):
            ok = True
        elif r["ep_alnum"] and rep_ep_alnum and (r["ep_alnum"] in rep_ep_alnum or rep_ep_alnum in r["ep_alnum"]):
            ok = True
        elif r["ev_alnum"] and rep_ev_alnum and (r["ev_alnum"] in rep_ev_alnum or rep_ev_alnum in r["ev_alnum"]):
            ok = True
        else:
            # Fuzzy fallback for minor NCEI post-2024 revisions (e.g. "east of" -> "on")
            if r["ev_alnum"] and rep_ev_alnum and len(r["ev_alnum"]) >= 25:
                if SequenceMatcher(None, r["ev_alnum"][:250], rep_ev_alnum[:250]).ratio() >= 0.72:
                    ok = True
            if not ok and r["ep_alnum"] and rep_ep_alnum and len(r["ep_alnum"]) >= 25:
                if SequenceMatcher(None, r["ep_alnum"][:250], rep_ep_alnum[:250]).ratio() >= 0.72:
                    ok = True
        if ok:
            matched.append(r)

    return matched


def build_trace_map(weather_clean_dir: str, noaa_cache_dir: str, out_path: str) -> dict:
    # Collect all unique filenames across all 4 weather_clean splits
    unique_files: dict[str, str] = {}
    for split in SPLITS:
        sp = os.path.join(weather_clean_dir, split)
        if not os.path.isdir(sp):
            continue
        for pf in sorted(glob.glob(os.path.join(sp, "*.json"))):
            fn = os.path.basename(pf)
            if fn not in unique_files:
                unique_files[fn] = pf

    print(f"Collected {len(unique_files)} unique weather_clean report instances across {len(SPLITS)} splits.")

    by_year: dict[int, list[tuple[str, str, dict]]] = defaultdict(list)
    for fn, pf in sorted(unique_files.items()):
        with open(pf, "r", encoding="utf-8") as fp:
            txt = json.load(fp)["text"]
        parsed = parse_hf_report(txt)
        by_year[parsed["begin_year"]].append((fn, txt, parsed))

    loaded_years: dict[int, tuple[str, list[dict]]] = {}

    def get_year_rows(yr: int) -> tuple[str, list[dict]]:
        if yr not in loaded_years:
            print(f"Loading NOAA {yr} ...")
            loaded_years[yr] = load_noaa_year_rows(yr, noaa_cache_dir)
        return loaded_years[yr]

    trace_entries: dict[str, dict] = {}
    traced_cnt = 0
    ep_counts = []
    ev_counts = []
    untraced = []

    for yr in sorted(by_year):
        # Evict old years
        for old_yr in list(loaded_years.keys()):
            if old_yr < yr - 1:
                del loaded_years[old_yr]

        fname_curr, rows_curr = get_year_rows(yr)
        # Pre-bucket by state for fast lookup
        by_state_curr: dict[str, list[dict]] = defaultdict(list)
        for r in rows_curr:
            by_state_curr[r["state"]].append(r)

        for fn, orig_text, parsed in by_year[yr]:
            allowed = STATION_ALLOWED_STATES.get(parsed["station"], set())
            cands = []
            for st_name in allowed:
                cands.extend(by_state_curr.get(st_name, ()))
            source_files = {fname_curr}

            if parsed["end_year"] != yr:
                fname_next, rows_next = get_year_rows(parsed["end_year"])
                for r in rows_next:
                    if r["state"] in allowed:
                        cands.append(r)
                source_files.add(fname_next)

            matched = match_rows_for_report(parsed, cands)
            if matched:
                traced_cnt += 1
                ep_ids = sorted({r["episode_id"] for r in matched if r["episode_id"]}, key=lambda x: int(x) if x.isdigit() else 0)
                ev_ids = sorted({r["event_id"] for r in matched if r["event_id"]}, key=lambda x: int(x) if x.isdigit() else 0)
                used_sources = sorted({r["source_file"] for r in matched})
                rebuilt_text = build_format_a_text(parsed["station"], parsed["dist_km"], matched)
                ep_counts.append(len(ep_ids))
                ev_counts.append(len(ev_ids))
                trace_entries[fn] = {
                    "noaa_traced": True,
                    "noaa_source_files": used_sources,
                    "noaa_episode_ids": ep_ids,
                    "noaa_event_ids": ev_ids,
                    "text": rebuilt_text,
                }
            else:
                untraced.append(fn)
                trace_entries[fn] = {
                    "noaa_traced": False,
                    "noaa_source_files": sorted(source_files),
                    "noaa_episode_ids": [],
                    "noaa_event_ids": [],
                    "text": orig_text,  # Keep cleaned HF fallback
                }

    ep_counts_sorted = sorted(ep_counts)
    ev_counts_sorted = sorted(ev_counts)
    summary = {
        "total_unique_instances": len(unique_files),
        "traced_count": traced_cnt,
        "traced_pct": round(100.0 * traced_cnt / len(unique_files), 2),
        "untraced_files": untraced,
        "episode_ids_per_report": {
            "avg": round(sum(ep_counts) / len(ep_counts), 2) if ep_counts else 0,
            "median": ep_counts_sorted[len(ep_counts_sorted) // 2] if ep_counts else 0,
            "max": max(ep_counts) if ep_counts else 0,
        },
        "event_ids_per_report": {
            "avg": round(sum(ev_counts) / len(ev_counts), 2) if ev_counts else 0,
            "median": ev_counts_sorted[len(ev_counts_sorted) // 2] if ev_counts else 0,
            "max": max(ev_counts) if ev_counts else 0,
        },
    }

    payload = {"summary": summary, "instances": trace_entries}
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, indent=2)

    print("\n=== NOAA TRACE SUMMARY ===")
    print(json.dumps(summary, indent=2))
    print(f"Saved trace map to {out_path}")
    return payload


def apply_to_weather_clean(weather_clean_dir: str, trace_map: dict) -> None:
    instances = trace_map["instances"]
    for split in SPLITS:
        sp = os.path.join(weather_clean_dir, split)
        if not os.path.isdir(sp):
            continue
        pfs = sorted(glob.glob(os.path.join(sp, "*.json")))
        traced = 0
        fallback = 0
        for pf in pfs:
            fn = os.path.basename(pf)
            entry = instances[fn]
            with open(pf, "r", encoding="utf-8") as fp:
                d = json.load(fp)
            d["text"] = entry["text"]
            d["noaa_traced"] = entry["noaa_traced"]
            d["noaa_source_files"] = entry["noaa_source_files"]
            d["noaa_episode_ids"] = entry["noaa_episode_ids"]
            d["noaa_event_ids"] = entry["noaa_event_ids"]
            with open(pf, "w", encoding="utf-8") as fp:
                json.dump(d, fp)
            if entry["noaa_traced"]:
                traced += 1
            else:
                fallback += 1
        print(f"Updated {split:26s}: total={len(pfs)}, noaa_traced={traced}, hf_fallback={fallback}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Trace weather_clean instances to official NOAA Storm Events records.")
    parser.add_argument("--noaa-cache-dir", default=NOAA_CACHE_DIR)
    parser.add_argument("--weather-clean-dir", default=WEATHER_CLEAN_DIR)
    parser.add_argument("--trace-map", default=TRACE_MAP_PATH)
    parser.add_argument("--apply-weather-clean", action="store_true")
    args = parser.parse_args()

    payload = build_trace_map(args.weather_clean_dir, args.noaa_cache_dir, args.trace_map)
    if args.apply_weather_clean:
        apply_to_weather_clean(args.weather_clean_dir, payload)


if __name__ == "__main__":
    main()
