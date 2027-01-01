# DTM Sentinel improvement plan

**What is left needs people.** Reviewers must judge the next round, outside users must try the page, and IOM must answer about the North Central and North West series. Keep private correspondence and raw records out of this repository.

The [31 December 2026 assessment](assessment.md) scored revision `9d0f963` at **79/100**. This is a project review score. Detection accuracy is still unknown. The aim is to demonstrate safe publication, useful alerts and repeatable operations. The [reassessment of 1 January 2027](assessment.md#reassessment-1-january-2027) gives **86/100** on the same rubric.

## Progress

| Step | Outcome | Status | Evidence |
|---|---|---|---|
| 1 | Confirm publication rights and protect reviewers | Reviewer privacy done 2027-01-01. Rights: North-East supported by a licence; **North Central and North West blocked**, no reply from IOM | [Publication record](publication-record.md), commits `3a5d9f1`, `71ca513` |
| 2 | Measure useful alerts and missed changes | Tools, frozen protocol and comparison done 2027-01-01. **Accuracy open:** no human has judged a case | [Protocol](evaluation-protocol.md), [comparison](../evaluation/comparison.json) |
| 3 | Reproduce and restore a production model | Done 2027-01-01. Reports carry full links from the next round on | [Clean-machine drill](https://github.com/batestguy/nigeria-idp-drift-monitor/actions/runs/53127812135), [runbook](runbook.md) |
| 4 | Test Amina's answers and protect the trial allowance | Done 2027-01-01. One live run of the questions so far | [Saved answers](../evaluation/amina-2027-01-01.json), `chat-service/worker.test.mjs` |
| 5 | Test the dashboard with intended users | Machine checks done 2027-01-01. **Blocked:** no outside person has tried it | [User test](user-test.md) |

Work through one step at a time. At each handoff, update the row with the status, date, evidence link and commit. Record any unresolved question and the next action below the table. Stop after the current step so the owner can review the result. If external evidence is missing, mark the step blocked and say exactly what is missing.

## 1. Confirm publication rights and protect reviewers

- Inventory what leaves the private workspace through reports, the public audit history, state pages, JSON downloads, chat context, workflow artifacts and notifications. Include older published versions.
- Compare those fields with [IOM's terms](https://dtm.iom.int/terms-conditions-use-and-privacy-policy-dtm-website-and-information-products) and documented permissions. Record the scope, date and decision without copying private messages. Treat silence as unresolved.
- Define which fields may be published. Keep reviewer identities, free-text notes, decision reasons and confidential evidence in a private log. Generate public records from an explicit list of approved fields.
- Test with invented reviewer names and notes. Check every public output for those strings, including the chat data. Document any historical exposure and agree on remediation before changing public history.

**Complete when** the publication decision covers every output, the public export passes the privacy checks and a reviewer can still trace decisions privately. If permission remains uncertain, record the affected fields and a safe publication option.

## 2. Measure useful alerts and missed changes

- Freeze the current [threshold policy](threshold-policy.md), model version, data snapshot and review criteria before assessing a future round. Keep the 13 pending reviews from the baseline separate from the independent evaluation.
- Check scoring consistency at zero, at the 500-person threshold, with skipped rounds and with insufficient history. Compare the historical rule with the deployed rule using the same training cutoff.
- Review all flags and a reproducible random sample of unflagged areas from each survey series. Record the sampling method, seed, review time and independent evidence. Separate inconclusive cases from confirmed and dismissed cases.
- Compare with a simple fixed-change rule at the same review workload. Report how often flags were useful, estimated misses with sampling weights, uncertainty and coverage gaps.

**Complete when** a second person can reproduce the comparison and explain its limitations. Without independent evidence, leave accuracy unknown and the evaluation open.

## 3. Reproduce and restore a production model

- Trace the scheduled job's temporary model store and automatic promotion in [pipeline.py](../src/dtm_sentinel/pipeline.py). Choose a durable private store within the existing budget.
- Link every report to the exact model artifact, input snapshot, policy, training cutoff, code revision and dependency lock. Make initial setup distinct from recovery after a missing or damaged model.
- Rebuild on a clean runner, compare the same input's alert IDs and scores, then rehearse rollback. Add the recovery procedure to the [runbook](runbook.md).

**Complete when** a clean runner can load the approved model and restore its predecessor without silently training a replacement. Save the comparison and recovery log.

## 4. Test Amina's answers and protect the trial allowance

- Build a fixed set of public or synthetic questions with expected facts and acceptable uncertainty. Cover numbers, places, dates, news attribution, missing data, misleading premises, unsupported causal claims and five-turn follow-ups.
- Automate the conversation, reload, network failure and budget tests with simulated provider responses. Check duplicate turns and concurrent sessions. Measure answer quality separately from interface behavior.
- Preserve the existing shared **$1.50 lifetime trial limit** and ledger. Verify current rates before any live evaluation. Test fair access across visitors without storing conversation text or personal details.

**Complete when** repeatable tests demonstrate correct history, no invented answers on the critical cases, safe failure and a shared cap that survives reloads and deployments. Record any remaining errors and the evaluated model version.

## 5. Test the dashboard with intended users

- Ask reviewers and journalists to find a flagged area, identify its survey date, interpret the score, distinguish news from survey evidence and explain what a missing flag means.
- Check the same tasks on mobile, desktop and with keyboard navigation. Record completion, time, errors and misunderstandings using anonymized notes.
- Prioritize errors that could change a decision. Retest the affected tasks after revisions and compare the results.

**Complete when** the report shows what users could do, which problems were corrected and what remains unresolved. Repeat the original assessment with evidence for every changed score.
