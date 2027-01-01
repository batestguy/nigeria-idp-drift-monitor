# Decision log

Short, dated record of project decisions that are not tool choices. Tool choices and their sources are in `docs/tooling-decisions.md`. Newest first.

## 2027-01-01: improvement plan, steps 1 to 5

**Owner's decisions.** Keep publishing both survey series although IOM has not replied (requests sent 2026-12-19 and 2026-12-20). Carry out the rest of the improvement plan and invite outside testers by email.

**What was found.** IOM publishes the North-East site assessment, round 52 included, under CC BY on the Humanitarian Data Exchange. Our local figures match it exactly (107 of 107 areas, rounds 51 and 52). The North Central and North West files carry restrictive terms, so that series still rests on the owner's decision alone. See `docs/publication-record.md`.

**Design choices.**
- **Reviewer names and reasons move to a private file.** The public logbook keeps the decision, the time and a random reference. Alternative: hide names only on the website. Rejected, because the logbook itself is public. The cost is a file that exists on one computer.
- **The approved model is rebuilt, not stored online.** Alternatives: a private repository, or an encrypted copy in this one. Both would send the model file off the owner's machine and add a secret to look after. Training takes seconds and the runner already fetches the full history, so a public recipe and fingerprint are enough. If anything differs, the run stops. Until now the month-end job trained and promoted a stand-in by itself.
- **The backtest states its expected figure** instead of working it back from the error, which missed falls to zero. No stored area has a zero, so `baseline.json` is unchanged.
- **Limits for Amina are per conversation start,** so nobody is cut off midway: two a day per network address (counted in shared groups, not as identities), twelve a day in total, 149 attempts for the lifetime of the trial (unchanged).
- **An independent review of this work by a second AI agent** found four faults before release: recovery could leave the older model in charge, a rule change could stop the month-end job, review commits carried the reviewer's git name, and the visitor limit was lost when the chat service slept. All were fixed and tested.
- **No flags were reviewed by the AI assistant.** The 13 open flags wait for a person.

## 2026-12-27: stage 8 publication polish, walkthrough, license, and Render blueprint

**What was added.**
- **`LICENSE` (MIT):** Covers code and documentation only, explicitly excluding IOM DTM displacement data.
- **`docs/walkthrough.md`:** Documents the published round 52 / round 19 check (13 flags waiting for review), the offline perturbation walkthrough (`tests/test_drift.py`, `test_serve.py`, `test_site.py`, `test_pipeline.py`), and the promote/rollback commands.
- **`README.md`:** Rewritten in the final Stage 8 order (what it does → architecture → quickstart → walkthrough → design decisions and trade-offs → reuse in another country → automation → limitations and attribution), with every metric traced to `lineage.json`, `baseline.json`, `reports/`, `audit/events.jsonl`, or `docs/decision-log.md`.
- **`render.yaml`:** Optional read-only Render blueprint (free Docker web service reading only committed public records; stores nothing on Render's ephemeral disk). The primary always-on view remains GitHub Pages.

**Still optional for the owner after v1.0.0.** Recording a 3-minute recruiter walkthrough video, archiving a Zenodo DOI, deploying the optional Render blueprint, and reviewing the 13 open flags.

## 2026-12-27: stage 7 automation, static status page, and notifications

**Design decisions.**
- **Stateless month-end runner (`pipeline.py --only-if-new-round`).** GitHub Actions runners start with an empty disk, so the scheduled workflow compares only the small national (Admin 0) table against `state/latest_round.json` first and exits immediately when there is no new round. When a new round appears, raw bronze/silver/gold data and an ephemeral MLflow store live only in `/tmp` during the job and are wiped when it ends; no raw DTM data enters git or cloud storage ($0/month). The private DVC archive stays on drive D.
- **Built-in 45-day keepalive instead of a third-party Action.** GitHub's 60-day auto-disable rule for scheduled workflows on public repositories was confirmed on 2026-12-27 (`docs.github.com`). Rather than adding an external dependency, `scheduled-check.yml` pushes an empty commit if the last commit is older than 45 days.
- **Static status page (`site.py`).** Reuses `serve.py`'s helpers and live audit-state logic to generate `.nojekyll`, `index.html`, `health.json`, `pending.json`, and per-state HTML/JSON pages with relative links only, so it works on GitHub Pages under the repo subpath and directly from `file://`. `pages.yml` listens to both `push` and `workflow_run` (after `Scheduled Round Check` completes), because commits pushed with the default `GITHUB_TOKEN` do not trigger a separate `push` workflow.
- **Push notifications (`notify.py`).** Uses the Python standard library to post plain-text alerts to `ntfy.sh` (free hosted limits re-checked 2026-12-27: 4,096 bytes per message, 250 messages/day, 60-request burst refill 1/5s). Skips cleanly when `NTFY_TOPIC` is unset or no flags await review; trims messages to 4,096 bytes; also sends high-priority failure alerts.
- **Stage 6 live API check note.** On 2026-12-27 IOM DTM API v3 returned 0 rows for Nigeria (`CountryName='Nigeria'`, `Admin0Pcode='NGA'`) and Chad while `get_all_countries` returned 54 countries. The contract gate stopped the live container run safely; the full Linux container pipeline was verified on a read-only copy of the stored bronze rounds.

## 2026-12-27: stage 6 serving, container setup, and runbook

**Owner's choices.** Start stage 6 while leaving the 13 open flags unreviewed so the waiting-for-review view shows real items. Skip the optional `openpyxl` Excel export for now.

**Design decisions.**
- **Read-only web service (`serve.py`).** FastAPI exposes `/`, `/health`, `/drift-status/{state}`, and `/pending`. It reads only `reports/`, `audit/events.jsonl`, `state/latest_round.json`, and `lineage.json` on each request, never raw `data/`, `mlflow.db`, or `.env`, and never writes to disk. Review decisions always come live from `audit/events.jsonl` because the cached `"review"` field inside `round-NNN.json` goes stale as soon as a reviewer appends a decision.
- **Self-contained accessible status page.** `GET /` serves semantic HTML5 with inline CSS (no external CDN links), WCAG 2.2 AA structure (skip link, landmarks, table captions and headers, high-contrast colors, visible focus outlines, text status labels), and escapes every dynamic value.
- **Isolated Docker Compose setup.** The `pipeline` service runs `dtm-sentinel pipeline` (`ingest -> silver -> baseline -> bootstrap model if needed -> drift`) into named Docker volumes (`dtm_data`, `dtm_mlflow`, `dtm_outputs`), never bind-mounting the repo tree or Windows `mlflow.db` (whose `file:///D:/...` artifact URIs do not work inside Linux). Without `DTMAPI_SUBSCRIPTION_KEY`, `pipeline` seeds the committed public outputs into `dtm_outputs` and exits 0 so the demo still works with no key. The `api` service has no `.env`, no access to raw data or MLflow, and mounts `dtm_outputs` read-only.
- **Container bootstrap training.** Because a container has no `.git` checkout or DVC remote, `pipeline.py` calls `train.train` directly with container metadata (`source = pipeline-bootstrap`, `dtmapi_version`, `python_version`) when the container's MLflow store has no production model yet, using a cutoff one day before the earliest series' newest round so the bootstrap check still flags new rounds.
- **One-page runbook (`docs/runbook.md`).** Written for a non-technical operations officer, with escalation placeholders, plain-language troubleshooting, and Docker instructions.

## 2026-12-20: publish stage 5 output now, not on 2027-01-05

**Owner's decision.** The first reports and the review logbook are pushed to the public repo on 2026-12-20, two weeks before the date given to IOM, because of time. If IOM objects, the `reports/` and `audit/` folders are removed in a new commit. Removing them does not erase them from git history, which anyone who cloned or forked the repo keeps; rewriting history was not planned. Raw bronze/silver data stays private (unchanged).

**First real check.** Version 4 (data up to 2026-02-27) was trained and promoted so that production had not seen the newest rounds: Lake Chad Basin round 52 (2026-03-31) and North Central and North West round 19 (2026-02-28). `dtm-sentinel drift` opened 13 flags (7 and 6), listed 1 area that went quiet and noted 8 changes of main cause. Version 3 (data up to 2026-03-31) remains registered; `rollback` returns to it.

## 2026-12-20: stage 5 choices, publishing, and no Evidently

**Owner's decisions.**
- **Areas that stop reporting** are listed in a separate "went quiet" section of each round's report: no flag, no review. Going quiet often means access was lost; that is worth seeing but is not a change in the figure.
- **The `production` model version decides the flags**, so `promote` and `rollback` change what is flagged. The gold `alert` column, whose limits are updated every round from the rounds before the one judged ("on-the-day limits"), is listed beside it for comparison only. A version that already learned from the round it judges has seen the answer (its limits include that change), so its report is written but no flag is opened: an opened flag can never be withdrawn. In normal use the check runs before the next training run, so production has not seen the new round. Only the newest round of each series is checked; rounds skipped between runs are named in a warning, not checked afterwards. A flag's ID is series, round, level and area, not the model version: a flag opened by one version stays open after a promote or rollback and is listed as "still waiting". The logbook is append-only by design and by git history; nothing stops a hand edit, and the reviewer ID is not authenticated.
- **A change of main cause** is a note beside the area, not a flag: the cause labels are coarse and IOM's wording changed over time.
- **Publishing.** The owner decided to publish stage 5 reports and the review log in the public repo. Raw bronze/silver data stays private (unchanged). On 2026-12-20 the owner emailed DTMSupport@iom.int asking for written permission, describing exactly what will be published, and stating the plan to start publishing on 2027-01-05 and to take the reports down if IOM objects. This supersedes "no stage 5 output in public until settled" (2026-12-19 entries below). Silence is not permission; the risk is the owner's informed choice. Every report carries the credit line the [DTM terms](https://dtm.iom.int/terms-and-conditions) require. Re-read live on 2026-12-20: the terms (dated 2017-02-24, heading "Intellectual Property") allow non-commercial viewing and downloading "without, inter alia, any right to sell, resell, redistribute or create derivative works therefrom", and "explicit prior written permission of IOM" for reproduction and distribution. The [API page](https://dtm.iom.int/data-and-analysis/dtm-api) has no terms of its own and points to that page. The API key portal's own terms were not read.
- **No Evidently (option A).** `evidently==0.7.23`, the newest release on 2026-12-20, fails on import with pandas 3.1.2 (`ImportError: cannot import name 'infer_dtype_from_object'`); it also adds about 50 packages, including a web server and a usage-reporting package (`iterative-telemetry`). It was removed again. Each round's report is a plain page written by the project itself. Alternatives: downgrade pandas to 2.x for the whole project, or wait for an Evidently release that supports pandas 3. Evidently never decided alerts (tooling decision 4), so no alert behaviour changes.

## 2026-12-20: Databricks Free Edition replaces DagsHub for hosted runs (stage 4 step e)

**What happened.** On 2026-12-20 DagsHub's sign-up page read "Registration is closed. New accounts cannot be created at this time." No announcement explaining it was found. Alternatives were compared (self-hosted MLflow on Hugging Face Spaces or Render with a free Neon database, Weights & Biases, Comet, Databricks). The owner chose Databricks Free Edition, partly because MLflow on Databricks is a widely recognised skill. Job-ad surveys put MLflow in just under a third of MLOps postings ([LevStack](https://levstack.io/en/blog/mlops-resume-keywords-ats-2026/), method unverified); no reliable count for Databricks was found.

**Decision.** `dtm-sentinel mirror` (or `train --databricks`) copies finished local runs to the Databricks experiment `/Shared/dtm-sentinel`: settings, scores and tags only, plus `model_version`, `local_run_id` and `model_file = kept local` tags. No file is ever sent, so the model file and its per-area wobbles stay local, as the owner decided, even though the workspace need not be private. The local store stays the master copy, and the registry with its `candidate` / `production` aliases stays local, because Unity Catalog aliases need an uploaded model. `mlflow.*` tags are not copied (they name the local Windows user and paths), except the run name. Databricks adds its own `mlflow.user` tag holding the login email, visible to anyone who can see the workspace.

**Checked.** Databricks' [Free Edition limits page](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations) (updated Nov 16, 2026, read 2026-12-20): no cost, "meant for non-commercial use", serverless compute with a daily quota, and accounts inactive "for a prolonged period" may be deleted. It says nothing about MLflow, access tokens or public viewing. In practice, on 2026-12-20, a personal access token from the laptop reached the workspace, and versions 1 to 3 were copied: all three FINISHED, settings and scores identical to the local runs, zero files. A test fails if any file reaches the target store; it was confirmed to fail when the copy step was changed to send one.

**Known issue fixed.** MLflow prints an emoji after each remote run, which the Windows console cannot show; the first copy stopped with a complete run still marked RUNNING (repaired by hand). The CLI now replaces such characters, and any failure marks the copied run FAILED so the next `mirror` sends it again.

**Still open.** Whether strangers can view the workspace without logging in (probably not), so the public view remains the planned GitHub Pages status page. The token expires after 90 days. The DVC remote decision before stage 7 had assumed private DagsHub; it needs a new answer.

## 2026-12-20: check for a new round at each month's end, not daily

**Decision (owner's choice).** The scheduled workflow (stage 7) checks for a new round once, on the last day of each month, and can also be started by hand ("check now", `workflow_dispatch`). This replaces the daily check in the original plan.

**Why.** Rounds are far apart and irregular. Gaps between consecutive rounds, from `data/gold/features.parquet` (Admin 2, first reporting date per round, days ÷ 30.44):

| Series | Rounds | Typical gap (median) | Shortest | Longest |
|---|---|---|---|---|
| North-East (Lake Chad Basin Crisis) | 52, Dec 2014 to Mar 2026 | 2 months | 1 | 8 |
| North-Central and North-West | 17, Aug 2019 to Feb 2026 (rounds 3 and 9 absent) | 4 months | 1 | 13 |

North-East gaps have lengthened: mostly 2 months in 2015 to 2018, 3 to 8 months since 2023.

**What it costs.** A new round waits on average about 15 days, at most about a month, before its alerts reach a reviewer (daily: under a day; weekly, the recommended option: up to 7 days). The manual button covers the case where the owner knows a round is out. How long DTM takes to put a round on the API after its reporting date was not checked; if that lag is already weeks, the extra wait matters less.

**For the build.** GitHub's schedule syntax has no "last day of month": schedule on days 28 to 31 and exit early unless tomorrow is the 1st. Scheduled runs can start late under load. The 60-day inactivity shutdown still applies, so the keepalive step (tool decision 6) stays.

## 2026-12-19: stage 4 built locally (steps a to c), three versions registered

**What exists.** `dtm-sentinel train [--until DATE]`, `promote [VERSION]`, `rollback` and `models` (`train.py`, with the model itself in `change_score.py`). Versions 1, 2 and 3 were trained from commit `8a89b96` with the cut-offs planned below. The owner then practised on the real store: promoted version 2, promoted version 3, rolled back to 2, and promoted 3 again. Version 3 now holds both `candidate` and `production`. Step d (tour of the MLflow screen) was finished on 2026-12-20; step e (DagsHub) remains.

**Choices made while building.**
- **The model file holds only each area's wobble, not its latest figure.** The caller passes the previous and the new figure. Less to leak, but it is still per-area information derived from DTM data, so `train` only writes to the local store.
- **Training refuses to run** on uncommitted code or when the data does not match `dvc.lock`; otherwise the recorded commit and data hash could be untrue.
- **`rollback` follows a list** of replaced production versions kept as a tag on the registered model, so it can be repeated to go further back.
- **Training is not a `dvc.yaml` stage**: every run adds a new version, so it is a deliberate act and not a rebuild.

**How old limits behave on later rounds.** Local areas, total alerts, from the `later.*` metrics of each run. Both columns count only areas that both can score; "refreshed" means limits recalculated every round.

| Version | Series | Later rounds | Frozen limits | Refreshed limits | Same alerts |
|---|---|---|---|---|---|
| 1 (to 2023) | North-East | 6 | 49 | 41 | 40 |
| 1 (to 2023) | North-Central/North-West | 6 | 50 | 48 | 38 |
| 2 (to 2024) | North-East | 3 | 29 | 29 | 27 |
| 2 (to 2024) | North-Central/North-West | 3 | 29 | 26 | 22 |

State alerts were identical. Frozen limits raised as many alerts or somewhat more, and in North-Central/North-West about a quarter of them were different ones. That favours retraining when new rounds arrive, but it rests on 3 to 6 rounds, says nothing about which alerts are right, and is not a clean test because the rule was chosen on all rounds. Version 3 has no later rounds, so it has no result.

**Checked.** The rule is written twice (SQL in stage 3, Python in the model). On each area's first round after the cut-off the two must agree: they do on all 326 rows (version 1) and 321 rows (version 2). The stage 3 tables are byte-identical after `baseline.py` was reorganised. 65 tests, ruff and mypy pass.

## 2026-12-19: stage 4 plan (training and model registry)

**Decisions (owner approved).**

1. **The model is the stage 3 change score**, not an isolation forest. What it "learns" is each area's usual wobble. Why: there is no list of confirmed events, so nothing could show that a forest is better, and a reviewer needs a reason they can read ("3 times this area's normal"). A forest may be added later as a comparison only.
2. **MLflow runs locally first, DagsHub is connected afterwards.** Nothing can leak while what is safe to share is being settled, and the tool is learned before the hosting. Cost: the versions must be logged again to DagsHub. Alternatives considered: DagsHub from the start, Weights & Biases, a self-hosted server.
3. **Three versions, separated by what they are allowed to know.** Each uses only rounds with a reporting date up to its cut-off, and is then run on the later rounds it has not seen.

| Version | Data up to | Last round used (North-East / North-Central and North-West) | Later rounds to test on |
|---|---|---|---|
| 1 | 2023-12-31 | 46 / 13 | 6 / 6 |
| 2 | 2024-12-31 | 49 / 16 | 3 / 3 |
| 3 | all data | 52 / 19 | none yet |

**What the test on later rounds can show.** Whether an older version starts to flag too much or too little, so how often the reference needs refreshing. Not whether the flags are right. It is not a clean out-of-sample test either: the window and the 2.5 limit were chosen after looking at all rounds. Version 3 has no unseen rounds, and its test result must be left empty, not zero.

**Steps.** (a) A `train` command that logs settings, metrics, the DVC data hash, git commit, `dtmapi` and Python versions and the lockfile. (b) Build the three versions. (c) `promote` and `rollback` commands that move the `production` alias. (d) Walk through the MLflow screen. (e) Connect DagsHub.

**What must not be published.** The `reference` table holds each area's latest displacement figure, so neither it nor a model file containing it goes to a public DagsHub project. Only settings, summary metrics and hashes are candidates, and the open terms-of-use question still applies.

**Done so far.** `mlflow==3.18.2` is in the project environment. Adding it moved two indirect packages to older versions (`cryptography` 51.0.1 to 50.0.2, `python-dateutil` 4.0.0 to 2.9.0.post0); all 56 tests, ruff and mypy pass. The local store is `mlflow.db` and `mlartifacts/` in the repo folder, both ignored by git, with an empty experiment `dtm-sentinel`. In a throwaway store, two versions were registered, version 2 promoted and version 1 restored through the `production` alias; the right version answered each time.

**Not checked.** Whether DagsHub supports aliases and MLflow 3.x clients, and whether its public experiments can be read without logging in: its pages do not say. Commands in this project must set `MLFLOW_DISABLE_TELEMETRY=true`, because MLflow collects anonymous usage data by default.

## 2026-12-19: stage 3 baseline choices

**Decisions (owner approved), with evidence in `docs/threshold-policy.md`:** causes compared in three groups; "normal" is an area's last 8 changes; alerts at 2.5 times the usual wobble and at least 500 people; the expected figure is the last round's value, because the trend method had a larger error in every group.

**A bug found by recomputing.** The first version counted each area's first figure as a jump from 1 person, which stretched its limits for 8 rounds and hid alerts. An independent pandas calculation exposed it. After the fix, wobble and alert agree on all 9,462 rows, and a test covers it.

**Left for later.** Logging the backtest to MLflow moves to stage 4, when MLflow is added. No baseline plots yet. Areas that stop reporting raise no alert; stage 5 must list them.

## 2026-12-19: North-Central/North-West round 9, local figures not used in the baseline

**Decision.** Stage 3 ignores the Admin 2 (local area) figures of North-Central/North-West round 9 (December 2021) and keeps its Admin 1 (state) totals. Bronze and silver keep the round as received. For local areas, round 10 is compared with round 8. Applied in `gold.sql`.

**Why.** The local figures served by the API disagree with IOM's own publications for the same round:
- The API's eight state totals equal the [round 9 report](https://migration.iom.int/sites/g/files/tmzbdl1461/files/reports/Round%209%20North-central%20and%20North-west%20mobility%20report.pdf) (March 2022) exactly.
- None of the 17 round 9 local figures read from that report and the [population variation dashboard](https://migration.iom.int/sites/g/files/tmzbdl1461/files/reports/DTM%20Nigeria%20-%20NCNW%20Round%209%20Dashboard%20of%20IDP%20Population%20Variation_0.pdf) matches the API. Guma is 123,989 in the report and 57,212 in the API; Sabon Birni is 13,626 and 10,426. The dashboard's round 8 figures do match the API.
- Some values sit on the wrong area: the API gives Sabon Birni's 13,626 to Shagari, and Rabah's 10,426 to Sabon Birni. Whether all the differences come from mislabelling is not established.
- IOM's [round 9 location assessment file](https://data.humdata.org/dataset/nigeria-displacement-data-north-central-west-location-assessment-iom-dtm) covers fewer people (788,284 against 969,757), so it cannot replace the API figures. Summed by local area, it is close to API rounds 8 and 10 (median absolute log difference 0.06 and 0.19) and far from API round 9 (0.93).

All sources accessed 2026-12-19. Alternatives: drop the round entirely (loses state totals that are confirmed), or keep it (false jumps would loosen the local thresholds).

**Contact with IOM.** The owner will follow up at the end of the project. Until permission is settled, the terms-of-use entry below still applies: no raw data and no stage 5 output in public. The same licence text appears on the Humanitarian Data Exchange page, so that check is closed.

## 2026-12-19: stage 2 storage choices

**The private data copy lives in a folder on the owner's drive D** (a DVC "local remote"; owner's choice). The path is in `.dvc/config.local`, which is not committed. It replaces DagsHub as the DVC remote for now; DagsHub is still planned for MLflow. Alternatives offered: a private DagsHub project, a private Google Drive folder. Costs accepted: no copy outside this computer, and a scheduled GitHub Action cannot reach the folder, so **this must be revisited before stage 7**.

**Corrections by IOM: the newest version is used, and reported.** Every version stays in bronze. `lineage.json` lists each round with more than one version. A version is compared with the newest stored one, so a correction that is later undone is also recorded.

**The whole history is fetched whenever a new round appears or no data is stored.** This replaces the stage 1 choice of fetching only new rounds, which could not see corrections and left a fresh clone with no data. The daily check still makes one small request. A correction can go unseen until the next round arrives; `--full` forces a check.

**Counting details, settled from the data** (pull of 2026-12-19, 17,317 local rows):
- North-East round 26, the 11 SA rows under the wrong state: grouped by the state they list, SA equals BA exactly in all six states; grouped by local area code it does not. So the state is right and the area is wrong. They count towards the state's sex share and are left out of the local one.
- In 15 rounds BA and SA carry different reporting dates. A round takes the date of the measurement that is counted.
- Cause labels differing only in capitals are merged. `Conflict` and `Conflict/violence` are kept apart: the second appears from North-East round 50 and North-Central/North-West round 14, so it looks like a relabelling, and stage 3 must decide before using the dominant cause.
- The two survey series overlap in some states and dates (for example Bauchi and Taraba in early 2021). They are separate series and must not be added together.

**Checked.** The silver tables hold 510 state rows and 9,124 local rows. Recomputing them with pandas from the stage 1 CSV files gave the same counts, measurement, dates and sex shares for every row. The build also stops unless each round's state and local totals equal the national table.

**Known limits.** Female share is missing for 3,102 of 9,634 rows, where no SA split exists. Origin of displacement stays in bronze only.

## 2026-12-19: what the real data looks like, and how ingestion treats it

Figures below come from a live v3 pull on 2026-12-19 (`uv run dtm-sentinel ingest --full`; 769 / 2,174 / 17,317 rows at Admin 0 / 1 / 2). Source: International Organization for Migration (IOM), DTM API, Displacement Tracking Matrix, accessed 2026-12-19.

**Two measurements of the same people.** The response variables table in the [API documentation](https://dtm-apim-portal.iom.int/baseline-assessment-api-technical-documentation) defines `assessmentType` as BA (baseline assessment) and SA (site assessment). Many rounds carry both. They must never be added: North-East round 37 is 2,191,193 in each, and the [published round 37 dashboard](https://dtm.iom.int/sites/g/files/tmzbdl1461/files/reports/DTM%20Round%2037%20Baseline%20Dashboard.pdf) also says 2,191,193. Ingestion keeps both, as received.

**Decision (owner approved 2026-12-19): which one to count, applied in stage 2.** BA where it exists, SA otherwise, with one exception: North-East round 21 uses SA. The sex split always comes from SA, as a share. Evidence:
- Where the totals differ in a fully covered round (North-East 15), BA (1,832,743) matches the Round XV report as quoted in search results; the report itself was not opened. SA is 1,811,663.
- Comparing each version with the neighbouring rounds, area by area, BA fits better or about equally in every round that has both from North-East round 13 on, except round 21, where BA puts 65% of people in different areas from SA and fits far worse (misfit 1.31 against 0.05).
- Before North-East round 13, SA covers only some areas.
- From North-East round 41, and North-Central/North-West round 10, only SA exists. The switch is a change of instrument and stage 3 must check it is not mistaken for drift.

An earlier proposal (SA whenever it covers at least as many areas) was dropped because it picks the worse version in rounds 15, 26, 28, 30, 32 and 35.

**Known quirks, listed in `gates.py` so the backfill passes.** Any new case of the same fault stops the run.
- North-Central/North-West has no round 3.
- North-East round 26: 11 SA rows list a local area under the wrong state.

**Area codes changed in 2026** from `NGA008` style to `NG008`. Both are accepted at ingestion; stage 2 must normalise them or every area will look new.

**Errors or warnings.** Changed columns, invalid values, duplicate keys, unexplained round gaps, dates going backwards, areas under the wrong state, and levels that disagree stop the run and save nothing. A drop of more than 20% in areas covered only warns, because it can be real (unreachable areas). Level totals must match exactly; they do in all history.

**Known limits.** (Superseded by the stage 2 entry above: later runs fetched only newer rounds.) One SA row (North-East round 5, Abuja Municipal) has a sex split that does not add up to its total; it is not gated.

## 2026-12-19: DTM terms of use

**Found.** The [DTM terms](https://dtm.iom.int/terms-and-conditions) (dated 2017) allow viewing and downloading for non-commercial use, without a right to "redistribute or create derivative works", require crediting DTM, and require IOM's written permission for reproduction and distribution. They are written for the DTM website; the [API page](https://dtm.iom.int/data-and-analysis/dtm-api) links to them but does not say whether they govern API data. The licence on the Humanitarian Data Exchange copy was not readable (HTTP 403) and is still unchecked.

**Decision (existing repo rule applies).** Raw bronze/silver data goes to a private remote only; users fetch their own with their own key.

**Open, must be settled before stage 5 output is public.** Whether publishing drift reports and per-area change figures counts as derivative work. Plan: ask IOM in writing (DTMSupport@iom.int).

## 2026-12-17: stage 1 ingestion choices

**Test fixtures are synthetic.** Committed test samples copy the shape of real DTM v3 responses (same columns, types and envelope) but use invented areas and counts. Real responses stay on the owner's machine only (`data/`, ignored by git). Why: the repo is public and the DTM/IOM terms on republishing raw figures are not yet checked; synthetic fixtures are safe either way.

**Fetch Admin 0, 1 and 2.** Drift is watched at Admin 1 (state) and Admin 2 (LGA). Admin 0 (national) is fetched as a consistency check that the levels agree; the tolerance for disagreement is set once real data has been looked at.

**Full history on the first run, then new rounds only.** The first run backfills every available round so stage 3 has the longest history to learn from and to backtest methods A and B; later runs fetch only rounds newer than `state/latest_round.json`. Rounds are tracked per DTM operation (North-East and North-Central/North-West have separate series).

**Pre-flight, 2026-12-17.** `https://dtmapi.iom.int/v3/displacement/country-list` without a key answers HTTP 401 (service up, key required); a deliberately invalid host fails to connect. The client reads the key from the `DTMAPI_SUBSCRIPTION_KEY` environment variable (dtmapi 0.2.1 source).

## 2026-12-17: commit author email

**Decision.** Commits in this repo use the owner's GitHub no-reply address (`<id>+<username>@users.noreply.github.com`), set in this repository's local git config only. The first two commits, which carried a personal address, were rewritten to the no-reply address and force-pushed.

**Why.** The repo is public, and every commit's author email is visible to anyone. The repo was minutes old with no forks, clones or collaborators, so rewriting history was cheap then and would only get harder later.

**What this does not fix.** Copies made before the rewrite (GitHub's event feed, any crawler that fetched the repo in those minutes) may still hold the old address. Other repositories are unaffected, because the global git config was not changed.

## 2026-12-17: Python environment

**Decision.** `uv` manages the project: Python 3.12 (`.python-version`), exact versions locked in `uv.lock`, project environment in `.venv/` inside the repo on drive D. uv's global settings (cache and Python install folders on drive C) are left at their defaults, as the owner chose.

**Why.** One command (`uv sync`) gives a stranger the identical environment, which is the reproducibility promise of the project. Leaving uv's defaults avoids changing a machine-wide tool used by other projects.

**Checked.** Versions on PyPI on 2026-12-17: dtmapi 0.2.1, pydantic 2.14.4, pandas 3.1.2, evidently 0.7.23, mlflow 3.18.1, all supporting Python 3.12. Environment runs Python 3.12.13; `ruff check`, `mypy src` pass; pytest runs with no tests yet.

## 2026-12-17: repository name

**Decision.** Public repo `nigeria-idp-drift-monitor` (owner's choice). The project keeps the name DTM Sentinel in its documents.
