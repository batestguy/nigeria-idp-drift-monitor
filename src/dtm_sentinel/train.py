"""Fit the change-score model, log it to MLflow, and move versions in and out of production."""

import json
import os
import platform
import subprocess
import sys
import tempfile
import tomllib
from datetime import date
from importlib.metadata import version as installed
from pathlib import Path
from typing import Any

# Must be set before MLflow is imported: it collects usage data by default.
os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

import duckdb
import mlflow
import pandas as pd
import yaml
from mlflow.exceptions import MlflowException
from mlflow.models import ModelSignature
from mlflow.types import ColSpec, Schema

from dtm_sentinel import baseline, bronze

EXPERIMENT = MODEL = "dtm-sentinel"
MODEL_CODE = Path(__file__).with_name("change_score.py")
REPLACED = "replaced_versions"  # tag: production versions that were replaced, oldest first
INPUTS = ["operation", "admin_level", "admin_code", "idps", "prev_idps"]
SIGNATURE = ModelSignature(
    inputs=Schema(
        [
            ColSpec("string", "operation"),
            ColSpec("long", "admin_level"),
            ColSpec("string", "admin_code"),
            ColSpec("double", "idps"),
            ColSpec("double", "prev_idps"),
        ]
    ),
    outputs=Schema([ColSpec("double", "score"), ColSpec("string", "status")]),
)


class ModelError(RuntimeError):
    """A model version could not be trained or moved; production is unchanged."""


def connect(folder: Path = Path(".")) -> None:
    """Use the MLflow store in `folder`. Only local stores: model files hold per-area figures."""
    store = f"sqlite:///{(folder / 'mlflow.db').resolve().as_posix()}"
    mlflow.set_tracking_uri(store)
    mlflow.set_registry_uri(store)  # overrides any MLFLOW_REGISTRY_URI
    if mlflow.get_experiment_by_name(EXPERIMENT) is None:
        mlflow.create_experiment(
            EXPERIMENT, artifact_location=(folder / "mlartifacts").resolve().as_uri()
        )
    mlflow.set_experiment(EXPERIMENT)


def provenance() -> dict[str, str]:
    """What a version was made from. Stops if the commit or the data hash would not be true."""

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(command, capture_output=True, text=True)
        except OSError as exc:
            raise ModelError(f"cannot run {command[0]}: {exc}") from exc

    watched = ["src", "uv.lock", "policy.toml", "dvc.yaml", "dvc.lock", "data/bronze.dvc"]
    changes = run("git", "status", "--porcelain", "--", *watched)
    if changes.returncode:
        raise ModelError(f"not a git checkout: {changes.stderr.strip()}")
    if changes.stdout.strip():
        raise ModelError(f"commit these changes first:\n{changes.stdout.rstrip()}")
    if run(sys.executable, "-m", "dvc", "status", "--quiet").returncode:
        raise ModelError("the data does not match dvc.lock; run `dvc repro` and commit first")

    stages = yaml.safe_load(Path("dvc.lock").read_text(encoding="utf-8"))["stages"]
    paths = {item["path"]: item["md5"] for item in stages["silver"]["deps"]}
    paths |= {item["path"]: item["md5"] for item in stages["silver"]["outs"]}
    return {
        "git_commit": run("git", "rev-parse", "HEAD").stdout.strip(),
        "dvc_bronze_md5": paths["data/bronze"],
        "dvc_silver_md5": paths["data/silver"],
        "dtmapi_version": installed("dtmapi"),
        "python_version": platform.python_version(),
    }


def train(
    silver_dir: Path, policy_path: Path, made_from: dict[str, str], until: date | None = None
) -> str:
    """Learn each area's wobble from rounds up to `until` and register it as the candidate."""
    policy = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    with duckdb.connect() as db:
        baseline.score(db, silver_dir, policy, until)
        # The latest displacement figures stay out of the model file: it does not need them.
        wobbles = db.execute(
            "SELECT operation, admin_level, admin_code, wobble FROM reference "
            "WHERE wobble IS NOT NULL"
        ).df()
        backtest = db.execute("FROM backtest").df()
        last_rounds = db.execute(
            "SELECT operation, max(round), max(reporting_date) FROM idp GROUP BY 1 ORDER BY 1"
        ).fetchall()
    if wobbles.empty:
        raise ModelError("no area has enough history by that date to learn from")
    with duckdb.connect() as db:
        baseline.score(db, silver_dir, policy)
        later = db.execute("FROM features WHERE reporting_date > ?", [until or date.max]).df()

    newest = max(day for _, _, day in last_rounds)
    tags = {**made_from, "data_until": str(until or newest)}
    with mlflow.start_run(run_name=f"data-until-{tags['data_until']}", tags=tags):
        mlflow.log_params({**policy["reference"], **policy["alert"]})
        mlflow.log_params({"policy_version": policy["version"], "until": until or "all data"})
        mlflow.log_params({f"last_round.{bronze.slug(op)}": rnd for op, rnd, _ in last_rounds})
        mlflow.log_metric("areas_learned", len(wobbles))
        for row in backtest.to_dict("records"):
            name = f"backtest.{_group(row)}.{row['method']}"
            for metric in ("median_error", "mean_error", "alert_rate"):
                mlflow.log_metric(f"{name}.{metric}", row[metric])
        if Path("uv.lock").exists():
            mlflow.log_artifact("uv.lock", "environment")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wobbles.parquet"
            wobbles.to_parquet(path, index=False)
            info = mlflow.pyfunc.log_model(
                name="model",
                python_model=str(MODEL_CODE),
                artifacts={"wobbles": str(path)},
                model_config=policy["alert"],
                signature=SIGNATURE,
                pip_requirements=[
                    f"{name}=={installed(name)}" for name in ("mlflow", "pandas", "pyarrow")
                ],
            )
        # Judge the stored copy, not the code in memory. With no later rounds nothing is logged:
        # an empty result means "not tested", a zero would read as "no alerts".
        mlflow.log_metrics(later_rounds(mlflow.pyfunc.load_model(info.model_uri), later))

    # Registered last, so a run that failed above never becomes a version.
    entry = mlflow.register_model(info.model_uri, MODEL, tags=tags)
    mlflow.MlflowClient().set_registered_model_alias(MODEL, "candidate", entry.version)
    return str(entry.version)


def later_rounds(model: Any, later: pd.DataFrame) -> dict[str, float]:
    """Compare this frozen version with limits that were refreshed every round.

    Both are counted on the areas that both can score, so only the age of the limits differs.
    """
    if later.empty:
        return {}
    answers = model.predict(later[INPUTS].astype({"idps": float, "prev_idps": float}))
    later = later.assign(status=answers["status"])
    metrics: dict[str, float] = {}
    for (operation, level), rows in later.groupby(["operation", "admin_level"]):
        name = f"later.{_group({'operation': operation, 'admin_level': level})}"
        rounds = rows["round"].nunique()
        both = rows[(rows["status"] != "not scored") & rows["alert"].notna()]
        frozen, refreshed = both["status"] == "alert", both["alert"].astype(bool)
        metrics |= {
            f"{name}.rounds": rounds,
            f"{name}.share_not_scored": float((rows["status"] == "not scored").mean()),
            f"{name}.areas_compared_per_round": len(both) / rounds,
            f"{name}.alerts_per_round": frozen.sum() / rounds,
            f"{name}.alerts_per_round_if_refreshed": refreshed.sum() / rounds,
            f"{name}.alerts_in_common_per_round": (frozen & refreshed).sum() / rounds,
        }
    return metrics


def promote(version: str | None = None) -> str:
    """Point `production` at a version (default: the candidate), remembering the one it replaces."""
    client = mlflow.MlflowClient()
    aliases = _aliases(client)
    target = version or aliases.get("candidate")
    if target is None:
        raise ModelError("there is no candidate; run `dtm-sentinel train` first")
    try:
        client.get_model_version(MODEL, target)
    except MlflowException as exc:
        raise ModelError(f"there is no version {target}") from exc
    current = aliases.get("production")
    if current == target:
        raise ModelError(f"version {target} is already in production")
    if current is not None:
        _remember(client, [*_replaced(client), current])
    client.set_registered_model_alias(MODEL, "production", target)
    return target


def rollback() -> str:
    """Point `production` back at the version it replaced. Repeat to go back further."""
    client = mlflow.MlflowClient()
    _aliases(client)
    replaced = _replaced(client)
    if not replaced:
        raise ModelError("no earlier production version to go back to")
    client.set_registered_model_alias(MODEL, "production", replaced[-1])
    _remember(client, replaced[:-1])
    return replaced[-1]


def versions() -> list[dict[str, Any]]:
    client = mlflow.MlflowClient()
    aliases = _aliases(client)
    found = client.search_model_versions(f"name = '{MODEL}'")
    return [
        {
            "version": v.version,
            "until": v.tags.get("data_until"),
            "aliases": sorted(a for a, number in aliases.items() if number == str(v.version)),
        }
        for v in sorted(found, key=lambda v: int(v.version))
    ]


def _aliases(client: Any) -> dict[str, str]:
    try:
        found = client.get_registered_model(MODEL).aliases
    except MlflowException as exc:
        raise ModelError("no model is registered; run `dtm-sentinel train` first") from exc
    return {alias: str(number) for alias, number in found.items()}


def _replaced(client: Any) -> list[str]:
    found: list[str] = json.loads(client.get_registered_model(MODEL).tags.get(REPLACED, "[]"))
    return found


def _remember(client: Any, replaced: list[str]) -> None:
    client.set_registered_model_tag(MODEL, REPLACED, json.dumps(replaced))


def _group(row: dict[str, Any]) -> str:
    return f"{bronze.slug(row['operation'])}.admin{row['admin_level']}"
