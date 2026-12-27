# DTM Sentinel

An MLOps pipeline that watches IOM Displacement Tracking Matrix (DTM) figures on internally displaced people in Nigeria, flags unusual changes per state and LGA, and routes each alert to a human reviewer.

**Status:** fetching, validation, storage, the baseline, model versions, round reports with human review, the read-only web service with Docker and runbook, and automated checks with a static status page and push alerts are built (stages 1 to 7 of 8). The baseline scores every change against the area's own past; the rule and its limits are in `docs/threshold-policy.md`. Model versions are kept in a local MLflow store, and their settings and scores (never model files) can be copied to Databricks. Final v1.0 polish and release (stage 8) are not built yet. The plan is in `MLflowproject.txt`; tool decisions and their sources are in `docs/tooling-decisions.md`.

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

## Web service and Docker

```
uv run dtm-sentinel serve          # read-only status page and JSON API at http://127.0.0.1:8000
docker compose up --build          # run the pipeline and start the web service in isolated volumes
```

The service shows `/` (status page), `/health`, `/drift-status/<state>`, and `/pending`. It reads only `reports/`, `audit/events.jsonl`, `state/latest_round.json`, and `lineage.json`, never raw `data/` or `.env`. Without a `DTMAPI_SUBSCRIPTION_KEY`, `docker compose up` skips fetching and serves the published reports. For a non-technical operations guide, see `docs/runbook.md`.

## Automation, status page, and alerts

```
uv run dtm-sentinel site --out-dir _site     # build static HTML/JSON status site
uv run dtm-sentinel notify                   # send ntfy push alert if flags await review
```

Three GitHub Actions workflows live in `.github/workflows/`:

- **`ci.yml`** runs on every push and pull request to `main`: lint, format check, strict type check, offline tests (no API key needed), static site build, and a read-only Docker container smoke test.
- **`scheduled-check.yml`** checks for a new DTM round at each month's end (scheduled on days 28–31 at 06:00 UTC and exits early unless tomorrow is the 1st) or whenever triggered manually from the Actions tab. Raw data and temporary MLflow files stay in `/tmp` for the run only; only small public records (`state/latest_round.json`, `lineage.json`, `baseline.json`, `reports/`, `audit/events.jsonl`) are committed back when a new round appears.
- **`pages.yml`** builds and deploys the static status page (`index.html`, `health.json`, `pending.json`, and per-state pages) to GitHub Pages whenever public records change or after a successful scheduled run.

**One-time GitHub setup** (in repository **Settings**):
- Add secret `DTMAPI_SUBSCRIPTION_KEY` to enable the scheduled live round check (without it, the workflow skips fetching cleanly).
- Optionally add secret `NTFY_TOPIC` (your private `ntfy.sh` topic name) to receive push alerts when flags wait for review or when a scheduled check fails.
- Under **Pages**, set **Source** to **GitHub Actions**.

**60-day inactivity shutdown:** GitHub automatically disables scheduled workflows in public repositories after **60 days with no commits**. To prevent silent shutdown between irregular survey rounds, `scheduled-check.yml` includes a built-in keepalive step that pushes an empty commit if the last commit is older than 45 days. If the workflow is ever disabled anyway, open the **Actions** tab, select **Scheduled Round Check**, and click **Enable workflow**.

## Setup (development)

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync          # creates .venv with Python 3.12 and the locked packages
uv run pytest    # runs the tests (no API key needed)
```
