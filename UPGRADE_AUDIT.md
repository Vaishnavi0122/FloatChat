# FloatChat upgrade audit

## Baseline

- Vanilla HTML/CSS/JavaScript frontend and Python standard-library HTTP server.
- Fixed, global-bounds Argo snapshot from Argovis (2026-09-20 through 2026-09-26 UTC): 788 profiles, 642 floats, and 678,625 pressure-QC-good levels.
- Deterministic, inspectable query parser; local SQLite authentication and five guest questions.
- No trained ML model, historical current/wave matchup, or integrated global tsunami alert service.

## Delivered

- Added opt-in Copernicus Marine Toolbox subsets for global current `uo`/`vo` and wave `VHM0`/`VMDR`/`VTPK` fields, including request bounds, explicit provenance, valid times, grid-point coordinates, and honest unavailable states. No synthetic fallback.
- Added forecast and tsunami intents to chat, forecast pages, source status, a comparison limitation page, explicit ML unavailable status, and official INCOIS/PTWC links. NWS CAP checks remain limited to NWS-covered U.S. grid points.
- Added observation explorer latitude/longitude bounds, date filtering, and date-line-crossing longitude support; retained QC and source attribution.
- Hardened Argo repository normalization against invalid positions, values, QC, depth, timestamps, and exact duplicate rows.
- Preserved account placement, five-question guest quota, chat history, password confirmation, and no Google sign-in.
- Added optional dependency file, API/setup/limitations documentation, and local unit tests.

## Verification and limitations

Run `python -B -m unittest discover -s tests -v` and `node --check app.js`.

The project tests exercise local parsing, validation and response handling. Optional Copernicus dependencies are installed in the ignored project `.venv`; the Toolbox is detected there. A successful live Copernicus request is not claimed until the user signs in and the chosen point/time has product coverage. NWS is not global; official INCOIS/PTWC links are supplied without representing the linked sources as a verified all-clear. No ML model is trained or evaluated because the bundled week of observations is not sufficient evidence for a forecast claim.
