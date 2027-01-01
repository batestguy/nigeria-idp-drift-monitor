# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Current state

**All 8 stages are built, verified, and released as `v1.0.0`: 1 (ingest), 2 (store), 3 (baseline), 4 (train, local MLflow with runs copied to Databricks), 5 (drift and review, first reports published with 13 flags waiting for review), 6 (read-only FastAPI service, Docker Compose end-to-end pipeline, and operations runbook), 7 (CI/CD workflows, month-end scheduled check with 45-day keepalive, static GitHub Pages status site, and ntfy alerts), and 8 (final README order, walkthrough, MIT license, reuse guide, and optional Render blueprint).** **After v1.0.0 (to 2027-01-01):** approved-model recipe and recovery drill, evaluation protocol, Amina chat service (Cloudflare Worker with a Durable Object), and a three-minute demo at `/demo/`; self-assessed 86/100 (`docs/assessment.md`). No reviewer has judged an alert yet, so make no accuracy claim. Stage 8 choices: the top 2026-12-27 entry in `docs/decision-log.md`. Stage 7 choices: the second 2026-12-27 entry in `docs/decision-log.md`. Stage 6 choices: the third 2026-12-27 entry in `docs/decision-log.md`. Stage 5 choices: the 2026-12-20 entry in `docs/decision-log.md`. See the stage 4 entries in `docs/decision-log.md`. The alert rule is in `policy.toml`, explained in `docs/threshold-policy.md`. `MLflowproject.txt` is the full plan, `docs/tooling-decisions.md` the tool reasons, `docs/decision-log.md` the project decisions, including data quirks found in the real API. Read the 2026-12-19 entries before touching data: BA and SA rows are two measurements of the same people and must never be summed.

## What this project is

**DTM Sentinel**: an MLOps pipeline that monitors drift in Nigerian internally displaced persons (IDP) figures from the IOM Displacement Tracking Matrix (DTM). It is an MLOps project, not a modelling project. The point is a versioned, monitored pipeline with a human review gate, built on top of the official `dtmapi` PyPI client (API v3). Read `MLflowproject.txt` before planning any stage. It is the source of truth for scope.

## Working style

The owner is an applied statistician and data scientist who builds and runs MLOps pipelines. Records here are also read by people outside the field, so for every decision and architecture piece, explain in plain words what it is, why it was chosen and what the alternative was (statistics analogies welcome). Pause for questions before big steps. Let the owner approve decisions one at a time.

## Scope fence (do not drift past it)

- Not a forecasting model. The deliverable is a monitored, auditable drift detector.
- Not an API client. Wrap `dtmapi`. Do not reimplement it.
- Not streaming. DTM rounds arrive irregularly (North-East and North-Central/North-West have separate round series). The pipeline detects "a new round exists," not "it is Monday."
- Not a production SLA system. Not VBA (at most one optional `openpyxl` Excel export).
- PySpark/Delta are documented as not needed for Nigeria-only volume. DuckDB on Parquet is the deliberate choice.

## Planned architecture (eight stages, each a separate module)

1. **ingest**: a thin `DtMSource` wrapper around `dtmapi`. Nothing else calls the API directly. A Pydantic data contract covers required columns, admin codes, round numbers, numeric coercion and null policy. A round-existence check compares against a stored state file and exits cleanly with "no new round." Validation gates (missing Admin2 codes, round gaps, non-monotonic dates, duplicate keys) fail loudly and stop the run.
2. **store**: bronze (immutable raw Parquet named by round + retrieval date + hash) and silver (DuckDB SQL: deduplicated, normalised names, one row per `(round, admin_code)`). DVC tracks snapshots. Each run writes a `lineage.json` with round, retrieval timestamp, row counts, schema hash and git commit. A `dvc repro` pipeline rebuilds everything from a clean checkout.
3. **baseline**: gold features per admin unit per round (totals, delta vs previous round, sex share, dominant driver, reporting completeness). It also builds a versioned reference window and thresholds calibrated on historical variation. The threshold policy is written down in the repo. The expected value behind the change score is chosen by a rolling backtest between **A** (last round's value) and **B** (recent trend per day × days since last round, tolerance widening with the gap), with a later optional method **C** (local-level state-space model); see decision 4a in `docs/tooling-decisions.md`. It is never published as a forecast.
4. **train**: a simple detector (isolation forest or thresholded change score) logged to MLflow with the DVC snapshot hash, `dtmapi` version, Python version and lockfile. Registry aliases `candidate` / `production`, at least three versions, and a one-command rollback.
5. **drift**: the `production` model version scores each series' newest round; a plain-language report per round (no Evidently, see decision log 2026-12-20). Review gate `PENDING_REVIEW → CONFIRMED | DISMISSED`, with reviewer ID, timestamp and rationale, written to an **append-only** audit log (JSONL or SQLite). Never overwrite past decisions.
6. **serve**: FastAPI with `/health` and `/drift-status/{state}`, plus a pending-review view. Docker, with `docker-compose up` running ingest → drift → report end to end. A runbook for a non-technical operations officer.
7. **automate**: GitHub Actions CI (lint, type-check, pytest on mocked responses) and a month-end scheduled round check plus a manual "check now" trigger (decision 2026-12-20). Document the 60-day-inactivity schedule shutdown in the README.
8. **publish**: README order is: what it does → architecture → quickstart → walkthrough → design decisions → limitations. Add a "reuse in another country" config note and a v1.0 tag. Definition of done: a stranger sets one API key, runs one command, and sees a drift report within 30 minutes.

## Tool choices (decided 2026-12-17)

Full reasons, sources and open checks: `docs/tooling-decisions.md`. Where it disagrees with `MLflowproject.txt`, the decision note wins.

1. **Records in the repo.** The scheduled Action commits `state/latest_round.json`, the append-only audit log (JSONL) and `lineage.json`.
2. **Status page on GitHub Pages**, rebuilt after each run. FastAPI + Docker for the local `docker-compose up` demo. A read-only Render deploy comes near the end.
3. **MLflow runs locally first** (`mlflow.db`, git-ignored; set `MLFLOW_DISABLE_TELEMETRY=true`), and finished runs are copied to **Databricks Free Edition** (`/Shared/dtm-sentinel`; DagsHub registration was closed, 2026-12-20): settings, scores and tags only, never a file. The local store stays the master copy and keeps the registry and aliases. Never push the `reference` table or a model holding it: it contains raw figures. The DVC remote is a private folder on drive D (2026-12-19), to be revisited before stage 7.
4. **Alerts = per-unit change score** against each unit's reference window, thresholds written down (stage 3); expected value picked by backtest, A vs B (decision 4a). Evidently was dropped on 2026-12-20 (0.7.23 fails on pandas 3); reports are plain Markdown/JSON pages written by the project.
5. **Reviewer input = CLI command** that appends a CONFIRMED / DISMISSED / annotation event (reviewer ID, UTC timestamp, rationale) and commits it.
6. **Keepalive step** in the scheduled workflow against GitHub's 60-day inactivity shutdown; documented in the README.
7. **`uv` + `uv.lock`, Python 3.12**, installable unpublished package.
8. **ntfy push** from Actions when an alert enters `PENDING_REVIEW`.

Unchanged: DVC, MLflow `candidate` / `production` aliases, `dtmapi==0.2.1`, DuckDB on Parquet (DuckLake noted, not adopted).

**Publishing (owner's decision, 2026-12-20).** Stage 5 reports and the review logbook are to be published in the public repo; IOM was emailed for permission and told publishing starts 2027-01-05. The owner then published early, on 2026-12-20 (decision log); if IOM objects, remove `reports/` and `audit/` in a new commit. Raw bronze/silver data stays private.

## Rules specific to this repo

- The DTM subscription key comes from an environment variable (loaded via `python-dotenv`) and is never committed.
- Tests and CI must run **without a live API key**. Use recorded fixtures or mocked responses.
- Data snapshots go through DVC, not git. Small records (decision 1) are the exception.
- **Reviewer names and reasons never enter git.** They live in `private/`, on one computer; remind the owner to back it up.
- **No state on the Render disk.** The Render deploy only reads from the repo; its filesystem is wiped on restart.
- **No raw DTM data in a public remote until the DTM/IOM terms of use are checked.** If republishing is not allowed, raw bronze/silver goes to a private remote and users fetch it with their own key.

## Environment and commands

- **Pinned environment:** Python 3.12 (`.python-version`), managed by `uv`, lockfile `uv.lock`, project venv at `.venv/` inside the repo (on drive D). Package `dtm_sentinel` lives in `src/`. Always go through `uv run` / `uv add`; never `pip install` or a bare `python` from PATH (PATH resolves to other Pythons on this machine).
- **Leave uv's global settings at their defaults** (owner's decision): do not move its cache or Python install folders. Project files, data and outputs stay on drive D.
- **Git identity:** this repo's local git config uses the owner's GitHub no-reply email. Never commit with a personal email; see `docs/decision-log.md`.
- Install / sync: `uv sync`
- Add a package: `uv add <name>` (dev tool: `uv add --dev <name>`)
- Lint: `uv run ruff check .` · Format: `uv run ruff format .`
- Type-check: `uv run mypy src`
- Fetch and validate: `uv run dtm-sentinel ingest` (fetches all history when a round is new or no data is stored; `--full` forces it). Exit codes: 0 ok or no new round, 1 data failed validation, 3 API failed.
- After an ingest that saved files: `uv run dvc add data/bronze`, `uv run dvc repro`, `uv run dvc push`, then commit `data/bronze.dvc`, `dvc.lock`, `lineage.json`, `baseline.json` and `state/`. Commit code changes first, so lineage names a commit that holds the code that ran.
- DVC remote on a new machine: `uv run dvc remote add --local -d private <folder>`. Bronze files are never edited or deleted.
- Tests: `uv run pytest` · Single test: `uv run pytest tests/test_x.py::test_name`
- Versions checked 2026-12-17 on PyPI: dtmapi 0.2.1, evidently 0.7.23, mlflow 3.18.1, all support Python 3.12. mlflow is now pinned at 3.18.2; evidently is not used (decision log 2026-12-20).
- Models: `uv run dtm-sentinel train [--until DATE] [--databricks]` (commit first; it refuses uncommitted code or stale data), `promote [VERSION]`, `rollback`, `models`, `mirror` (copy runs Databricks lacks; needs `DATABRICKS_HOST` and `DATABRICKS_TOKEN` in `.env`; exit 3 if the copy fails, local runs unchanged).
- New-round check: `uv run dtm-sentinel drift` (reports in `reports/`, flags appended to `audit/events.jsonl`); `pending` lists open flags; `review FLAG_ID --confirm|--dismiss|--note --reviewer ID --reason TEXT` appends a decision and commits only the logbook (`--no-commit` to skip). Decisions are final; correct one with a note. Reviewer ID and reason go to the git-ignored `private/reviews.jsonl`, never to `audit/`; `history FLAG_ID` shows them. Public fields are allow-listed (`audit.PUBLIC_FIELDS`, `serve.ITEM_FIELDS`); see `docs/publication-record.md`.
- Approved model: `promote`, `rollback` and `record` rewrite `models/approved.json` (recipe and fingerprint, no figures); commit it. An empty store rebuilds from it and stops on a mismatch; `pipeline --bootstrap` is for the Docker demo only. `recovery-drill EMPTY_FOLDER [--fetch]` proves it; also a manual GitHub workflow.
- Evaluation: `evaluate compare|worksheet|summarise` (`docs/evaluation-protocol.md`). Worksheets hold unpublished figures: keep them in `private/`.
- Chat service tests: `node --test chat-service/worker.test.mjs`; `node chat-service/grade.mjs --live FILE` spends 15 of the shared 149 attempts.
- MLflow screen: `uv run mlflow server --backend-store-uri sqlite:///mlflow.db` with `MLFLOW_DISABLE_TELEMETRY=true`, then http://127.0.0.1:5000
- Web service: `uv run dtm-sentinel serve` (read-only FastAPI on `http://127.0.0.1:8000`: `/`, `/health`, `/drift-status/{state}`, `/pending`; reads only `reports/`, `audit/events.jsonl`, `state/latest_round.json`, `lineage.json`).
- End-to-end pipeline: `uv run dtm-sentinel pipeline [--only-if-new-round]` (skips live ingest when `DTMAPI_SUBSCRIPTION_KEY` is missing; `--only-if-new-round` checks Admin 0 against `state/latest_round.json` first for stateless cloud runners; runs ingest → silver → baseline → rebuild the approved model if the store is empty → drift).
- Static status page: `uv run dtm-sentinel site --out-dir _site` (writes `.nojekyll`, `index.html`, `health.json`, `pending.json`, and `states/<slug>.{html,json}` with relative links).
- Notifications: `uv run dtm-sentinel notify [--site-url URL] [--failure MSG]` (posts to `ntfy.sh` using `NTFY_TOPIC`; skips cleanly when unset or no pending flags).
- Workflows: `.github/workflows/ci.yml` (lint, format, mypy, pytest, site build, Docker smoke test), `scheduled-check.yml` (month-end + manual check, raw data in `/tmp`, 45-day keepalive, ntfy alerts), `pages.yml` (GitHub Pages deploy on `push` and `workflow_run`).
- Docker demo: `docker compose up --build` (runs `pipeline` then read-only `api` using isolated named volumes; runbook in `docs/runbook.md`). Before relying on them, re-check the Databricks Free Edition, Render and DTM terms pages live (list in `docs/tooling-decisions.md`).
