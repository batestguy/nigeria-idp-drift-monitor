"""Bronze: raw survey rounds, saved once and never edited.

One Parquet file per admin level, survey series and round. The name carries the round, the
retrieval time and a fingerprint of the contents. When the source corrects a round, the
corrected version is saved beside the old one; the newest version is the one in use.
"""

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

from dtm_sentinel.source import AdminLevel

TIME_FORMAT = "%Y%m%dT%H%M%SZ"
NAME = re.compile(r"^(?P<series>.+)_r(?P<round>\d+)_(?P<time>\d{8}T\d{6}Z)_(?P<hash>[0-9a-f]{12})$")


@dataclass(frozen=True, order=True)
class Snapshot:
    level: int
    series: str
    round: int
    retrieved: str
    fingerprint: str
    path: Path

    @property
    def key(self) -> tuple[int, str, int]:
        return self.level, self.series, self.round


def slug(operation: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", operation.lower()).strip("-")


def fingerprint(df: pd.DataFrame) -> str:
    """Identify the contents, ignoring row order, column order and the API's own row ids."""
    columns = sorted(c for c in df.columns if c != "id")
    rows = df[columns].sort_values(columns, ignore_index=True)
    text = rows.to_csv(index=False, lineterminator="\n", date_format="%Y-%m-%dT%H:%M:%S")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def versions(bronze_dir: Path) -> dict[tuple[int, str, int], list[Snapshot]]:
    """Every stored version of every round, oldest first."""
    found: dict[tuple[int, str, int], list[Snapshot]] = defaultdict(list)
    for path in sorted(bronze_dir.glob("admin[012]/*.parquet")):
        match = NAME.match(path.stem)
        if match is None:
            raise ValueError(f"unexpected file name in bronze: {path}")
        level, rnd = int(path.parent.name[-1]), int(match["round"])
        snap = Snapshot(level, match["series"], rnd, match["time"], match["hash"], path)
        found[snap.key].append(snap)
    return {key: sorted(snaps, key=lambda s: s.retrieved) for key, snaps in found.items()}


def save(
    tables: dict[AdminLevel, pd.DataFrame], bronze_dir: Path, retrieved: datetime
) -> tuple[list[Snapshot], list[Snapshot]]:
    """Store rounds that are new or changed. Returns (new, corrected) snapshots."""
    stamp = retrieved.strftime(TIME_FORMAT)
    stored = versions(bronze_dir)
    new: list[Snapshot] = []
    corrected: list[Snapshot] = []
    for level, table in tables.items():
        for (operation, rnd), rows in table.groupby(["operation", "roundNumber"]):
            key = (level, slug(str(operation)), int(rnd))
            mark = fingerprint(rows)
            earlier = stored.get(key, [])
            # Compare with the newest version only: a correction that is later undone must
            # be stored again, or the undone figures would stay in use.
            if earlier and earlier[-1].fingerprint == mark:
                continue
            name = f"{key[1]}_r{key[2]:02d}_{stamp}_{mark}.parquet"
            path = bronze_dir / f"admin{level}" / name
            if path.exists():
                raise FileExistsError(f"bronze files are never overwritten: {path}")
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            rows.assign(admin_level=level).to_parquet(temp, index=False)
            temp.replace(path)
            snap = Snapshot(*key, stamp, mark, path)
            (corrected if earlier else new).append(snap)
    return new, corrected
