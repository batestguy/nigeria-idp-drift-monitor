# Evaluation protocol, version 1

How to find out whether the alerts are useful. Written on 2027-01-01, before the next survey round. **Accuracy is unknown until people complete it.**

## Frozen for the next round

| Item | Value |
|---|---|
| Model | Version 4, fingerprint `c017f7fef983` (`models/approved.json`) |
| Alert rule | `policy.toml` version 1 |
| Random seed | 20270101 |
| Sample | Every flagged local area, plus up to 10 unflagged local areas from each group below. States are left out: their totals contain the local areas |
| Groups | Each survey series, split into *near* (score of 1 or more in size) and *calm* |
| Independent evidence | IOM round reports and site counts, dated news, a named local source. Not this dashboard, its score or Amina |

Changing any of these means a new protocol version, written before its round is seen.

## What a reviewer does

1. `uv run dtm-sentinel evaluate worksheet --folder private/evaluation/NAME --seed 20270101`
2. Give the reviewer `cases.csv` only. It does not say which areas were flagged. `key.csv` does, so keep it back. The public dashboard shows the flags too: ask the reviewer not to open it until the sheet is done, and where possible fill the sheet in before the new round's page is published. The check is only as blind as that.
3. For each case the reviewer fills in:
   - `verdict`: **real** (evidence that displacement changed by about this much), **not real** (coverage, method or an error explains it), or **inconclusive**.
   - `evidence`: a link or reference. Required for real and not real.
   - `minutes`: time spent.
4. `uv run dtm-sentinel evaluate summarise --folder private/evaluation/NAME`

The reviewer should not be the person who built the model. Ideally two people judge the same cases and disagreements are reported.

## What is reported

The share of flags that were real with a 95% interval, the estimated number of missed areas with a range, inconclusive cases separately, and review time. Each sampled area stands for the unsampled ones in its group. The range for missed areas adds up the separate intervals of the groups, so it is wide on purpose. It treats inconclusive cases as if they were like the settled ones, so many inconclusive cases make it too narrow.

## What past data can already say

`uv run dtm-sentinel evaluate compare` writes `evaluation/comparison.json`, covering local and state rows for the first check and local areas only for the second.

**The two copies of the rule agree.** The historical table and a model frozen before each of the last 8 rounds gave the same answer in all 2,445 cases, 96 of them "not scored". Tests add a fall to zero, a 499 and a 500 person change, a skipped round and too little history.

**Compared with picking the biggest changes,** with the same number of flags in every round:

| Last 8 rounds | North-East, ours | North-East, biggest | North-West and Central, ours | North-West and Central, biggest |
|---|---|---|---|---|
| Flags | 45 | 45 | 65 | 65 |
| Flagged by both | 18 | 18 | 24 | 24 |
| In the larger half of areas | 64% | 91% | 63% | 92% |
| Median size of change | 40% | 14% | 79% | 67% |
| Change still there next round | 36 of 38 | 37 of 38 | 47 of 59 | 45 of 59 |

Our rule gives smaller places a fair look. It is **not** shown to be better at finding changes that last: those shares are about the same. Lasting one more round is also weak evidence, because a change in coverage lasts too.

## Limits

- The window and limits were chosen on the same history, so these figures flatter the rule.
- Areas near each other move together, so the intervals are somewhat too narrow.
- Areas with too little history are not scored and not sampled.
- The 13 flags open since 2026-12-20 are a pilot. They were seen before this protocol was written. The command leaves those two rounds out unless you ask for them with `--pilot`.
