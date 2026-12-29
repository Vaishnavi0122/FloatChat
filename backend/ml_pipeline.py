"""Time-safe ML experiments and inference for FloatChat current and wave tasks."""
import csv
import gzip
import json
import math
import random
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression

ROOT = Path(__file__).resolve().parents[1]
ML_DATA = ROOT / "data" / "ml"
MODEL_DIR = ROOT / "models" / "ml"
REPORT_DIR = ROOT / "reports" / "ml"
CURRENT_HORIZONS = (6, 12, 24)
MAX_TRAIN_SAMPLES = 50_000
MODEL_VERSION = "floatchat-ml-v1"


def _time(value):
    if isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)


def _time_features(value):
    stamp = _time(value)
    phase = 2 * math.pi * (stamp.timetuple().tm_yday - 1) / (366 if stamp.year % 4 == 0 else 365)
    return [math.sin(phase), math.cos(phase)]


def _geo_features(lat, lon):
    return [float(lat), math.sin(math.radians(float(lon))), math.cos(math.radians(float(lon)))]


def current_features(timestamp, latitude, longitude, u_ms, v_ms):
    return np.asarray([*_geo_features(latitude, longitude), *_time_features(timestamp), float(u_ms), float(v_ms)], dtype=float)


def wave_features(timestamp, latitude, longitude, swh_m):
    return np.asarray([*_geo_features(latitude, longitude), *_time_features(timestamp), float(swh_m)], dtype=float)


def regression_metrics(observed, predicted):
    observed, predicted = np.asarray(observed, dtype=float), np.asarray(predicted, dtype=float)
    valid = np.isfinite(observed) & np.isfinite(predicted)
    observed, predicted = observed[valid], predicted[valid]
    if not len(observed):
        return {"count": 0, "mae": None, "rmse": None, "bias": None, "r2": None}
    residual = predicted - observed
    denominator = float(np.sum((observed - observed.mean()) ** 2))
    r2 = 1.0 - float(np.dot(residual, residual)) / denominator if denominator > 0 else None
    return {"count": int(len(observed)), "mae": float(np.mean(np.abs(residual))),
            "rmse": float(np.sqrt(np.mean(residual ** 2))), "bias": float(np.mean(residual)),
            "r2": float(r2) if r2 is not None else None}


def direction_degrees(u, v):
    """Bearing clockwise from true north toward which the vector points."""
    return np.mod(np.degrees(np.arctan2(np.asarray(u), np.asarray(v))), 360.0)


def vector_metrics(observed, predicted):
    observed, predicted = np.asarray(observed, dtype=float), np.asarray(predicted, dtype=float)
    output = {
        "eastward_velocity": regression_metrics(observed[:, 0], predicted[:, 0]),
        "northward_velocity": regression_metrics(observed[:, 1], predicted[:, 1]),
    }
    obs_speed = np.hypot(observed[:, 0], observed[:, 1])
    pred_speed = np.hypot(predicted[:, 0], predicted[:, 1])
    output["speed"] = regression_metrics(obs_speed, pred_speed)
    usable = np.isfinite(obs_speed) & np.isfinite(pred_speed) & (obs_speed >= 0.05)
    if usable.any():
        delta = np.abs(direction_degrees(predicted[usable, 0], predicted[usable, 1]) - direction_degrees(observed[usable, 0], observed[usable, 1]))
        delta = np.minimum(delta, 360 - delta)
        output["direction"] = {"count": int(usable.sum()), "mae": float(delta.mean()), "unit": "degrees", "calm_speed_cutoff_m_s": 0.05}
    else:
        output["direction"] = {"count": 0, "mae": None, "unit": "degrees", "calm_speed_cutoff_m_s": 0.05}
    return output


def time_split(stamp, train_end, validation_end):
    """Assign each example by issue time; valid times never move samples backward."""
    day = _time(stamp).date()
    train_end, validation_end = date.fromisoformat(train_end), date.fromisoformat(validation_end)
    if day <= train_end:
        return "train"
    if day <= validation_end:
        return "validation"
    return "test"


def split_indices(issue_times, train_end, validation_end):
    groups = {name: [] for name in ("train", "validation", "test")}
    for index, stamp in enumerate(issue_times):
        groups[time_split(stamp, train_end, validation_end)].append(index)
    return {name: np.asarray(indexes, dtype=int) for name, indexes in groups.items()}


def _append_group(groups, name, x, y, times, rng, train_seen, cap=MAX_TRAIN_SAMPLES):
    if not len(x):
        return
    if name == "train":
        # Keep a deterministic reservoir sample of train examples while retaining
        # every validation and test example for their reported metrics.
        for row_x, row_y, stamp in zip(x, y, times):
            train_seen[0] += 1
            if len(groups[name][0]) < cap:
                groups[name][0].append(row_x.copy()); groups[name][1].append(row_y.copy()); groups[name][2].append(stamp)
            else:
                j = rng.randrange(train_seen[0])
                if j < cap:
                    groups[name][0][j] = row_x.copy(); groups[name][1][j] = row_y.copy(); groups[name][2][j] = stamp
    else:
        groups[name][0].extend(x)
        groups[name][1].extend(y)
        groups[name][2].extend(times)


def load_current_examples(horizon_hours, train_end="2021-12-31", validation_end="2022-12-31", cap=MAX_TRAIN_SAMPLES):
    if horizon_hours not in CURRENT_HORIZONS:
        raise ValueError(f"Current horizon must be one of {CURRENT_HORIZONS} hours.")
    paths = sorted((ML_DATA / "raw" / "currents").glob("*.csv.gz"))
    if not paths:
        raise FileNotFoundError("NOAA drifter files are missing. Run python -m backend.ml_data first.")
    groups = {name: ([], [], []) for name in ("train", "validation", "test")}
    rng, train_seen = random.Random(51931 + horizon_hours), [0]
    step = horizon_hours // 6
    for path in paths:
        by_id = {}
        with gzip.open(path, "rt", newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            next(reader, None)  # NOAA units row
            for row in reader:
                try:
                    stamp = _time(row["time"])
                    values = (float(row["latitude"]), float(row["longitude"]), float(row["ve"]), float(row["vn"]))
                except (ValueError, TypeError, KeyError):
                    continue
                if not all(math.isfinite(v) for v in values):
                    continue
                lat, lon, u, v = values
                if not (-90 <= lat <= 90 and -180 <= lon <= 180 and abs(u) <= 5 and abs(v) <= 5):
                    continue
                by_id.setdefault(row["ID"], []).append((stamp, lat, lon, u, v))
        for trajectory in by_id.values():
            trajectory.sort(key=lambda r: r[0])
            if len(trajectory) <= step:
                continue
            stamps = [r[0] for r in trajectory]
            x_rows, y_rows, issue = [], [], []
            for i in range(len(trajectory) - step):
                future = trajectory[i + step]
                if future[0] - trajectory[i][0] != timedelta(hours=horizon_hours):
                    continue
                now = trajectory[i]
                if time_split(now[0], train_end, validation_end) != time_split(future[0], train_end, validation_end):
                    continue
                x_rows.append(current_features(now[0], now[1], now[2], now[3], now[4]))
                y_rows.append([future[3], future[4]])
                issue.append(now[0].isoformat().replace("+00:00", "Z"))
            if not x_rows:
                continue
            x, y = np.asarray(x_rows), np.asarray(y_rows)
            indexes = split_indices(issue, train_end, validation_end)
            for name, idx in indexes.items():
                _append_group(groups, name, x[idx], y[idx], [issue[i] for i in idx], rng, train_seen, cap)
    out = {}
    for name, (xs, ys, ts) in groups.items():
        out[name] = {"x": np.asarray(xs, dtype=float), "y": np.asarray(ys, dtype=float), "times": ts,
                     "sample_count": train_seen[0] if name == "train" else len(ys)}
    out["source_train_candidates"] = train_seen[0]
    return out


def load_current_examples_all(train_end="2021-12-31", validation_end="2022-12-31", cap=MAX_TRAIN_SAMPLES):
    """Parse the NOAA files once and assemble every evaluated horizon together."""
    paths = sorted((ML_DATA / "raw" / "currents").glob("*.csv.gz"))
    if not paths:
        raise FileNotFoundError("NOAA drifter files are missing. Run python -m backend.ml_data first.")
    groups = {h: {name: ([], [], []) for name in ("train", "validation", "test")} for h in CURRENT_HORIZONS}
    rng = {h: random.Random(51931 + h) for h in CURRENT_HORIZONS}
    seen = {h: [0] for h in CURRENT_HORIZONS}
    steps = {h: h // 6 for h in CURRENT_HORIZONS}
    for path_index, path in enumerate(paths, start=1):
        if path_index == 1 or path_index % 20 == 0 or path_index == len(paths):
            print(f"Reading NOAA file {path_index}/{len(paths)}: {path.name}", flush=True)
        by_id = {}
        with gzip.open(path, "rt", newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            next(reader, None)  # NOAA units row
            for row in reader:
                try:
                    stamp = _time(row["time"])
                    lat, lon, u, v = map(float, (row["latitude"], row["longitude"], row["ve"], row["vn"]))
                except (ValueError, TypeError, KeyError):
                    continue
                if not all(math.isfinite(value) for value in (lat, lon, u, v)):
                    continue
                if not (-90 <= lat <= 90 and -180 <= lon <= 180 and abs(u) <= 5 and abs(v) <= 5):
                    continue
                by_id.setdefault(row["ID"], []).append((stamp, lat, lon, u, v))
        for trajectory in by_id.values():
            trajectory.sort(key=lambda value: value[0])
            for horizon, step in steps.items():
                x_rows, y_rows, issue = [], [], []
                for index in range(len(trajectory) - step):
                    now, future = trajectory[index], trajectory[index + step]
                    if future[0] - now[0] != timedelta(hours=horizon):
                        continue
                    if time_split(now[0], train_end, validation_end) != time_split(future[0], train_end, validation_end):
                        continue
                    x_rows.append(current_features(now[0], now[1], now[2], now[3], now[4]))
                    y_rows.append([future[3], future[4]])
                    issue.append(now[0])
                if not x_rows:
                    continue
                x, y = np.asarray(x_rows), np.asarray(y_rows)
                indexes = split_indices(issue, train_end, validation_end)
                for split, selected in indexes.items():
                    _append_group(groups[horizon], split, x[selected], y[selected],
                                  [issue[i].isoformat().replace("+00:00", "Z") for i in selected],
                                  rng[horizon], seen[horizon], cap)
    output = {}
    for horizon, horizon_groups in groups.items():
        output[horizon] = {name: {"x": np.asarray(values[0], dtype=float), "y": np.asarray(values[1], dtype=float),
                                  "times": values[2], "sample_count": seen[horizon][0] if name == "train" else len(values[1])}
                           for name, values in horizon_groups.items()}
        output[horizon]["source_train_candidates"] = seen[horizon][0]
    return output


def load_wave_examples(train_end="2015-12-31", validation_end="2017-12-31", cap=MAX_TRAIN_SAMPLES):
    path = ML_DATA / "wave_daily.csv.gz"
    if not path.is_file():
        raise FileNotFoundError("Satellite wave data are missing. Run python -m backend.ml_data first.")
    groups = {name: ([], [], []) for name in ("train", "validation", "test")}
    rng, train_seen = random.Random(90210), [0]
    previous_key, previous = None, None
    with gzip.open(path, "rt", newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            try:
                stamp = _time(row["timestamp"])
                lat, lon, height, nobs = map(float, (row["latitude"], row["longitude"], row["swh_m"], row["nobs"]))
            except (ValueError, TypeError, KeyError):
                previous_key, previous = None, None
                continue
            key = (lat, lon)
            if key != previous_key:
                previous_key, previous = key, None
            if previous is not None and stamp - previous[0] == timedelta(days=1):
                if time_split(previous[0], train_end, validation_end) != time_split(stamp, train_end, validation_end):
                    previous = (stamp, height, nobs)
                    continue
                feature = wave_features(previous[0], lat, lon, previous[1])
                target = np.asarray([height], dtype=float)
                group = time_split(previous[0], train_end, validation_end)
                _append_group(groups, group, feature.reshape(1, -1), target.reshape(1, -1),
                              [previous[0].isoformat().replace("+00:00", "Z")], rng, train_seen, cap)
            previous = (stamp, height, nobs)
    out = {}
    for name, (xs, ys, ts) in groups.items():
        out[name] = {"x": np.asarray(xs, dtype=float), "y": np.asarray(ys, dtype=float), "times": ts,
                     "sample_count": train_seen[0] if name == "train" else len(ys)}
    out["source_train_candidates"] = train_seen[0]
    return out


def _fit_regression(family, x, y, depth=12):
    if family == "linear_regression":
        model = LinearRegression()
    else:
        model = RandomForestRegressor(n_estimators=40, max_depth=depth, min_samples_leaf=5,
                                      max_features=1.0, n_jobs=4, random_state=42)
    target = np.asarray(y)
    model.fit(x, target.reshape(-1) if target.ndim == 2 and target.shape[1] == 1 else target)
    return model


def _metric_rows(kind, horizon, y, prediction, model_name, split):
    records = []
    if kind == "currents":
        scores = vector_metrics(y, prediction)
        for target, metric in scores.items():
            records.append({"kind": kind, "horizon_hours": horizon, "split": split, "model": model_name,
                            "target": target, "unit": "m/s" if target != "direction" else "degrees", **metric})
    else:
        records.append({"kind": kind, "horizon_hours": horizon, "split": split, "model": model_name,
                        "target": "significant_wave_height", "unit": "m",
                        **regression_metrics(y.reshape(-1), prediction.reshape(-1))})
    return records


def _select_and_evaluate(kind, horizon, data, metrics_rows):
    train, val, test = (data[name] for name in ("train", "validation", "test"))
    if min(len(train["y"]), len(val["y"]), len(test["y"])) < 100:
        raise ValueError(f"Insufficient chronological train/validation/test samples for {kind} {horizon}h: {len(train['y'])}/{len(val['y'])}/{len(test['y'])}.")
    if kind == "currents":
        baseline_val = val["x"][:, -2:]
        baseline_test = test["x"][:, -2:]
    else:
        baseline_val = val["x"][:, -1:]
        baseline_test = test["x"][:, -1:]
    metrics_rows.extend(_metric_rows(kind, horizon, val["y"], baseline_val, "persistence", "validation"))
    # Fixed model configuration is compared with the persistence baseline on
    # validation; the final estimators are then refit on train + validation.
    selected_depth = 12
    validation_linear = _fit_regression("linear_regression", train["x"], train["y"])
    validation_forest = _fit_regression("random_forest", train["x"], train["y"], selected_depth)
    metrics_rows.extend(_metric_rows(kind, horizon, val["y"], validation_linear.predict(val["x"]), "linear_regression", "validation"))
    metrics_rows.extend(_metric_rows(kind, horizon, val["y"], validation_forest.predict(val["x"]), "random_forest", "validation"))
    # Test timestamps and targets are never used for fitting or model choice.
    x_final = np.concatenate((train["x"], val["x"]), axis=0)
    y_final = np.concatenate((train["y"], val["y"]), axis=0)
    final = {
        "linear_regression": _fit_regression("linear_regression", x_final, y_final),
        "random_forest": _fit_regression("random_forest", x_final, y_final, selected_depth),
    }
    predictions = {"persistence": baseline_test}
    for name, model in final.items():
        predictions[name] = model.predict(test["x"])
    for name, pred in predictions.items():
        metrics_rows.extend(_metric_rows(kind, horizon, test["y"], pred, name, "test"))
    return final, selected_depth, predictions


def _write_plots(kind, horizon, y, prediction, unit):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    prefix = f"{kind}_{horizon}h"
    if kind == "currents":
        names = (("eastward velocity", 0), ("northward velocity", 1))
    else:
        names = (("significant wave height", 0),)
    saved = []
    rng = np.random.default_rng(421)
    y = np.asarray(y).reshape(len(y), -1)
    prediction = np.asarray(prediction).reshape(len(prediction), -1)
    keep = np.arange(len(y))
    if len(keep) > 20_000:
        keep = np.sort(rng.choice(keep, 20_000, replace=False))
    for label, col in names:
        fig, ax = plt.subplots(figsize=(6, 5))
        ax.scatter(y[keep, col], prediction[keep, col], s=5, alpha=.28)
        low = float(min(y[keep, col].min(), prediction[keep, col].min()))
        high = float(max(y[keep, col].max(), prediction[keep, col].max()))
        ax.plot([low, high], [low, high], color="#c65d36", lw=1)
        ax.set(xlabel=f"Observed {label} ({unit})", ylabel=f"Predicted {label} ({unit})", title=f"{kind.title()} {horizon} h: prediction vs observation")
        fig.tight_layout(); p = REPORT_DIR / f"{prefix}_{'uv'[col] if kind == 'currents' else 'swh'}_pred_obs.png"; fig.savefig(p, dpi=150); plt.close(fig); saved.append(p.name)
        fig, ax = plt.subplots(figsize=(6, 4))
        residual = prediction[keep, col] - y[keep, col]
        ax.scatter(prediction[keep, col], residual, s=5, alpha=.28)
        ax.axhline(0, color="#c65d36", lw=1)
        ax.set(xlabel=f"Predicted ({unit})", ylabel=f"Residual: predicted − observed ({unit})", title=f"{kind.title()} {horizon} h residuals")
        fig.tight_layout(); p = REPORT_DIR / f"{prefix}_{'uv'[col] if kind == 'currents' else 'swh'}_residuals.png"; fig.savefig(p, dpi=150); plt.close(fig); saved.append(p.name)
    return saved


def train_all():
    MODEL_DIR.mkdir(parents=True, exist_ok=True); REPORT_DIR.mkdir(parents=True, exist_ok=True)
    metrics_rows, model_entries, plots = [], {}, []
    current_manifest = json.loads((ML_DATA / "current_dataset.json").read_text(encoding="utf-8"))
    wave_manifest = json.loads((ML_DATA / "wave_dataset.json").read_text(encoding="utf-8"))
    print("Parsing the complete NOAA sample once for the three current horizons…", flush=True)
    current_data = load_current_examples_all()
    for horizon in CURRENT_HORIZONS:
        data = current_data[horizon]
        print(f"Fitting current models for {horizon} hours ({len(data['train']['y'])} fit, {len(data['validation']['y'])} validation, {len(data['test']['y'])} test samples)…", flush=True)
        final, depth, pred = _select_and_evaluate("currents", horizon, data, metrics_rows)
        p = MODEL_DIR / f"currents_{horizon}h_evaluated.joblib"
        joblib.dump({"model_version": MODEL_VERSION, "kind": "currents", "horizon_hours": horizon,
                     "feature_names": ["latitude", "sin_longitude", "cos_longitude", "day_of_year_sin", "day_of_year_cos", "issue_u_m_s", "issue_v_m_s"],
                     "selected_random_forest_max_depth": depth, "models": final}, p)
        model_entries[f"currents_{horizon}h"] = {"artifact": str(p.relative_to(ROOT)), "horizon_hours": horizon,
            "train_candidates": data["source_train_candidates"], "train_fit": len(data["train"]["y"]),
            "validation_samples": len(data["validation"]["y"]), "test_samples": len(data["test"]["y"]),
            "random_forest_max_depth": depth, "evaluation_period": [min(data["test"]["times"]), max(data["test"]["times"])]}
        if horizon == 24:
            best = pred["random_forest"]
            plots.extend(_write_plots("currents", horizon, data["test"]["y"], best, "m/s"))
    print("Parsing satellite wave samples and fitting the 24-hour model…", flush=True)
    wdata = load_wave_examples()
    wave_final, wave_depth, wave_pred = _select_and_evaluate("waves", 24, wdata, metrics_rows)
    wave_path = MODEL_DIR / "waves_24h_evaluated.joblib"
    joblib.dump({"model_version": MODEL_VERSION, "kind": "waves", "horizon_hours": 24,
                 "feature_names": ["latitude", "sin_longitude", "cos_longitude", "day_of_year_sin", "day_of_year_cos", "issue_swh_m"],
                 "selected_random_forest_max_depth": wave_depth, "models": wave_final}, wave_path)
    model_entries["waves_24h"] = {"artifact": str(wave_path.relative_to(ROOT)), "horizon_hours": 24,
        "train_candidates": wdata["source_train_candidates"], "train_fit": len(wdata["train"]["y"]),
        "validation_samples": len(wdata["validation"]["y"]), "test_samples": len(wdata["test"]["y"]),
        "random_forest_max_depth": wave_depth, "evaluation_period": [min(wdata["test"]["times"]), max(wdata["test"]["times"])]}
    plots.extend(_write_plots("waves", 24, wdata["test"]["y"], wave_pred["random_forest"], "m"))
    for row in metrics_rows:
        for key in ("mae", "rmse", "bias", "r2"):
            if row.get(key) is not None:
                row[key] = round(float(row[key]), 8)
    manifest = {
        "status": "evaluated", "model_version": MODEL_VERSION,
        "evaluation_method": "Chronological issue-time split; fixed model configurations are compared with persistence on validation, then refit on train+validation; untouched future test set evaluated once. Current trajectory and wave-grid targets crossing a split boundary are excluded. Fit data are capped by deterministic reservoir sampling; validation/test include all valid examples.",
        "current_dataset": current_manifest, "wave_dataset": wave_manifest,
        "configuration": {"current_horizons_hours": list(CURRENT_HORIZONS), "wave_horizons_hours": [24],
            "current_train_through": "2021-12-31", "current_validation_through": "2022-12-31", "current_test_after": "2022-12-31",
            "wave_train_through": "2015-12-31", "wave_validation_through": "2017-12-31", "wave_test_after": "2017-12-31",
            "training_sample_cap": MAX_TRAIN_SAMPLES, "rf_configuration": {"n_estimators": 40, "max_depth": 12, "min_samples_leaf": 5, "n_jobs": 4}, "random_state": 42,
            "metric_sign_convention": "bias = prediction - observation",
            "direction_convention": "Bearing toward which current flows, clockwise from true north; evaluated only where observed speed >= 0.05 m/s."},
        "models": model_entries, "metrics": metrics_rows, "plots": plots,
        "limitations": ["Current reference is QC-interpolated surface drifter velocity, not a depth-resolved Eulerian current field.",
            "Wave target is satellite-observation-derived daily 2-degree L4 gridded SWH; it is not an in-situ buoy truth.",
            "NOAA current source uses centered 12-hour velocity estimates; online predictions require the caller's issue-time observed velocity.",
            "Wave product ends in 2020 and supports only evaluated 24-hour daily predictions.",
            "Evaluation is temporal at sampled global locations; it does not establish all-location or operational forecast skill.",
            "Copernicus numerical forecasts are a separate external comparator and are not used as training labels."],
    }
    (REPORT_DIR / "metrics.json").write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8")
    with (REPORT_DIR / "metrics.csv").open("w", newline="", encoding="utf-8") as stream:
        fields = ["kind", "horizon_hours", "split", "model", "target", "unit", "count", "mae", "rmse", "bias", "r2", "calm_speed_cutoff_m_s"]
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader(); writer.writerows(metrics_rows)
    _load_model.cache_clear()
    return manifest


@lru_cache(maxsize=8)
def _load_model(kind, horizon):
    base_name = f"currents_{horizon}h.joblib" if kind == "currents" else "waves_24h.joblib"
    evaluated_path = MODEL_DIR / base_name.replace(".joblib", "_evaluated.joblib")
    path = evaluated_path if evaluated_path.is_file() else MODEL_DIR / base_name
    if not path.is_file():
        raise FileNotFoundError("FloatChat ML models have not been trained. Follow the README experiment commands.")
    return joblib.load(path)


def predict_current(payload):
    try:
        lat, lon = float(payload["latitude"]), float(payload["longitude"])
        u, v = float(payload["u_ms"]), float(payload["v_ms"])
        horizon = int(payload["horizon_hours"])
        issue = _time(payload["issue_time"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Provide numeric latitude, longitude, u_ms, v_ms, a valid issue_time, and horizon_hours.") from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not all(math.isfinite(x) and abs(x) <= 5 for x in (u, v)):
        raise ValueError("Coordinates or current components are outside accepted physical bounds.")
    if horizon not in CURRENT_HORIZONS:
        raise ValueError(f"Evaluated current horizons are {CURRENT_HORIZONS} hours only.")
    artifact = _load_model("currents", horizon)
    x = current_features(issue, lat, lon, u, v).reshape(1, -1)
    forecasts = {name: model.predict(x)[0].tolist() for name, model in artifact["models"].items()}
    forecasts["persistence"] = [u, v]
    valid = issue + timedelta(hours=horizon)
    return {"kind": "currents", "source": "FloatChat-trained ML using NOAA/AOML QC drifter references",
        "reference_character": "observed surface drifter velocity; prediction starts from user-supplied issue-time components",
        "model_version": artifact["model_version"], "issue_time": issue.isoformat(), "valid_time": valid.isoformat(),
        "latitude": lat, "longitude": lon, "horizon_hours": horizon, "units": {"eastward_velocity": "m/s", "northward_velocity": "m/s", "speed": "m/s", "direction": "degrees toward, clockwise from true north"},
        "models": {name: {"eastward_velocity": float(values[0]), "northward_velocity": float(values[1]),
            "speed": float(math.hypot(*values)), "direction": float(direction_degrees(values[0], values[1])) if math.hypot(*values) >= .05 else None}
            for name, values in forecasts.items()},
        "input_notice": "Issue-time velocity is supplied by the user and is not independently verified. The historical sampled NOAA references end in June 2025; later issue dates extrapolate beyond the training study. Outputs are research predictions, not operational navigation advice."}


def predict_wave(payload):
    try:
        lat, lon, swh = float(payload["latitude"]), float(payload["longitude"]), float(payload["swh_m"])
        issue = _time(payload["issue_time"])
        horizon = int(payload.get("horizon_hours", 24))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Provide numeric latitude, longitude, swh_m, a valid issue_time, and 24-hour horizon.") from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not math.isfinite(swh) or not 0 <= swh <= 40:
        raise ValueError("Coordinates or significant wave height are outside accepted physical bounds.")
    if horizon != 24:
        raise ValueError("Only the 24-hour wave horizon has been trained and evaluated.")
    artifact = _load_model("waves", 24)
    x = wave_features(issue, lat, lon, swh).reshape(1, -1)
    forecasts = {name: float(np.asarray(model.predict(x)).reshape(-1)[0]) for name, model in artifact["models"].items()}
    forecasts["persistence"] = swh
    return {"kind": "waves", "source": "FloatChat-trained ML using Copernicus satellite-observed daily SWH reference",
        "reference_character": "satellite-observation-derived daily 2-degree grid; historical reference period ends 2020",
        "model_version": artifact["model_version"], "issue_time": issue.isoformat(), "valid_time": (issue + timedelta(hours=24)).isoformat(),
        "latitude": lat, "longitude": lon, "horizon_hours": 24, "unit": "m", "current_swh_input_m": swh,
        "models": {name: {"significant_wave_height_m": value} for name, value in forecasts.items()},
        "input_notice": "Issue-time significant wave height is supplied by the user and is not independently verified. Model reference data end in 2020; output is research-only."}


def status():
    metrics_path = REPORT_DIR / "metrics.json"
    if not metrics_path.is_file():
        return {"status": "unavailable", "model_version": None, "message": "No FloatChat ML models have completed training and held-out evaluation.", "metrics": None}
    report = json.loads(metrics_path.read_text(encoding="utf-8"))
    missing = [str(ROOT / entry["artifact"]) for entry in report.get("models", {}).values() if not (ROOT / entry["artifact"]).is_file()]
    return {"status": "unavailable" if missing else "evaluated", "model_version": report.get("model_version"),
        "message": "Model artifacts are missing; rerun training." if missing else "Chronological evaluation is available. See the dataset and horizon limitations below.",
        "missing_artifacts": missing, "models": report.get("models"), "limitations": report.get("limitations"), "evaluation_period": report.get("configuration")}


def evaluation(kind=None):
    path = REPORT_DIR / "metrics.json"
    if not path.is_file():
        raise FileNotFoundError("No completed evaluation report exists yet.")
    report = json.loads(path.read_text(encoding="utf-8"))
    if kind not in (None, "currents", "waves"):
        raise ValueError("kind must be currents or waves.")
    if kind:
        report["metrics"] = [row for row in report["metrics"] if row["kind"] == kind]
        report["models"] = {key: value for key, value in report["models"].items() if key.startswith(kind + "_")}
    return report


if __name__ == "__main__":
    result = train_all()
    print(json.dumps({"status": result["status"], "models": result["models"], "metrics": result["metrics"]}, indent=2))

