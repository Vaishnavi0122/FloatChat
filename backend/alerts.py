"""Official NWS tsunami-alert lookup; scope is limited to NWS-covered U.S. areas."""
from datetime import datetime, timezone
import json
import math
import threading
import time
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import Request, urlopen

API = "https://api.weather.gov"
SOURCE = "https://www.tsunami.gov/"
INCOIS = "https://tsunami.incois.gov.in/TEWS/"
DISCLAIMER = ("FloatChat is an ocean-data research and information platform. It is not an official "
              "tsunami-warning system. Follow instructions issued by the relevant official authorities.")
_cache = {}
_lock = threading.Lock()


def _get_json(url):
    req = Request(url, headers={"User-Agent": "FloatChat academic ocean-data platform (local project)",
                                "Accept": "application/geo+json, application/ld+json"})
    with urlopen(req, timeout=8) as response:
        return json.load(response)


def _numbers(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        raise ValueError("Provide latitude and longitude to check official alerts for a location.")
    if not math.isfinite(lat) or not -90 <= lat <= 90 or not math.isfinite(lon) or not -180 <= lon <= 180:
        raise ValueError("Coordinates must be valid decimal degrees (latitude −90…90, longitude −180…180).")
    return lat, lon


def filter_tsunami_alerts(payload):
    features = payload.get("features", []) if isinstance(payload, dict) else []
    found = []
    for feature in features:
        props = feature.get("properties") or {}
        event = str(props.get("event") or "")
        if not any(kind in event.casefold() for kind in ("tsunami warning", "tsunami advisory", "tsunami watch")):
            continue
        found.append({"event_id": props.get("id") or feature.get("id"), "event": event,
                      "headline": props.get("headline"), "description": props.get("description"),
                      "area": props.get("areaDesc"), "sent": props.get("sent"),
                      "effective": props.get("effective"), "expires": props.get("expires"),
                      "severity": props.get("severity"), "source_url": props.get("web") or feature.get("id")})
    return found


def status(lat, lon, force=False):
    lat, lon = _numbers(lat, lon)
    key = (round(lat, 3), round(lon, 3))
    now = time.time()
    with _lock:
        cached = _cache.get(key)
        if not force and cached and now - cached[0] < 30:
            return {**cached[1], "cache": "hit"}
    checked = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    base = {"checked_at": checked, "location": {"latitude": lat, "longitude": lon},
            "authority": "U.S. National Weather Service (NOAA)", "source_url": SOURCE,
            "coverage": "NWS grid-covered locations in the United States and its territories only.",
            "disclaimer": DISCLAIMER, "cache": "miss"}
    try:
        point = _get_json(f"{API}/points/{lat:.4f},{lon:.4f}")
        if not (point.get("properties") or {}).get("forecastOffice"):
            return {**base, "status": "unavailable", "message": "The selected point is outside the NWS warning API coverage. This check says nothing about tsunami warnings from other authorities."}
        payload = _get_json(f"{API}/alerts/active?{urlencode({'point': f'{lat:.4f},{lon:.4f}'})}")
        alerts = filter_tsunami_alerts(payload)
        if alerts:
            result = {**base, "status": "active_official_alert", "alerts": alerts,
                      "message": "Active NWS tsunami alert information was returned for this point. Read the official bulletin and follow local authority instructions."}
        else:
            result = {**base, "status": "no_active_warning_reported", "alerts": [],
                      "message": "No active tsunami warning, advisory, or watch was reported by NWS for this covered point at the check time. This is not an all-clear and does not query authorities outside NWS coverage."}
    except HTTPError as exc:
        result = {**base, "status": "unavailable", "alerts": [],
                  "message": "The NWS alert service could not confirm coverage or status for this point.", "http_status": exc.code}
    except Exception:
        result = {**base, "status": "unavailable", "alerts": [],
                  "message": "The NWS service did not return a usable status. Check the official tsunami source directly; this is not an all-clear."}
    with _lock:
        _cache[key] = (now, result)
        for old, (created, _) in list(_cache.items()):
            if now - created > 30:
                _cache.pop(old, None)
    return result
