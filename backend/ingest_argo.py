"""Download a bounded, reproducible profile subset from the public Argovis Argo API."""
import argparse
import csv
import json
import math
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
START = "2026-09-20T00:00:00Z"
END = "2026-09-27T00:00:00Z"
BOX = "[[-180,-90],[180,90]]"  # Global bounds, [lon,lat] corners
PARAMETERS = [
    "temperature", "salinity", "pressure", "doxy",
    "temperature_argoqc", "salinity_argoqc", "pressure_argoqc", "doxy_argoqc",
]


def number(value):
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def good_qc(value):
    return number(value) == 1


def depth_from_pressure(pressure_dbar, latitude):
    """Approximate depth in metres from dbar using the UNESCO latitude correction."""
    p = pressure_dbar
    sin2 = math.sin(math.radians(latitude)) ** 2
    gravity = 9.780318 * (1 + 5.2788e-3 * sin2 + 2.36e-5 * sin2**2) + 1.092e-6 * p
    return (((-1.82e-15 * p + 2.279e-10) * p - 2.2512e-5) * p + 9.72659) * p / gravity


def region_name(lon, lat):
    # Basin labels are approximate geographic bins for the dashboard, not
    # authoritative coastline or marine-boundary polygons.
    if lat >= 66:
        return "Arctic Ocean"
    if lat <= -60:
        return "Southern Ocean"
    if -80 <= lon < 20:
        return "Atlantic Ocean"
    if 20 <= lon < 147:
        if 5 <= lat <= 30 and 50 <= lon < 78:
            return "Arabian Sea"
        if 5 <= lat <= 30 and 78 <= lon <= 100:
            return "Bay of Bengal"
        return "Indian Ocean"
    return "Pacific Ocean"


def get_at(arrays, positions, name, i):
    pos = positions.get(name)
    if pos is None or pos >= len(arrays) or i >= len(arrays[pos]):
        return None
    return arrays[pos][i]


def main():
    DATA_DIR.mkdir(exist_ok=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cached", action="store_true", help="Reprocess the archived Argovis response without a network request")
    args = parser.parse_args()
    query = {
        "startDate": START, "endDate": END, "box": BOX,
        "data": ",".join(PARAMETERS),
    }
    raw_path = DATA_DIR / "argo_profiles.json"
    if args.cached:
        if not raw_path.is_file():
            raise RuntimeError("No archived Argovis response is available to reprocess.")
        profiles = json.loads(raw_path.read_text(encoding="utf-8"))
    else:
        url = "https://argovis-api.colorado.edu/argo?" + urllib.parse.urlencode(query)
        request = urllib.request.Request(url, headers={
            "x-argokey": "guest", "Accept": "application/json",
            "User-Agent": "FloatChat academic project data snapshot",
        })
        with urllib.request.urlopen(request, timeout=120) as response:
            profiles = json.load(response)
        if not isinstance(profiles, list) or not profiles:
            raise RuntimeError("Argovis returned no profiles for the selected time and region.")
        raw_path.write_text(json.dumps(profiles, separators=(",", ":")), encoding="utf-8")
    if not isinstance(profiles, list) or not profiles:
        raise RuntimeError("Argovis response did not contain any profiles.")
    fields = ["float_id", "profile_id", "cycle_number", "timestamp", "region", "latitude", "longitude",
              "depth", "pressure", "pressure_qc", "temperature", "temperature_qc", "salinity", "salinity_qc",
              "oxygen", "oxygen_qc", "temperature_mode", "salinity_mode", "oxygen_mode", "source_url", "bgc_source_url"]
    rows = []
    catalog = {}
    oxygen_levels = 0
    for profile in profiles:
        coords = profile.get("geolocation", {}).get("coordinates", [None, None])
        lon, lat = number(coords[0]), number(coords[1])
        if lon is None or lat is None:
            continue
        names = profile.get("data_info", [[]])[0]
        positions = {name: i for i, name in enumerate(names)}
        arrays = profile.get("data", [])
        n = max((len(a) for a in arrays if isinstance(a, list)), default=0)
        platform = str(profile.get("_id", "")).split("_")[0]
        source_url = next((source.get("url", "") for source in profile.get("source", [])
                           if source.get("source") and "argo_core" in source["source"]), "")
        bgc_source_url = next((source.get("url", "") for source in profile.get("source", [])
                               if source.get("source") and "argo_bgc" in source["source"]), "")
        units_modes = profile.get("data_info", [[], [], []])[2] if len(profile.get("data_info", [])) > 2 else []
        modes = {name: (units_modes[i][1] if i < len(units_modes) and len(units_modes[i]) > 1 else "")
                 for i, name in enumerate(names)}
        profile_rows = []
        for i in range(n):
            pressure = number(get_at(arrays, positions, "pressure", i))
            pressure_qc = get_at(arrays, positions, "pressure_argoqc", i)
            if pressure is None or not good_qc(pressure_qc):
                continue
            temperature = number(get_at(arrays, positions, "temperature", i))
            temp_qc = get_at(arrays, positions, "temperature_argoqc", i)
            salinity = number(get_at(arrays, positions, "salinity", i))
            sal_qc = get_at(arrays, positions, "salinity_argoqc", i)
            oxygen = number(get_at(arrays, positions, "doxy", i))
            oxy_qc = get_at(arrays, positions, "doxy_argoqc", i)
            if oxygen is not None and good_qc(oxy_qc):
                oxygen_levels += 1
            row = {
                "float_id": platform, "profile_id": profile.get("_id"),
                "cycle_number": profile.get("cycle_number"), "timestamp": profile.get("timestamp"),
                "region": region_name(lon, lat), "latitude": lat, "longitude": lon,
                "depth": round(depth_from_pressure(pressure, lat), 2), "pressure": pressure, "pressure_qc": pressure_qc,
                "temperature": temperature, "temperature_qc": temp_qc,
                "salinity": salinity, "salinity_qc": sal_qc,
                "oxygen": oxygen, "oxygen_qc": oxy_qc,
                "temperature_mode": modes.get("temperature", ""),
                "salinity_mode": modes.get("salinity", ""),
                "oxygen_mode": modes.get("doxy", ""), "source_url": source_url, "bgc_source_url": bgc_source_url,
            }
            rows.append(row)
            profile_rows.append(row)
        if platform:
            old = catalog.get(platform)
            measures = {name for name, key in (("Temperature", "temperature"), ("Salinity", "salinity"), ("Oxygen", "oxygen"))
                        if any(r[key] is not None and r[key + "_qc"] == 1 for r in profile_rows)}
            if old:
                measures.update(x for x in old["measurements"].split("; ") if x)
            latest = profile.get("timestamp", "")[:10]
            newest_profile = old is None or latest >= old["last_observation"]
            catalog[platform] = {
                "float_id": platform,
                "region": region_name(lon, lat) if newest_profile else old["region"],
                "latitude": lat if newest_profile else old["latitude"],
                "longitude": lon if newest_profile else old["longitude"],
                "deployment_date": "",
                "last_observation": max(latest, old["last_observation"] if old else ""),
                "max_depth": max(max((r["depth"] for r in profile_rows), default=0), old["max_depth"] if old else 0),
                "status": "Observed in snapshot", "measurements": "; ".join(sorted(measures)),
            }
    with (DATA_DIR / "observations.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader(); writer.writerows(rows)
    float_fields = ["float_id", "region", "latitude", "longitude", "deployment_date", "last_observation", "max_depth", "status", "measurements"]
    with (DATA_DIR / "floats.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=float_fields); writer.writeheader()
        writer.writerows(sorted(catalog.values(), key=lambda x: x["float_id"]))
    metadata = {
        "dataset_name": "Global Argo GDAC profile snapshot via Argovis API",
        "dataset_type": "observed Argo profiles",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "api_endpoint": "https://argovis-api.colorado.edu/argo",
        "query": query, "profile_count": len(profiles), "float_count": len(catalog),
        "good_pressure_level_count": len(rows), "good_oxygen_level_count": oxygen_levels,
        "quality_policy": "Rows require pressure_argoqc=1; measurements are used in analysis only when their corresponding *_argoqc flag equals 1.",
        "parameter_units": {"temperature": "degree_Celsius", "salinity": "psu", "pressure": "decibar", "doxy": "micromole/kg"},
        "depth_method": "Approximate depth (m) derived from pressure using the UNESCO latitude correction; pressure dbar is retained.",
        "citation": "Argo (2000). Argo float data and metadata from Global Data Assembly Centre (Argo GDAC). SEANOE. https://doi.org/10.17882/42182",
        "acknowledgement": "These data were collected and made freely available by the International Argo Program and the national programs that contribute to it (https://argo.ucsd.edu, https://www.ocean-ops.org). The Argo Program is part of the Global Ocean Observing System.",
        "coverage": "Global bounds across the Atlantic, Pacific, Indian, Southern, and Arctic oceans, subject to available Argo profiles in the selected time window.",
        "note": "A bounded global snapshot, not a live feed. Profile-level source URLs are preserved in observations.csv and the raw API response is archived in argo_profiles.json.",
    }
    (DATA_DIR / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps({"profiles": len(profiles), "floats": len(catalog), "good_pressure_levels": len(rows),
                      "good_oxygen_levels": oxygen_levels, "regions": sorted({r['region'] for r in rows}),
                      "retrieved_at_utc": metadata['retrieved_at_utc']}, indent=2))


if __name__ == "__main__":
    main()
