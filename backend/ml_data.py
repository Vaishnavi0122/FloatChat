"""Reproducible acquisition and validation of independent current/wave references.

The NOAA drifter product and Copernicus satellite-derived SWH product are kept
separate from the existing Argo observation snapshot and operational forecast
integration. See README for the exact sample-window and provenance policy.
"""
import argparse
import csv
import gzip
import json
import math
import os
import shutil
import tempfile
import urllib.parse
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ML_DATA = ROOT / "data" / "ml"
RAW = ML_DATA / "raw"
NOAA_ENDPOINT = "https://erddap.aoml.noaa.gov/hdb/erddap/tabledap/drifter_6h.csv"
NOAA_FIELDS = ["ID", "time", "latitude", "longitude", "ve", "vn", "temp"]
WAVE_DATASET = "cmems_obs-wave_glo_phy-swh_my_multi-l4-2deg_P1D-m"
WAVE_PRODUCT = "WAVE_GLO_PHY_SWH_L4_MY_014_007"


def month_windows(start: date, end: date):
    """One repeatable, global 8-day sample window per month (11th–18th)."""
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        first = date(year, month, 11)
        last = date(year, month, 18)
        lo, hi = max(first, start), min(last, end)
        if lo <= hi:
            yield lo, hi
        month += 1
        if month == 13:
            year, month = year + 1, 1


def _noaa_url(lo: date, hi: date):
    constraints = f"&time>={lo.isoformat()}T00:00:00Z&time<={(hi + timedelta(days=1)).isoformat()}T00:00:00Z"
    fields = urllib.parse.quote(",".join(NOAA_FIELDS), safe=",")
    # Percent-encode both comparison operators so HTTP clients/proxies preserve
    # the ERDDAP tabledap query exactly.
    return NOAA_ENDPOINT + "?" + fields + urllib.parse.quote(constraints, safe="&=:-TZ.")


def download_noaa_window(lo: date, hi: date, timeout=120):
    request = urllib.request.Request(_noaa_url(lo, hi), headers={
        # AOML's front-end proxy rejects non-browser-default Python user agents.
        # The endpoint is public ERDDAP; this contact-free agent identifies the client.
        "User-Agent": "Mozilla/5.0 (compatible; FloatChatAcademicResearch/1.0)",
        "Accept": "text/csv",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", errors="replace").replace("\n", " ")
        raise RuntimeError(f"NOAA HTTP {exc.code}: {detail[:350]}") from exc


def _csv_records(payload: bytes):
    reader = csv.DictReader(payload.decode("utf-8-sig").splitlines())
    # ERDDAP CSV includes a units row immediately after the column header.
    next(reader, None)
    for row in reader:
        try:
            stamp = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
            lat, lon = float(row["latitude"]), float(row["longitude"])
            u, v = float(row["ve"]), float(row["vn"])
        except (ValueError, TypeError, KeyError):
            continue
        if (not all(math.isfinite(x) for x in (lat, lon, u, v)) or not -90 <= lat <= 90
                or not -180 <= lon <= 180 or abs(u) > 5 or abs(v) > 5):
            continue
        yield {"buoy_id": row["ID"], "timestamp": stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
               "latitude": lat, "longitude": lon, "u_ms": u, "v_ms": v,
               "sst_c": _finite(row.get("temp"))}


def _finite(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number > -900000 else None
    except (ValueError, TypeError):
        return None


def acquire_currents(start="2012-01-01", end="2025-06-18", workers=4):
    """Download QC/interpolated NOAA observations for the fixed monthly windows."""
    directory = RAW / "currents"
    directory.mkdir(parents=True, exist_ok=True)
    lo_date, hi_date = date.fromisoformat(start), date.fromisoformat(end)
    windows = list(month_windows(lo_date, hi_date))
    results, errors = [], []
    valid = raw_rows = 0
    with ThreadPoolExecutor(max_workers=max(1, min(4, workers))) as pool:
        futures = {pool.submit(download_noaa_window, lo, hi): (lo, hi) for lo, hi in windows}
        for future in as_completed(futures):
            lo, hi = futures[future]
            try:
                payload = future.result()
                path = directory / f"{lo:%Y-%m}.csv.gz"
                with gzip.open(path, "wb", compresslevel=6) as stream:
                    stream.write(payload)
                lines = payload.decode("utf-8-sig").splitlines()
                raw_rows += max(0, len(lines) - 2)
                valid += sum(1 for _ in _csv_records(payload))
                results.append((lo, hi))
            except Exception as exc:
                errors.append({"window": f"{lo}/{hi}", "error_type": type(exc).__name__, "message": str(exc)[:400]})
    if errors:
        raise RuntimeError(f"NOAA acquisition incomplete for {len(errors)} windows; first failed window {errors[0]['window']} ({errors[0]['error_type']}). No complete-dataset claim is made.")
    manifest = {
        "source": "NOAA/AOML Global Drifter Program 6-hour interpolated QC dataset",
        "dataset_id": "drifter_6h", "endpoint": NOAA_ENDPOINT,
        "doi": "10.25921/7ntx-z961", "citation": "Lumpkin & Centurioni (2019), NOAA NCEI, DOI 10.25921/7ntx-z961",
        "license": "Free redistribution per ERDDAP metadata; preserve NOAA citation and no-warranty notice.",
        "variables": {"ID": "drifter identifier", "time": "UTC", "latitude": "degrees_north", "longitude": "degrees_east", "ve": "eastward velocity, m/s", "vn": "northward velocity, m/s", "temp": "sea-surface temperature, °C (optional feature)"},
        "coverage": "Global drifter trajectories; irregular spatial sampling, latitude coverage in source metadata approximately -78.3° to 89.98°.",
        "native_temporal_resolution": "6 hours; velocity is a 12-hour centered difference estimate.",
        "acquisition_period": {"requested_start": start, "requested_end": end},
        "sampling": "For reproducible manageable global study subset, download all returned rows from 00:00 UTC on the 11th through 00:00 UTC on the 19th of each month (clipped at requested bounds). No Argo data are overwritten.",
        "quality_rules": "Use NOAA/AOML QC-interpolated product; discard malformed/non-finite coordinates or velocity, coordinates outside physical bounds, and component magnitudes over 5 m/s. NOAA QC product itself remains the source of quality screening.",
        "raw_rows_before_numeric_screen": raw_rows, "valid_rows_after_numeric_screen": valid,
        "sampled_windows": len(results), "missing_windows": 0,
        "files": sorted(p.name for p in directory.glob("*.csv.gz")),
    }
    (ML_DATA / "current_dataset.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def acquire_waves(start="2002-01-16", end="2020-12-31", grid_stride=5):
    """Subset satellite-observed daily significant wave height globally."""
    import copernicusmarine
    raw_dir = RAW / "waves"
    raw_dir.mkdir(parents=True, exist_ok=True)
    nc_path = raw_dir / "satellite_swh_l4_global_2deg_daily.nc"
    with tempfile.TemporaryDirectory(prefix="floatchat-wave-") as folder:
        copernicusmarine.subset(
            dataset_id=WAVE_DATASET,
            variables=["VAVH_DAILY_MEAN", "VAVH_DAILY_NBR"],
            minimum_longitude=-179, maximum_longitude=179,
            minimum_latitude=-89, maximum_latitude=89,
            start_datetime=start + "T00:00:00", end_datetime=end + "T23:59:00",
            output_directory=folder, output_filename="floatchat_swh",
        )
        files = list(Path(folder).glob("*.nc"))
        if not files:
            raise RuntimeError("Copernicus returned no NetCDF wave subset.")
        # Copy to a new ML-only path; Argo and existing forecast files are untouched.
        shutil.copyfile(files[0], nc_path)
    count, total_cells, sampled_gridpoints = extract_wave_csv(nc_path, ML_DATA / "wave_daily.csv.gz", grid_stride)
    manifest = {
        "source": "Copernicus Marine multi-mission satellite-observed significant wave height, L4 reprocessed product",
        "product_id": WAVE_PRODUCT, "dataset_id": WAVE_DATASET, "doi": "10.48670/moi-00177",
        "citation": "Copernicus Marine Service Information, WAVE_GLO_PHY_SWH_L4_MY_014_007, DOI 10.48670/moi-00177",
        "license": "Copernicus Marine data licence; include required source credit and product citation.",
        "variables": {"VAVH_DAILY_MEAN": "daily mean significant wave height, m", "VAVH_DAILY_NBR": "valid satellite observations contributing to daily cell mean, count"},
        "coverage": "Global 2° gridded product, approximately 90°S–90°N and 180°W–180°E; ocean cells with valid satellite retrievals only.",
        "observation_period": {"start": start, "end": end}, "native_temporal_resolution": "Daily statistics from 00:00 through 23:59 UTC.",
        "spatial_sampling": f"Deterministic {grid_stride}-cell stride on the native 2° grid (nominal 10° spacing) for a globally distributed, reproducible computational subset.",
        "quality_rules": "Use the product's valid-data daily mean only when observation count is >=1, height is finite and nonnegative; source states only valid satellite data are included.",
        "grid_stride": grid_stride, "sampled_gridpoints": sampled_gridpoints,
        "sampled_grid_day_cells": total_cells, "valid_samples": count,
        "missing_or_invalid_samples": total_cells - count,
        "data_character": "Satellite-observation-derived L4 gridded reference, not an in-situ buoy truth and not a forecast product.",
        "netcdf_file": str(nc_path.relative_to(ROOT)), "processed_file": "data/ml/wave_daily.csv.gz",
    }
    (ML_DATA / "wave_dataset.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def extract_wave_csv(nc_path, output_path, stride=5):
    import numpy as np
    import xarray as xr
    count = total = 0
    with xr.open_dataset(nc_path) as ds:
        names = {name.lower(): name for name in ds.variables}
        def find(options):
            return next((names[key] for key in options if key in names), None)
        t_name, y_name, x_name = find(("time",)), find(("latitude", "lat")), find(("longitude", "lon"))
        h_name, n_name = find(("vavh_daily_mean",)), find(("vavh_daily_nbr",))
        if not all((t_name, y_name, x_name, h_name, n_name)):
            raise RuntimeError("Wave subset lacks time/latitude/longitude/VAVH_DAILY_MEAN/VAVH_DAILY_NBR fields.")
        lat = np.asarray(ds[y_name].values)[::stride]
        lon = np.asarray(ds[x_name].values)[::stride]
        # The subset is modest (< 650 cells per day at default stride). Keeping
        # this table grid-major lets the training reader form leakage-safe,
        # adjacent-day targets without an in-memory reorder.
        heights = np.asarray(ds[h_name].transpose(t_name, y_name, x_name).isel({y_name: slice(None, None, stride), x_name: slice(None, None, stride)}).values)
        nobs = np.asarray(ds[n_name].transpose(t_name, y_name, x_name).isel({y_name: slice(None, None, stride), x_name: slice(None, None, stride)}).values)
        stamps = [np.datetime_as_string(np.datetime64(stamp, "s"), unit="s") + "Z" for stamp in ds[t_name].values]
        with gzip.open(output_path, "wt", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(["timestamp", "latitude", "longitude", "swh_m", "nobs"])
            total = len(stamps) * len(lat) * len(lon)
            for iy, y in enumerate(lat):
                for ix, x in enumerate(lon):
                    for ti, stamp_text in enumerate(stamps):
                        h, n = float(heights[ti, iy, ix]), float(nobs[ti, iy, ix])
                        if np.isfinite(h) and h >= 0 and np.isfinite(n) and n >= 1:
                            writer.writerow([stamp_text, f"{float(y):.4f}", f"{float(x):.4f}", f"{h:.6f}", f"{n:.0f}"])
                            count += 1
    return count, total, len(lat) * len(lon)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-currents", action="store_true")
    parser.add_argument("--skip-waves", action="store_true")
    parser.add_argument("--current-start", default="2012-01-01")
    parser.add_argument("--current-end", default="2025-06-18")
    parser.add_argument("--wave-start", default="2002-01-15")
    parser.add_argument("--wave-end", default="2020-12-31")
    parser.add_argument("--wave-grid-stride", type=int, default=5)
    args = parser.parse_args()
    ML_DATA.mkdir(parents=True, exist_ok=True)
    result = {}
    if not args.skip_currents:
        result["currents"] = acquire_currents(args.current_start, args.current_end)
    if not args.skip_waves:
        result["waves"] = acquire_waves(args.wave_start, args.wave_end, args.wave_grid_stride)
    print(json.dumps({k: {key: value for key, value in v.items() if key not in ("files", "variables")} for k, v in result.items()}, indent=2))


if __name__ == "__main__":
    main()
