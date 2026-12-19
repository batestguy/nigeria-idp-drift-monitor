"""Stage 1: fetch new survey rounds, validate them, save them, then remember them."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from dtm_sentinel import contract, gates, rounds
from dtm_sentinel.source import ADMIN_LEVELS, AdminLevel, Source


class GateError(ValueError):
    """At least one validation gate failed; nothing was saved."""

    def __init__(self, issues: list[gates.Issue]) -> None:
        self.issues = issues
        super().__init__("\n".join(f"[{i.gate}] {i.detail}" for i in issues))


@dataclass
class Result:
    new_rounds: dict[str, list[int]] = field(default_factory=dict)
    rows: dict[AdminLevel, int] = field(default_factory=dict)
    warnings: list[gates.Issue] = field(default_factory=list)
    folder: Path | None = None


def ingest(source: Source, state_path: Path, data_dir: Path, *, full: bool = False) -> Result:
    """Fetch rounds newer than the state file, or the whole history when `full` is set."""
    state = rounds.load_state(state_path)
    known: rounds.State = {} if full else state

    # The national table is small, so it doubles as the "is there a new round?" question.
    national = contract.validate(source.fetch(0), 0)
    if national.empty:
        raise contract.ContractError("admin 0: the API returned no rows")
    latest = rounds.latest_rounds(national)
    vanished = sorted(set(state) - set(latest))
    if vanished:
        raise contract.ContractError(f"survey series no longer in the API: {vanished}")
    to_fetch = rounds.operations_with_new_rounds(latest, known)
    if not to_fetch:
        return Result()

    parts: dict[AdminLevel, list[pd.DataFrame]] = {level: [] for level in ADMIN_LEVELS}
    for op in to_fetch:
        start = known[op].round + 1 if op in known else 1
        is_new = (national["operation"] == op) & (national["roundNumber"] >= start)
        parts[0].append(national[is_new])
        for level in ADMIN_LEVELS[1:]:
            raw = source.fetch(level, operation=op, from_round=start)
            parts[level].append(contract.validate(raw, level))
    tables = {level: pd.concat(frames, ignore_index=True) for level, frames in parts.items()}

    issues = gates.run_gates(tables, known)
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise GateError(errors)

    folder = data_dir / datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    for level, df in tables.items():
        df.to_csv(folder / f"admin{level}.csv", index=False)
    # Last step on purpose: a failed run must be retried, not remembered as done.
    rounds.save_state(state_path, {**state, **{op: latest[op] for op in to_fetch}})

    by_op = tables[2].groupby("operation")["roundNumber"].unique()
    return Result(
        new_rounds={str(op): sorted(int(r) for r in found) for op, found in by_op.items()},
        rows={level: len(df) for level, df in tables.items()},
        warnings=issues,
        folder=folder,
    )
