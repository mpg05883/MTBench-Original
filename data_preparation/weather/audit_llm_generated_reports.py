"""Audit MTBench weather reports against the official NOAA Storm Events Database
to deterministically identify whether any weather reports were LLM-generated or edited.

Usage:
    # 1. Self-test (offline, verifies synthetic LLM-rewritten narratives are flagged)
    python data_preparation/weather/audit_llm_generated_reports.py --self-test

    # 2. Download public NOAA Storm Events details CSV.gz files (~200 MB)
    python data_preparation/weather/audit_llm_generated_reports.py --download-only

    # 3. Run full audit offline against cached NOAA CSV.gz files
    python data_preparation/weather/audit_llm_generated_reports.py --audit-only --scope all
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from difflib import SequenceMatcher
import glob
import gzip
import json
import os
import re
import sys
import urllib.request

NOAA_INDEX_URL = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
DEFAULT_RAW_DIR = "data/raw/weather/text"
DEFAULT_PROCESSED_DIR = "data/processed/weather"
DEFAULT_NOAA_CACHE_DIR = "data/raw/weather/noaa_storm_events"
DEFAULT_REPORT_JSON = "data/processed/weather/llm_audit_report.json"
DEFAULT_FLAGGED_CSV = "data/processed/weather/llm_audit_flagged.csv"

PROCESSED_SPLITS = [
    "aligned_in7days_out1days",
    "aligned_in14days_out3days",
    "aligned_in7days_out1days_multi",
    "aligned_in14days_out3days_multi",
    "QAshort",
    "QAlong",
]

HEADER_RE = re.compile(
    r"^The following events were reported: .+?\. "
    r"These occurred near station [A-Z0-9]+, approximately [\d.]+ km away, "
    r"between \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} and \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\."
)

LLM_MARKERS = [
    re.compile(r"\bdelve\b", re.I),
    re.compile(r"\bmoreover\b", re.I),
    re.compile(r"\bfurthermore\b", re.I),
    re.compile(r"\bin summary\b", re.I),
    re.compile(r"\bit is worth noting\b", re.I),
    re.compile(r"\bunderscores\b", re.I),
    re.compile(r"\btestament\b", re.I),
    re.compile(r"\bserves as a reminder\b", re.I),
]

NWS_MARKERS = re.compile(
    r"\b(?:EST|EDT|CST|CDT|MST|MDT|PST|PDT|AST|HST|MPH|KTS|NWS|COOP|ASOS|EF[0-5]|F[0-5]|"
    r"Doppler|spotter|mesonet|radar|county|counties|interstate|highway|hwy|rte)\b",
    re.I,
)


def norm_ws(text: str) -> str:
    """Collapse all whitespace runs into a single space."""
    return re.sub(r"\s+", " ", text).strip()


def norm_alnum(text: str) -> str:
    """Normalize to lowercase alphanumeric tokens (punctuation/spacing insensitive)."""
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def split_sentences(text: str) -> list[str]:
    """Split text into sentences using the same rule as MTBench create_pairs.py."""
    cleaned = norm_ws(text)
    if not cleaned or cleaned.lower() == "nan":
        return []
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return [p.strip() for p in parts if p.strip() and p.strip().lower() != "nan"]


def remove_duplicate_sentences(paragraph: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", paragraph)
    seen = set()
    unique = []
    for s in sentences:
        if s not in seen:
            unique.append(s)
            seen.add(s)
    return " ".join(unique)


def parse_weather_report(text: str) -> dict:
    """Split a weather report into header, episode narrative, and event narrative."""
    m_ep = re.search(r"Episode Narrative:(.*?)(?:Event Narrative:|$)", text, re.S)
    m_ev = re.search(r"Event Narrative:(.*)$", text, re.S)
    header = text.split("Episode Narrative:")[0].strip() if "Episode Narrative:" in text else text.strip()
    ep = m_ep.group(1).strip() if m_ep else ""
    ev = m_ev.group(1).strip() if m_ev else ""
    if ep.lower() == "nan":
        ep = ""
    if ev.lower() == "nan":
        ev = ""
    return {
        "header": header,
        "header_matches_template": bool(HEADER_RE.match(header)),
        "episode_narrative": ep,
        "event_narrative": ev,
    }


def compute_stylometry(narrative: str) -> dict:
    """Lightweight stylometric features for flagged candidates."""
    llm_hits = sum(1 for rx in LLM_MARKERS if rx.search(narrative))
    nws_hits = len(NWS_MARKERS.findall(narrative))
    has_double_space = "  " in narrative
    has_em_dash = ("\u2014" in narrative) or ("\u2013" in narrative)
    has_markdown = ("**" in narrative) or ("##" in narrative)
    return {
        "char_len": len(narrative),
        "llm_marker_hits": llm_hits,
        "nws_marker_hits": nws_hits,
        "has_double_space": has_double_space,
        "has_em_dash": has_em_dash,
        "has_markdown": has_markdown,
    }


def load_raw_reports(raw_dir: str) -> list[dict]:
    """Load all raw weather reports from data/raw/weather/text/news_*.json."""
    reports = []
    for path in sorted(glob.glob(os.path.join(raw_dir, "news_*.json"))):
        station = os.path.basename(path).replace("news_", "").replace(".json", "")
        with open(path, "r", encoding="utf-8") as fp:
            d = json.load(fp)
        for idx, (ts_b, ts_e, txt) in enumerate(
            zip(d["BEGIN_TIMESTAMP"], d["END_TIMESTAMP"], d["NEWS"])
        ):
            reports.append(
                {
                    "id": f"{station}#{idx}",
                    "station": station,
                    "idx": idx,
                    "begin_ts": ts_b,
                    "end_ts": ts_e,
                    "begin_year": int(ts_b[:4]),
                    "end_year": int(ts_e[:4]),
                    "text": txt,
                    "dedup_text": remove_duplicate_sentences(txt),
                }
            )
    return reports


def load_processed_membership(processed_dir: str) -> dict[str, dict[str, list[str]]]:
    """Map (station, dedup_text) and (station, nar_prefix) -> list of processed split filenames."""
    by_exact: dict[tuple[str, str], list[str]] = defaultdict(list)
    by_nar_key: dict[tuple[str, str], list[str]] = defaultdict(list)
    split_counts: dict[str, int] = {}
    for split in PROCESSED_SPLITS:
        split_dir = os.path.join(processed_dir, split)
        if not os.path.isdir(split_dir):
            continue
        files = sorted(glob.glob(os.path.join(split_dir, "*.json")))
        split_counts[split] = len(files)
        for pf in files:
            fn = os.path.basename(pf)
            station = fn.split("_")[0]
            with open(pf, "r", encoding="utf-8") as fp:
                txt = json.load(fp).get("text", "")
            tag = f"{split}/{fn}"
            by_exact[(station, txt)].append(tag)
            parsed = parse_weather_report(txt)
            nar_key = norm_ws(parsed["episode_narrative"] + " " + parsed["event_narrative"])[:160]
            if nar_key:
                by_nar_key[(station, nar_key)].append(tag)
    return {"by_exact": by_exact, "by_nar_key": by_nar_key, "split_counts": split_counts}


def discover_required_years(reports: list[dict]) -> list[int]:
    years = set()
    for r in reports:
        years.add(r["begin_year"])
        years.add(r["end_year"])
    return sorted(years)


def download_noaa_csvs(years: list[int], cache_dir: str) -> dict[int, str]:
    """Download StormEvents_details-ftp_v1.0_d{year}_c*.csv.gz for each year into cache_dir."""
    os.makedirs(cache_dir, exist_ok=True)
    # Check which years are already cached
    cached: dict[int, str] = {}
    missing_years: list[int] = []
    for yr in years:
        existing = sorted(glob.glob(os.path.join(cache_dir, f"StormEvents_details-ftp_v1.0_d{yr}_c*.csv.gz")))
        if existing:
            cached[yr] = existing[-1]
        else:
            missing_years.append(yr)

    if not missing_years:
        print(f"All {len(years)} NOAA CSV.gz files already cached in {cache_dir}.")
        return cached

    print(f"Fetching NOAA NCEI directory index from {NOAA_INDEX_URL} ...")
    req = urllib.request.Request(NOAA_INDEX_URL, headers={"User-Agent": "MTBench-Audit/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="replace")

    # Find latest creation timestamp file for each missing year
    matches = re.findall(r'href="(StormEvents_details-ftp_v1\.0_d(\d{4})_c\d+\.csv\.gz)"', html)
    latest_by_year: dict[int, str] = {}
    for fname, yr_s in matches:
        yr = int(yr_s)
        if yr not in latest_by_year or fname > latest_by_year[yr]:
            latest_by_year[yr] = fname

    for yr in missing_years:
        if yr not in latest_by_year:
            raise RuntimeError(f"Could not find NOAA StormEvents_details file for year {yr} at {NOAA_INDEX_URL}")
        fname = latest_by_year[yr]
        url = NOAA_INDEX_URL + fname
        dst = os.path.join(cache_dir, fname)
        tmp = dst + ".part"
        print(f"Downloading {fname} ...")
        req_f = urllib.request.Request(url, headers={"User-Agent": "MTBench-Audit/1.0"})
        with urllib.request.urlopen(req_f, timeout=120) as resp, open(tmp, "wb") as out:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
        os.replace(tmp, dst)
        size_mb = os.path.getsize(dst) / (1024 * 1024)
        print(f"  Saved {dst} ({size_mb:.2f} MB)")
        cached[yr] = dst

    return cached


class NoaaYearIndex:
    """In-memory index of NOAA Storm Events narratives for one year."""

    def __init__(self, year: int):
        self.year = year
        self.full_ws: set[str] = set()
        self.full_alnum: set[str] = set()
        self.sent_ws: set[str] = set()
        self.sent_alnum: set[str] = set()
        # Store normalized narratives by (month, day) for fuzzy fallback on flagged candidates
        self.by_date: dict[str, list[str]] = defaultdict(list)
        # Also store normalized full narratives for substring fallback (rare concatenated sentences)
        self.by_month_full: dict[int, list[str]] = defaultdict(list)
        self.row_count = 0

    def add_narrative(self, raw_nar: str, begin_date_str: str):
        if not raw_nar:
            return
        nw = norm_ws(raw_nar)
        if not nw:
            return
        self.full_ws.add(nw)
        na = norm_alnum(nw)
        if na:
            self.full_alnum.add(na)
        for s in split_sentences(nw):
            self.sent_ws.add(s)
            sa = norm_alnum(s)
            if sa:
                self.sent_alnum.add(sa)
        # Parse BEGIN_DATE_TIME like "11-SEP-13 17:50:00" or BEGIN_YEARMONTH "201309"
        if begin_date_str:
            self.by_date[begin_date_str].append(nw)

    @classmethod
    def from_csv_gz(cls, year: int, path: str) -> "NoaaYearIndex":
        idx = cls(year)
        month_seen: dict[int, set[str]] = defaultdict(set)
        with gzip.open(path, "rt", encoding="utf-8", errors="replace", newline="") as fp:
            reader = csv.DictReader(fp)
            for row in reader:
                idx.row_count += 1
                ym = row.get("BEGIN_YEARMONTH", "")
                day = row.get("BEGIN_DAY", "").zfill(2)
                date_key = f"{ym[:4]}-{ym[4:6]}-{day}" if len(ym) == 6 else ""
                month = int(ym[4:6]) if len(ym) == 6 else 0
                for col in ("EPISODE_NARRATIVE", "EVENT_NARRATIVE"):
                    val = row.get(col, "")
                    if val:
                        idx.add_narrative(val, date_key)
                        nw = norm_ws(val)
                        if nw and nw not in month_seen[month]:
                            month_seen[month].add(nw)
                            idx.by_month_full[month].append(nw)
        return idx


def match_report_against_indices(report: dict, indices: list[NoaaYearIndex]) -> dict:
    """Classify a single weather report against one or more NoaaYearIndex objects."""
    parsed = parse_weather_report(report["text"])
    ep = parsed["episode_narrative"]
    ev = parsed["event_narrative"]

    if not ep and not ev:
        return {
            "bucket": "TEMPLATE_ONLY",
            "header_matches_template": parsed["header_matches_template"],
            "total_sentences": 0,
            "matched_sentences": 0,
            "unmatched_sentences": [],
            "best_fuzzy_ratio": 0.0,
            "best_fuzzy_noaa": "",
            "stylometry": compute_stylometry(""),
        }

    # Fast path: check if both non-empty sections match full NOAA narratives directly
    ep_nw = norm_ws(ep)
    ev_nw = norm_ws(ev)
    ep_full_ok = (not ep_nw) or any(
        (ep_nw in idx.full_ws) or (norm_alnum(ep_nw) in idx.full_alnum) for idx in indices
    )
    ev_full_ok = (not ev_nw) or any(
        (ev_nw in idx.full_ws) or (norm_alnum(ev_nw) in idx.full_alnum) for idx in indices
    )

    sents = split_sentences(ep) + split_sentences(ev)
    if ep_full_ok and ev_full_ok:
        return {
            "bucket": "VERBATIM_NOAA",
            "header_matches_template": parsed["header_matches_template"],
            "total_sentences": len(sents),
            "matched_sentences": len(sents),
            "unmatched_sentences": [],
            "best_fuzzy_ratio": 1.0,
            "best_fuzzy_noaa": "",
            "stylometry": compute_stylometry(ep + " " + ev),
        }

    # Sentence-level matching (handles multi-event concatenation & deduplication)
    matched = 0
    unmatched: list[str] = []
    for s in sents:
        sa = norm_alnum(s)
        if not sa:
            matched += 1
            continue
        found = any((s in idx.sent_ws) or (sa in idx.sent_alnum) for idx in indices)
        if found:
            matched += 1
        else:
            unmatched.append(s)

    # Substring fallback for concatenated sentences missing whitespace after period
    if unmatched:
        still_unmatched = []
        month = int(report["begin_ts"][5:7])
        end_month = int(report["end_ts"][5:7])
        cand_months = {month, end_month, max(1, month - 1), min(12, end_month + 1)}
        month_corpus = []
        for idx in indices:
            for m in cand_months:
                month_corpus.extend(idx.by_month_full.get(m, ()))
        for s in unmatched:
            # Check if s is a substring of any NOAA narrative in those months,
            # or if s itself is a concatenation of NOAA narratives without space
            sa = norm_alnum(s)
            if any((s in nar) or (sa and sa in norm_alnum(nar)) for nar in month_corpus):
                matched += 1
            else:
                still_unmatched.append(s)
        unmatched = still_unmatched

    # Classify
    if not unmatched:
        bucket = "VERBATIM_NOAA"
        best_ratio = 1.0
        best_noaa = ""
    else:
        bucket = "PARTIAL_NOAA_OR_EDITED" if matched > 0 else "UNMATCHED_CANDIDATE_LLM"
        # Compute best fuzzy match on the report's begin date for diagnostic diff
        date_key = report["begin_ts"][:10]
        date_cands = []
        for idx in indices:
            date_cands.extend(idx.by_date.get(date_key, ()))
        probe = unmatched[0]
        best_ratio = 0.0
        best_noaa = ""
        for cand in date_cands[:200]:
            r = SequenceMatcher(None, probe[:300].lower(), cand[:300].lower()).ratio()
            if r > best_ratio:
                best_ratio = r
                best_noaa = cand[:300]

    return {
        "bucket": bucket,
        "header_matches_template": parsed["header_matches_template"],
        "total_sentences": len(sents),
        "matched_sentences": matched,
        "unmatched_sentences": unmatched,
        "best_fuzzy_ratio": round(best_ratio, 4),
        "best_fuzzy_noaa": best_noaa,
        "stylometry": compute_stylometry(ep + " " + ev),
    }


def run_self_test() -> None:
    """Verify matcher accepts genuine NOAA text and flags synthetic LLM rewrites."""
    idx = NoaaYearIndex(2013)
    real_ep = (
        "A deep southerly flow over Colorado, ahead of a near stationary low pressure system "
        "over the Great Basin, pumped copious amounts of monsoonal moisture into the area.  "
        "By the 14th, storm totals ranged from 6 to 18 inches, highest in the foothills of Boulder County."
    )
    real_ev = "Flash flooding occurred along Boulder Creek, damaging roads and bridges."
    idx.add_narrative(real_ep, "2013-09-11")
    idx.add_narrative(real_ev, "2013-09-11")
    idx.by_month_full[9].extend([norm_ws(real_ep), norm_ws(real_ev)])

    hdr = (
        "The following events were reported: Flash Flood. These occurred near station USW00003017, "
        "approximately 31.7681 km away, between 2013-09-11 17:50:00 and 2013-09-15 18:45:00. "
        "Thankfully, no injuries or fatalities were reported."
    )

    cases = [
        (
            "genuine_verbatim",
            f"{hdr}\n\nEpisode Narrative: {real_ep}\nEvent Narrative: {real_ev}",
            "VERBATIM_NOAA",
        ),
        (
            "template_only",
            f"{hdr}\n\nEpisode Narrative: \nEvent Narrative: ",
            "TEMPLATE_ONLY",
        ),
        (
            "llm_full_rewrite",
            (
                f"{hdr}\n\nEpisode Narrative: Notably, a persistent atmospheric pattern brought "
                "extraordinary rainfall across Colorado's Front Range, underscoring the region's "
                "vulnerability to severe hydrological events.\nEvent Narrative: Residents experienced "
                "widespread disruptions as swollen creeks inundated local infrastructure."
            ),
            "UNMATCHED_CANDIDATE_LLM",
        ),
        (
            "llm_partial_injection",
            (
                f"{hdr}\n\nEpisode Narrative: {real_ep}\nEvent Narrative: {real_ev} "
                "Overall, this historic deluge serves as a reminder of extreme weather risks."
            ),
            "PARTIAL_NOAA_OR_EDITED",
        ),
        (
            "llm_fabricated_event",
            (
                f"{hdr}\n\nEpisode Narrative: Severe convective storms swept through the metropolitan "
                "corridor during the late afternoon hours, prompting emergency advisories.\n"
                "Event Narrative: Gusty winds and brief heavy downpours were observed near the airport."
            ),
            "UNMATCHED_CANDIDATE_LLM",
        ),
    ]

    all_ok = True
    for name, txt, expected in cases:
        rep = {
            "id": name,
            "station": "USW00003017",
            "begin_ts": "2013-09-11 17:50:00",
            "end_ts": "2013-09-15 18:45:00",
            "begin_year": 2013,
            "end_year": 2013,
            "text": txt,
        }
        res = match_report_against_indices(rep, [idx])
        ok = res["bucket"] == expected
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}: got={res['bucket']}, expected={expected}")
        if not ok:
            all_ok = False
    if not all_ok:
        sys.exit(1)
    print("All 5 self-test cases passed.")


def run_audit(
    raw_dir: str,
    processed_dir: str,
    noaa_cache_dir: str,
    report_json: str,
    flagged_csv: str,
    scope: str,
) -> None:
    print(f"Loading raw weather reports from {raw_dir} ...")
    reports = load_raw_reports(raw_dir)
    print(f"Loaded {len(reports)} raw reports.")

    print(f"Indexing processed weather splits in {processed_dir} ...")
    proc = load_processed_membership(processed_dir)

    # Attach processed membership to each raw report
    for r in reports:
        tags = set(proc["by_exact"].get((r["station"], r["dedup_text"]), ()))
        parsed = parse_weather_report(r["text"])
        nar_key = norm_ws(parsed["episode_narrative"] + " " + parsed["event_narrative"])[:160]
        if nar_key:
            tags.update(proc["by_nar_key"].get((r["station"], nar_key), ()))
        r["processed_tags"] = sorted(tags)

    if scope == "processed":
        reports = [r for r in reports if r["processed_tags"]]
        print(f"Filtered to {len(reports)} raw reports referenced by processed splits.")

    # Group reports by begin_year so we only hold adjacent NOAA year indices in RAM
    by_year: dict[int, list[dict]] = defaultdict(list)
    for r in reports:
        by_year[r["begin_year"]].append(r)

    years = sorted(by_year.keys())
    csv_paths: dict[int, str] = {}
    for yr in discover_required_years(reports):
        found = sorted(glob.glob(os.path.join(noaa_cache_dir, f"StormEvents_details-ftp_v1.0_d{yr}_c*.csv.gz")))
        if not found:
            raise FileNotFoundError(
                f"Missing NOAA CSV.gz for year {yr} in {noaa_cache_dir}. Run with --download-only first."
            )
        csv_paths[yr] = found[-1]

    # Cache loaded year indices (keep at most 2 years in memory at once)
    loaded_indices: dict[int, NoaaYearIndex] = {}

    def get_index(yr: int) -> NoaaYearIndex | None:
        if yr not in csv_paths:
            return None
        if yr not in loaded_indices:
            print(f"Indexing NOAA {yr} ({os.path.basename(csv_paths[yr])}) ...")
            loaded_indices[yr] = NoaaYearIndex.from_csv_gz(yr, csv_paths[yr])
            print(f"  Loaded {loaded_indices[yr].row_count:,} NOAA rows, {len(loaded_indices[yr].sent_ws):,} unique sentences.")
        return loaded_indices[yr]

    overall_buckets = Counter()
    header_non_template = 0
    by_year_buckets: dict[str, Counter] = defaultdict(Counter)
    by_station_buckets: dict[str, Counter] = defaultdict(Counter)
    by_split_buckets: dict[str, Counter] = defaultdict(Counter)
    flagged_rows: list[dict] = []

    for yr in years:
        # Evict older years to keep RAM low
        for old_yr in list(loaded_indices.keys()):
            if old_yr < yr - 1:
                del loaded_indices[old_yr]

        idx_curr = get_index(yr)
        year_reports = by_year[yr]
        for r in year_reports:
            idxs = [idx_curr]
            if r["end_year"] != yr:
                idx_next = get_index(r["end_year"])
                if idx_next is not None:
                    idxs.append(idx_next)
            res = match_report_against_indices(r, idxs)
            bucket = res["bucket"]
            overall_buckets[bucket] += 1
            by_year_buckets[str(yr)][bucket] += 1
            by_station_buckets[r["station"]][bucket] += 1
            if not res["header_matches_template"]:
                header_non_template += 1
            for tag in r["processed_tags"]:
                split = tag.split("/")[0]
                by_split_buckets[split][bucket] += 1

            if bucket in ("PARTIAL_NOAA_OR_EDITED", "UNMATCHED_CANDIDATE_LLM"):
                flagged_rows.append(
                    {
                        "id": r["id"],
                        "station": r["station"],
                        "begin_ts": r["begin_ts"],
                        "end_ts": r["end_ts"],
                        "bucket": bucket,
                        "matched_sentences": res["matched_sentences"],
                        "total_sentences": res["total_sentences"],
                        "best_fuzzy_ratio": res["best_fuzzy_ratio"],
                        "processed_splits": ";".join(r["processed_tags"]),
                        "llm_marker_hits": res["stylometry"]["llm_marker_hits"],
                        "nws_marker_hits": res["stylometry"]["nws_marker_hits"],
                        "unmatched_sample": " | ".join(res["unmatched_sentences"][:3])[:500],
                        "best_fuzzy_noaa": res["best_fuzzy_noaa"][:300],
                    }
                )

    summary = {
        "scope": scope,
        "total_reports_audited": len(reports),
        "header_non_template_count": header_non_template,
        "overall_buckets": dict(overall_buckets),
        "by_processed_split": {k: dict(v) for k, v in sorted(by_split_buckets.items())},
        "by_year": {k: dict(v) for k, v in sorted(by_year_buckets.items())},
        "flagged_count": len(flagged_rows),
        "flagged_top_20": flagged_rows[:20],
    }

    os.makedirs(os.path.dirname(report_json), exist_ok=True)
    with open(report_json, "w", encoding="utf-8") as fp:
        json.dump(summary, fp, indent=2)

    fieldnames = [
        "id",
        "station",
        "begin_ts",
        "end_ts",
        "bucket",
        "matched_sentences",
        "total_sentences",
        "best_fuzzy_ratio",
        "processed_splits",
        "llm_marker_hits",
        "nws_marker_hits",
        "unmatched_sample",
        "best_fuzzy_noaa",
    ]
    with open(flagged_csv, "w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(flagged_rows)

    print("\n=== AUDIT SUMMARY ===")
    print(f"Total audited: {len(reports):,}")
    print(f"Non-template headers: {header_non_template}")
    for k, v in overall_buckets.most_common():
        print(f"  {k:<26} {v:>6,} ({100.0 * v / len(reports):.2f}%)")
    print(f"Saved JSON report to {report_json}")
    print(f"Saved flagged CSV ({len(flagged_rows)} rows) to {flagged_csv}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit MTBench weather reports against NOAA Storm Events.")
    parser.add_argument("--raw-dir", default=DEFAULT_RAW_DIR)
    parser.add_argument("--processed-dir", default=DEFAULT_PROCESSED_DIR)
    parser.add_argument("--noaa-cache-dir", default=DEFAULT_NOAA_CACHE_DIR)
    parser.add_argument("--report-json", default=DEFAULT_REPORT_JSON)
    parser.add_argument("--flagged-csv", default=DEFAULT_FLAGGED_CSV)
    parser.add_argument("--scope", choices=["all", "processed"], default="all")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--download-only", action="store_true")
    parser.add_argument("--audit-only", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        run_self_test()
        return

    if not args.audit_only:
        reports = load_raw_reports(args.raw_dir)
        years = discover_required_years(reports)
        download_noaa_csvs(years, args.noaa_cache_dir)
        if args.download_only:
            return

    run_audit(
        raw_dir=args.raw_dir,
        processed_dir=args.processed_dir,
        noaa_cache_dir=args.noaa_cache_dir,
        report_json=args.report_json,
        flagged_csv=args.flagged_csv,
        scope=args.scope,
    )


if __name__ == "__main__":
    main()
