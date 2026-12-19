from types import SimpleNamespace

import pandas as pd
import pytest
from conftest import OP_A, OP_B, FakeSource, make_admin2
from dtmapi import DTMAuthenticationError

from dtm_sentinel import bronze, cli
from dtm_sentinel import ingest as ingest_module
from dtm_sentinel.contract import ContractError
from dtm_sentinel.ingest import GateError, ingest
from dtm_sentinel.rounds import load_state
from dtm_sentinel.source import DtMSource, SourceError


@pytest.fixture
def paths(tmp_path):
    return tmp_path / "state" / "latest_round.json", tmp_path / "bronze"


def files(paths):
    return {p: p.read_bytes() for p in paths[1].rglob("*") if p.is_file()}


def two_series(a=range(1, 4), b=range(1, 3)):
    return pd.concat([make_admin2(OP_A, a), make_admin2(OP_B, b)], ignore_index=True)


def test_first_run_takes_everything_then_nothing_new(paths):
    source = FakeSource(two_series())
    result = ingest(source, *paths)
    assert result.new_rounds == {OP_A: [1, 2, 3], OP_B: [1, 2]}
    assert {op: m.round for op, m in load_state(paths[0]).items()} == {OP_A: 3, OP_B: 2}
    assert result.files_saved == len(files(paths)) == 15  # 5 rounds at 3 admin levels

    before = paths[0].read_text()
    source.calls.clear()
    assert ingest(source, *paths).checked_only
    assert source.calls == [0]  # only the small question was asked
    assert paths[0].read_text() == before


def test_new_round_is_added_and_old_files_are_untouched(paths):
    ingest(FakeSource(two_series()), *paths)
    before = files(paths)
    result = ingest(FakeSource(two_series(b=range(1, 4))), *paths)
    assert result.new_rounds == {OP_B: [3]}
    assert result.corrected == []
    assert result.files_saved == 3
    assert before.items() <= files(paths).items()


def test_fresh_clone_with_state_but_no_data_fetches_everything(paths):
    source = FakeSource(two_series())
    ingest(source, *paths)
    paths[1].rename(paths[1].with_name("lost"))
    assert ingest(source, *paths).files_saved == 15


def test_full_run_on_unchanged_data_saves_nothing(paths):
    raw = two_series()
    ingest(FakeSource(raw), *paths)
    shuffled = raw.sample(frac=1, random_state=1).assign(id=range(len(raw)))
    result = ingest(FakeSource(shuffled), *paths, full=True)
    assert not result.checked_only
    assert result.files_saved == 0


def test_correction_is_kept_beside_the_original_and_can_be_undone(paths, monkeypatch):
    clock = iter(pd.date_range("2026-01-01", periods=3, tz="UTC"))
    monkeypatch.setattr(ingest_module, "datetime", SimpleNamespace(now=lambda _: next(clock)))
    raw = make_admin2()
    fixed = raw.copy()
    fixed.loc[0, "numPresentIdpInd"] += 5
    ingest(FakeSource(raw), *paths)
    before = files(paths)

    result = ingest(FakeSource(fixed), *paths, full=True)
    assert {(s.level, s.round) for s in result.corrected} == {(0, 1), (1, 1), (2, 1)}
    assert result.new_rounds == {}
    assert before.items() <= files(paths).items()

    ingest(FakeSource(raw), *paths, full=True)
    newest = bronze.versions(paths[1])[2, "series-a", 1]
    assert len(newest) == 3
    assert newest[0].fingerprint == newest[2].fingerprint != newest[1].fingerprint


def test_round_number_going_backwards_stops_the_run(paths):
    ingest(FakeSource(make_admin2()), *paths)
    with pytest.raises(ContractError, match=OP_A):
        ingest(FakeSource(make_admin2(rounds=range(1, 3))), *paths)


def test_failed_gate_saves_nothing(paths):
    raw = make_admin2()
    with pytest.raises(GateError, match="round-gaps"):
        ingest(FakeSource(raw[raw["roundNumber"] != 2]), *paths)
    assert not paths[0].exists()
    assert not paths[1].exists()


def test_vanished_series_stops_the_run(paths):
    ingest(FakeSource(two_series()), *paths)
    with pytest.raises(ContractError, match=OP_B):
        ingest(FakeSource(make_admin2(OP_A)), *paths)


def test_empty_response_stops_the_run(paths):
    source = FakeSource(make_admin2())
    source.tables[0] = source.tables[0].head(0)
    with pytest.raises(ContractError, match="no rows"):
        ingest(source, *paths)


class StubClient:
    def __init__(self, error=None):
        self.error, self.filters = error, None

    def get_idp_admin2_data(self, **filters):
        self.filters = filters
        if self.error:
            raise self.error
        return make_admin2()


def test_wrapper_asks_for_one_country_and_translates_errors():
    client = StubClient()
    DtMSource(client=client).fetch(2)
    assert client.filters == {"CountryName": "Nigeria"}
    with pytest.raises(SourceError, match="bad key"):
        DtMSource(client=StubClient(DTMAuthenticationError("bad key"))).fetch(2)


def test_cli_exit_codes(paths, monkeypatch, capsys):
    raw = make_admin2()
    args = ["ingest", "--state", str(paths[0]), "--data-dir", str(paths[1])]
    monkeypatch.setattr(cli, "load_dotenv", lambda *_: None)
    monkeypatch.setattr(cli, "DtMSource", lambda: FakeSource(raw[raw["roundNumber"] != 2]))
    assert cli.main(args) == cli.EXIT_INVALID_DATA
    assert "nothing was saved" in capsys.readouterr().err
    monkeypatch.setattr(cli, "DtMSource", lambda: FakeSource(raw))
    assert cli.main(args) == cli.EXIT_OK
    assert cli.main(args) == cli.EXIT_OK
    assert "No new round." in capsys.readouterr().out
