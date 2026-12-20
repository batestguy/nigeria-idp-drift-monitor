# DTM Sentinel

An MLOps pipeline that watches IOM Displacement Tracking Matrix (DTM) figures on internally displaced people in Nigeria, flags unusual changes per state and LGA, and routes each alert to a human reviewer.

**Status:** fetching, validation, storage, the baseline, model versions, and round reports with human review work (stages 1 to 5 of 8). The baseline scores every change against the area's own past; the rule and its limits are in `docs/threshold-policy.md`. Model versions are kept in a local MLflow store, and their settings and scores (never model files) can be copied to Databricks. The web service, scheduled checks and the v1.0 release are not built yet. The plan is in `MLflowproject.txt`; tool decisions and their sources are in `docs/tooling-decisions.md`.

## Getting the data

The DTM terms do not allow the raw figures to be republished, so this repository holds only fingerprints of them. Fetch your own copy with a free [DTM API key](https://dtm.iom.int/data-and-analysis/dtm-api) (copy `.env.example` to `.env` and put the key there):

```
uv run dtm-sentinel ingest    # fetch, validate and store the survey rounds (data/bronze)
uv run dvc repro              # build the cleaned tables (data/silver), scores (data/gold) and their records
```

`ingest` does nothing when there is no new round. `dvc repro` does nothing when the data and code are unchanged. `lineage.json` records which rounds, retrieval times and commit are behind the current tables.

Displacement data: International Organization for Migration (IOM), Displacement Tracking Matrix (DTM).

## Model versions

```
uv run dtm-sentinel train                      # learn each area's usual wobble, register a candidate
uv run dtm-sentinel train --until 2024-12-31   # the same, using only rounds up to a date
uv run dtm-sentinel models                     # list versions
uv run dtm-sentinel promote                    # put the candidate (or a given version) into production
uv run dtm-sentinel rollback                   # put the previous production version back
uv run mlflow server --backend-store-uri sqlite:///mlflow.db   # browse runs at http://127.0.0.1:5000
```

Every version records its data hash, git commit, settings, scores, package versions and lockfile. `train` stops if the code is not committed or the data is out of date. Set `MLFLOW_DISABLE_TELEMETRY=true` before using the `mlflow` command directly. The store stays on your machine because model files hold per-area values derived from DTM data.

## Round reports and review

```
uv run dtm-sentinel drift      # check each series' newest round: reports in reports/, flags in audit/events.jsonl
uv run dtm-sentinel pending    # list flags waiting for a decision
uv run dtm-sentinel review FLAG_ID --confirm --reviewer ID --reason "why"   # or --dismiss / --note
```

A flag means a figure moved far more than usual for that area. It is a question for a person, not a finding. Decisions are added to the logbook and never overwritten. How to read a report and decide a flag: `docs/review-guide.md`. The first reports (North-East round 52, North-Central/North-West round 19) are in `reports/`.

## Setup (development)

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync          # creates .venv with Python 3.12 and the locked packages
uv run pytest    # runs the tests (no API key needed)
```
