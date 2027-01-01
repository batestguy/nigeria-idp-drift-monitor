"""The approved models: a small public record that lets a clean machine rebuild production.

The model file stays private. What is public is `models/approved.json`: for the production version
and the one it replaced, the data cutoff, the alert rule and a fingerprint of everything the model
learned. A machine with an empty MLflow store fetches the survey history itself, trains with the
recorded cutoff and compares fingerprints. If they differ it stops: it never puts a different
model into production by itself. A different fingerprint normally means IOM corrected old figures
or the code changed, and a person has to approve a new version.
"""

import hashlib
import json
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import mlflow
import pandas as pd

from dtm_sentinel import audit, baseline, bronze, drift, train

RECORD = Path("models/approved.json")
VERSION_TAG = "approved_version"  # on a rebuilt version: the number it has in the record
KEPT_TAGS = ("git_commit", "dvc_bronze_md5", "dvc_silver_md5", "dtmapi_version", "python_version")
RULE = ("window", "min_changes", "wobbles", "min_wobble", "min_people")


def fingerprint(wobbles: pd.DataFrame) -> str:
    """Hash of what the model learned. Rounded, so the last digits of a sum cannot change it."""
    rows = wobbles.sort_values(["operation", "admin_level", "admin_code"]).to_dict("records")
    lines = [
        f"{r['operation']}|{r['admin_level']}|{r['admin_code']}|{r['wobble']:.9f}" for r in rows
    ]
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def text_hash(path: Path) -> str:
    """Hash of a text file that is the same with Windows and Unix line endings."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def rule(policy_path: Path) -> dict[str, float]:
    policy = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    values = policy["reference"] | policy["alert"]
    return {name: float(values[name]) for name in RULE}


def describe(version: str) -> dict[str, Any]:
    """The public record of one version in the connected MLflow store."""
    entry = mlflow.MlflowClient().get_model_version(train.MODEL, version)
    run = mlflow.get_run(str(entry.run_id))
    wobbles = _learned(version)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            lock = mlflow.artifacts.download_artifacts(
                run_id=entry.run_id, artifact_path="environment/uv.lock", dst_path=tmp
            )
            lock_hash = text_hash(Path(lock))
        except (mlflow.exceptions.MlflowException, OSError):
            lock_hash = None  # trained outside a checkout
    return {
        "version": entry.tags.get(VERSION_TAG, str(entry.version)),
        "data_until": entry.tags["data_until"],
        "areas_learned": len(wobbles),
        "fingerprint": fingerprint(wobbles),
        "rule": {name: float(run.data.params[name]) for name in RULE},
        "scoring_code_sha256": text_hash(train.MODEL_CODE),
        "uv_lock_sha256": lock_hash,
        **{name: entry.tags.get(name) for name in KEPT_TAGS},
    }


def write(path: Path = RECORD) -> dict[str, Any]:
    """Record the production version and the one `rollback` would restore."""
    client = mlflow.MlflowClient()
    current = train._aliases(client).get("production")
    if current is None:
        raise train.ModelError("no version is in production; nothing to record")
    replaced = train._replaced(client)
    record = {
        "approved_at": audit.now(),
        "production": describe(current),
        "previous": describe(replaced[-1]) if replaced else None,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    return record


def read(path: Path = RECORD) -> dict[str, Any] | None:
    if not path.exists():
        return None
    record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return record


def rebuild(entry: dict[str, Any], silver_dir: Path, policy_path: Path) -> str:
    """Train the recorded version again and prove it is the same. Returns its local number.

    Nothing is promoted here, and a version that does not match is never promoted anywhere.
    """
    label = f"approved version {entry['version']}"
    if (now := rule(policy_path)) != entry["rule"]:
        raise train.ModelError(
            f"{label} used the rule {entry['rule']}, but policy.toml says {now}; "
            "train and promote a new version"
        )
    if text_hash(train.MODEL_CODE) != entry["scoring_code_sha256"]:
        raise train.ModelError(f"the scoring code changed since {label}; approve a new version")
    made_from = {name: str(entry[name]) for name in KEPT_TAGS if entry.get(name)}
    made_from |= {"source": "rebuilt-from-record", VERSION_TAG: entry["version"]}
    local = train.train(silver_dir, policy_path, made_from, date.fromisoformat(entry["data_until"]))
    found = fingerprint(_learned(local))
    if found != entry["fingerprint"]:
        raise train.ModelError(
            f"the rebuilt model is not {label}: fingerprint {found[:12]}, recorded "
            f"{entry['fingerprint'][:12]}. IOM may have corrected earlier figures. Nothing was "
            "put into production; check the data, then train and promote a new version"
        )
    return local


def restore(record: dict[str, Any], silver_dir: Path, policy_path: Path) -> str | None:
    """Rebuild production, and the version before it so that `rollback` works here too.

    Nothing is promoted until production is proven, so a failure never leaves the older version
    in charge. The older one is a convenience: after a change of rule or scoring code it cannot
    be rebuilt any more, which is reported but does not stop production. Returns that reason.
    """
    current = rebuild(record["production"], silver_dir, policy_path)
    previous = problem = None
    if record.get("previous"):
        try:
            previous = rebuild(record["previous"], silver_dir, policy_path)
        except (train.ModelError, baseline.BaselineError) as exc:
            problem = f"the previous version was not rebuilt, so rollback has no target: {exc}"
            print(f"WARNING {problem}")
    if previous is not None:
        train.promote(previous)
    train.promote(current)
    return problem


def made_with(model: Any, record: dict[str, Any] | None, lineage_path: Path) -> dict[str, Any]:
    """What a round report was made from: the exact model, and the survey data it was given.

    The model is recognised by what it learned and its limits. Version numbers are not enough:
    a rebuilt store counts from 1 again.
    """
    lineage = json.loads(lineage_path.read_text("utf-8")) if lineage_path.exists() else {}
    lock = Path("uv.lock")
    stored = model.unwrap_python_model()
    about: dict[str, Any] = {"fingerprint": fingerprint(stored.wobbles)}
    for entry in filter(None, ((record or {}).get(name) for name in ("production", "previous"))):
        limits = {name: entry["rule"][name] for name in stored.limits if name in entry["rule"]}
        same_limits = {name: float(stored.limits[name]) for name in limits} == limits
        if entry["fingerprint"] == about["fingerprint"] and same_limits:
            names = ("version", "rule", "scoring_code_sha256", "git_commit")
            about |= {name: entry[name] for name in names}
            about["trained_with_uv_lock_sha256"] = entry["uv_lock_sha256"]
            break
    return {
        "model": about,
        "input_data_fingerprint": lineage.get("bronze", {}).get("fingerprint"),
        "report_code_commit": lineage.get("git_commit"),
        "report_uv_lock_sha256": text_hash(lock) if lock.exists() else None,
    }


@dataclass(frozen=True)
class Drill:
    production: str
    previous: str | None
    published_flags: int
    differences: list[str]
    rolled_back_to: str | None


def drill(
    record: dict[str, Any],
    silver_dir: Path,
    gold_dir: Path,
    policy_path: Path,
    published: Path,
    scratch: Path,
) -> Drill:
    """Rebuild production from nothing, repeat the published checks, then roll back.

    Uses a store in `scratch`; the real store, reports and logbook are only read.
    """
    scratch.mkdir(parents=True, exist_ok=True)
    if (scratch / "mlflow.db").exists():
        raise train.ModelError(f"{scratch} already holds a model store; use an empty folder")
    train.connect(scratch)
    problem = restore(record, silver_dir, policy_path)
    model, version, until = drift.production()
    reports = drift.check(gold_dir, model, version, until, scratch / "reports", scratch / "log")
    differences, flags = [problem] if problem else [], 0
    for report in reports:
        name = f"{bronze.slug(report.operation)}/round-{report.round:03d}.json"
        if not (published / name).exists():
            differences.append(f"{name}: not published yet")
            continue
        before = json.loads((published / name).read_text(encoding="utf-8"))
        if before["model_version"] != version:
            differences.append(f"{name}: published with version {before['model_version']}")
        old = {f["alert_id"]: f["score"] for f in before["flagged"]}
        new = {f["alert_id"]: f["score"] for f in report.flagged}
        flags += len(old)
        differences += [
            f"{key}: published {old.get(key)}, rebuilt {new.get(key)}"
            for key in sorted(old.keys() | new.keys())
            if old.get(key) != new.get(key)
        ]
    back = None
    if record.get("previous") and not problem:
        train.rollback()
        _, back, _ = drift.production()
        if back != record["previous"]["version"]:
            differences.append(f"rollback gave version {back}")
    return Drill(version, (record.get("previous") or {}).get("version"), flags, differences, back)


def _learned(version: str) -> pd.DataFrame:
    model = mlflow.pyfunc.load_model(f"models:/{train.MODEL}/{version}")
    wobbles: pd.DataFrame = model.unwrap_python_model().wobbles
    return wobbles
