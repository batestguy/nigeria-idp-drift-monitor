import pandas as pd
import pytest
from conftest import OP_A, OP_B, FakeSource, make_admin2
from dtmapi import DTMAuthenticationError

from dtm_sentinel import cli
from dtm_sentinel.contract import ContractError
from dtm_sentinel.ingest import GateError, ingest
from dtm_sentinel.rounds import load_state
from dtm_sentinel.source import DtMSource, SourceError


@pytest.fixture
def paths(tmp_path):
    return tmp_path / "state" / "latest_round.json", tmp_path / "incoming"


def two_series(a=range(1, 4), b=range(1, 3)):
    return pd.concat([make_admin2(OP_A, a), make_admin2(OP_B, b)], ignore_index=True)


def test_first_run_takes_everything_then_nothing_new(paths):
    source = FakeSource(two_series())
    result = ingest(source, *paths)
    assert result.new_rounds == {OP_A: [1, 2, 3], OP_B: [1, 2]}
    assert {op: m.round for op, m in load_state(paths[0]).items()} == {OP_A: 3, OP_B: 2}
    assert len(pd.read_csv(result.folder / "admin2.csv")) == result.rows[2]

    before = paths[0].read_text()
    source.calls.clear()
    assert ingest(source, *paths).folder is None
    assert source.calls == [(0, None, None)]  # only the small question was asked
    assert paths[0].read_text() == before


def test_only_the_series_with_a_new_round_is_fetched(paths):
    ingest(FakeSource(two_series()), *paths)
    source = FakeSource(two_series(b=range(1, 4)))
    result = ingest(source, *paths, full=False)
    assert result.new_rounds == {OP_B: [3]}
    assert source.calls[1:] == [(1, OP_B, 3), (2, OP_B, 3)]
    assert {op: m.round for op, m in load_state(paths[0]).items()} == {OP_A: 3, OP_B: 3}


def test_full_ignores_state(paths):
    source = FakeSource(two_series())
    ingest(source, *paths)
    paths[1].rename(paths[1].with_name("old"))
    assert ingest(source, *paths, full=True).new_rounds == {OP_A: [1, 2, 3], OP_B: [1, 2]}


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


def test_wrapper_passes_filters_and_translates_errors():
    client = StubClient()
    DtMSource(client=client).fetch(2, operation=OP_A, from_round=4)
    assert client.filters == {"CountryName": "Nigeria", "Operation": OP_A, "FromRoundNumber": 4}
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
