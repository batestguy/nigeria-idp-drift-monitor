"""Which survey rounds have already been ingested, and which are new."""

import json
from datetime import date
from pathlib import Path

import pandas as pd
from pydantic import BaseModel


class RoundMark(BaseModel):
    round: int
    reporting_date: date


# One entry per DTM operation: the two Nigerian series are numbered independently.
State = dict[str, RoundMark]


def load_state(path: Path) -> State:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {op: RoundMark.model_validate(mark) for op, mark in raw.items()}


def save_state(path: Path, state: State) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {op: state[op].model_dump(mode="json") for op in sorted(state)}
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    temp.replace(path)  # atomic, so a crash cannot leave a half-written state file


def latest_rounds(df: pd.DataFrame) -> State:
    """The newest round per operation in a validated table."""
    state: State = {}
    for op, group in df.groupby("operation"):
        newest = int(group["roundNumber"].max())
        when = group.loc[group["roundNumber"] == newest, "reportingDate"].max()
        state[str(op)] = RoundMark(round=newest, reporting_date=when.date())
    return state


def operations_with_new_rounds(latest: State, known: State) -> list[str]:
    return sorted(
        op for op, mark in latest.items() if op not in known or mark.round > known[op].round
    )
