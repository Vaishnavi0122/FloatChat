"""Explainable, rule-based intent and filter extraction for the demo."""
import re
from datetime import datetime, timezone

VARIABLES = {
    "temperature": ("temperature", "°C"), "salinity": ("salinity", "PSU"),
    "oxygen": ("oxygen", "µmol/kg"), "pressure": ("pressure", "dbar"),
}
REGIONS = ["Arabian Sea", "Bay of Bengal", "Indian Ocean", "Atlantic Ocean", "Pacific Ocean", "Southern Ocean", "Arctic Ocean"]


def parse_query(query: str) -> dict:
    text = query.strip()
    low = text.lower()
    var = next((key for key in VARIABLES if key in low), "temperature")
    found_regions = [name for name in REGIONS if name.lower() in low]
    region = found_regions[0] if found_regions else None
    depth_match = re.search(r"(?:at|below|above|near|around|under)\s+(\d{1,4})\s*(?:m|meters?)?\b", low)
    depth = int(depth_match.group(1)) if depth_match else None
    depth_mode = (depth_match.group(0).split()[0] if depth_match else None)
    if depth_mode == "under":
        depth_mode = "below"
    if depth_mode == "around":
        depth_mode = "near"
    float_match = re.search(r"\b(\d{7})\b", text)
    compare = any(word in low for word in ("compare", "versus", " vs "))
    trend = any(word in low for word in ("trend", "change with depth", "profile", "variation"))
    anomaly = any(word in low for word in ("unusual", "anomal", "low oxygen"))
    lat_match = re.search(r"\blat(?:itude)?\s*[:=]?\s*(-?\d{1,2}(?:\.\d+)?)\s*°?\s*([NS])?", low)
    lon_match = re.search(r"\blon(?:gitude)?\s*[:=]?\s*(-?\d{1,3}(?:\.\d+)?)\s*°?\s*([EW])?", low)
    latitude = (abs(float(lat_match.group(1))) * (-1 if lat_match.group(2) == "s" else 1)) if lat_match and lat_match.group(2) else (float(lat_match.group(1)) if lat_match else None)
    longitude = (abs(float(lon_match.group(1))) * (-1 if lon_match.group(2) == "w" else 1)) if lon_match and lon_match.group(2) else (float(lon_match.group(1)) if lon_match else None)
    if latitude is None or longitude is None:
        # Require an explicit coordinate separator. ISO dates use hyphens and
        # must never be mistaken for latitude/longitude pairs.
        pair = re.search(r"\b(?:at\s+)?(-?\d{1,2}(?:\.\d+)?)\s*[,/]\s*(-?\d{1,3}(?:\.\d+)?)\b", low)
        if pair:
            latitude, longitude = float(pair.group(1)), float(pair.group(2))
    horizon_match = re.search(r"(?:next|over|for)\s+(\d{1,3})\s*(hours?|hrs?|days?)\b|\b(\d{1,3})\s*(hours?|hrs?|days?)\s+(?:forecast|ahead)\b", low)
    if horizon_match:
        number = int(horizon_match.group(1) or horizon_match.group(3))
        unit = (horizon_match.group(2) or horizon_match.group(4)).lower()
        horizon_hours = number * (24 if unit.startswith("d") else 1)
    else:
        horizon_hours = 24
    date_match = re.search(r"\b(20\d{2}-\d{2}-\d{2}(?:t\d{2}:\d{2})?)\b", low)
    start_time = date_match.group(1).upper() if date_match else None
    is_tsunami = any(word in low for word in ("tsunami", "tidal wave")) and any(word in low for word in ("warning", "advisory", "watch", "alert", "status", "active"))
    is_wave_forecast = any(word in low for word in ("wave", "swell")) and any(word in low for word in ("forecast", "predict", "next", "tomorrow", "hours", "days"))
    is_current_forecast = any(term in low for term in ("current speed", "current velocity", "ocean current", "surface drift")) and any(word in low for word in ("forecast", "predict", "next", "tomorrow", "hours", "days"))
    is_ml = any(term in low for term in ("machine learning", "ml model", "experimental model", "validated model", "prediction model")) or ("predict" in low and not is_wave_forecast and not is_current_forecast) or ("forecast" in low and var in ("temperature", "salinity") and not is_wave_forecast)
    intent = "tsunami" if is_tsunami else "waves" if is_wave_forecast else "currents" if is_current_forecast else "predictions" if is_ml else "comparison" if compare else "anomaly_review" if anomaly else "trend" if trend else "lookup"
    return {"query": text, "variable": var, "unit": VARIABLES[var][1], "region": region, "regions": found_regions,
            "depth": depth, "depth_mode": depth_mode if depth is not None else None,
            "float_id": float_match.group(1) if float_match else None,
            "latitude": latitude, "longitude": longitude, "start_time": start_time, "horizon_hours": horizon_hours,
            "intent": intent,
            "visualization": "forecast" if intent in ("currents", "waves") else "official alert status" if intent == "tsunami" else "experimental model status" if intent == "predictions" else "comparison" if compare else "profile" if trend or depth is None else "depth lookup"}
