"""The model file itself. MLflow stores a copy of this script and runs it to load a version.

It must stand alone: a stored version has to keep working when the rest of the package changes,
so it imports nothing from `dtm_sentinel`.
"""

from typing import Any

import mlflow
import numpy as np
import pandas as pd

KEYS = ["operation", "admin_level", "admin_code"]


class ChangeScore(mlflow.pyfunc.PythonModel):  # type: ignore[misc, name-defined]
    """Divides an area's change since its previous round by the wobble learned for that area."""

    def load_context(self, context: Any) -> None:
        self.wobbles = pd.read_parquet(context.artifacts["wobbles"])
        self.limits = context.model_config

    def predict(self, context: Any, model_input: pd.DataFrame, params: Any = None) -> pd.DataFrame:
        rows = model_input.reset_index(drop=True)
        # validate: a duplicated area in the stored table would silently duplicate answers
        wobble = rows[KEYS].merge(self.wobbles, on=KEYS, how="left", validate="m:1")["wobble"]
        now, before = rows["idps"], rows["prev_idps"]
        # clip() keeps missing figures missing, so they end up "not scored"
        score = (np.log(now.clip(lower=1)) - np.log(before.clip(lower=1))) / wobble
        alert = (score.abs() > self.limits["wobbles"]) & (
            (now - before).abs() >= self.limits["min_people"]
        )
        status = np.where(score.isna(), "not scored", np.where(alert, "alert", "normal"))
        answers = pd.DataFrame({"score": score, "status": status})
        answers.index = model_input.index  # given back last: pandas matches columns by index
        return answers


mlflow.models.set_model(ChangeScore())
