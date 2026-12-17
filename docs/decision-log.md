# Decision log

Short, dated record of project decisions that are not tool choices. Tool choices and their sources are in `docs/tooling-decisions.md`. Newest first.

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
