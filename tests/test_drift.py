"""New-round check and review logbook, on synthetic gold tables and a throwaway MLflow store."""

import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import mlflow
import pandas as pd
import pytest

from dtm_sentinel import audit, baseline, cli, drift, train

POLICY = Path(__file__).parents[1] / "policy.toml"
OP = "Series A"
JUMPS, QUIET, CAUSE = "NG001001", "NG001002", "NG002001"
ROUNDS = range(1, 11)
JUMP_ID = f"series-a/r10/a2/{JUMPS}"


def day(rnd: int) -> date:
    return date(2020, 1, 1) + timedelta(days=60 * rnd)


@pytest.fixture
def silver(tmp_path):
    rows = []
    for rnd in ROUNDS:
        figures = {
            JUMPS: 20000 if rnd == 10 else 10000 + 500 * (rnd % 2),  # jumps in the last round
            CAUSE: 5000 + 100 * (rnd % 2),  # steady, but its main cause changes in round 10
        }
        if rnd < 10:
            figures[QUIET] = 3000 + 100 * (rnd % 2)  # stops reporting after round 9
        for code, n in figures.items():
            rows.append(
                {
                    "operation": OP,
                    "admin_level": 2,
                    "round": rnd,
                    "reporting_date": day(rnd),
                    "admin_code": code,
                    "idps": n,
                    "admin_name": f"Area {code[-1]}",
                    "state_code": code[:5],
                    "state_name": "Northland",
                    "assessment_type": "SA",
                    "reason": "Natural disaster" if code == CAUSE and rnd == 10 else "Conflict",
                }
            )
    table = pd.DataFrame(rows)
    folder = tmp_path / "silver"
    folder.mkdir()
    table.drop(columns="reason").to_parquet(folder / "idp.parquet")
    table.to_parquet(folder / "idp_reason.parquet")
    return folder


@pytest.fixture(scope="session")
def empty_store(tmp_path_factory):
    path = tmp_path_factory.mktemp("mlflow") / "mlflow.db"
    mlflow.set_tracking_uri(f"sqlite:///{path.as_posix()}")
    mlflow.search_experiments()
    return path


@pytest.fixture
def setup(tmp_path, monkeypatch, empty_store, silver):
    """Gold tables, and a production version that learned from rounds 1 to 9 only."""
    shutil.copy(empty_store, tmp_path)
    monkeypatch.chdir(tmp_path)
    train.connect(tmp_path)
    baseline.build(silver, tmp_path / "gold", POLICY, tmp_path / "baseline.json")
    train.train(silver, POLICY, {"git_commit": "abc"}, day(9))
    train.promote()
    return tmp_path


def run(folder: Path) -> list[drift.RoundReport]:
    model, version, until = drift.production()
    return drift.check(folder / "gold", model, version, until, folder / "reports", folder / "log")


def test_a_jump_is_flagged_and_opened_for_review(setup):
    (report,) = run(setup)
    assert report.round == 10 and report.model_version == "1"
    assert [f["alert_id"] for f in report.flagged] == [JUMP_ID]
    assert report.flagged[0]["change"] == 20000 - 10500  # round 9 was 10,500
    assert report.opened == [JUMP_ID] and not report.warnings
    events = audit.read(setup / "log")
    assert [(e["event"], e["status"], e["alert_id"]) for e in events] == [
        ("opened", audit.PENDING, JUMP_ID)
    ]


def test_quiet_areas_and_cause_changes_are_listed_but_not_flagged(setup):
    (report,) = run(setup)
    assert [q["admin_code"] for q in report.went_quiet] == [QUIET]
    assert report.went_quiet[0]["last_round"] == 9
    assert [(c["admin_code"], c["to"]) for c in report.cause_changed] == [
        (CAUSE, "Natural disaster")
    ]
    flagged = {f["admin_code"] for f in report.flagged}
    assert QUIET not in flagged and CAUSE not in flagged


def test_report_pages_carry_the_credit_line(setup):
    run(setup)
    page = (setup / "reports" / "series-a" / "round-010.md").read_text(encoding="utf-8")
    saved = json.loads((setup / "reports" / "series-a" / "round-010.json").read_text("utf-8"))
    assert "Source: International Organization for Migration (IOM)" in page
    assert JUMP_ID in page and "Went quiet" in page
    assert saved["flagged"][0]["alert_id"] == JUMP_ID


def test_running_again_opens_nothing_new_and_shows_the_decision(setup):
    run(setup)
    audit.review(JUMP_ID, audit.DISMISSED, "tester", "site list changed", setup / "log")
    (report,) = run(setup)
    assert report.opened == []
    assert report.flagged[0]["review"] == audit.DISMISSED
    assert [e["event"] for e in audit.read(setup / "log")] == ["opened", "decided"]


def test_a_version_that_saw_the_round_is_warned_about(setup, silver):
    train.train(silver, POLICY, {"git_commit": "abc"})
    train.promote()
    (report,) = run(setup)
    assert report.model_version == "2" and report.saw_round
    assert any("includes this round" in w for w in report.warnings)
    assert report.opened == [] and audit.read(setup / "log") == []
    assert all(f["review"] == "not opened" for f in report.flagged)


class NothingScored:
    def predict(self, rows):
        return pd.DataFrame({"score": [float("nan")] * len(rows), "status": "not scored"})


def test_a_level_missing_the_newest_round_is_warned_about(setup):
    features = pd.read_parquet(setup / "gold" / "features.parquet")
    states = features[features["round"] < 10].assign(admin_level=1)
    rows = pd.concat([features, states], ignore_index=True)
    reference = pd.read_parquet(setup / "gold" / "reference.parquet")
    report = drift._check_round(OP, rows, reference, NothingScored(), "9", "2020-01-01")
    assert any("No state figures are usable for round 10" in w for w in report.warnings)
    assert report.areas["not_scored"] == report.areas["reported"] - report.areas["first_time"]


def test_rounds_skipped_since_the_last_report_are_named(setup):
    folder = setup / "reports" / "series-a"
    folder.mkdir(parents=True)
    (folder / "round-008.json").write_text("{}", encoding="utf-8")
    (report,) = run(setup)
    assert any("Round(s) 9 arrived" in w for w in report.warnings)


def test_a_damaged_logbook_stops_everything_and_is_not_written_to(tmp_path):
    log = tmp_path / "events.jsonl"
    log.write_bytes(b'{"event": "opened", "alert_id": "x"')  # cut off, as after a crash
    with pytest.raises(audit.AuditError, match="whole line"):
        audit.append({"event": "note"}, log)
    with pytest.raises(audit.AuditError, match="line 1"):
        audit.read(log)
    assert log.read_bytes() == b'{"event": "opened", "alert_id": "x"'


def test_commit_records_only_the_logbook(tmp_path, monkeypatch):
    import subprocess

    def git(*args):
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout

    monkeypatch.chdir(tmp_path)
    git("init", "-q")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "test")
    Path("other.txt").write_text("staged, not part of the review", encoding="utf-8")
    git("add", "other.txt")
    log = Path("audit") / "events.jsonl"
    audit.append({"event": "opened", "alert_id": "x", "status": audit.PENDING}, log)
    assert audit.commit("x", audit.CONFIRMED, log) is None
    assert git("show", "--name-only", "--format=%s", "HEAD").split() == [
        "Review",
        "x:",
        "CONFIRMED",
        "audit/events.jsonl",
    ]
    assert git("show", "--no-patch", "--format=%an %ae %cn %ce").count("test") == 0
    assert "other.txt" in git("diff", "--cached", "--name-only")


def test_no_production_version_stops_the_check(tmp_path, monkeypatch, empty_store):
    shutil.copy(empty_store, tmp_path)
    monkeypatch.chdir(tmp_path)
    train.connect(tmp_path)
    with pytest.raises(drift.DriftError):
        drift.production()


def opened_log(tmp_path: Path) -> Path:
    log = tmp_path / "events.jsonl"
    audit.append({"event": "opened", "alert_id": "x", "status": audit.PENDING}, log)
    return log


def test_decisions_are_appended_never_rewritten(tmp_path):
    log = opened_log(tmp_path)
    before = log.read_text(encoding="utf-8")
    audit.review("x", audit.CONFIRMED, "ann", "matches field report", log)
    audit.review("x", None, "bob", "second look agrees", log)
    after = log.read_text(encoding="utf-8")
    assert after.startswith(before)
    events = audit.read(log)
    assert [e["event"] for e in events] == ["opened", "decided", "note"]
    assert "by" not in events[1] and events[1]["at"].endswith("Z")
    told = audit.history("x", log)
    assert [(e.get("by"), e.get("reason")) for e in told[1:]] == [
        ("ann", "matches field report"),
        ("bob", "second look agrees"),
    ]
    assert audit.states(events) == {"x": audit.CONFIRMED}


@pytest.mark.parametrize(
    ("alert", "status", "reviewer", "reason"),
    [
        ("missing", audit.CONFIRMED, "ann", "why"),
        ("x", audit.CONFIRMED, "", "why"),
        ("x", audit.CONFIRMED, "ann", "  "),
        ("x", "MAYBE", "ann", "why"),
    ],
)
def test_bad_reviews_are_refused_and_change_nothing(tmp_path, alert, status, reviewer, reason):
    log = opened_log(tmp_path)
    before = log.read_text(encoding="utf-8")
    with pytest.raises(audit.AuditError):
        audit.review(alert, status, reviewer, reason, log)
    assert log.read_text(encoding="utf-8") == before


def test_the_public_logbook_refuses_fields_that_are_not_approved(tmp_path):
    log = opened_log(tmp_path)
    before = log.read_bytes()
    for extra in ({"reason": "why"}, {"by": "ann"}, {"note": "text"}):
        with pytest.raises(audit.AuditError, match="not approved"):
            audit.append({"event": "decided", "alert_id": "x", "status": "CONFIRMED"} | extra, log)
    assert log.read_bytes() == before


def test_git_ignores_the_private_review_file():
    import subprocess

    root = Path(__file__).parents[1]
    done = subprocess.run(["git", "check-ignore", "private/reviews.jsonl"], cwd=root)
    assert done.returncode == 0
    assert "private/" in (root / ".dockerignore").read_text("utf-8").splitlines()


def test_a_decision_is_final(tmp_path):
    log = opened_log(tmp_path)
    audit.review("x", audit.DISMISSED, "ann", "duplicate site", log)
    with pytest.raises(audit.AuditError, match="already DISMISSED"):
        audit.review("x", audit.CONFIRMED, "bob", "changed my mind", log)


def test_cli_lists_pending_and_records_a_review(tmp_path, capsys):
    log = tmp_path / "events.jsonl"
    audit.append(
        {
            "event": "opened",
            "alert_id": "x",
            "status": audit.PENDING,
            "area": "Area 1",
            "prev_idps": 100,
            "idps": 900,
            "score": 4.2,
        },
        log,
    )
    assert cli.main(["pending", "--log", str(log)]) == 0
    assert "1 flag(s) waiting" in capsys.readouterr().out
    args = ["review", "x", "--confirm", "--reviewer", "ann", "--reason", "seen", "--no-commit"]
    assert cli.main([*args, "--log", str(log)]) == 0
    assert cli.main(["pending", "--log", str(log)]) == 0
    assert "0 flag(s) waiting" in capsys.readouterr().out
    assert cli.main([*args, "--log", str(log)]) == 1
