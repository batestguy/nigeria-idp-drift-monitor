# Threshold policy, version 1

When does a change in displacement figures deserve a person's attention? The numbers are in `policy.toml`, the rule in `src/dtm_sentinel/gold.sql`, the results in `baseline.json`. Rebuild with `uv run dvc repro`. The owner approved the window, the alert limit and the cause groups on 2026-12-19; the 4-change minimum and the rule for choosing between methods A and B are implementation choices.

## The rule

Each area (state or local government area) is compared only with its own past, within its own survey series. It is flagged when all three hold:

1. **Unusual for this area.** The change since its previous round is more than **2.5** times its usual wobble. The wobble is the root mean square of its last **8** changes, on the log scale, leaving out the round being judged.
2. **Not trivially small in percentage terms.** The wobble is never taken as less than **0.05** (about 5%), so a very calm area needs a change of about 13% to be flagged.
3. **Enough people.** The figure moved by at least **500** people.

An area with fewer than **4** past changes is *not scored*. That is stored as empty, never as "no alert". A flag means "look at this", not "something happened": a person decides.

## Why these numbers

All evidence uses silver data from the 2026-12-19 pull (North-East rounds 1-52, North-Central/North-West rounds 1-19). Each round was judged using earlier rounds only.

**Window: 8 changes.** Windows of 4, 6, 8, 12, 16 and all past changes were compared with a 90% interval score (lower is better) on rounds with a long history. From 6 to 12 the scores were close (North-East local areas: 0.946, 0.949, 0.963). The whole history was clearly worse in the North-East (1.373) and slightly worse in North-Central/North-West (2.420 against 2.348), because the unstable early rounds stretch the limits. This comparison was exploratory and its script is not in the repo.

**Limit: 2.5 wobbles, 500 people.** Chosen by how many reviews a person can handle. Average local alerts per round over the last 8 rounds:

| Rule | North-East (about 107 areas) | North-Central/North-West (about 172 areas) |
|---|---|---|
| 2 wobbles, minimum 0.05 | 7.8 | 10.1 |
| **2.5 wobbles, minimum 0.05 (chosen)** | **5.6** | **8.1** |
| 3 wobbles, minimum 0.10 | 2.9 | 6.8 |

State alerts average 0.25 and 0.1 per round. The chosen row is reproduced in `baseline.json`; the others come from the same exploratory work.

**Expected figure: the previous round (method A).** The alternative (method B) adds the area's recent trend per day, with limits that widen with the square root of elapsed time. The rule for choosing: B replaces A only if its median error is lower in both series at both levels. It is higher in all four.

| Median error, log scale | Cases | A: last value | B: trend |
|---|---|---|---|
| North-East, states | 274 | 0.023 | 0.031 |
| North-East, local areas | 4,711 | 0.021 | 0.042 |
| North-Central/North-West, states | 97 | 0.084 | 0.111 |
| North-Central/North-West, local areas | 1,711 | 0.087 | 0.144 |

**Limits do not widen with the gap between rounds.** Longer gaps did not bring steadily larger changes, and widening the limits by the square root of time left alert rates about the same. Every build repeats the A/B comparison and warns if B starts to win. The expected figure is used only inside this rule and is never a forecast.

## Choices about the data

- **Causes** are compared in three groups: conflict and insecurity, natural disaster, other. IOM's newer label "Conflict/violence" appears to cover the older "Conflict" and "Insecurity". A mixed label goes with the first cause it names. A label not seen before stops the build. Causes are stored but do not raise alerts in this version.
- **North-Central/North-West round 9** is left out for local areas only; see `docs/decision-log.md`.
- **The two survey series are never mixed.** An area covered by both is scored separately in each. Today no state is in both.
- **Coverage.** State rows carry the number of local areas that reported, now and in the previous round, because a total can fall when fewer places are reached.

## The change of survey instrument

Counting moved from one assessment type (BA) to another (SA). It must not look like drift.

- **North-East, round 41:** no sign of a jump. The median local change was 1.0%, in line with neighbouring rounds, and 1 of 107 local areas was flagged.
- **North-Central/North-West, round 10:** cannot be settled. 12 of 155 local areas were flagged and the median change was about 20%, but this compares round 10 with round 8, 13 months earlier, so real change and the new instrument cannot be told apart. Treat flags in that round with caution.

## What this does not tell you

- **How many flags are real events.** There is no list of confirmed events to test against, so the limits rest on reviewer workload, not on proven accuracy.
- **Honest out-of-sample performance.** The window and limits were chosen on the same past rounds they are reported on, so the figures above are somewhat flattering.
- **Slow change.** A steady rise of a few percent per round never trips a round-to-round rule.
- **Areas that stop reporting.** They have no figure to score, so they raise no alert. Stage 5 must list them.
- **Areas that always swing widely** are hard to flag, because large changes are normal for them.
