# DTM Sentinel assessment

31 December 2026 | Revision 9d0f963 | **79/100**

The project demonstrates the lifecycle of a real displacement monitoring service. The clearest evidence is the path from validated inputs to a reviewable alert on a deployed page. The weakest evidence concerns how often alerts are useful to reviewers.

This is my weighted assessment of a public MLOps reference project. It is neither a certification nor a measurement of model accuracy. Each category earns credit for implemented and demonstrated behavior. I deducted points for evidence gaps that affect reuse or operational decisions.

| Area | Points | Reason |
|---|---:|---|
| Purpose and scope | 9/10 | Defined decision, two distinct survey series and explicit limits. Limited evidence of field use. |
| Data quality and traceability | 17/20 | Contracts, quality gates, versioned stages and lineage. No full archive of historical data as originally released. |
| Statistical evidence | 14/20 | Earlier rounds inform each reference. Fair comparison of baseline methods. No independent evaluation of alert quality. |
| Engineering and operations | 18/20 | Automated tests, deployment, container smoke test, rollback and runbook. Cloud runs bootstrap a fresh model in temporary storage. |
| Communication and usability | 9/10 | Accessible lists, map, dates, scores and narrative alongside the review queue. Survey age could be clearer in the opening view. |
| AI reliability and spending | 7/10 | Server-side cap, limited context and chat history. No repeatable suite for answer correctness or fair access to the pooled allowance. |
| Publication and review governance | 5/10 | Attribution and review log exist. Publication clearance remains unverified. Reviewer identities, notes and reasons can enter public outputs. |

## Evidence

- [Live health record](https://batestguy.github.io/nigeria-idp-drift-monitor/health.json) and [review queue](https://batestguy.github.io/nigeria-idp-drift-monitor/pending.json) showed 13 pending reviews in nine states. The two rounds scored 113 and 193 areas. Seven and six were flagged respectively. The resulting 4.25% is the share of scored observations flagged. It cannot establish accuracy or national displacement prevalence.
- The [latest test run examined](https://github.com/batestguy/nigeria-idp-drift-monitor/actions/runs/52918646146) passed 108 tests. The [manual check](https://github.com/batestguy/nigeria-idp-drift-monitor/actions/runs/52715658922) reported no new round. This does not establish that no newer IOM product exists outside the configured feed.
- The [recorded backtest](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/baseline.json) favored the last observed count over trend by median absolute log error in all four comparable groups. The [threshold policy](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/docs/threshold-policy.md#L56-L62) acknowledges tuning on that history. Reviewers should also sample unflagged areas to measure missed cases.
- [Historical SQL](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/src/dtm_sentinel/gold.sql#L145-L165) reconstructs the prior value from log error for the last-value method. At a current count of zero this can miss a drop that the deployed absolute-change test catches. None of the 9,462 local feature rows had a current count of zero. Treat this as a regression-test case rather than evidence of current harm.
- The [production lookup](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/src/dtm_sentinel/pipeline.py#L59-L83) automatically trains and promotes on an empty model store. The [scheduled run](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/.github/workflows/scheduled-check.yml) uses temporary storage. Record an immutable model identifier, training cutoff, policy and input versions with each automated report. Rehearse recovery on a clean runner.
- [Reviewer details](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/src/dtm_sentinel/site.py#L435-L442) and the [publication decision](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/docs/decision-log.md#L47) warrant attention before onboarding reviewers. Keep the private log separate from a public export that only includes approved fields. Confirm permitted use with IOM. This assessment makes no legal determination.
- The [chat service](https://github.com/batestguy/nigeria-idp-drift-monitor/blob/9d0f963/chat-service/worker.mjs) limits the shared trial to 149 attempts under current price assumptions. A visitor can use multiple sessions. Test correct answers, refusals, follow-ups, misleading headlines and unavailable data with fixed examples, and meter use per visitor as well as globally.

## External benchmarks

I used [Google's MLOps architecture guide](https://docs.cloud.google.com/architecture/mlops-continuous-delivery-and-automation-pipelines-in-machine-learning) for automation, validation and traceability, [IOM's DTM API description](https://dtm.iom.int/data-and-analysis/dtm-api) and [terms of use](https://dtm.iom.int/terms-conditions-use-and-privacy-policy-dtm-website-and-information-products) for scope and publication questions, and [OWASP's guidance on unbounded consumption](https://genai.owasp.org/llm2026/llm062026-unbounded-consumption/) for chat resource controls. These sources do not assign the score.

## Next evaluation

Follow the [improvement plan](improvement-plan.md) one step at a time.

Freeze the current rule before the next release. Have reviewers assess all alerts and a stratified random sample of unflagged areas using independent evidence. Keep inconclusive reviews separate. Report the fraction of alerts judged useful, uncertainty, review time and missed cases with sampling weights. Compare the result with a simple fixed-change rule at the same workload. Retain the exact input vintage and model for each round.

## Reassessment, 1 January 2027

Revision `71ca513` | **86/100**, up from 79

Same rubric and maximum points. A separate AI review agent scored the work at 83 before its findings were fixed, and named three further points it would give once shown: removing reviewer names from review commits, a recovery drill on a clean machine, and lasting chat limits in the live service. All three were then shown. That reviewer did not score the final version, and it is the same kind of AI that did the work, so this is not an independent audit.

| Area | Before | Now | Why, and what would earn the rest |
|---|---:|---:|---|
| Purpose and scope | 9 | 9/10 | Unchanged. Needs evidence of use by outside people. |
| Data quality and traceability | 17 | 17/20 | Future reports name their exact model and data, and two North-East rounds match IOM's public files. The two published reports predate this, and there is still no archive of history as first released. |
| Statistical evidence | 14 | 15/20 | The live and historical rules agree on 2,445 cases, and the rule was compared with a simple one at equal workload. It was not shown to be better at finding lasting changes. Nobody has judged an alert. |
| Engineering and operations | 18 | 19/20 | An empty machine rebuilt the approved model and repeated 13 flags ([drill](https://github.com/batestguy/nigeria-idp-drift-monitor/actions/runs/53127812135)). Needs a real new round handled this way. |
| Communication and usability | 9 | 9/10 | Survey age opens the page and automated accessibility checks are clean. Needs tests with people. |
| AI reliability and spending | 7 | 9/10 | 15 fixed questions, 13 offline tests and daily limits that are working live. One run only, and someone with many addresses could still use up the trial. |
| Publication and review governance | 5 | 8/10 | Reviewer names and reasons stay private, and every public field is listed. IOM has not permitted the North Central and North West figures. |
| **Total** | **79** | **86/100** | |

Alert accuracy is still unknown. Most of the remaining points need reviewers, users and IOM, not more code.
