"""Copy finished training runs to a second MLflow store, such as Databricks, without any file.

Only settings (params), scores (metrics) and labels (tags) are sent. No artifact call is ever
made, so the model file, which holds per-area figures derived from DTM data, stays local. The
registry and its `candidate` / `production` aliases also stay local: on Databricks they need an
uploaded model. Each copied run carries `local_run_id` and `model_version` tags pointing back.
"""

import os
from typing import Any

import mlflow
from mlflow.entities import Metric, Param, RunTag
from mlflow.exceptions import MlflowException

from dtm_sentinel import train

# A workspace path, not tied to a person: /Shared is visible to everyone in the workspace.
EXPERIMENT = os.environ.get("DTM_SENTINEL_REMOTE_EXPERIMENT", "/Shared/dtm-sentinel")
SOURCE_RUN = "local_run_id"  # set last, so a half-copied run is sent again next time
KEPT_SYSTEM_TAGS = {"mlflow.runName"}  # other mlflow.* tags name local users and paths


def mirror(target: str = "databricks", experiment: str = EXPERIMENT) -> list[str]:
    """Send local runs that `target` lacks. Returns the local ids of the runs sent."""
    local = mlflow.MlflowClient()  # the store train.connect() chose
    remote = mlflow.MlflowClient(tracking_uri=target)
    source = local.get_experiment_by_name(train.EXPERIMENT)
    if source is None:
        raise train.ModelError("there are no local runs; run `dtm-sentinel train` first")
    try:
        found = remote.get_experiment_by_name(experiment)
        remote_id = found.experiment_id if found else remote.create_experiment(experiment)
        already = {run.data.tags.get(SOURCE_RUN) for run in _all_runs(remote, remote_id)}
    except MlflowException as exc:
        raise train.ModelError(f"cannot reach {target}: {exc}") from exc

    versions = {
        v.run_id: str(v.version) for v in local.search_model_versions(f"name = '{train.MODEL}'")
    }
    todo = [
        run
        for run in _all_runs(local, source.experiment_id)
        if run.info.status == "FINISHED" and run.info.run_id not in already
    ]
    for run in sorted(todo, key=lambda r: r.info.start_time):
        _copy(run, remote, remote_id, versions.get(run.info.run_id))
    return [run.info.run_id for run in todo]


def _copy(run: Any, remote: Any, experiment_id: str, version: str | None) -> None:
    tags = {
        key: value
        for key, value in run.data.tags.items()
        if not key.startswith("mlflow.") or key in KEPT_SYSTEM_TAGS
    }
    tags["model_file"] = "kept local"
    if version is not None:
        tags["model_version"] = version
    created = remote.create_run(
        experiment_id, start_time=run.info.start_time, tags=tags, run_name=run.info.run_name
    )
    new_id = created.info.run_id
    stamp = run.info.end_time or run.info.start_time
    params = [Param(k, str(v)) for k, v in run.data.params.items()]
    metrics = [Metric(k, v, stamp, 0) for k, v in run.data.metrics.items()]
    try:
        for i in range(0, len(params), 100):  # MLflow's per-call limits
            remote.log_batch(new_id, params=params[i : i + 100])
        for i in range(0, len(metrics), 1000):
            remote.log_batch(new_id, metrics=metrics[i : i + 1000])
        remote.set_terminated(new_id, status="FINISHED", end_time=run.info.end_time)
        remote.log_batch(new_id, tags=[RunTag(SOURCE_RUN, run.info.run_id)])
    except Exception as exc:  # any failure, even printing, leaves a FAILED run, sent again later
        remote.set_terminated(new_id, status="FAILED")
        raise train.ModelError(f"copying run {run.info.run_id} failed: {exc}") from exc


def _all_runs(client: Any, experiment_id: str) -> list[Any]:
    runs: list[Any] = []
    token = None
    while True:
        page = client.search_runs([experiment_id], max_results=500, page_token=token)
        runs += list(page)
        token = page.token
        if not token:
            return runs
