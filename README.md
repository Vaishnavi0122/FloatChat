# FloatChat

**Ask the Ocean. Understand the Data. Discover What Lies Beneath.**

FloatChat is an academic mini project that turns plain-language questions into filters over real Argo profile observations and, when configured, requests current and wave fields from Copernicus Marine forecast products. It returns QC-screened summaries, charts, float locations, source references, and CSV exports. Its natural-language parser is rule-based and inspectable; it does not use an LLM or provide a locally trained prediction model.

## Data source and reproducibility

The bundled dataset is a **downloaded global snapshot of real Argo profile observations**, retrieved from the public Argovis API, which serves Argo data:

- Observation window: 2026-09-20 through 2026-09-26 UTC
- Spatial subset: global longitude and latitude bounds; profiles are grouped into approximate Atlantic, Pacific, Indian, Southern, and Arctic Ocean basins, with Arabian Sea and Bay of Bengal labels retained
- Coverage in the bundled snapshot: 788 profiles from 642 floats across seven labels (Atlantic, Pacific, Indian, Southern, and Arctic Oceans, plus Arabian Sea and Bay of Bengal); latitude range is 90°S to 78.4°N
- Levels retained: 678,625 records with pressure QC flag 1; 191,911 oxygen values also have QC flag 1
- Parameters: temperature, salinity, pressure, dissolved oxygen where available, and their QC flags
- Units from profile metadata: temperature °C, salinity PSU, pressure dbar, dissolved oxygen µmol/kg

`data/argo_profiles.json` archives the raw Argovis response, including profile IDs, timestamps, QC flags, data modes, and upstream source file URLs. `data/observations.csv` is the flattened table used by the app; `data/floats.csv` contains the unique float catalog; `data/metadata.json` records the query and citation. The converter in `backend/ingest_argo.py` reproduces the global one-week query and flattening steps.

Analysis requires Argo QC flag `1` for pressure and for each variable independently. Other raw values and their flags remain in the archived source data/CSV but are excluded from summaries. The app converts pressure (dbar) to approximate depth (m) with a latitude correction and retains pressure alongside it. The snapshot is fixed and does not update automatically when new profiles arrive. Retrieved 2026-10-08; observation dates are 2026-09-20 through 2026-09-26 UTC.

Argo’s guidance describes the profile parameters, data modes, and QC flags; flag 1 means good data, while flag 2 is probably good. For scientific use, follow the relevant delayed-mode, adjusted-value, and uncertainty guidance for the application. FloatChat’s QC=1 filter is a conservative demo policy, not a substitute for expert review.

Please acknowledge Argo when reusing the data. The Argo program requests the following acknowledgement: “These data were collected and made freely available by the International Argo Program and the national programs that contribute to it (https://argo.ucsd.edu, https://www.ocean-ops.org). The Argo Program is part of the Global Ocean Observing System.” See references below.

## Problem and objectives

Oceanographic profile files can be difficult for non-specialists to explore. This project demonstrates a modular workflow for natural-language query parsing, structured filtering, scientific summaries, and interactive presentation.

Objectives: make profile data approachable; show how a query becomes explicit filters; visualize temperature, salinity, and oxygen by depth; and communicate provenance and data-quality limits.

## Features

- Dashboard with observed profile coverage and suggested queries
- Natural-language query parsing for variable, region, depth, float ID, and comparison intent
- Five guest questions before local account sign-in is required; passwords are stored as PBKDF2 hashes and sessions are held in a local SQLite database
- Float explorer and profile details, location map, observation table, and CSV download
- Interactive profile visualizations and QC-screened descriptive statistics
- Observation review flags using an explicitly illustrative oxygen threshold
- Simplified Ocean Safety View, ocean learning pages, and saved queries
- Responsive layout, accessible controls, loading and empty states

## Architecture

```text
Browser UI (HTML / CSS / JavaScript)
    -> JSON API (Python standard library HTTP server)
        -> explainable query parser
            -> Argo snapshot repository -> QC-filtered analysis
            -> optional Copernicus Marine Toolbox -> current/wave model fields
            -> official NWS API -> coverage-scoped active alerts
    <- answer + result + source and limitation metadata
```

The snapshot and repository are separated so a future GDAC source can replace the current bounded subset. The app can run offline from the bundled snapshot.

## Technology stack

HTML, CSS, JavaScript, Python 3.10+, CSV, JSON, SVG, urllib. Historical Argo exploration and local authentication need no third-party runtime dependencies. Live forecast retrieval is an optional integration requiring the Copernicus Marine Toolbox and xarray/netCDF4; see below. This academic demo provides local account sign-in and guest limits. A public production deployment should add email verification, account recovery, stronger abuse controls, HTTPS-only cookies, and a maintained Argo ingestion pipeline.

## Installation and run

Requires Python 3.10 or newer. No package installation is required for the Argo snapshot app. For a clean project-local environment on Windows:

```powershell
cd C:\Users\VAISHNAVI\Desktop\float_chat_ai
py -3 -m venv .venv
.\.venv\Scripts\python.exe -B -m backend.server
```

Open [http://localhost:8000](http://localhost:8000). Stop the server with Ctrl+C.

To refresh the same date window globally from Argovis (internet required):

```powershell
python -B -m backend.ingest_argo
```

## API documentation

- `GET /api/health` — service, snapshot, profile, float, and observation counts
- `GET /api/floats` — float catalog, optional `region` and `q`
- `GET /api/observations` — QC-screened records, optional `region`, `variable`, depth, float, and `limit`
- `POST /api/chat` — JSON `{ "query": "temperature near Arabian Sea at 1000 m" }`; guest access is limited to five questions
- `GET /api/auth/status`, `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout` — local account and guest-quota endpoints
- `GET /api/analytics` — QC-screened summaries
- `GET /api/safety?region=Arabian%20Sea` — regional snapshot summary
- `GET /api/alerts` — observations below the documented illustrative threshold
- `GET /api/export?...` — filtered CSV download

Errors use JSON with a useful `error` message and appropriate HTTP status. CORS is disabled by default because the interface is same-origin. Set `FLOATCHAT_HOST` and `FLOATCHAT_PORT` to configure the bind address and port. Set `FLOATCHAT_CORS_ORIGIN` only when serving the UI from a separate trusted origin.

## Scientific limitations

This is a bounded time snapshot with global spatial bounds, not the complete historical global Argo archive or a live feed. Region names are approximate basin classifications from profile coordinates. Values can be realtime or adjusted according to each profile’s Argo data mode; those modes are preserved in the source archive and flattened records. QC flag 1 does not remove all scientific uncertainty. The oxygen review threshold is illustrative and is not a validated warning threshold. Current and wave outputs, when configured, are numerical forecast model fields from Copernicus, not Argo observations; FloatChat does not calculate local confidence intervals or advise marine operations. The integrated NWS CAP alert lookup has coverage only for its U.S. and territory grid points. The INCOIS and PTWC Indian Ocean links direct users to official sources; FloatChat does not claim a globally comprehensive tsunami alert feed. Experimental current/wave ML is separately trained on NOAA drifter and Copernicus satellite wave references; it does not use Argo as a prediction target. `Argovis` and Argo source metadata are provided for traceability.

## Optional live forecast and alert services

The Argo app works without these optional connections. To enable Copernicus current and wave forecast retrieval, install the optional libraries and configure your Copernicus Marine account outside the repository:

```powershell
.\.venv\Scripts\python.exe -m pip install --resume-retries 10 -r requirements-forecasting.txt
.\.venv\Scripts\copernicusmarine.exe login
```

Run `copernicusmarine login` once for the same Windows user account that runs FloatChat. The Toolbox saves credentials in its user configuration and reuses them for later current and wave requests; do not run login every time you start the app. If you change accounts or the saved configuration is removed, run login again. Keep the credentials file private and out of the project. Then start the app using `.\.venv\Scripts\python.exe -B -m backend.server`. The Toolbox requests the selected location, variables and time window; current values are then sampled at the nearest available vertical model level to the requested depth. If the Toolbox is absent, credentials are invalid, or the location/time is outside product coverage, FloatChat displays an unavailable error and never substitutes demo values. Current and wave forecast products publish up to 10-day horizons; available times and model-grid coverage may be shorter. See the official [Copernicus credential configuration guide](https://help.marine.copernicus.eu/en/articles/8185007-copernicus-marine-toolbox-credentials-configuration), [global physics product](https://data.marine.copernicus.eu/product/GLOBAL_ANALYSISFORECAST_PHY_001_024/services), [global waves product](https://data.marine.copernicus.eu/product/GLOBAL_ANALYSISFORECAST_WAV_001_027/services), and [Toolbox subset documentation](https://help.marine.copernicus.eu/en/articles/8283072-copernicus-marine-toolbox-api-subset).

The tsunami panel makes an explicitly scoped active-alert lookup against the official NWS API only after a coordinate query covered by the NWS grid. For Indian Ocean information, use the [INCOIS Tsunami Warning Centre](https://tsunami.incois.gov.in/TEWS/) and the documented [PTWC Indian Ocean feed](https://www.weather.gov/ptwc/feeds/ptwc_rss_indian.xml). A failed lookup, absent alert, or external feed state must not be interpreted as an all-clear.

## Upgrade APIs

- `GET /api/forecast/sources` — optional Toolbox installation status and product identifiers; does not assert that credentials work
- `GET /api/forecast/currents?latitude=...&longitude=...&depth_m=...&horizon_hours=...&start_time=...` — real Copernicus `uo`/`vo` subset and derived speed/bearing
- `GET /api/forecast/waves?...` — real Copernicus significant wave height, mean direction and peak period
- `GET /api/forecast/comparison` — explicit limitation response; no unsupported Argo/forecast overlay
- `GET /api/tsunami?lat=...&lon=...` — NWS coverage-aware active tsunami alert lookup
- `GET /api/predictions/status` or `/api/ml/status` — ML model registry status
- `GET /api/ml/evaluation?kind=currents|waves` — chronological evaluation report and metrics
- `POST /api/ml/predict/current` — experimental current prediction from issue-time velocity, location, time, and evaluated 6/12/24 h horizon
- `POST /api/ml/predict/waves` — experimental 24 h SWH prediction from issue-time height, location, and time

Chat intent routing supports current/wave requests when the query includes coordinates, plus tsunami status questions and model-availability questions. Historical questions still use the bundled Argo snapshot and preserve the five-question guest limit. The data explorer supports variable, basin, depth, latitude/longitude bounding boxes (including dateline crossing), and start/end dates.

## Experimental machine-learning study

The ML experiment is optional and independent of the existing Argo snapshot and Copernicus numerical forecast interface. It downloads a reproducible, globally distributed sample of NOAA/AOML 6-hour interpolated QC drifter observations (one 8-day window per month) for surface eastward/northward current targets, and the Copernicus Marine multi-mission satellite-observed daily significant-wave-height L4 product on a 10° nominal spatial sample. Dataset provenance, sample counts, gaps, licenses/citations, and exact periods are saved as JSON manifests in `data/ml/`; raw and processed downloads are excluded from source control. No Argo files are replaced.

Install the optional packages, ensure Copernicus Marine credentials are configured, and run:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-forecasting.txt
.\.venv\Scripts\python.exe -m backend.ml_data
.\.venv\Scripts\python.exe -m backend.ml_pipeline
```

The current targets are 6, 12, and 24-hour velocity components; the wave target is next-day daily SWH. Inputs include issue-time observed state, location, and annual phase. A fixed linear regression and random forest configuration are compared with persistence on a chronological validation period; final models are refit on train plus validation. Metrics are then computed once on the later untouched test period; exact dates, sample counts and scores are recorded in `reports/ml/metrics.json` and `.csv`, with diagnostic plots alongside. Trained artifacts are written to `models/ml/`. NOAA records are parsed once for all three current horizons. If a complete external dataset cannot be acquired or a split does not contain sufficient samples, training stops without fabricating labels or scores.

Current references are moving surface drifters, not Eulerian or depth-resolved currents; their velocity estimates use centered 12-hour differences, so the API requires caller-supplied issue-time velocity. Wave reference is satellite-observation-derived daily 2° grid SWH, not buoy truth, and its product period ends in 2020. It supports only the evaluated 24-hour daily task. Test samples share global grid locations with earlier years, so this is temporal skill evaluation, not a spatial-generalization test. Neither model is operational; predictions must not be used for navigation or safety decisions. Copernicus numerical forecast fields are not training labels.

## Validation

Run project checks from the repository root:

```powershell
python -B -m unittest discover -s tests -v
node --check app.js
```

The Python suite covers snapshot queries, forecast intent/coordinates, alert response interpretation, validation, vector-derived current direction, and ML time-split/metrics/prediction response behavior. Copernicus and ML data retrieval additionally require upstream access, network service availability, and product coverage; automated local tests do not assert that live upstream retrieval succeeds.

## Screenshots

Run the app and capture the dashboard, query analysis, map, and data explorer for a presentation. No screenshots are bundled.

## Future scope

Connect to a continuously refreshed GDAC index; ingest NetCDF with xarray/argopy; expose delayed-mode adjusted values and uncertainty explicitly; add database-backed history; evaluate the query parser against an annotated set; and add domain-reviewed alert criteria.

## Team members

Add team names, enrollment numbers, department, institution, and faculty guide before submission.

## References

1. Argo Program, [Data from GDACs](https://argo.ucsd.edu/data/data-from-gdacs/).
2. Argo Program, [How to use Argo profile files](https://argo.ucsd.edu/data/how-to-use-argo-files/).
3. Argo Program, [Acknowledging Argo and dataset DOI](https://argo.ucsd.edu/data/acknowledging-argo/); Argo GDAC DOI: [10.17882/42182](https://doi.org/10.17882/42182).
4. Argovis, [public API](https://argovis-api.colorado.edu/docs/) and profile service: `https://argovis-api.colorado.edu/argo`.
5. Wong, A. P. S., et al. (2020), “Argo Data 1999–2019: Two Million Temperature-Salinity Profiles and Subsurface Velocity Observations From a Global Array of Profiling Floats,” *Frontiers in Marine Science*, 7(700), [doi:10.3389/fmars.2020.00700](https://doi.org/10.3389/fmars.2020.00700).
6. NOAA/AOML Global Drifter Program, [6-hour interpolated data](https://www.aoml.noaa.gov/phod/gdp/interpolated/data/all.php), Lumpkin & Centurioni (2019), [doi:10.25921/7ntx-z961](https://doi.org/10.25921/7ntx-z961).
7. Copernicus Marine Service, [global multi-mission satellite wave-height L4 product](https://data.marine.copernicus.eu/product/WAVE_GLO_PHY_SWH_L4_MY_014_007/description), [doi:10.48670/moi-00177](https://doi.org/10.48670/moi-00177).
