# Decision log

Short, dated record of project decisions that are not tool choices. Tool choices and their sources are in `docs/tooling-decisions.md`. Newest first.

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

**Known limits.** Later runs fetch only newer rounds, so a silent correction to an old round is not noticed until `--full` is run. One SA row (North-East round 5, Abuja Municipal) has a sex split that does not add up to its total; it is not gated.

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
