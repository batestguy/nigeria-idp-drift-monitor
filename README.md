# DTM Sentinel

An MLOps pipeline that watches International Organization for Migration (IOM) Displacement Tracking Matrix (DTM) figures on internally displaced people in Nigeria, flags unusual round-to-round changes per state and local government area (LGA), and routes every alert to a human reviewer.

**Status:** All 8 stages are built and released (`v1.0.0`). Automated checks, month-end round detection, the static status page, and the container demo are all in place.

**See it:** [three-minute demo](https://batestguy.github.io/nigeria-idp-drift-monitor/demo/) · [live monitor](https://batestguy.github.io/nigeria-idp-drift-monitor/). In the latest North-East round the total rose 1.5% while Gombi rose 80%; this pipeline puts that question in front of a person.

**Built with:** Python, DuckDB, Parquet, DVC, MLflow, Databricks, Pydantic, FastAPI, Docker, GitHub Actions, Cloudflare Workers and Durable Objects, DeepSeek, ntfy, uv.

**Improvement plan:** see [progress on the five steps](docs/improvement-plan.md) and the [assessment](docs/assessment.md), a self-assessed 86/100. Whether the alerts are accurate is still unknown: the [evaluation protocol](docs/evaluation-protocol.md) is ready and needs human reviewers. You can [try the dashboard in ten minutes](docs/user-test.md).

**Scope fence**
- **Not a forecasting model.** The deliverable is a monitored, auditable drift detector. The expected value used inside the alert rule is never published as a prediction.
- **Not an API client.** The pipeline wraps the official `dtmapi` PyPI package (API v3) and does not reimplement it.
- **Not streaming.** Nigerian DTM survey rounds arrive irregularly and months apart across two separate series, so the pipeline checks "does a new round exist?" rather than assuming a fixed weekly feed.
- **Not a production SLA system.** It is a reference implementation with a documented operations handover.
- **Not VBA.** No macros anywhere (the optional Excel export was skipped for v1.0).

**License:** The code and documentation in this repository are released under the [MIT License](LICENSE). That license does **not** cover IOM DTM displacement data, which remains governed by IOM's terms (see [Limitations and attribution](#limitations-and-attribution)).

## Architecture

```mermaid
flowchart LR
    A["1. Ingest (dtmapi + contract + gates)"] --> B["2. Store (bronze/silver Parquet + DVC)"]
    B --> C["3. Baseline (DuckDB gold + A/B backtest)"]
    C --> D["4. Train (MLflow versions + rollback)"]
    D --> E["5. Drift and review (reports + audit log)"]
    E --> F["6. Serve (FastAPI + Docker + runbook)"]
    F --> G["7. Automate (GitHub Actions + Pages + ntfy)"]
    G --> H["8. Publish (README + walkthrough + v1.0)"]
```

| Stage | Module(s) | Key output / guide |
|---|---|---|
| 1. Ingest | `src/dtm_sentinel/source.py`, `contract.py`, `gates.py`, `rounds.py`, `ingest.py` | Validated rounds, `state/latest_round.json` |
| 2. Store | `src/dtm_sentinel/bronze.py`, `silver.py`, `silver.sql`, `dvc.yaml` | Immutable bronze/silver Parquet, `lineage.json` |
| 3. Baseline | `src/dtm_sentinel/baseline.py`, `gold.sql`, `policy.toml` | `baseline.json`, [docs/threshold-policy.md](docs/threshold-policy.md) |
| 4. Train | `src/dtm_sentinel/change_score.py`, `train.py`, `mirror.py` | Local MLflow versions, `candidate`/`production` aliases, Databricks metadata mirror |
| 5. Drift & review | `src/dtm_sentinel/drift.py`, `audit.py` | `reports/`, `audit/events.jsonl`, [docs/review-guide.md](docs/review-guide.md) |
| 6. Serve | `src/dtm_sentinel/serve.py`, `pipeline.py`, `Dockerfile`, `docker-compose.yml` | Read-only API, Docker demo, [docs/runbook.md](docs/runbook.md) |
| 7. Automate | `src/dtm_sentinel/site.py`, `notify.py`, `.github/workflows/*.yml` | CI, month-end check, GitHub Pages status site, `ntfy` alerts |
| 8. Publish | `README.md`, `docs/walkthrough.md`, `LICENSE`, `render.yaml` | Release documentation, walkthrough, optional Render blueprint |

## Quickstart (under 30 minutes)

### Option 1: One-command Docker demo

Requires [Docker](https://docs.docker.com/).

```
docker compose up --build
```

- **No API key:** skips fetching and serves the published reports and 13 waiting flags at `http://127.0.0.1:8000` (`/` status page, `/health`, `/drift-status/<state>`, `/pending`).
- **With an API key:** copy `.env.example` to `.env`, set `DTMAPI_SUBSCRIPTION_KEY` (free key from the [DTM API portal](https://dtm.iom.int/data-and-analysis/dtm-api)), and run the same command. The container fetches data, cleans and scores it, trains a starter model if its volume is empty (`--bootstrap`, demo only), checks the latest rounds, and starts the read-only web service in isolated Docker volumes.

Stop and clean up with `docker compose down -v`.

### Option 2: Local development with `uv`

Requires [uv](https://docs.astral.sh/uv/) (installs Python 3.12 and the locked dependencies).

```
uv sync                               # create .venv with locked packages
uv run pytest                         # run the offline test suite (no API key needed)
uv run dtm-sentinel serve             # read-only web service at http://127.0.0.1:8000
uv run dtm-sentinel site --out-dir _site   # build offline static HTML/JSON status site
```

Full pipeline commands (with a DTM API key in `.env`):

```
uv run dtm-sentinel ingest                                 # fetch, validate, store new rounds
uv run dvc repro                                           # rebuild silver, gold, lineage.json, baseline.json
uv run dtm-sentinel train [--until YYYY-MM-DD]             # train and register candidate model
uv run dtm-sentinel models                                 # list versions and aliases
uv run dtm-sentinel promote [VERSION]                      # promote candidate (or version) to production
uv run dtm-sentinel rollback                               # restore previous production version
uv run dtm-sentinel record                                 # write models/approved.json (promote and rollback do this too)
uv run dtm-sentinel recovery-drill EMPTY_FOLDER            # rebuild the approved model from nothing, compare, roll back
uv run dtm-sentinel drift                                  # check newest rounds, write reports, open flags
uv run dtm-sentinel pending                                # list flags waiting for review
uv run dtm-sentinel review FLAG_ID --confirm --reviewer ID --reason "why"   # or --dismiss / --note
uv run dtm-sentinel history FLAG_ID                        # who decided and why (private, this computer only)
uv run dtm-sentinel evaluate compare                       # our rule against "biggest change first"
```

Browse the local MLflow store with `MLFLOW_DISABLE_TELEMETRY=true` and `uv run mlflow server --backend-store-uri sqlite:///mlflow.db` at `http://127.0.0.1:5000`.

## Walkthrough

Model version 4 (trained on data up to `2026-02-27`) checked Lake Chad Basin Crisis round 52 (`2026-03-31`, 113 areas scored, 7 flagged) and North Central and North West round 19 (`2026-02-28`, 206 areas reported, 193 scored, 6 flagged, 1 went quiet, 8 main-cause changes). All 13 flags are open in [audit/events.jsonl](audit/events.jsonl).

- Step-by-step real run, perturbation walkthrough, and rollback demo: [docs/walkthrough.md](docs/walkthrough.md)
- How to read a report and decide a flag: [docs/review-guide.md](docs/review-guide.md)
- Non-technical operations handover guide: [docs/runbook.md](docs/runbook.md)
- Latest published reports: [North-East round 52](reports/lake-chad-basin-crisis/round-052.md) · [North-Central/North-West round 19](reports/north-central-and-north-west/round-019.md)

## Design decisions and trade-offs

Full dated record: [docs/decision-log.md](docs/decision-log.md) and [docs/tooling-decisions.md](docs/tooling-decisions.md).

- **Why PySpark and Delta Lake were documented but not adopted:** Nigeria-only DTM volume is small — 769 national, 2,174 state, and 17,317 local raw rows in the 2026-12-19 pull, producing 9,634 silver rows in `lineage.json`. DuckDB on Parquet gives open columnar storage, reproducible SQL, and fast local builds on a $0/month stack without cluster overhead.
- **Per-unit change score chosen by backtest:** Each area is scored against its own last 8 round-to-round changes (flag rule in `policy.toml`: more than 2.5 times usual wobble, minimum wobble 0.05, and at least 500 people; [docs/threshold-policy.md](docs/threshold-policy.md)). Method A (last round's value) beat Method B (trend per day) on median log error in all four series/level groups (`baseline.json`: 0.0227 vs 0.0314, 0.0212 vs 0.0423, 0.0841 vs 0.1114, 0.0868 vs 0.1443). `evidently==0.7.23` was dropped because it fails to import on pandas 3.
- **Data quirks handled explicitly:** BA (baseline assessment) and SA (site assessment) are two measurements of the same people and are never summed. North-Central/North-West round 9 Admin 2 figures are excluded from the baseline after checking IOM's published reports (`docs/decision-log.md`, 2026-12-19). Admin codes changed in 2026 (`NGA008` → `NG008`) and are normalized in silver.
- **Privacy and $0/month hosting:** Raw bronze/silver data stays private (drive D DVC remote locally; `/tmp` only during cloud runs, wiped when the job exits). Model files stay local; only settings, scores, and tags are mirrored to Databricks Free Edition. The primary always-on public view is a static GitHub Pages site (`pages.yml`), never sleeping; an optional read-only [render.yaml](render.yaml) blueprint serves the FastAPI app from committed public records without storing state on disk.
- **Rebuild the model, do not publish it:** `models/approved.json` holds the recipe and fingerprint of the approved model. The month-end check rebuilds it from IOM's history and stops if the fingerprint differs, instead of training a stand-in. Trade-off: a correction by IOM to old figures stops the check until a person approves a new version.
- **Append-only audit trail:** Review decisions (`PENDING_REVIEW` → `CONFIRMED` | `DISMISSED`) and follow-up `--note` events are appended to `audit/events.jsonl` and committed to git history. Reviewer names and reasons never enter it: they stay in a private file, linked by a random reference ([docs/publication-record.md](docs/publication-record.md)). Both the web service and static site read live decisions straight from the logbook.

## Reuse in another country

To point DTM Sentinel at a different country covered by DTM API v3:

1. **`src/dtm_sentinel/source.py`:** change `DtMSource(country="Nigeria")` to the target country name (confirm spelling via `DTMApi().get_all_countries()`).
2. **`src/dtm_sentinel/gates.py`:** clear the Nigeria-specific known round gaps and state/LGA quirks, then run an initial `dtm-sentinel ingest --full` and review any new gate errors before deciding whether they are genuine data quirks.
3. **`src/dtm_sentinel/silver.sql` and `src/dtm_sentinel/gold.sql`:** verify whether the country publishes both BA and SA rows (adjust the counting rule if needed) and remove the Nigeria-specific North-Central/North-West round 9 Admin 2 exclusion.
4. **`policy.toml`:** re-run `uv run dvc repro`, inspect `baseline.json` (confirm whether last value still beats trend), and calibrate `window`, `wobbles`, `min_wobble`, and `min_people` to your reviewers' capacity.
5. **`models/approved.json`:** delete it, train and promote your own first model, and commit the new record. It describes the Nigerian model and will refuse other data. Empty `PILOT` in `src/dtm_sentinel/evaluate.py`.
6. **`src/dtm_sentinel/serve.py`:** replace `NIGERIAN_STATES` and `STATE_ALIASES` with the target country's Admin 1 names.

## Automation, status page, and alerts

Three GitHub Actions workflows live in `.github/workflows/`:

- **`ci.yml`** runs on every push and pull request to `main`: lint, format check, strict type check, the offline test suite, static site build, and a read-only Docker container smoke test.
- **`scheduled-check.yml`** checks for a new DTM round at each month's end (days 28–31 at 06:00 UTC, exiting early unless tomorrow is the 1st) or via manual trigger. Raw data stays in `/tmp`; only small public records are committed back when a new round appears.
- **`recovery-drill.yml`**, started by hand, rebuilds the approved model on an empty machine, repeats the published checks and rolls back.
- **`pages.yml`** deploys the static HTML/JSON status site to GitHub Pages when public records change, after a successful round check and twice daily at 05:23 and 17:23 UTC. Each build checks Nigerian publisher feeds and displays up to three displacement headlines from the past 30 days. Recent links are cached between builds. The news panel has no effect on survey data, scores or reviews.
- For a manual news refresh in a local checkout, run `uv run python -m dtm_sentinel.news` before rebuilding the site. Local builds and the read-only service use the saved headlines offline. Opening an article requires an internet connection.

One-time GitHub repository setup (**Settings**):

| Setting | Value | Purpose |
|---|---|---|
| Secret `DTMAPI_SUBSCRIPTION_KEY` | Your free DTM API key | Enables live month-end checks (skips cleanly if unset) |
| Secret `NTFY_TOPIC` (optional) | Private `ntfy.sh` topic name | Sends push alerts for pending reviews and run failures |
| **Pages → Source** | **GitHub Actions** | Publishes the static status site |

## Limitations and attribution

- **No ground-truth event list:** Thresholds are calibrated on historical variation and reviewer workload (about 5.6 alerts/round in North-East and 8.1 in North-Central/North-West over the last 8 rounds in `baseline.json`), not on proven detection accuracy.
- **Not a forecast, not official IOM figures:** Flags highlight unusual round-to-round movements for human inspection; site-coverage changes can move figures as much as population movement.
- **Slow drift and quiet areas:** Gradual multi-round shifts may stay below round-to-round thresholds; areas that stop reporting are listed under **Went quiet** rather than flagged.
- **Unauthenticated reviewer ID:** The CLI records whatever reviewer ID is supplied; git history is the tamper-evidence layer.
- **GitHub 60-day inactivity shutdown:** GitHub automatically disables scheduled workflows in public repositories after 60 days without commits. `scheduled-check.yml` includes a built-in keepalive step that pushes an empty commit if the latest commit is older than 45 days. If the workflow is ever disabled anyway, open the **Actions** tab, select **Scheduled Round Check**, and click **Enable workflow**.
- **Raw data availability:** The full raw datasets stay private. Public reports include selected area counts and changes. The North-East figures match files IOM publishes under CC BY. For North Central and North West, IOM has not answered a permission request ([docs/publication-record.md](docs/publication-record.md)).

Displacement data: International Organization for Migration (IOM), Displacement Tracking Matrix (DTM), <https://dtm.iom.int>. Data accessed through the DTM API.


### AI IDP Monitor

The dashboard shows a bullet-point summary of the survey rounds, pending changes, interpretation and news. Every successful round check refreshes the publisher feeds and rebuilds the summary, even when the review queue is unchanged. Twice-daily news checks also continue. Filtering the table has no effect on this summary. Reading the summary does not trigger a paid model call.

The initial DeepSeek Flash draft was edited against the public observations and dated headlines. It is displayed only for the matching evidence in `reviewed.json`. One trial request used 429 input and 211 output tokens. At peak rates of $0.30 and $1.20 per million respectively, the estimated cost is $0.000382, within the $1.50 total trial limit. Scheduled summaries do not call DeepSeek.

On new inputs the Pages build can run LangGraph with Qwen3.5-0.8B locally on the build machine. The survey and news readers select a caution and headline topics. A rules-based check limits those choices to known labels and matching headline terms. Python calculates the figures from the queue. The output describes headlines only and cannot confirm an event or attribute a survey change to it. If inference fails or the inputs change, a rule-based summary remains available.

To regenerate the optional plan, build the static site first, then run
`uv run --with langgraph==1.3.6 python build_brief.py PATH_TO_LLAMA_SERVER PATH_TO_GGUF _site/pending.json`
and rebuild the site. The Pages workflow pins the runner and model checksums. Only the generated site is published.

### Amina, the AI data journalist

Amina is a fictional assistant. Each question sends the current conversation to DeepSeek Flash through a Cloudflare Worker. The worker reads the dashboard's public `chat-context.json`, which contains survey rounds, review counts, dates, scores and headline references. The browser keeps the conversation in memory for five questions. Reloading clears that copy. The service ledger stores a random session ID and turn numbers, plus the daily group number described below. Visitors should avoid sharing personal details.

The public trial reserves one cent for the earlier summary and one cent for each of up to 149 chat attempts, including failures. The shared SQLite ledger in `chat-service/worker.mjs` reserves each attempt before the provider call. Reloading never resets the shared allowance. Requests are limited to 22,000 UTF-8 bytes of provider payload and 320 output tokens. The allowance assumes the published DeepSeek Flash peak rates above. Recheck pricing before changing the model or caps. One network address can start two conversations a day and all visitors together twelve. This slows down heavy use; someone with several addresses could still use up the trial over a few days. To count visitors, the service stores one of 65,536 daily group numbers, each shared by tens of thousands of addresses, and deletes it on a later day. People sharing an address share the limit. The origin check does not authenticate users.

`node --test chat-service/worker.test.mjs` tests history, duplicates, rushes, restarts, failures and the cap against a pretend provider. `chat-service/questions.json` holds 15 questions with expected facts. On 2027-01-01 the live service passed all of them (`evaluation/amina-2027-01-01.json`, model name `deepseek-flash`, served by DeepSeek-V4.1-Flash-1214 according to DeepSeek's pricing page that day). That is one run: answers vary, and a provider can change the model behind a name. Repeat it with `node chat-service/grade.mjs --live FILE`, which uses 15 of the shared attempts. It starts 11 conversations, so the two-a-day limit per visitor has to be raised for the run.

The Worker deploys separately using `wrangler deploy --config chat-service/wrangler.toml --no-bundle`. Configure `DEEPSEEK_API_KEY` only as an encrypted Worker secret. Preserve the Worker name, Durable Object binding, object name and ledger across releases. Replacing the ledger would reset the trial. Never embed a provider key in the site or its build outputs.

### Dashboard imagery and boundaries

The photographs are historical context. Their licenses are separate from the code license.

- [IDP Camp Maiduguri Borno State Nigeria](https://commons.wikimedia.org/wiki/File:IDP_Camp_Maiduguri_Borno_State_Nigeria.jpg) by Ifeatu Nnaobi (2018), via Wikimedia Commons. The photograph and its cropped, tinted presentation are licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- [An IDP Camp Maiduguri Borno State Nigeria](https://commons.wikimedia.org/wiki/File:An_IDP_Camp_Maiduguri_Borno_State_Nigeria.jpg) by Ifeatu Nnaobi (2018), via Wikimedia Commons. The cropped guide photograph is licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- [Civilian Joint Force members patrol in Maiduguri](https://commons.wikimedia.org/wiki/File:Civilian_Joint_Force_members_patrol_in_Maiduguri.jpg) by C. Oduah, Voice of America (2016), via Wikimedia Commons. Public domain in the United States. Displayed cropped and faded.
- [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) public-domain Admin 1 boundaries at 1:10m, simplified for display. Map shading represents pending review counts. It does not measure security risk.
