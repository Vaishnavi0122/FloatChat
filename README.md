# FloatChat

### Ask the Ocean. Understand the Data. Discover What Lies Beneath.

FloatChat is an academic project that transforms natural-language questions into structured queries over real Argo oceanographic profile observations. It also integrates optional Copernicus Marine forecast products to retrieve ocean current and wave information.

The platform provides scientific summaries, interactive visualizations, float locations, observation filtering, source references and CSV exports through a user-friendly interface.

Its natural-language query parser is rule-based and explainable. It does not depend on a large language model.

---

## 1. Project Overview

Oceanographic data is collected by thousands of autonomous Argo profiling floats across the world's oceans. However, accessing and interpreting these observations can be difficult for users without specialized technical knowledge.

FloatChat addresses this challenge by providing a conversational interface through which users can explore oceanographic observations using natural-language queries.

Users can ask questions about ocean temperature, salinity, dissolved oxygen, pressure, depth and geographical regions. The platform converts these questions into structured filters and presents the corresponding results through tables, charts and summaries.

### Project Objectives

- Make oceanographic profile data easier to access and understand.
- Enable natural-language exploration of Argo observations.
- Visualize temperature, salinity and dissolved oxygen at different depths.
- Provide geographical information about Argo floats.
- Apply quality-control filtering to improve the reliability of displayed observations.
- Integrate optional ocean current and wave forecast information.
- Demonstrate an explainable approach to natural-language query processing.

---

## 2. Key Features

- Interactive ocean-data dashboard.
- Natural-language query processing.
- Search by ocean variable, geographical region, depth and float ID.
- Argo float explorer and profile details.
- Interactive float-location map.
- Observation tables and CSV exports.
- Temperature, salinity and dissolved oxygen visualizations.
- Quality-controlled scientific summaries.
- Observation review flags using an illustrative oxygen threshold.
- Simplified Ocean Safety View.
- Ocean learning pages.
- Saved queries.
- Local account registration and authentication.
- Five guest questions before local account sign-in is required.
- Optional Copernicus Marine current and wave forecast integration.
- Experimental machine-learning predictions for ocean currents and waves.
- Responsive interface with accessible controls.

---

## 3. Technology Stack

| Component              | Technologies                                    |
| ---------------------- | ----------------------------------------------- |
| Frontend               | HTML, CSS, JavaScript                           |
| Backend                | Python                                          |
| Server                 | Python standard-library HTTP server             |
| Data Processing        | Python, CSV, JSON                               |
| Database               | SQLite                                          |
| Authentication         | PBKDF2 password hashing                         |
| Oceanographic Data     | Argo, Argovis API                               |
| Forecast Integration   | Copernicus Marine Toolbox                       |
| Machine Learning       | Linear Regression, Random Forest                |
| Current Reference Data | NOAA/AOML Global Drifter Program                |
| Wave Reference Data    | Copernicus Marine satellite wave-height product |
| Testing                | Python unittest, Node.js                        |

---

## 4. Data Sources

### Argo Oceanographic Data

The primary historical dataset is obtained through the public Argovis API, which provides access to Argo profile observations.

The bundled raw archive contains a global snapshot covering:

- Observation period: 20 September 2026 – 26 September 2026 (UTC).
- 788 profiles from 642 floats.
- Seven geographical labels: Atlantic, Pacific, Indian, Southern and Arctic Oceans, Arabian Sea and Bay of Bengal.
- Temperature, salinity, pressure and dissolved oxygen measurements where available.
- Associated quality-control flags.

### Dataset Files

| File                      | Purpose                                               |
| ------------------------- | ----------------------------------------------------- |
| `data/argo_profiles.json` | Archived raw Argovis profile response                 |
| `data/observations.csv`   | Flattened observation dataset used by the application |
| `data/floats.csv`         | Unique Argo float catalogue                           |
| `data/metadata.json`      | Dataset query and provenance information              |

**Important:** `data/observations.csv` is excluded from GitHub because of its large file size. It is generated locally using the ingestion pipeline. The raw archive `data/argo_profiles.json` is included in the repository.

### Data Quality Control

FloatChat applies a conservative quality-control policy:

- Pressure observations must have QC flag 1.
- Individual variables are filtered using their respective QC flags.
- Other raw values and QC flags are retained in the archived source data.
- Pressure measurements are converted to approximate depth in metres using a latitude correction.

QC flag 1 indicates good data. This filtering policy is intended for demonstration and does not replace expert scientific assessment.

### Data Reproducibility

The original snapshot is a fixed historical dataset and does not update automatically.

The observation CSV can be regenerated using the ingestion pipeline. Regenerating it through the live API may produce different results if the upstream data changes.

---

## 5. System Architecture

```text
              Browser Interface
             HTML / CSS / JavaScript
                       |
                       v
                 JSON API Server
                       |
                       v
            Natural Language Parser
                       |
          +------------+-------------+
          |            |             |
          v            v             v
      Argo Data    Copernicus      NWS API
      Repository   Marine API     Alerts
          |            |             |
          v            v             v
     QC Filtering   Forecast      Alert Data
          |         Retrieval
          |
          v
    Scientific Analysis
          |
          v
    Results, Charts,
    Maps and CSV Exports
```

The application separates data ingestion, repository access, query processing, scientific analysis and presentation into different modules.

---

## 6. Project Structure

```text
FloatChat/
│
├── backend/
│   ├── __init__.py
│   ├── alerts.py
│   ├── auth.py
│   ├── forecasting.py
│   ├── ingest_argo.py
│   ├── ml_data.py
│   ├── ml_pipeline.py
│   ├── query_engine.py
│   ├── repository.py
│   └── server.py
│
├── data/
│   ├── argo_profiles.json
│   ├── observations.csv       # Generated locally; not in GitHub
│   ├── floats.csv
│   ├── metadata.json
│   └── ml/
│       ├── current_dataset.json
│       └── wave_dataset.json
│
├── reports/
│   └── ml/
│       ├── metrics.csv
│       ├── metrics.json
│       └── diagnostic plots
│
├── tests/
│   ├── test_ml_pipeline.py
│   └── test_platform.py
│
├── app.js
├── index.html
├── styles.css
├── requirements.txt
├── requirements-forecasting.txt
├── README.md
└── UPGRADE_AUDIT.md
```

---

## 7. Installation and Setup

### Prerequisites

- Python 3.10 or newer.
- Git.
- Internet connection for retrieving or refreshing Argo observations.
- A modern web browser.

### Step 1: Clone the Repository

```bash
git clone https://github.com/Vaishnavi0122/FloatChat.git
cd FloatChat
```

### Step 2: Create a Virtual Environment

For Windows PowerShell:

```powershell
py -3 -m venv .venv
```

Activate it:

```powershell
.\.venv\Scripts\Activate.ps1
```

### Step 3: Install Required Dependencies

The basic historical Argo application uses Python standard-library functionality and does not require third-party Python packages for its core operation.

Optional forecasting and machine-learning functionality requires additional dependencies, described in the relevant sections below.

### Step 4: Generate the Argo Observation Dataset

The large file `data/observations.csv` is not stored in GitHub.

After cloning the repository, generate it by running:

```powershell
python -B -m backend.ingest_argo
```

This runs the Argo ingestion pipeline and creates:

```text
data/observations.csv
```

An active internet connection is required to retrieve observations from the Argovis API.

**Important:**

- You do not need to manually download or transfer `observations.csv`.
- The ingestion script generates the CSV locally.
- The generated dataset may differ from the original snapshot if upstream API data changes.
- Historical Argo exploration, filtering and summary features require the generated dataset.
- Copernicus forecasts and separate ML experiments use independent data sources.

### Step 5: Start FloatChat

From the project root, run:

```powershell
python -B -m backend.server
```

Open your browser and visit:

```text
http://localhost:8000
```

To stop the server, press `Ctrl + C` in the terminal.

---

## 8. API Documentation

| Endpoint                | Description                          |
| ----------------------- | ------------------------------------ |
| `GET /api/health`       | Service and dataset status           |
| `GET /api/floats`       | Retrieves the float catalogue        |
| `GET /api/observations` | Retrieves QC-screened observations   |
| `POST /api/chat`        | Processes natural-language questions |
| `GET /api/auth/status`  | Checks authentication status         |
| `POST /api/auth/signup` | Creates a local account              |
| `POST /api/auth/login`  | Logs in a user                       |
| `POST /api/auth/logout` | Logs out a user                      |
| `GET /api/analytics`    | Returns scientific summaries         |
| `GET /api/safety`       | Returns regional snapshot summaries  |
| `GET /api/alerts`       | Retrieves observation review flags   |
| `GET /api/export`       | Exports filtered observations as CSV |

### Example Natural-Language Query

```json
{
  "query": "temperature near Arabian Sea at 1000 m"
}
```

The application converts the query into structured filters and returns relevant results.

---

## 9. Optional Copernicus Marine Integration

FloatChat can retrieve real ocean current and wave forecast fields from Copernicus Marine products.

This integration is optional. The historical Argo application can operate independently.

### Install Optional Dependencies

```powershell
python -m pip install --resume-retries 10 -r requirements-forecasting.txt
```

### Configure Copernicus Credentials

```powershell
copernicusmarine login
```

Configure your Copernicus Marine account using the official Toolbox authentication process.

Keep your credentials private. Never commit credential files or passwords to GitHub.

Once configured, start FloatChat normally:

```powershell
python -B -m backend.server
```

The application retrieves available forecast information for the selected location, variables and time window.

If credentials are unavailable, the Toolbox is not installed or the requested data is outside product coverage, the application reports that the forecast is unavailable rather than substituting fabricated values.

---

## 10. Experimental Machine-Learning Study

FloatChat includes a separate experimental machine-learning component for ocean current and wave prediction.

This experiment is independent of the historical Argo observation dataset.

### Ocean Current Prediction

The current prediction experiment uses NOAA/AOML Global Drifter Program observations.

It evaluates:

- Eastward velocity.
- Northward velocity.
- 6-hour prediction horizon.
- 12-hour prediction horizon.
- 24-hour prediction horizon.

### Wave Prediction

The wave experiment uses Copernicus Marine satellite-observed daily significant wave-height data.

The target is next-day significant wave height (SWH).

### Models Evaluated

- Linear Regression.
- Random Forest.
- Persistence baseline.

The models are evaluated using chronological training, validation and test splits to avoid using future observations during training.

### Run the ML Pipeline

Install optional dependencies and configure the required Copernicus Marine credentials first.

Then run:

```powershell
python -m backend.ml_data
python -m backend.ml_pipeline
```

Evaluation metrics are saved in:

```text
reports/ml/metrics.json
reports/ml/metrics.csv
```

Diagnostic plots are stored in:

```text
reports/ml/
```

Trained model artifacts are written to:

```text
models/ml/
```

### ML Limitations

- Current targets are derived from moving surface drifters, not depth-resolved ocean currents.
- Wave reference data is satellite-observation-derived daily SWH, not buoy ground truth.
- The wave product period ends in 2020.
- The evaluation is temporal, not a spatial-generalization test.
- Models are experimental and are not operational forecasting systems.
- Predictions must not be used for navigation or safety decisions.

---

## 11. Scientific Limitations

FloatChat is an academic demonstration platform.

Its historical Argo dataset is a bounded snapshot rather than a continuously updated global archive.

Other limitations include:

- Geographical region labels are approximate basin classifications.
- QC flag 1 does not eliminate all scientific uncertainty.
- The oxygen review threshold is illustrative and is not a validated warning threshold.
- Copernicus current and wave outputs are numerical forecast model fields, not Argo observations.
- The integrated NWS alert lookup has limited geographical coverage.
- Indian Ocean tsunami information is linked to official INCOIS and PTWC sources; the application does not provide a globally comprehensive tsunami alert service.
- Experimental ML outputs are not suitable for operational marine decisions.

Users should consult the original scientific data sources and their documentation before using the data for research or operational applications.

---

## 12. Testing and Validation

Run the project checks from the repository root.

### Python Tests

```powershell
python -B -m unittest discover -s tests -v
```

### JavaScript Syntax Check

```powershell
node --check app.js
```

The tests cover snapshot queries, forecast intent and coordinates, alert response interpretation, validation, vector-derived current direction, and ML evaluation and prediction behaviour.

Live external data retrieval also depends on upstream service availability, network access and product coverage.

---

## 13. Future Scope

Potential future improvements include:

- Integration with a continuously refreshed Argo GDAC index.
- NetCDF ingestion using xarray and argopy.
- Improved representation of delayed-mode adjusted values and uncertainty.
- Database-backed query history.
- Evaluation of the natural-language parser using an annotated query dataset.
- Domain-reviewed scientific alert criteria.
- Improved user authentication and account recovery.
- Expanded geographical and temporal coverage.

---

## 14. Team Members

| S. No. | Name              | Roll Number |
| ------ | ----------------- | ----------- |
| 1      | Y.S. S. Vaishnavi | 23EG107F29  |
| 2      | Srinidhi          | 23EG107F31  |
| 3      | Karthik           | 23EG107F51  |

**Faculty Guide:** Mrs. P. Roja Rani, Assistant Professor  

**Department:** Artificial Intelligence and Machine Learning (AIML)  

**Institution:** Anurag University

---

## 15. Acknowledgements

We acknowledge the International Argo Program and the national programs that contribute to the collection and distribution of Argo oceanographic observations.

Argo acknowledgement:

"These data were collected and made freely available by the International Argo Program and the national programs that contribute to it. The Argo Program is part of the Global Ocean Observing System."

We also acknowledge Argovis, Copernicus Marine Service and NOAA/AOML Global Drifter Program for providing the data resources used in this project.

---

## 16. References

1. Argo Program – Data from GDACs: [https://argo.ucsd.edu/data/data-from-gdacs/](https://argo.ucsd.edu/data/data-from-gdacs/)

2. Argo Program – How to Use Argo Profile Files: [https://argo.ucsd.edu/data/how-to-use-argo-files/](https://argo.ucsd.edu/data/how-to-use-argo-files/)

3. Argo Program – Acknowledging Argo: [https://argo.ucsd.edu/data/acknowledging-argo/](https://argo.ucsd.edu/data/acknowledging-argo/)

4. Argovis – Public API: [https://argovis-api.colorado.edu/docs/](https://argovis-api.colorado.edu/docs/)

5. Wong, A. P. S., et al. (2020). "Argo Data 1999–2019: Two Million Temperature-Salinity Profiles and Subsurface Velocity Observations From a Global Array of Profiling Floats." Frontiers in Marine Science, 7(700). [https://doi.org/10.3389/fmars.2020.00700](https://doi.org/10.3389/fmars.2020.00700)

6. NOAA/AOML Global Drifter Program – 6-hour Interpolated Data: [https://www.aoml.noaa.gov/phod/gdp/interpolated/data/all.php](https://www.aoml.noaa.gov/phod/gdp/interpolated/data/all.php)

7. Lumpkin & Centurioni (2019). Global Drifter Program quality-controlled data. [https://doi.org/10.25921/7ntx-z961](https://doi.org/10.25921/7ntx-z961)

8. Copernicus Marine Service – Global Multi-Mission Satellite Wave-Height Product: [https://data.marine.copernicus.eu/product/WAVE_GLO_PHY_SWH_L4_MY_014_007/description](https://data.marine.copernicus.eu/product/WAVE_GLO_PHY_SWH_L4_MY_014_007/description)

---

## 17. License

Add the appropriate project license before distributing or publishing FloatChat for reuse.
