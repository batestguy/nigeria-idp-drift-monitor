# Publication record

What this project makes public, on what basis, and what stays private. Checked on 2027-01-01. This is a working record, not legal advice.

## Basis for publishing

| Survey series | Basis | Status |
|---|---|---|
| Lake Chad Basin Crisis (North-East) | IOM publishes the same survey as [Nigeria Site Assessment Data](https://data.humdata.org/dataset/nigeria-site-assessment-data) under CC BY, which allows sharing and adapting with credit. Our local figures for rounds 51 and 52 match those files in 107 of 107 areas each (`evaluation/open-licence-check.json`, made by `check_open_licence.py`). | Supported by a licence IOM granted, for local area totals in those two rounds. Cause labels were not compared |
| North Central and North West | IOM's [files for this series](https://data.humdata.org/dataset/nigeria-displacement-data-north-central-west-site-assessment-iom-dtm) and the DTM API carry terms that allow non-commercial viewing and downloading, without a right to redistribute or make derivative works. The owner asked IOM for permission on 2026-12-19 and 2026-12-20. No reply was found on 2027-01-01. | **Unresolved.** Published by the owner's decision |

**Owner's decision, 2027-01-01.** Keep both series public without a reply from IOM. No reply is not permission; the owner accepts that risk for the North Central and North West figures.

**Safe option if IOM objects, or if the owner changes their mind.** Remove `reports/north-central-and-north-west/` and that series' lines from the site, and keep the North-East series. Affected: 6 flags, 1 area that went quiet and 8 changes of main cause in round 19. Earlier copies stay in git history.

## What is public

| Output | Fields |
|---|---|
| `reports/` (page and `.json`) | Area names and codes, previous and current figures, change, score, main cause. From the next round on, also model and data fingerprints. The two reports of 2026-12-20 predate that; the recovery drill shows that model version 4 (`models/approved.json`) reproduces their 13 flags and scores |
| `audit/events.jsonl` | The list `PUBLIC_FIELDS` in `src/dtm_sentinel/audit.py`. For a decision: flag, decision, time and a random reference |
| Website pages, `states/*.json`, `pending.json` | The fields above, limited by `ITEM_FIELDS` in `src/dtm_sentinel/serve.py` |
| `chat-context.json` and the chat provider | Area, state, figures, score, date and three headlines. Visitors' questions go to DeepSeek and are not stored by this project. For the daily limits the service keeps one of 65,536 group numbers per conversation, worked out from the visitor's network address, until the first conversation of a later day |
| Workflow artifacts, kept 90 days | The same reports and logbook, `lineage.json`, `baseline.json` |
| Phone alerts (ntfy), off until a topic is set | Area names, change and score |
| `models/approved.json` | Settings, dates, counts and hashes. No area names or figures |
| `evaluation/` | Counts, and Amina's answers to fixed questions about public data |
| MLflow copy on Databricks (not public) | Settings, scores and tags |

## What stays private

Raw and cleaned survey tables, model files, `.env`, evaluation worksheets, and **who reviewed a flag and why** (`private/reviews.jsonl`, ignored by git and Docker). A reviewer on the same machine can read it with `dtm-sentinel history FLAG_ID`. The file exists on one computer only: back it up.

`review` commits under a neutral name, so a reviewer's own git name is not published. GitHub still shows which account pushed the commit.

## Checks

- `tests/test_site.py` plants an invented name and note in the logbook, a report and a hand-edited line, then searches every page, download, chat file and phone alert for them.
- `audit.append` refuses any field that is not on the public list.
- Past exposure: on 2027-01-01 no version of `audit/` in git history held a reviewer name or reason, because no flag had been reviewed. No history needed rewriting.
