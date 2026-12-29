"""CSV repository for the pinned Argo profile snapshot."""
import csv
import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def load_csv(name):
    with (DATA / name).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def metadata():
    with (DATA / "metadata.json").open(encoding="utf-8") as f:
        return json.load(f)


def source_label():
    info = metadata()
    return f"{info['dataset_name']} · snapshot {info['retrieved_at_utc'][:10]}"


@lru_cache(maxsize=1)
def floats():
    return load_csv("floats.csv")


@lru_cache(maxsize=1)
def observations():
    rows = load_csv("observations.csv")
    numeric = ("latitude", "longitude", "depth", "temperature", "salinity", "oxygen", "pressure")
    qc_for = {"temperature": "temperature_qc", "salinity": "salinity_qc", "oxygen": "oxygen_qc"}
    clean = []
    positions = {}
    for row in rows:
        for key in numeric:
            try:
                row[key] = float(row[key]) if row[key] not in ("", "-") else None
                if row[key] is not None and not math.isfinite(row[key]):
                    row[key] = None
            except ValueError:
                row[key] = None
        for key in ("temperature_qc", "salinity_qc", "oxygen_qc", "pressure_qc"):
            if key in row:
                try:
                    qc = float(row[key]) if row[key] not in ("", "-") else None
                    row[key] = int(qc) if qc is not None and math.isfinite(qc) else None
                except (TypeError, ValueError, OverflowError):
                    row[key] = None
        # Retain every original measurement and QC flag in CSV; analytical fields
        # include only Argo good-data flag 1 values.
        for value, qc in qc_for.items():
            if row.get(qc) != 1:
                row[value] = None
        # Reject malformed positions/levels/timestamps rather than making them
        # look like valid global observations in maps or summaries.
        if row["latitude"] is None or not -90 <= row["latitude"] <= 90:
            continue
        if row["longitude"] is None or not -180 <= row["longitude"] <= 180:
            continue
        if row["pressure"] is None or row["pressure"] < 0 or row.get("pressure_qc") != 1 or row["depth"] is None or row["depth"] < 0:
            continue
        try:
            datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            continue
        # Deduplicate exact level records only; distinct values at the same
        # pressure remain valid members of the original profile.
        key = tuple(row.get(name) for name in ("float_id", "profile_id", "timestamp", "latitude", "longitude",
                                                "pressure", "temperature", "temperature_qc", "salinity",
                                                "salinity_qc", "oxygen", "oxygen_qc"))
        if key not in positions:
            positions[key] = True
            clean.append(row)
    return clean


def _parse_time(value):
    if not value:
        return None
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Time filters must use ISO-8601 dates or timestamps.") from exc
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


def filter_observations(params):
    rows = observations()
    region = params.get("region", "").lower()
    variable = params.get("variable")
    float_id = params.get("float_id", "")
    def number(name, default):
        value = params.get(name)
        try:
            result = float(default if value is None or str(value).strip() == "" else value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a number.") from exc
        if not math.isfinite(result):
            raise ValueError(f"{name} must be a finite number.")
        return result
    lo, hi = number("min_depth", 0), number("max_depth", 6000)
    min_lat, max_lat = number("min_lat", -90), number("max_lat", 90)
    min_lon, max_lon = number("min_lon", -180), number("max_lon", 180)
    start, end = _parse_time(params.get("start_time")), _parse_time(params.get("end_time"))
    if start and end and start > end:
        raise ValueError("start_time must be earlier than or equal to end_time.")
    if lo < 0 or hi < lo or hi > 6000:
        raise ValueError("Depth bounds must satisfy 0 ≤ min_depth ≤ max_depth ≤ 6000 m.")
    if not -90 <= min_lat <= 90 or not -90 <= max_lat <= 90 or min_lat > max_lat:
        raise ValueError("Latitude bounds must satisfy −90 ≤ min_lat ≤ max_lat ≤ 90.")
    if not -180 <= min_lon <= 180 or not -180 <= max_lon <= 180:
        raise ValueError("Longitude bounds must be between −180 and 180 degrees.")
    rows = [r for r in rows if (not region or region in r["region"].lower())
            and (not float_id or float_id in r["float_id"])
            and min_lat <= r["latitude"] <= max_lat
            and (min_lon <= r["longitude"] <= max_lon if min_lon <= max_lon else r["longitude"] >= min_lon or r["longitude"] <= max_lon)
            and lo <= r["depth"] <= hi
            and (start is None or _parse_time(r["timestamp"]) >= start)
            and (end is None or _parse_time(r["timestamp"]) <= end)]
    if variable and variable not in {"temperature", "salinity", "oxygen", "pressure"}:
        return []
    return rows


def stats(rows, variable):
    vals = sorted(r[variable] for r in rows if r.get(variable) is not None)
    if not vals:
        return {"count": 0}
    mean = sum(vals) / len(vals)
    mid = len(vals) // 2
    median = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    return {"count": len(vals), "mean": round(mean, 2), "median": round(median, 2),
            "min": round(vals[0], 2), "max": round(vals[-1], 2),
            "stddev": round((sum((v - mean) ** 2 for v in vals) / len(vals)) ** .5, 2)}
