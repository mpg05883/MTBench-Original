# Rebuilding the MTBench Weather Datasets

This document describes how we built the clean univariate (`data/processed/weather_clean/`) and multivariate (`data/processed/weather_clean_multi/`) weather datasets, along with every design choice, rationale, diagnostic figure, and reproduction command.

---

## 1. Design Choices & Rationale

| Area | Design Choice | Rationale |
| --- | --- | --- |
| **Event alignment & leakage** | Convert `END_TIMESTAMP` (LST) → `END_UTC`; enforce `input_timestamps[-1] <= END_UTC < output_timestamps[0]` | Eliminates the `56.4%–57.6%` post-`END` temporal leakage and fixes the LST-vs-UTC mismatch. |
| **Timestamp storage vs. rendering** | Keep `input_timestamps` / `output_timestamps` saved in **UTC**; add `station_timezone` (IANA) and DST-aware `input_timestamps_local` / `output_timestamps_local` | Preserves canonical UTC storage while matching the DST-aware local clock times (`EDT`/`EST`, etc.) used in `91.2%` of storm narratives. |
| **Hourly binning & real timestamps** | Clock-hour bins `[HH:00:00, HH:59:59]`; pick 1 real reading closest to each station's dominant METAR minute (`:53`/`:51`) | Keeps real `:51`–`:56` timestamps without splitting jitter across arbitrary bin boundaries (`99.7%–99.9%` steps stay within `55–65 min`) and avoids alternating between `:00` synoptic and `:53` METAR. |
| **Upstream NOAA GHCNh patching** | Stream needed `(station, year)` NOAA GHCN-Hourly `.psv` files in memory (`0 MB` cached on disk) | Recovered `159 / 660` unique missing temperature hours (`0` errors), lifting 0-gap completeness to `93.7%–96.2%`. |
| **1-hour precipitation** | Replace `precipitation_3_hour` (`95.2%–95.9%` missing) with NOAA GHCNh `precipitation` (1-hour) across `740` station-years | Drops precipitation missingness from `~95.5%` to **`2.24%–2.72%`** (`0` fetch errors). |
| **Calm-wind exact zeroing** | When `wind_speed == 0.0`, set `u_wind = v_wind = 0.0` (`observed = True`) | Physically exact (calm wind has zero vector components); cuts wind missingness from `~11.5%` to **`2.12%–2.22%`**. |
| **Physical QC bounds (`qc_bounds.py`)** | Reject out-of-bounds raw values before binning (`temp [-60,60]`, `RH [0,100]`, `vis [0,160]`, `ws [0,75]`, `wd [0,360]`, `precip_1h [0,300]`) | Removes all 5 impossible sensor spikes (`439.1 m/s` wind, `102%–1222%` RH) and flags them `observed = False` unless a valid same-hour reading exists. |
| **Missing continuous values** | Linear time interpolation within each window (separate `input` and `output`, plus `bfill`/`ffill` at edges) + boolean `input_observed` / `output_observed` masks | Causal within `input_window` (only uses `<= END_UTC` data), no spline overshoot on storm fronts, and explicit masks allow evaluation to ignore imputed points. |
| **Edge-padding filter** | Drop instances where `> 1/4` of `input_window` or `> 1/4` of `output_window` is edge-padded on `temperature` | Removes the `4` extreme outage-tail files (`USW00012839_2`, `USW00012849_3`, `USW00012916_6` in short aligned; `USW00012916_6` in `QAshort`), keeping `5,287 / 5,291` files (`99.92%`). |
| **Missing `precipitation_1_hour`** | Tiered rule: fill `1–3h` contiguous gaps with `0.0` (`observed = False`); leave `≥ 4h` gauge outages as `null` | Avoids smearing drizzle via linear interpolation and avoids injecting false "dry" `0.0 mm` readings during multi-day (`24–336h`) rain-gauge outages. |

---

## 2. Diagnostic Figures

### Contiguous Missing-Hour Gaps (Pre-NOAA Patching, Univariate Temperature)
![Gap Length Histograms](../figures/weather/gap_length_histograms.png)

### Edge-Padding Lengths (Univariate Temperature, Input & Output)
![Edge Padding Histograms](../figures/weather/edge_padding_histograms.png)

![Output Edge Padding Bar Plots](../figures/weather/output_edge_padding_barplots.png)

### 5-Channel Missingness After Calm-Wind Fix (Excluding `precipitation_1_hour`)
![5-Channel Missingness Boxplots](../figures/weather/multivariate_missing_boxplots_v2.png)

### Contiguous Missing 1-Hour Precipitation Gaps
![1-Hour Precipitation Gap Boxplots](../figures/weather/precip_1h_gap_boxplots.png)

---

## 3. Final Dataset Summary (`5,287` Files Each)

| Dataset | Remaining Files | Dropped (`>1/4` padded) | `temp` missing (pre-interp) | `u_wind`/`v_wind` missing (pre-interp) | `precip_1h` files w/ `≥4h` `null`s |
| --- | ---: | ---: | ---: | ---: | ---: |
| `aligned_in7days_out1days` | **1,956** | 3 | 0.10% | 2.12% | 156 (7.98%) |
| `aligned_in14days_out3days` | **1,959** | 0 | 0.09% | 2.22% | 253 (12.91%) |
| `QAshort` | **644** | 1 | 0.12% | 2.17% | 66 (10.25%) |
| `QAlong` | **728** | 0 | 0.11% | 2.21% | 97 (13.32%) |

---

## 4. Reproducing the Rebuilt Weather Datasets

Run from the repository root:

```bash
# 1. Rebuild univariate weather datasets -> data/processed/weather_clean/
python data_preparation/weather/recreate_univariate_real.py

# 2. Rebuild multivariate weather datasets -> data/processed/weather_clean_multi/
#    (Add --refetch-noaa to re-stream all 740 NOAA GHCNh 1h precipitation files from scratch)
python data_preparation/weather/recreate_multivariate_real.py --refetch-noaa

# 3. Verify 0 out-of-bounds values, 0 post-END leaks, and UTC + DST local timestamp fields
python data_preparation/weather/audits/verify_rebuilt_weather.py
```
