# Review guide

How to read a round report and decide a flag. Written for the person who reviews, not for developers.

## Where things are

- `reports/<series>/round-NNN.md`: one page per survey round checked, for people. A `.json` file with the same name holds the same content for programs.
- `audit/events.jsonl`: the public logbook. One line per event: a flag opened, confirmed, dismissed, or a note. Lines are only ever added, never changed or removed.

The two survey series are checked separately: `lake-chad-basin-crisis` (North-East) and `north-central-and-north-west`.

## Checking for a new round

```
uv run dtm-sentinel ingest     # fetch, if IOM has published a new round
uv run dvc repro               # rebuild the tables
uv run dtm-sentinel drift      # check each series' newest round, write reports, open flags
```

`drift` uses the model version marked `production`. If that version already learned from the round, it writes the report but opens no flags, because it has already seen the answer. Only the newest round of each series is checked. Any rounds skipped since the last check are named in a warning.

## What a report says

- **Flagged**: areas whose figure moved much more than usual for that area (rule: `docs/threshold-policy.md`). **Score** is the change measured in the area's usual round-to-round wobble: +6.8 means a rise about 6.8 times bigger than normal. A flag needs a score beyond ±2.5 and a change of at least 500 people.
- **Went quiet**: areas that reported last round but not this one. Listed, not flagged, because a missing figure usually means access was lost, not that people moved.
- **Main cause changed**: IOM's main reason for displacement changed for the area. A note only, because the labels are broad and their wording has changed over time.
- **Not judged**: areas with too little history when the model was trained. Empty means "not scored", never "no alert".

A flag is a question, not a finding. A change in which sites the teams reached can move a figure as much as people moving.

## Deciding a flag

```
uv run dtm-sentinel pending
uv run dtm-sentinel review FLAG_ID --confirm --reviewer YOUR_ID --reason "one sentence"
uv run dtm-sentinel review FLAG_ID --dismiss --reviewer YOUR_ID --reason "one sentence"
uv run dtm-sentinel review FLAG_ID --note    --reviewer YOUR_ID --reason "one sentence"
git push
```

- **Confirm**: the change looks real, for example it matches news of attacks, returns, floods or a camp closure.
- **Dismiss**: a false alarm, for example sites added or dropped, a boundary or name change, or a figure that bounces back in the next round.
- **Note**: a remark without a decision, for example "asked IOM, waiting".

Every review records your reviewer ID, the time (UTC) and your reason. **Your ID and reason stay private.** They go to `private/reviews.jsonl` on this computer, which git ignores. The public logbook gets the decision, the time and a random reference that links the two. `review` commits the public logbook and nothing else. Use `--no-commit` to skip the commit.

To see who decided a flag and why, on the same computer:

```
uv run dtm-sentinel history FLAG_ID
```

Back up the `private/` folder. If it is lost, the public decisions remain but nobody can say who made them or why.

**Decisions are final.** A confirmed or dismissed flag cannot be changed. To correct one, add a note that says why, so the record keeps both the decision and the correction. Do not edit `audit/events.jsonl` by hand: the reviewer ID is not checked, and only the git history protects the record.

## Questions to ask before deciding

1. Did the number of sites or wards covered change? Check the IOM round report for the area.
2. Is there an event that explains it: an attack, an eviction, a relocation, a return programme, a flood?
3. Did a nearby area move the other way? People may have moved within the region.
4. Is the change mostly in one sex or age group? That often points to a counting change.

## Publishing and its limits

Reports and the public logbook are in this repository by the owner's decision of 2026-12-20. What is public, and on what basis, is in `docs/publication-record.md`. Raw data is not public. If IOM objects, `reports/` and `audit/` will be removed in a new commit. Reports are not forecasts and not official IOM figures.
