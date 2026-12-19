# DTM Sentinel

An MLOps pipeline that watches IOM Displacement Tracking Matrix (DTM) figures on internally displaced people in Nigeria, flags unusual changes per state and LGA, and routes each alert to a human reviewer.

**Status:** fetching, validation and storage work (stages 1 and 2 of 8). Drift detection is not built yet. The plan is in `MLflowproject.txt`; tool decisions and their sources are in `docs/tooling-decisions.md`.

## Getting the data

The DTM terms do not allow the raw figures to be republished, so this repository holds only fingerprints of them. Fetch your own copy with a free [DTM API key](https://dtm.iom.int/data-and-analysis/dtm-api) (copy `.env.example` to `.env` and put the key there):

```
uv run dtm-sentinel ingest    # fetch, validate and store the survey rounds (data/bronze)
uv run dvc repro              # build the cleaned tables (data/silver) and lineage.json
```

`ingest` does nothing when there is no new round. `dvc repro` does nothing when the data and code are unchanged. `lineage.json` records which rounds, retrieval times and commit are behind the current tables.

Displacement data: International Organization for Migration (IOM), Displacement Tracking Matrix (DTM).

## Setup (development)

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync          # creates .venv with Python 3.12 and the locked packages
uv run pytest    # runs the tests (no API key needed)
```
