# Decision log

Short, dated record of project decisions that are not tool choices. Tool choices and their sources are in `docs/tooling-decisions.md`. Newest first.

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
