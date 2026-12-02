"""Fetch point-in-time composite_figi from Massive /v3/reference/tickers and attach to all rebuilt finance JSONs."""

from __future__ import annotations

import concurrent.futures
import json
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rebuild_finance_massive import get_api_key

FOLDERS = [
    ("data/processed/finance/aligned_in7tradingdays_out1tradingday", False),
    ("data/processed/finance/QAshort_7tradingdays", True),
    ("data/processed/finance/aligned_in30tradingdays_out7tradingdays", False),
    ("data/processed/finance/QAlong_30tradingdays", True),
    ("data/processed/finance/aligned_in7tradingdays_out1tradingday_mv", False),
    ("data/processed/finance/QAshort_7tradingdays_mv", True),
    ("data/processed/finance/aligned_in30tradingdays_out7tradingdays_mv", False),
    ("data/processed/finance/QAlong_30tradingdays_mv", True),
]


def fetch_figi_for_key(ticker: str, pub_date: str, api_key: str) -> tuple[str, str | None]:
    cache_key = f"{ticker}@{pub_date}"
    session = requests.Session()
    # 1. Point-in-time Ticker Details v3
    url = f"https://api.massive.com/v3/reference/tickers/{ticker}"
    for attempt in range(5):
        try:
            r = session.get(url, params={"date": pub_date, "apiKey": api_key}, timeout=20)
        except requests.RequestException:
            time.sleep(2)
            continue
        if r.status_code == 429:
            time.sleep(10)
            continue
        if r.status_code == 200:
            res = r.json().get("results", {})
            figi = res.get("composite_figi")
            if figi:
                return cache_key, figi
            break
        if r.status_code == 404:
            break
        time.sleep(1)

    # 2. Fallback: search tickers list (active=false then active=true) for delisted/renamed tickers
    for active in ("false", "true"):
        try:
            r = session.get(
                "https://api.massive.com/v3/reference/tickers",
                params={"ticker": ticker, "market": "stocks", "active": active, "limit": 5, "apiKey": api_key},
                timeout=20,
            )
            if r.status_code == 200:
                for item in r.json().get("results", []):
                    if item.get("composite_figi"):
                        return cache_key, item["composite_figi"]
        except requests.RequestException:
            pass
    return cache_key, None


def main() -> None:
    api_key = get_api_key()
    cache_path = Path("data/raw/finance/massive_figi_cache.json")
    cache: dict[str, str | None] = json.loads(cache_path.read_text()) if cache_path.is_file() else {}

    # Collect unique (ticker, pub_date) keys across all 8 folders
    needed: set[tuple[str, str]] = set()
    for folder, is_qa in FOLDERS:
        for f in Path(folder).glob("*.json"):
            d = json.load(open(f))
            tk = d["meta"]["ticker"]
            pub_date = (d["published_utc"] if is_qa else d["text"]["published_utc"])[:10]
            if f"{tk}@{pub_date}" not in cache or cache[f"{tk}@{pub_date}"] is None:
                needed.add((tk, pub_date))

    print(f"Fetching composite_figi for {len(needed)} unique (ticker, date) pairs...")
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(fetch_figi_for_key, tk, dt, api_key): (tk, dt) for tk, dt in sorted(needed)}
        for fut in concurrent.futures.as_completed(futs):
            k, figi = fut.result()
            cache[k] = figi
            done += 1
            if done % 200 == 0 or done == len(needed):
                print(f"  Fetched {done}/{len(needed)}...")

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, indent=2, sort_keys=True))

    # Attach composite_figi to every JSON in all 8 folders
    missing_tickers: set[str] = set()
    for folder, is_qa in FOLDERS:
        files = sorted(Path(folder).glob("*.json"))
        attached = 0
        for f in files:
            d = json.load(open(f))
            tk = d["meta"]["ticker"]
            pub_date = (d["published_utc"] if is_qa else d["text"]["published_utc"])[:10]
            figi = cache.get(f"{tk}@{pub_date}")
            d["composite_figi"] = figi
            d["meta"]["composite_figi"] = figi
            if figi:
                attached += 1
            else:
                missing_tickers.add(f"{tk}@{pub_date}")
            f.write_text(json.dumps(d))
        print(f"  {folder}: attached composite_figi to {attached}/{len(files)} files")

    if missing_tickers:
        print(f"Missing composite_figi ({len(missing_tickers)}): {sorted(missing_tickers)[:15]}")
    else:
        print("100% of rebuilt instances have a valid composite_figi!")


if __name__ == "__main__":
    main()
