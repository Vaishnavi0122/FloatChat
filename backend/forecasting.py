"""Opt-in, data-backed Copernicus Marine forecasts for FloatChat.

All numerical forecast values come from Copernicus Marine Toolbox subsets. If
the Toolbox, credentials, or source data are unavailable, callers receive an
explicit unavailable/error response; this module never synthesizes values.
"""
from datetime import datetime, timedelta, timezone
from functools import wraps
import importlib.util
import math
import threading
import time

COPERNICUS_MARINE = "https://data.marine.copernicus.eu/"
PRODUCTS = {
    "currents": {
        "product": "GLOBAL_ANALYSISFORECAST_PHY_001_024",
        "dataset": "cmems_mod_glo_phy-cur_anfc_0.083deg_PT6H-i",
        "variables": ["uo", "vo"],
    },
    "waves": {
        "product": "GLOBAL_ANALYSISFORECAST_WAV_001_027",
        "dataset": "cmems_mod_glo_wav_anfc_0.083deg_PT3H-i",
        "variables": ["VHM0", "VMDR", "VTPK"],
    },
}
_CACHE = {}
_CACHE_LOCK = threading.Lock()
_CACHE_SECONDS = 600
_REQUEST_SLOTS = threading.BoundedSemaphore(2)


class ForecastError(ValueError):
    pass


def validate_request(params, kind):
    if kind not in PRODUCTS:
        raise ForecastError("Unknown forecast type.")
    try:
        lat, lon = float(params.get("latitude")), float(params.get("longitude"))
    except (TypeError, ValueError):
        raise ForecastError("Enter latitude and longitude as numbers.")
    if not math.isfinite(lat) or not -90 <= lat <= 90:
        raise ForecastError("Latitude must be between -90 and 90 degrees.")
    if not math.isfinite(lon) or not -180 <= lon <= 180:
        raise ForecastError("Longitude must be between -180 and 180 degrees.")
    try:
        horizon = int(params.get("horizon_hours", 24))
    except (TypeError, ValueError):
        raise ForecastError("Forecast horizon must be a whole number of hours.")
    max_horizon = 240
    if not 1 <= horizon <= max_horizon:
        raise ForecastError("Choose a forecast horizon between 1 and 240 hours (10 days).")
    start_text = str(params.get("start_time", "")).strip()
    if not start_text:
        start = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    else:
        try:
            start = datetime.fromisoformat(start_text.replace("Z", "+00:00"))
        except ValueError:
            raise ForecastError("Enter a valid ISO-8601 forecast start time.")
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        start = start.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if start < now - timedelta(days=1) or start > now + timedelta(days=10):
        raise ForecastError("Select a start time from the past 24 hours through the next 10 days; actual source coverage can be shorter.")
    depth = 0.0
    if kind == "currents":
        try:
            depth = float(params.get("depth_m", 0))
        except (TypeError, ValueError):
            raise ForecastError("Depth must be a number in metres.")
        if not math.isfinite(depth) or not 0 <= depth <= 5000:
            raise ForecastError("Depth must be between 0 and 5000 metres for this product.")
    end = start + timedelta(hours=horizon)
    if end > now + timedelta(days=10):
        raise ForecastError("The selected period extends beyond the product's 10-day forecast horizon. Move the start time earlier or shorten the request.")
    return {"latitude": lat, "longitude": lon, "depth_m": depth, "horizon_hours": horizon,
            "start": start, "end": end}


def _cli_subset(kind, request):
    if importlib.util.find_spec("copernicusmarine") is None:
        raise ForecastError("Forecast retrieval is unavailable: install the optional Copernicus Marine Toolbox (see README).")
    import copernicusmarine
    spec = PRODUCTS[kind]
    from tempfile import TemporaryDirectory
    from pathlib import Path
    with TemporaryDirectory(prefix="floatchat-cmems-", ignore_cleanup_errors=True) as folder:
        try:
            copernicusmarine.subset(
                dataset_id=spec["dataset"], variables=spec["variables"],
                minimum_longitude=request["longitude"] - 0.05,
                maximum_longitude=request["longitude"] + 0.05,
                minimum_latitude=max(-90, request["latitude"] - 0.05),
                maximum_latitude=min(90, request["latitude"] + 0.05),
                start_datetime=request["start"].strftime("%Y-%m-%dT%H:%M:%S"),
                end_datetime=request["end"].strftime("%Y-%m-%dT%H:%M:%S"),
                # Current products use discrete vertical levels. Request the
                # small location/time subset across depths, then choose the
                # nearest available level in _normalise_dataset. Asking the
                # service for exactly 0 m fails because its shallowest level
                # is below the surface (about 0.494 m in this product).
                output_directory=folder, output_filename="floatchat_subset", force_download=True,
            )
        except Exception as exc:
            # Preserve a useful configuration hint without exposing credentials or local paths.
            message = (str(exc).strip() or type(exc).__name__).splitlines()[0][:240]
            if "auth" in message.lower() or "credential" in message.lower() or "401" in message:
                raise ForecastError("Copernicus Marine rejected access. Configure a valid account with `copernicusmarine login`, then retry.")
            raise ForecastError(f"Copernicus Marine subset request failed: {message}")
        files = sorted(Path(folder).glob("*.nc"))
        if not files:
            raise ForecastError("Copernicus Marine returned no NetCDF subset for that location and time. Check forecast coverage and retry.")
        try:
            import xarray as xr
        except ImportError:
            raise ForecastError("Forecast files were retrieved, but xarray is not installed. Install the optional forecasting dependencies.")
        try:
            with xr.open_dataset(files[0]) as ds:
                return _normalise_dataset(ds, kind, request)
        except ForecastError:
            raise
        except Exception as exc:
            raise ForecastError(f"Could not read Copernicus Marine forecast data: {str(exc).splitlines()[0][:180]}")


def _coordinate(ds, candidates):
    for name in candidates:
        if name in ds.coords:
            return name
    return None


def _normalise_dataset(ds, kind, request):
    lat_key, lon_key = _coordinate(ds, ("latitude", "lat")), _coordinate(ds, ("longitude", "lon"))
    time_key = _coordinate(ds, ("time", "valid_time"))
    if not lat_key or not lon_key or not time_key:
        raise ForecastError("Forecast subset is missing expected latitude, longitude, or valid-time coordinates.")
    lon = request["longitude"]
    lon_values = ds[lon_key].values
    try:
        if float(lon_values.min()) >= 0 and lon < 0:
            lon += 360
    except (TypeError, ValueError):
        pass
    point = ds.sel({lat_key: request["latitude"], lon_key: lon}, method="nearest")
    selected_lat = float(point[lat_key].values)
    selected_lon = float(point[lon_key].values)
    if selected_lon > 180:
        selected_lon -= 360
    selected_depth = None
    if kind == "currents":
        depth_key = _coordinate(point, ("depth", "deptht", "lev"))
        if depth_key:
            point = point.sel({depth_key: request["depth_m"]}, method="nearest")
            selected_depth = float(point[depth_key].values)
    expected = {"currents": ("uo", "vo"), "waves": ("VHM0", "VMDR", "VTPK")}[kind]
    missing = [name for name in expected if name not in point.data_vars]
    if missing:
        raise ForecastError("Forecast subset did not contain expected fields: " + ", ".join(missing))
    timestamps = point[time_key].values
    initialization_time = None
    for source in (point.coords, point.attrs, ds.attrs):
        for name in ("forecast_reference_time", "forecast_reference_date", "initialization_time", "analysis_time"):
            raw_init = source.get(name) if hasattr(source, "get") else None
            if raw_init is not None:
                try:
                    if hasattr(raw_init, "values"):
                        raw_init = raw_init.values
                    if hasattr(raw_init, "astype"):
                        raw_init = raw_init.astype("datetime64[ms]").astype(datetime)
                    elif not isinstance(raw_init, datetime):
                        raw_init = datetime.fromisoformat(str(raw_init).replace("Z", "+00:00"))
                    if raw_init.tzinfo is None:
                        raw_init = raw_init.replace(tzinfo=timezone.utc)
                    initialization_time = raw_init.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                    break
                except (ValueError, TypeError, OverflowError):
                    continue
        if initialization_time:
            break
    values = {key: point[key].values for key in expected}
    rows = []
    for index, raw_time in enumerate(timestamps):
        valid = raw_time.astype("datetime64[ms]").astype(datetime).replace(tzinfo=timezone.utc)
        if valid < request["start"] - timedelta(hours=1) or valid > request["end"] + timedelta(hours=1):
            continue
        row = {"valid_time": valid.isoformat().replace("+00:00", "Z")}
        for key, arr in values.items():
            try:
                val = float(arr[index])
                row[key] = val if math.isfinite(val) and abs(val) < 1e20 else None
            except (TypeError, ValueError, IndexError):
                row[key] = None
        if kind == "currents":
            u, v = row.get("uo"), row.get("vo")
            if u is not None and v is not None:
                row["speed_m_s"], row["direction_toward_deg"] = current_speed_direction(u, v)
            else:
                row.update(speed_m_s=None, direction_toward_deg=None)
        rows.append(row)
    if not rows or all(all(v is None for k, v in r.items() if k != "valid_time") for r in rows):
        raise ForecastError("No valid forecast values were returned at the selected grid point. It may be land or outside current model coverage.")
    spec = PRODUCTS[kind]
    retrieved = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return {"intent": kind, "data": rows, "source": "Copernicus Marine Service",
            "product_id": spec["product"], "dataset_id": spec["dataset"],
            "location": {"requested_latitude": request["latitude"], "requested_longitude": request["longitude"],
                         "grid_latitude": selected_lat, "grid_longitude": selected_lon},
            "depth_m": selected_depth, "requested_depth_m": request["depth_m"] if kind == "currents" else None,
            "forecast_initialization_time": initialization_time,
            "initialization_note": ("Initialization time supplied in the source dataset." if initialization_time else
                                    "The downloaded subset does not expose a forecast-run initialization timestamp; valid times are shown individually."),
            "valid_time_start": rows[0]["valid_time"], "valid_time_end": rows[-1]["valid_time"],
            "retrieved_at": retrieved, "horizon_hours": request["horizon_hours"],
            "model_version": (ds.attrs.get("model") or ds.attrs.get("model_version") or None),
            "uncertainty": None,
            "uncertainty_note": "The requested product subset does not provide a calibrated pointwise uncertainty estimate through this interface.",
            "units": {"current_velocity": "m/s", "wave_height": "m", "wave_period": "s", "direction": "degrees"},
            "direction_convention": "Current direction is a bearing clockwise from true north toward which the flow goes; mean wave direction is the product's direction FROM convention.",
            "note": "Numerical forecast model output, not a direct observation. Spatial values use the nearest ocean grid point."}


def current_speed_direction(eastward, northward):
    """Return speed and bearing clockwise from north toward which flow goes."""
    speed = math.hypot(eastward, northward)
    direction_toward = math.degrees(math.atan2(eastward, northward)) % 360 if speed else None
    return speed, direction_toward


def get_forecast(kind, params):
    request = validate_request(params, kind)
    key = (kind, request["latitude"], request["longitude"], request["depth_m"],
           request["start"].isoformat(), request["horizon_hours"])
    now = time.time()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and now - entry[0] < _CACHE_SECONDS:
            return {**entry[1], "cache": "hit"}
    if not _REQUEST_SLOTS.acquire(blocking=False):
        raise ForecastError("The forecast service is handling its maximum number of simultaneous requests. Please retry shortly.")
    try:
        result = _cli_subset(kind, request)
    finally:
        _REQUEST_SLOTS.release()
    result["cache"] = "miss"
    with _CACHE_LOCK:
        _CACHE[key] = (now, result)
        for old_key, (created, _) in list(_CACHE.items()):
            if now - created > _CACHE_SECONDS:
                _CACHE.pop(old_key, None)
        while len(_CACHE) > 64:
            _CACHE.pop(next(iter(_CACHE)))
    return result


def source_health():
    configured = importlib.util.find_spec("copernicusmarine") is not None
    return {"available": configured, "status": "toolbox-installed" if configured else "toolbox-not-installed",
            "message": "Copernicus Marine Toolbox detected. Configure account credentials once with `copernicusmarine login`; saved credentials are reused, while validity and product coverage are checked for each forecast request." if configured else "Install the optional Copernicus Marine Toolbox and configure account credentials to retrieve forecasts.",
            "sources": {key: {"product_id": value["product"], "dataset_id": value["dataset"]} for key, value in PRODUCTS.items()}}
