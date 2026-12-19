"""Build the silver tables from bronze and record where they came from."""

import hashlib
import json
import subprocess
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import duckdb

from dtm_sentinel import bronze

TABLES = ("idp", "idp_reason")


class SilverError(ValueError):
    """The silver tables broke one of their own rules; nothing was written."""


def build(bronze_dir: Path, silver_dir: Path, lineage_path: Path) -> dict[str, Any]:
    """Write the silver tables and the lineage record. Returns the lineage record."""
    stored = bronze.versions(bronze_dir)
    if not stored:
        raise SilverError(f"no data in {bronze_dir}; run `dtm-sentinel ingest` or `dvc pull` first")
    current = [snaps[-1] for snaps in stored.values()]

    with duckdb.connect() as db:
        db.execute(
            "CREATE TABLE bronze AS SELECT * FROM read_parquet(?, union_by_name = true)",
            [[str(s.path) for s in current]],
        )
        db.execute(files("dtm_sentinel").joinpath("silver.sql").read_text(encoding="utf-8"))
        problems = [row[0] for row in db.execute("FROM problems").fetchall()]
        if problems:
            more = f"\n... and {len(problems) - 10} more" if len(problems) > 10 else ""
            raise SilverError("\n".join(problems[:10]) + more)

        silver_dir.mkdir(parents=True, exist_ok=True)
        tables = {}
        for name in TABLES:
            db.table(name).write_parquet(str(silver_dir / f"{name}.parquet"))
            columns = [row[:2] for row in db.execute(f"DESCRIBE {name}").fetchall()]
            count = db.execute(f"SELECT count(*) FROM {name}").fetchall()[0][0]
            tables[name] = {"rows": count, "schema_hash": _digest(json.dumps(columns))}
        newest = db.execute(
            "SELECT operation, max(round), max(reporting_date) FROM idp GROUP BY 1 ORDER BY 1"
        ).fetchall()

    by_round = {(s.series, s.round): s.retrieved for s in current if s.level == 2}
    lineage = {
        "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **_git_state(),
        "bronze": {
            # Same fingerprint means the same raw data went in.
            "fingerprint": _digest("\n".join(sorted(f"{s.key} {s.fingerprint}" for s in current))),
            "files_used": len(current),
            "latest": {
                op: {
                    "round": rnd,
                    "reporting_date": day.isoformat(),
                    "retrieved_at": by_round[bronze.slug(op), rnd],
                }
                for op, rnd, day in newest
            },
            "corrected_rounds": [
                {
                    "series": s[-1].series,
                    "round": s[-1].round,
                    "admin_level": s[-1].level,
                    "versions": len(s),
                    "in_use_since": s[-1].retrieved,
                }
                for _, s in sorted(stored.items())
                if len(s) > 1
            ],
        },
        "silver": tables,
    }
    lineage_path.write_text(json.dumps(lineage, indent=2) + "\n", encoding="utf-8", newline="\n")
    return lineage


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _git_state() -> dict[str, Any]:
    """The commit that built the tables; None where there is no git checkout."""

    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(["git", *args], capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            return None
        return done.stdout.strip()

    changes = git("status", "--porcelain", "--", "src", "uv.lock", "dvc.yaml")
    return {
        "git_commit": git("rev-parse", "HEAD"),
        # True means the commit above does not fully describe the code that ran.
        "uncommitted_code": None if changes is None else bool(changes),
    }
