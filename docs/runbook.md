# Operations Runbook — DTM Sentinel

A one-page guide for an operations officer who does not work with machine learning or code.

## What this tool does

DTM Sentinel watches official displacement figures published by the International Organization for Migration (IOM) Displacement Tracking Matrix (DTM) for Nigeria. Whenever a new survey round appears, it checks each state and local government area against its own past round-to-round swings and writes a plain-language report.

When an area moves much more than usual for that area, the tool opens a **flag** marked `PENDING_REVIEW` and waits for a person to look at it.

**What it does not do:**
- It is **not a forecast**. It does not predict future displacement.
- It is **not an official IOM finding**. A flag only means "a person should check this figure."
- It does **not** prove an area was calm when no flag appears. Areas with no survey coverage or too little history are not judged.

## Reading the status webpage and links

When the service is running locally (usually `http://127.0.0.1:8000`), four pages are available:

| Address | What it shows |
|---|---|
| `/` | A simple status page: latest survey round per series, every flag waiting for review, and links to each state. |
| `/health` | Whether the service is working (`ok` or `degraded`), which rounds are loaded, and how many flags are waiting. |
| `/drift-status/<state>` | The status for one Nigerian state (for example `/drift-status/Yobe` or `/drift-status/FCT`), including any flags, areas that stopped reporting, and past review decisions. |
| `/pending` | The list of all flags still waiting for a human decision (add `?state=Yobe` to view one state only). |

## What a flag means and how to decide it

A flag is raised when an area's count changes by more than **2.5 times its usual round-to-round swing** and by at least **500 people** (rule details: `docs/threshold-policy.md`).

Before deciding, check:
1. Did the survey team cover fewer or more sites than in the previous round?
2. Is there a known event (attack, flood, relocation, camp closure, or returns)?
3. Did a neighbouring area move by a similar amount in the other direction?

Record a decision from the project folder (full steps: `docs/review-guide.md`):

```text
uv run dtm-sentinel pending
uv run dtm-sentinel review FLAG_ID --confirm --reviewer YOUR_ID --reason "short explanation"
uv run dtm-sentinel review FLAG_ID --dismiss --reviewer YOUR_ID --reason "short explanation"
uv run dtm-sentinel review FLAG_ID --note    --reviewer YOUR_ID --reason "remark without deciding"
```

- **Confirm**: the move appears real.
- **Dismiss**: likely a counting or coverage change, not real movement.
- **Note**: adds context without closing the flag (or explains a correction to an earlier decision).

Your name and reason stay private on this computer (`private/reviews.jsonl`; read them with `uv run dtm-sentinel history FLAG_ID`, and back that folder up). Decisions are **final** and added to an append-only public logbook (`audit/events.jsonl`). The status page shows updated decisions on refresh.

## Areas listed without a flag

- **Went quiet**: reported in the previous round but missing in the newest one. Listed so loss of access is visible, not flagged.
- **Main cause changed**: IOM's main reason label changed. Listed as a note only because labels are broad and wording has shifted over time.

## Who to escalate to

Fill in local names and email addresses when handing over the service.

| Role | When to contact | Contact |
|---|---|---|
| **Field / Operations Focal Point** | A flag looks real or an area went quiet and needs local confirmation | _To be assigned at handover_ |
| **Pipeline Owner** | The service reports `degraded`, a run stops with an error, or a model rollback is needed | _To be assigned at handover_ |
| **IOM DTM Support** | Possible error or inconsistency in the published survey figures | `DTMSupport@iom.int` |

## Troubleshooting

| Symptom | What it usually means | What to do |
|---|---|---|
| `/health` shows `degraded` or returns error 503 | The review logbook or a round report file is unreadable or half-written | Contact the Pipeline Owner; do **not** edit `audit/events.jsonl` by hand. Check git history for the last good copy. |
| `/drift-status/<state>` returns 404 | The state name is misspelled or not a Nigerian state | Use a Nigerian state name such as `Borno`, `Yobe`, `Sokoto`, or `FCT`. |
| `dtm-sentinel ingest` exits with code 1 | Incoming data failed a safety check (missing area code, duplicate row, gap, or date order) | Nothing was saved. Contact the Pipeline Owner to inspect the message before retrying. |
| `dtm-sentinel ingest` exits with code 3 | Could not reach the DTM API, or the API key is missing or expired | Check internet access and confirm `DTMAPI_SUBSCRIPTION_KEY` is valid in `.env`. |
| Too many or unexpected flags after a model change | A newly promoted model version is behaving differently from the last one | Roll back to the previous version: `uv run dtm-sentinel rollback`. Then check `uv run dtm-sentinel models`. |
| "Model version learned from data up to ... which includes this round" | The active model already saw the round being checked, so no flags were opened | Ask the Pipeline Owner to promote a model trained before that round (`dtm-sentinel models`). |
| Pipeline stops with "no version is in production" | No model version is marked `production` yet | Ask the Pipeline Owner to run `uv run dtm-sentinel promote`. |

## Recovering the model on a clean computer

The model file is never published. What is published is `models/approved.json`: the recipe and fingerprint of the production model and of the one before it. A clean computer fetches the survey history, rebuilds the model and compares fingerprints.

**Practise it** (safe: it uses a throwaway folder and only reads the real records):

```text
uv run dtm-sentinel recovery-drill EMPTY_FOLDER            # on this computer
uv run dtm-sentinel recovery-drill EMPTY_FOLDER --fetch --data-dir ANOTHER_EMPTY_FOLDER
```

The second form, or the **Recovery Drill** workflow in the GitHub **Actions** tab, starts from nothing and needs the DTM API key. A pass says `Drill passed: no differences.`

| Message | Meaning | What to do |
|---|---|---|
| `the rebuilt model is not approved version N` | The survey history or the code is not what it was. Usually IOM corrected an old figure. Nothing was put into production. | Pipeline Owner: run `dtm-sentinel ingest --full`, look at the corrections, then train, check and promote a new version. |
| `used the rule ..., but policy.toml says ...` | The alert limits were edited without approving a new model. | Undo the edit, or train and promote a new version. |
| `no model is in production and there is no models/approved.json` | The record is missing. | Restore it from git. Do **not** use `--bootstrap`: that trains a stand-in and is only for a first setup or the demo. |

`WARNING the previous version was not rebuilt` is not a failure: it happens after the rule or scoring code changes. Production works, but this computer has nothing to roll back to.

`promote`, `rollback` and `record` rewrite `models/approved.json`. Commit it each time, otherwise the month-end check keeps using the earlier model.

## Running the self-contained container demo

Anyone with Docker installed can start the whole service in one command:

```text
docker compose up --build
```

- **Without an API key:** the container skips fetching new data and serves the already-published reports and pending flags at `http://127.0.0.1:8000`.
- **With an API key** (placed in `.env`): the container fetches data, builds the cleaned and scored tables, checks the latest rounds (training a starter model if its internal store is empty), and then starts the read-only web service.

To stop it and clean up temporary container storage: `docker compose down -v`.

Container runs store data inside isolated Docker volumes, so they never overwrite your working folder or raw files on your computer.

## Data privacy and credit

- Raw displacement figures (`data/`) and API keys (`.env`) are kept private and are **never** baked into the container image or served by the web service.
- The web service reads only the round reports, review logbook, round tracker, and lineage record.
- Every page carries the required source credit:

> Source: International Organization for Migration (IOM), Displacement Tracking Matrix (DTM), <https://dtm.iom.int>. Data accessed through the DTM API.
