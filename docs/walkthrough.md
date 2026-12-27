# Walkthrough

Three concrete ways to inspect how DTM Sentinel behaves: the real Nigeria round check published in this repository, the offline perturbation test of the human review gate, and a model version promote/rollback cycle.

## 1. Real Nigeria check (published reports)

Model version 4 was trained on data up to `2026-02-27` so that the `production` model had not seen the newest round in either series (`docs/decision-log.md`, 2026-12-20). Running `uv run dtm-sentinel drift` produced:

| Series | Round | Reporting date | Reported | Scored | Flagged | Went quiet | Cause changed |
|---|--:|---|--:|--:|--:|--:|--:|
| Lake Chad Basin Crisis | 52 | `2026-03-31` | 113 | 113 | 7 | 0 | 0 |
| North Central and North West | 19 | `2026-02-28` | 206 | 193 | 6 | 1 | 8 |

- Full reports: [round-052.md](../reports/lake-chad-basin-crisis/round-052.md) and [round-019.md](../reports/north-central-and-north-west/round-019.md) (with matching `.json` files).
- Review logbook: [events.jsonl](../audit/events.jsonl) — 13 `opened` events marked `PENDING_REVIEW`.
- Reviewer instructions: [review-guide.md](review-guide.md).

Every flag is a question for a human reviewer, not a finding. For example, Damaturu (Yobe) moved from 22,585 (round 51) to 35,772 (round 52), a rise of +13,187 (+58.4%, score +6.8); Dange-Shuni (Sokoto) moved from 4,615 (round 18) to 90 (round 19), a drop of -4,525 (-98.0%, score -5.9).

## 2. Perturbation walkthrough (offline, no API key)

The automated test suite triggers the entire human review gate using synthetic data shaped like real DTM v3 responses:

1. **Steady baseline:** Rounds 1 to 9 stay steady around 10,000–10,500 people for one local area (`NG001001`), while a second area (`NG001002`) reports steadily around 3,000–3,100 and a third (`NG002001`) stays around 5,000–5,100.
2. **Deliberate perturbation in round 10:** `NG001001` jumps to 20,000; `NG001002` stops reporting; `NG002001` keeps its count steady but changes main cause from `Conflict` to `Natural disaster`.
3. **Drift check runs:** Only `NG001001` is flagged and opened as `PENDING_REVIEW`. `NG001002` appears under **Went quiet** (not flagged). `NG002001` appears under **Main cause changed** (not flagged).
4. **Human review gate:** `dtm-sentinel pending` lists the open flag. `dtm-sentinel review <FLAG_ID> --confirm|--dismiss --reviewer ID --reason "..."` appends a decision to the logbook. A second decision on the same flag is refused because decisions are final; follow-up corrections use `--note`.
5. **Live serving and static site:** Both `dtm-sentinel serve` (`/drift-status/<state>`, `/pending`, `/`) and `dtm-sentinel site` read decisions straight from the logbook, so updated decisions appear immediately even though the original round JSON keeps its creation-time snapshot.
6. **Idempotent rerun:** Running `dtm-sentinel drift` or `dtm-sentinel pipeline` again opens zero duplicate flags.

Reproduce every step offline right now:

```
uv run pytest tests/test_drift.py tests/test_serve.py tests/test_site.py tests/test_pipeline.py -v
```

## 3. Model versions, promotion, and one-command rollback

Every model version records its data hash, git commit, threshold policy, scores, package versions, and lockfile in the local MLflow store (`mlflow.db`, git-ignored). Only summary metadata (never model files or per-area wobbles) can be copied to Databricks Free Edition via `dtm-sentinel mirror`.

```
uv run dtm-sentinel train --until 2024-12-31   # fit a candidate on earlier rounds only
uv run dtm-sentinel models                     # list versions and candidate/production aliases
uv run dtm-sentinel promote                    # move candidate to production
uv run dtm-sentinel rollback                   # restore the previous production version in one command
```

`train` refuses to run on uncommitted code or stale data (`dvc.lock` mismatch). A version that already learned from the round being checked emits a warning and opens no flags, because it has already seen the answer.
