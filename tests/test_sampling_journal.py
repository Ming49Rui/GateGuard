import json

import pytest

from gateguard.linuxlab import SamplingJournal, choose_point


def setup_journal(tmp_path):
    path = tmp_path/"telemetry/readings.jsonl"
    path.parent.mkdir()
    path.write_bytes(b'{"record_id":"1","voltage_v":220}\n')
    return path, SamplingJournal(tmp_path)


def test_confirm_and_replay(tmp_path):
    path, journal = setup_journal(tmp_path)
    checkpoint = path.read_bytes()
    row = {"record_id":"2","voltage_v":223}
    path.write_bytes(checkpoint + (json.dumps(row)+"\n").encode())
    assert journal.confirm([row])
    assert not journal.fault()
    path.write_bytes(path.read_bytes().replace(b"223", b"224"))
    assert journal.fault()["confirmed"] == 2
    with pytest.raises(RuntimeError):
        journal.replay()
    path.write_bytes(checkpoint)
    journal.replay()
    journal.replay()
    assert not journal.fault()
    assert len(path.read_bytes().splitlines()) == 2


def test_unconfirmed_writes_not_admitted(tmp_path):
    path, journal = setup_journal(tmp_path)
    with pytest.raises(ValueError):
        journal.confirm([{"record_id":"1"}])
    path.write_bytes(b"")
    assert not journal.confirm([{"record_id":"2"}])
    assert len(journal.rows) == 1
    with pytest.raises(RuntimeError, match="no trustworthy"):
        choose_point([], journal, "test", tmp_path)
    assert path.read_bytes() == b""
