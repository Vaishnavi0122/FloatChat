"""Small same-origin JSON API and static file server for the FloatChat demo."""
import json
import os
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from . import alerts, auth, forecasting, query_engine, repository

ROOT = Path(__file__).resolve().parents[1]
VARIABLE_LABELS = {"temperature": "Temperature", "salinity": "Salinity", "oxygen": "Oxygen", "pressure": "Pressure"}


def nearest_per_profile(rows, target, tolerance=50):
    """Keep the closest available level to target for each Argo profile."""
    nearest = {}
    for row in rows:
        distance = abs(row["depth"] - target)
        if distance > tolerance:
            continue
        key = row.get("profile_id") or f"{row['float_id']}:{row['timestamp']}"
        current = nearest.get(key)
        if current is None or distance < abs(current["depth"] - target):
            nearest[key] = row
    return list(nearest.values())


class Handler(BaseHTTPRequestHandler):
    def send_json(self, value, status=200, headers=None):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        origin = os.getenv("FLOATCHAT_CORS_ORIGIN")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
        extra_headers = (headers or {}).items() if isinstance(headers, dict) else (headers or [])
        for name, value in extra_headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def cookie(self, name):
        jar = SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
            return jar[name].value if name in jar else ""
        except Exception:
            return ""

    def cookie_header(self, name, value, max_age):
        secure = "; Secure" if os.getenv("FLOATCHAT_SECURE_COOKIES") == "1" else ""
        return f"{name}={value}; Path=/; Max-Age={max_age}; HttpOnly; SameSite=Lax{secure}"

    def current_user(self):
        return auth.user_for_session(self.cookie("floatchat_session"))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        params = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        try:
            if parsed.path == "/api/forecast/sources":
                return self.send_json(forecasting.source_health())
            if parsed.path in ("/api/forecast/currents", "/api/forecast/waves"):
                kind = "currents" if parsed.path.endswith("currents") else "waves"
                try:
                    return self.send_json(forecasting.get_forecast(kind, params))
                except forecasting.ForecastError as exc:
                    return self.send_json({"error": str(exc), "intent": kind}, 503)
            if parsed.path == "/api/forecast/comparison":
                return self.send_json({"status": "unavailable", "message": "FloatChat does not yet have a compatible, co-located historical current or wave observation series to compare with these model outputs. Argo temperature and salinity profiles are different measurements and are not substituted.", "source": "Argo snapshot and Copernicus Marine forecast products"})
            if parsed.path == "/api/predictions/status":
                try:
                    from . import ml_pipeline
                    return self.send_json(ml_pipeline.status())
                except ImportError:
                    return self.send_json({"status": "unavailable", "message": "Install the optional ML dependencies from requirements-forecasting.txt to load the experimental model registry."})
            if parsed.path == "/api/ml/status":
                try:
                    from . import ml_pipeline
                    return self.send_json(ml_pipeline.status())
                except ImportError:
                    return self.send_json({"status": "unavailable", "message": "Install the optional ML dependencies from requirements-forecasting.txt to load the experimental model registry."})
            if parsed.path == "/api/ml/evaluation":
                try:
                    from . import ml_pipeline
                    return self.send_json(ml_pipeline.evaluation(params.get("kind")))
                except ImportError as exc:
                    return self.send_json({"error": "Install the optional ML dependencies from requirements-forecasting.txt."}, 503)
                except FileNotFoundError as exc:
                    return self.send_json({"error": str(exc)}, 503)
                except ValueError as exc:
                    return self.send_json({"error": str(exc)}, 400)
            if parsed.path == "/api/tsunami":
                try:
                    return self.send_json(alerts.status(params.get("lat"), params.get("lon")))
                except ValueError as exc:
                    return self.send_json({"error": str(exc), "source_url": alerts.SOURCE, "incois_url": alerts.INCOIS}, 400)
            if parsed.path == "/api/auth/status":
                user = self.current_user()
                if user:
                    return self.send_json({"authenticated": True, "email": user["email"], "free_questions": auth.FREE_QUESTIONS})
                guest = auth.guest_token_from_cookie(self.cookie("floatchat_guest"))
                headers = {}
                if not guest:
                    guest, signed = auth.new_guest()
                    headers["Set-Cookie"] = self.cookie_header("floatchat_guest", signed, 365 * 24 * 60 * 60)
                used = auth.guest_count(guest)
                return self.send_json({"authenticated": False, "email": None, "free_questions": auth.FREE_QUESTIONS,
                    "questions_used": used, "remaining": max(0, auth.FREE_QUESTIONS - used)}, headers=headers)
            if parsed.path == "/api/health":
                return self.send_json({"status": "ok", "dataset": repository.source_label(), "observations": repository.metadata()["good_pressure_level_count"], "profiles": repository.metadata()["profile_count"], "floats": repository.metadata()["float_count"]})
            if parsed.path == "/api/floats":
                region, q = params.get("region", "").lower(), params.get("q", "").lower()
                data = [f for f in repository.floats() if (not region or region in f["region"].lower()) and (not q or q in f["float_id"].lower() or q in f["region"].lower())]
                return self.send_json({"data": data, "count": len(data), "source": repository.source_label()})
            if parsed.path == "/api/search":
                term = params.get("q", "").lower()[:100]
                data = [f for f in repository.floats() if not term or term in f["float_id"].lower() or term in f["region"].lower()]
                return self.send_json({"data": data, "count": len(data), "source": repository.source_label()})
            if parsed.path in ("/api/observations", "/api/export"):
                rows = repository.filter_observations(params)
                if parsed.path == "/api/export":
                    import csv, io
                    out = io.StringIO()
                    cols = list(rows[0].keys()) if rows else ["float_id", "timestamp", "region", "latitude", "longitude", "depth", "temperature", "salinity", "oxygen", "pressure"]
                    writer = csv.DictWriter(out, fieldnames=cols); writer.writeheader(); writer.writerows(rows)
                    body = out.getvalue().encode()
                    self.send_response(200); self.send_header("Content-Type", "text/csv; charset=utf-8")
                    self.send_header("Content-Disposition", "attachment; filename=floatchat-observations.csv")
                    self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
                variable = params.get("variable", "temperature")
                limit = min(int(params.get("limit", 2000)), 10000)
                return self.send_json({"data": rows[:limit], "count": len(rows), "stats": repository.stats(rows, variable), "source": repository.source_label()})
            if parsed.path == "/api/analytics":
                rows = repository.observations()
                return self.send_json({"stats": {v: repository.stats(rows, v) for v in VARIABLE_LABELS}, "regions": sorted({r["region"] for r in rows}), "count": len(rows), "source": repository.source_label()})
            if parsed.path == "/api/safety":
                region = params.get("region", "Arabian Sea")
                rows = repository.filter_observations({"region": region})
                surface = [r for r in rows if 80 <= r["depth"] <= 120]
                deep = [r for r in rows if 950 <= r["depth"] <= 1050]
                def mean(group, key):
                    values = [r[key] for r in group if r.get(key) is not None]
                    return round(sum(values) / len(values), 2) if values else None
                return self.send_json({"region": region, "temperature": mean(surface, "temperature"),
                    "salinity": mean(surface, "salinity"), "oxygen": mean(deep, "oxygen"),
                    "latest": max((r["timestamp"] for r in rows), default=None),
                    "flagged": any(r["oxygen"] is not None and r["oxygen"] < 80 for r in rows),
                    "source": repository.source_label()})
            if parsed.path == "/api/alerts":
                rows = repository.observations()
                alerts = [{**r, "variable": "oxygen", "value": r["oxygen"], "severity": "Review"} for r in rows if r["oxygen"] is not None and r["oxygen"] < 80]
                return self.send_json({"data": alerts, "threshold": "Illustrative review threshold: oxygen < 80 µmol/kg; not a validated warning threshold.", "source": repository.source_label()})
            return self.static(parsed.path)
        except (ValueError, OSError, KeyError) as exc:
            return self.send_json({"error": f"Could not process request: {exc}"}, 400)

    def do_POST(self):
        path = urlparse(self.path).path
        if path in ("/api/auth/signup", "/api/auth/login", "/api/auth/logout"):
            return self.handle_auth_post(path)
        if path in ("/api/ml/predict/current", "/api/ml/predict/waves"):
            try:
                from . import ml_pipeline
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                result = ml_pipeline.predict_current(body) if path.endswith("current") else ml_pipeline.predict_wave(body)
                return self.send_json(result)
            except (ValueError, FileNotFoundError) as exc:
                return self.send_json({"error": str(exc)}, 400 if isinstance(exc, ValueError) else 503)
            except (TypeError, json.JSONDecodeError) as exc:
                return self.send_json({"error": f"Invalid JSON request: {exc}"}, 400)
            except ImportError:
                return self.send_json({"error": "Install the optional ML dependencies from requirements-forecasting.txt."}, 503)
        if path != "/api/chat":
            return self.send_json({"error": "Endpoint not found"}, 404)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            query = str(body.get("query", ""))[:500].strip()
            if len(query) < 3:
                return self.send_json({"error": "Enter a question with at least 3 characters."}, 400)
            parsed = query_engine.parse_query(query)
            if parsed["intent"] in ("currents", "waves") and (parsed["latitude"] is None or parsed["longitude"] is None):
                return self.send_json({"intent": parsed["intent"], "query": parsed, "data": [], "answer": "Please include a specific location as latitude and longitude, for example: ‘Forecast ocean current speed at latitude 12.5 longitude 72.8 for the next 24 hours.’ The app will request model output for that point; it will not guess a location."})
            if parsed["intent"] == "tsunami" and (parsed["latitude"] is None or parsed["longitude"] is None):
                return self.send_json({"intent": "tsunami", "query": parsed, "data": [], "answer": "To check an official status, specify latitude and longitude. FloatChat can query NOAA/NWS alerts only inside its U.S. grid coverage. For Indian Ocean bulletins, consult INCOIS directly. Missing status is not an all-clear."})
            guest = None
            response_headers = {}
            if not self.current_user():
                guest = auth.guest_token_from_cookie(self.cookie("floatchat_guest"))
                if not guest:
                    guest, signed = auth.new_guest()
                    response_headers["Set-Cookie"] = self.cookie_header("floatchat_guest", signed, 365 * 24 * 60 * 60)
                used = auth.consume_guest_question(guest)
                if used is None:
                    return self.send_json({"error": "You’ve used all 5 free questions. Log in or create an account to continue.",
                        "login_required": True, "remaining": 0}, 402, response_headers)
            if parsed["intent"] in ("currents", "waves"):
                try:
                    result = forecasting.get_forecast(parsed["intent"], {
                        "latitude": parsed["latitude"], "longitude": parsed["longitude"],
                        "depth_m": parsed["depth"] or 0,
                        "horizon_hours": parsed["horizon_hours"], "start_time": parsed["start_time"],
                    })
                    result["query"] = parsed
                    result["answer"] = f"Retrieved {len(result['data'])} {parsed['intent']} forecast time steps from Copernicus Marine at the nearest ocean grid point. Values are model output, not direct observations."
                    return self.send_json(result, headers=response_headers)
                except forecasting.ForecastError as exc:
                    return self.send_json({"error": str(exc), "intent": parsed["intent"], "query": parsed}, 503, response_headers)
            if parsed["intent"] == "tsunami":
                try:
                    status = alerts.status(parsed["latitude"], parsed["longitude"])
                    return self.send_json({"intent": "tsunami", "query": parsed, "alert": status,
                        "answer": status["message"], "data": [], "source": status["authority"], "timestamp": status["checked_at"]}, headers=response_headers)
                except ValueError as exc:
                    return self.send_json({"error": str(exc), "intent": "tsunami"}, 400, response_headers)
            if parsed["intent"] == "predictions":
                try:
                    from . import ml_pipeline
                    model_status = ml_pipeline.status()
                except ImportError:
                    model_status = {"status": "unavailable", "message": "Optional ML dependencies are not installed."}
                answer = ("Experimental current and wave models have chronological evaluation reports. Open ML predictions to review the held-out metrics and required issue-time inputs. These research models are not operational." if model_status["status"] == "evaluated" else model_status.get("message", "No evaluated ML models are available."))
                return self.send_json({"intent": "predictions", "query": parsed, "data": [], "answer": answer,
                    "source": "FloatChat model registry", "model_status": model_status}, headers=response_headers)
            params = {"region": "" if len(parsed["regions"]) > 1 else parsed["region"] or "", "float_id": parsed["float_id"] or ""}
            rows = repository.filter_observations(params)
            var = parsed["variable"]
            available = [r for r in rows if r[var] is not None]
            if parsed["depth"] is not None:
                if parsed["depth_mode"] == "below":
                    available = [r for r in available if r["depth"] >= parsed["depth"]]
                elif parsed["depth_mode"] == "above":
                    available = [r for r in available if r["depth"] <= parsed["depth"]]
                else:
                    available = nearest_per_profile(available, parsed["depth"])
            if parsed["intent"] == "anomaly_review" and var == "oxygen":
                available = [r for r in available if r[var] < 80]
            available.sort(key=lambda r: (r["float_id"], r["depth"]))
            if not available:
                return self.send_json({"query": parsed, "answer": "No matching Argo observations were found in this snapshot. Try another region or depth.", "data": [], "stats": {"count": 0}, "source": repository.source_label()}, headers=response_headers)
            stats = repository.stats(available, var)
            word = VARIABLE_LABELS[var].lower()
            answer = f"The selected Argo snapshot contains {stats['count']} {word} observations"
            answer += f" for {parsed['region']}" if parsed["region"] else " across the selected Argo snapshot"
            answer += f", ranging from {stats['min']} to {stats['max']} {parsed['unit']}."
            if parsed["depth"] is not None and parsed["depth_mode"] in ("at", "near"):
                if available:
                    value = round(sum(r[var] for r in available) / len(available), 2)
                    answer = f"At approximately {parsed['depth']} m, the observed mean {word} is {value} {parsed['unit']} across {len(available)} matching profiles."
            groups = {}
            if parsed["intent"] == "comparison":
                for region_name in parsed["regions"]:
                    group = [r for r in available if r["region"] == region_name]
                    groups[region_name] = repository.stats(group, var)
                if groups:
                    details = "; ".join(f"{name}: mean {val.get('mean', '—')} {parsed['unit']} ({val.get('count', 0)} values)" for name, val in groups.items())
                    answer = f"Argo snapshot comparison for {word}: {details}."
            if parsed["intent"] == "anomaly_review":
                answer = f"Found {len(available)} Argo oxygen records below the illustrative 80 µmol/kg review threshold. These are candidates for review, not validated alerts."
            return self.send_json({"query": parsed, "answer": answer, "data": available[::max(1, (len(available) + 4999) // 5000)], "stats": stats, "groups": groups, "source": repository.source_label(), "timestamp": max(r["timestamp"] for r in available), "note": "Observed Argo profile subset retrieved through Argovis; this is a dated snapshot, not a live feed."}, headers=response_headers)
        except (ValueError, TypeError) as exc:
            return self.send_json({"error": f"Invalid request body: {exc}"}, 400)

    def handle_auth_post(self, path):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if path == "/api/auth/logout":
                auth.delete_session(self.cookie("floatchat_session"))
                guest, signed = auth.new_guest()
                return self.send_json({"authenticated": False, "email": None, "free_questions": auth.FREE_QUESTIONS,
                    "questions_used": 0, "remaining": auth.FREE_QUESTIONS}, headers=[
                    ("Set-Cookie", self.cookie_header("floatchat_session", "", 0)),
                    ("Set-Cookie", self.cookie_header("floatchat_guest", signed, 365 * 24 * 60 * 60)),
                ])
            email, password = str(body.get("email", "")), str(body.get("password", ""))
            if len(email) > 254 or len(password) > 256:
                return self.send_json({"error": "Email or password is too long."}, 400)
            if path == "/api/auth/signup":
                user = auth.create_user(email, password)
            else:
                user = auth.verify_user(email, password)
                if not user:
                    return self.send_json({"error": "Email or password is incorrect."}, 401)
            session = auth.create_session(user["id"])
            return self.send_json({"authenticated": True, "email": user["email"], "free_questions": auth.FREE_QUESTIONS}, headers=[
                ("Set-Cookie", self.cookie_header("floatchat_session", session, auth.SESSION_SECONDS)),
                ("Set-Cookie", self.cookie_header("floatchat_guest", "", 0)),
            ])
        except ValueError as exc:
            return self.send_json({"error": str(exc)}, 400)
        except (json.JSONDecodeError, TypeError) as exc:
            return self.send_json({"error": f"Invalid account request: {exc}"}, 400)

    def static(self, path):
        if path in {"/dashboard", "/ask", "/map", "/floats", "/explorer", "/analytics", "/alerts", "/safety", "/currents", "/waves", "/comparison", "/tsunami", "/predictions", "/sources", "/saved", "/learn", "/about"} or path.startswith("/floats/"):
            path = "/"
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (ROOT / rel).resolve()
        if ROOT.resolve() not in target.parents and target != ROOT.resolve():
            return self.send_json({"error": "Not found"}, 404)
        if not target.is_file():
            return self.send_json({"error": "Not found"}, 404)
        content_type = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}.get(target.suffix, "application/octet-stream")
        body = target.read_bytes(); self.send_response(200)
        self.send_header("Content-Type", content_type + "; charset=utf-8"); self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)


def main():
    host, port = os.getenv("FLOATCHAT_HOST", "127.0.0.1"), int(os.getenv("FLOATCHAT_PORT", "8000"))
    print(f"FloatChat running at http://{host}:{port}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
