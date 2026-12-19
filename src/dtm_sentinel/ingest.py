"""Stage 1: fetch new survey rounds, validate them, save them, then remember them."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from dtm_sentinel import bronze, contract, gates, rounds
from dtm_sentinel.source import ADMIN_LEVELS, AdminLevel, Source


class GateError(ValueError):
    """At least one validation gate failed; nothing was saved."""

    def __init__(self, issues: list[gates.Issue]) -> None:
        self.issues = issues
        super().__init__("\n".join(f"[{i.gate}] {i.detail}" for i in issues))


@dataclass
class Result:
    new_rounds: dict[str, list[int]] = field(default_factory=dict)
    corrected: list[bronze.Snapshot] = field(default_factory=list)
    rows: dict[AdminLevel, int] = field(default_factory=dict)
    warnings: list[gates.Issue] = field(default_factory=list)
    files_saved: int = 0
    checked_only: bool = False


def ingest(source: Source, state_path: Path, bronze_dir: Path, *, full: bool = False) -> Result:
    """Fetch the whole history when there is a new round, no stored data, or `full` is set.

    The history is small, and fetching all of it is how corrections to old rounds are seen.
    Rounds that did not change are not stored again.
    """
    state = rounds.load_state(state_path)

    # The national table is small, so it doubles as the "is there a new round?" question.
    national = contract.validate(source.fetch(0), 0)
    if national.empty:
        raise contract.ContractError("admin 0: the API returned no rows")
    latest = rounds.latest_rounds(national)
    vanished = sorted(
        op for op, mark in state.items() if op not in latest or latest[op].round < mark.round
    )
    if vanished:
        raise contract.ContractError(f"survey rounds no longer in the API, series: {vanished}")
    has_data = bool(bronze.versions(bronze_dir))
    if has_data and not full and not rounds.operations_with_new_rounds(latest, state):
        return Result(checked_only=True)

    tables: dict[AdminLevel, pd.DataFrame] = {0: national}
    for level in ADMIN_LEVELS[1:]:
        tables[level] = contract.validate(source.fetch(level), level)

    issues = gates.run_gates(tables)
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise GateError(errors)

    new, corrected = bronze.save(tables, bronze_dir, datetime.now(UTC))
    # Last step on purpose: a failed run must be retried, not remembered as done.
    rounds.save_state(state_path, latest)

    stored_now = {(s.series, s.round) for s in new if s.level == 2}
    return Result(
        new_rounds={
            op: found
            for op in latest
            if (found := sorted(r for series, r in stored_now if series == bronze.slug(op)))
        },
        corrected=corrected,
        rows={level: len(df) for level, df in tables.items()},
        warnings=issues,
        files_saved=len(new) + len(corrected),
    )
