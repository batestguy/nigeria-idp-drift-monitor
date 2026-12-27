# Tooling decisions (free tier), DTM Sentinel

**Decided:** 2026-12-17. **Sources accessed:** 2026-12-17, by web search. Search summaries were read; the linked pages themselves were **not** opened one by one, so every figure below is "as reported by the search", not confirmed live. See [Verify before relying](#verify-before-relying).

This note records what changed and why. On the owner's request, `MLflowproject.txt` was then updated to match it (same date; the git history keeps the original). Where the two disagree, this note wins.

## Summary

| # | Decision | Replaces / refines in the original plan |
|---|---|---|
| 1 | Saved records (round state, audit log, lineage) are committed to the git repo by the scheduled Action | Implicit "stored state file" on the serving host |
| 2 | Status page on GitHub Pages; FastAPI + Docker for the local demo; a read-only Render deploy added near the end | FastAPI as the main operator view |
| 3 | DagsHub public repo for hosted MLflow + DVC remote, subject to a DTM terms-of-use check before raw data is pushed | Unspecified MLflow / DVC hosting |
| 4 | Alerts come from a per-unit change score with written thresholds; Evidently 0.7.x (pinned) only for HTML/JSON reports | Evidently presets as the alert rule |
| 5 | Reviewer decisions entered by a CLI command that appends and commits an event | Unspecified reviewer input |
| 6 | Keepalive step in the scheduled workflow, plus README note | README note only |
| 7 | `uv` + lockfile, Python 3.12, installable (unpublished) package | Unspecified environment |
| 8 | ntfy push notification when an alert enters `PENDING_REVIEW` | No notification |

Unchanged: DVC, MLflow `candidate` / `production` aliases, `dtmapi==0.2.1` (API v3 by default), DuckDB on Parquet.

## Decisions

### 1. Saved records live in the repo

The scheduled GitHub Action commits three things after each run:

- `state/latest_round.json`, the last round seen per round series;
- the append-only audit log (JSONL), never rewritten;
- `lineage.json` for the run.

**Why.** Render's free web services have an ephemeral filesystem: files written at run time disappear on restart or redeploy. Render's free Postgres expires 30 days after creation, then has a 14-day grace period before it is deleted with its data, and has no backups. A git history is free, permanent, and doubles as an audit trail.

**Sources.** <https://render.com/docs/free>; <https://render.com/articles/do-render-apps-sleep-or-have-cold-starts>; <https://dev.to/build996/render-free-hosting-review-2026-deploy-web-apps-databases-and-cron-jobs-for-free-b39> (third-party). Accessed 2026-12-17. The 14-day grace period comes from a mid-2026 quote of Render's docs and is **not confirmed** on the live page.

### 2. Status page = GitHub Pages

A static page, rebuilt by Actions after each run, shows the current drift status per state and any alerts pending review. FastAPI (`/health`, `/drift-status/{state}`, pending-review view) and Docker stay, and serve the local `docker-compose up` demo.

**Follow-up (approved).** Near the end of the project, add a read-only Render deploy of the FastAPI service. It reads only from the repo and stores nothing. Its purpose is a live, deployed service to point to.

**Why.** Render's free web service sleeps after 15 minutes of inactivity, with a cold start reported at 30–60 seconds. DTM rounds arrive months apart, so a page rebuilt per run is always current and never asleep.

**Sources.** <https://render.com/docs/free>; <https://render.com/articles/do-render-apps-sleep-or-have-cold-starts>. Accessed 2026-12-17. GitHub Pages itself was not researched; its suitability is a standard assumption, **not checked** in this round.

### 3. DagsHub, public repo

> **Update 2026-12-19 (stage 2).** DagsHub is no longer the DVC remote: the DTM terms do not allow redistribution, and the owner chose a folder on drive D for the private copy. DagsHub stays the plan for MLflow. The pricing page, read that day, lists for the free plan: unlimited private repositories "for non-commercial use", up to 100 tracked experiments in private repositories, 2 collaborators, and "20GB of DagsHub Storage" (a comparison table on the same page also shows 200GB). See `docs/decision-log.md`.

> **Update 2026-12-19 (stage 4 plan).** MLflow runs locally first (`mlflow.db`, not committed); DagsHub is connected once the three versions and the rollback work. Read live that day: the [pricing page](https://dagshub.com/pricing) lists "Unlimited experiment tracking for public repositories" on the free plan, and the [MLflow page](https://dagshub.com/docs/integration_guide/mlflow_tracking/) says the model registry is supported. Neither mentions version aliases, supported MLflow versions or reading without an account, so test these before relying on them.

> **Update 2026-12-20 (stage 4 step e).** DagsHub registration was closed, so hosted runs go to **Databricks Free Edition** instead: settings, scores and tags only, no files, registry and aliases kept local. See `docs/decision-log.md` (2026-12-20). The text below is kept as the original reasoning.

DagsHub hosts the MLflow tracking server and the DVC remote in one place.

**Why public.** The free Individual plan is reported to cap private repos at about 100 experiment runs and to restrict private repos to non-commercial use; public repos are reported as unlimited.

**Follow-up (approved): terms of use first.** Before any raw DTM data (bronze or silver) is pushed to a public remote, read the IOM DTM terms of use. If republishing raw figures is not allowed: code, features and summaries stay public; raw bronze/silver goes to a private remote; users fetch the raw data themselves with their own DTM key.

**Sources.** <https://dagshub.com/plans>; <https://toolradar.com/tools/dagshub/pricing> (third-party). Accessed 2026-12-17. **Conflict:** the official plans page reports 200 GB managed storage on the free plan; a third-party review reports 20 GB. The 100-run cap comes from an undated comparison table. All three figures are **unconfirmed**.

### 4. Alert rule = per-unit change score; Evidently for reports only

**Update 2026-12-20: Evidently dropped.** `evidently==0.7.23`, the newest release, fails on import with pandas 3.1.2, so reports are plain Markdown/JSON pages written by the project. Details in `docs/decision-log.md` (2026-12-20, stage 5). The text below is kept as the original reasoning.

Each admin unit gets a change score for the new round against its own reference window. Thresholds are written down in the repo (stage 3, threshold policy). Crossing a threshold creates a `PENDING_REVIEW` event.

Evidently, pinned to a 0.7.x release, produces the HTML/JSON drift reports that sit beside the alerts. It does not decide alerts.

**Why.** Evidently's drift presets run distribution tests over a column of rows. One DTM round has at most about 37 rows at state level (36 states + FCT) and at most about 774 at LGA level, and DTM covers only part of the country, so the real counts are smaller. Tests on that few rows give unstable answers. A per-unit score is also easier to explain to a reviewer. This reasoning is the project's own judgement, not a sourced finding.

**Sources (versions only).** <https://github.com/evidentlyai/evidently>; <https://pypi.org/p/evidently>. Accessed 2026-12-17. Search results mentioned releases 0.7.11 and 0.7.17, and an announced (undated) simplification of the open-source API. The current latest version is **not confirmed**.

#### 4a. Expected-value method: A vs B, chosen by backtest (added 2026-12-17)

The change score needs an expected value for each unit in the new round. Stage 3 builds two candidates and picks one by backtest:

- **A, naive (last value).** Expected = the unit's value in its previous round. Tolerance = the unit's typical round-to-round change in the reference window.
- **B, trend per day.** Expected = previous value + recent trend × days since the previous round. The trend is the change per day (not per round) over the last few rounds in the reference window, so uneven gaps between rounds are handled. Tolerance widens with the gap, starting from the random-walk assumption that spread grows with the square root of elapsed days; this assumption is itself checked in the backtest.

**Backtest.** Rolling origin: for each past round *t*, fit using only rounds before *t*, score round *t*, compare. Report for each method: the error of the expected value (median absolute error, per unit and overall), the alert rate on rounds with no known event, and the alert rate on rounds with a documented event (if a labelled list of events can be assembled; otherwise say so). The winner, the loser's scores and the rule used to choose are logged to MLflow and written in the threshold policy. A stays as the fallback whenever a unit has too few past rounds for B (minimum to be set in stage 3).

**Later option: method C.** After the pipeline works end to end, add a local-level state-space model (Kalman filter), which handles uneven gaps natively and separates real movement from survey noise, optionally with partial pooling across units (multilevel). It enters the same backtest and is kept only if it beats A and B.

**Not a forecasting product.** The expected value is used only inside the alert rule and is not published as a prediction (scope fence unchanged).

**Sources.** None: a design choice.

### 5. Reviewer input = CLI command

A command appends one event (`CONFIRMED`, `DISMISSED`, or an annotation) to the audit log, with reviewer ID, timestamp (UTC) and rationale, then commits it. Past events are never edited. A GitHub issue form is out of scope for now.

**Why.** The status page from decision 2 is static and cannot accept input. A command keeps the log append-only and every decision in git history.

**Sources.** None: a design choice.

### 6. Keepalive in the scheduled workflow

The scheduled workflow includes a keepalive step (for example the keepalive-workflow action, which commits if the last commit is older than a set age, 45 days by default). The README documents the 60-day rule and how to re-enable a disabled workflow.

**Why.** In a public repo, GitHub disables scheduled workflows after 60 days with no repository activity. New rounds can be months apart, and the run that would commit new records may be the very one that has stopped. No sign of a 2026 change to this rule was found.

**Sources.** <https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows>; <https://npmjs.com/package/keepalive-workflow>; <https://dev.to/gautamkrishnar/how-to-prevent-github-from-suspending-your-cronjob-based-triggers-knf>; <https://github.com/PhrozenByte/gh-workflow-immortality> (alternative: re-enables via the API). Accessed 2026-12-17. The 60-day wording was found on GitHub Enterprise Server doc pages, not confirmed on the current github.com page.

### 7. Environment = `uv` + lockfile, Python 3.12

The project is an installable package (not published to PyPI), managed with `uv`, with `uv.lock` committed. Python 3.12.

**Why.** One pinned environment that a stranger can reproduce with one command. `dtmapi` reportedly needs Python 3.8 or later, so 3.12 is within range.

**Sources.** `dtmapi` requirement: <https://pypi.org/project/dtmapi/>, <https://dtmapi.readthedocs.io/en/latest/>, accessed 2026-12-17. `uv` itself was not researched in this round; this choice is the project's own suggestion. Compatibility of 3.12 with the pinned versions of every dependency is **not checked**.

### 8. Notifications = ntfy

When a run creates a `PENDING_REVIEW` event, the workflow sends a push notification through ntfy (a free push-notification service). The topic name is kept in a repository secret.

**Why.** Free, no account needed to receive, one HTTP request from Actions.

**Sources.** None: ntfy was not researched in this round. Its free-tier limits are **not checked**.

## Unchanged, with notes

- **DVC.** lakeFS acquired DVC (deal listed 2025-11-18). Its FAQ says DVC stays its own project, with no breaking changes and backward-compatible updates. Sources: <https://dvc.org/blog/dvc-joins-lakefs-your-questions-answered/>, <https://lakefs.io/blog/lakefs-acquires-dvc/>, accessed 2026-12-17. These are company statements; ongoing release activity is not independently confirmed.
- **MLflow aliases.** Aliases are mutable named references to a model version, so `candidate` / `production` and a one-command rollback work as planned. Source: <https://docs.databricks.com/aws/en/mlflow/models-in-uc>, accessed 2026-12-17 (Databricks docs; note that MLflow 3's `databricks-uc` default registry applies to Databricks only, and DagsHub uses the standard MLflow registry). The latest MLflow release is **not confirmed**.
- **`dtmapi==0.2.1`.** Official IOM Python client, defaults to API v3, needs a personal subscription key from the DTM API registration portal. The HNA API is a separate subscription and out of scope. Sources: <https://pypi.org/project/dtmapi/>, <https://dtmapi.readthedocs.io/en/latest/>, accessed 2026-12-17. Release date of 0.2.1 **not confirmed**.

## Considered, not adopted

- **DuckLake 1.0** (released April 2026, a lakehouse format with metadata in a SQL catalog; reference implementation in DuckDB 1.5.2). Not needed at Nigeria-only volume; DuckDB on Parquet stays. Sources: <https://duckdb.org/2026/04/13/ducklake-10.html>, <https://ducklake.select/2026/04/13/ducklake-10/>, accessed 2026-12-17. Later claims (DuckLake 1.1, DuckDB 2.0.x) rest on one secondary source and are unconfirmed.
- **Hugging Face Spaces** as a free host. Official docs still list free CPU Basic; 2026 forum reports describe quota errors and Docker being locked for free accounts. Too uncertain to build on. Sources: <https://huggingface.co/docs/hub/en/spaces-overview>, <https://huggingface.co/pricing>, accessed 2026-12-17.
- **Render free Postgres** for state. Rejected under decision 1.

## Verify before relying

Re-check these live before the stage that depends on them:

- [x] **DTM / IOM terms of use**: checked live 2026-12-19 and 2026-12-20 (`docs/decision-log.md`); raw data stays private.
- [x] **DagsHub free plan**: read 2026-12-19, see the update under decision 3. Registration closed 2026-12-20; replaced by Databricks Free Edition for hosted runs.
- [x] **Render free tier**: checked 2026-12-27 (`render.com/docs/free`): spins down after 15 minutes idle (~1 minute cold start), 750 free instance hours/month per workspace, ephemeral filesystem wiped on restart/spin-down (no persistent disk on free tier). Used only for the optional read-only deploy (`render.yaml`).
- [x] **GitHub 60-day rule**: confirmed 2026-12-27 on `docs.github.com` (public repos disable scheduled workflows after 60 days without commits; code pushes reset the timer; forks start disabled). Using a built-in 45-day keepalive step instead of a third-party Action.
- [x] **Current versions** of `dtmapi`, `evidently`, `mlflow`: checked 2026-12-17/19/20 (`dtmapi==0.2.1`, `mlflow==3.18.2`; `evidently` dropped due to pandas 3 incompatibility).
- [x] **ntfy** free-tier limits: checked 2026-12-27 (`docs.ntfy.sh`): 4,096 bytes per message, 60-request burst (refill 1 per 5s), 250 messages/day per visitor on the free hosted tier.

## What this note does not claim

It does not claim any figure was read on a live official page; all come from search summaries on 2026-12-17. It does not claim the chosen services will stay free or keep these limits. It does not assess legal terms for DTM data.
