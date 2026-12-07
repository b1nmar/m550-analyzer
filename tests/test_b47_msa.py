from unittest.mock import Mock

import pytest

from n63read import b47_battery as app, core


def read(*responses):
    tester = Mock()
    tester.read_did.side_effect = responses
    result = app.collect_msa(tester)
    calls = [(call.args[0], call.args[1]) for call in tester.read_did.call_args_list]
    return result, calls


def test_history_and_partial_dates():
    memory = bytearray([255] * 59)
    memory[42] = 4
    events = bytes([29, 2, 10, 0, 0, 0, 0] + [0] * 22)
    result, calls = read(bytes.fromhex("0f1ff0"), bytes(4), bytes(4), memory, events,
                         bytes.fromhex("010123000000aaffff"))
    assert calls == [(0x12, d) for d in (0xF150, 0x58B4, 0x58B5, 0x4092, 0x401D, 0x40AA)]
    assert result["status"] == "complete"
    history, dates, replacement = result["records"][3:]
    assert history["historical_counts"]["Carga baja de la batería"] == 4
    assert history["historical_counts"]["Tensión de arranque baja"] is None
    assert dates["events"] == [{"day": 29, "month": 2, "duration_minutes": 10, "slot": 1}]
    assert replacement["last_change_km"] == 2910
    assert replacement["last_change_day_counter"] == 170


@pytest.mark.parametrize("response", [b"", bytes.fromhex("ffffff"), core.HsfzTimeout("timeout")])
def test_unidentified_dde_stops(response):
    result, calls = read(response)
    assert calls == [(0x12, 0xF150)]
    assert result["status"] == "unavailable"


def test_interrupted_preserves_results():
    result, calls = read(bytes.fromhex("0f1f90"), b"bad", core.NegativeResponse(0x22, 0x31),
                         bytes(53), core.ConnectionLost("closed"))
    assert result["status"] == "partial"
    assert result["records"][1]["status"] == "unexpected_length"
    assert result["records"][2]["nrc"] == "0x31"
    assert result["records"][-1]["status"] == "connection_lost"
    assert len(calls) == 5


@pytest.mark.parametrize(("reply", "status"), [
    (b"\x7e\x00", "positive"),
    (core.NegativeResponse(0x3E, 0x11), "negative"),
    (core.HsfzTimeout("timeout"), "no_answer"),
])
def test_presence_then_identity_on_same_link(reply, status):
    tester = Mock()
    tester.request.side_effect = [reply]
    tester.read_did.side_effect = core.HsfzTimeout("timeout")
    result = app.collect_msa(tester)
    assert [call[0] for call in tester.mock_calls] == ["request", "read_did"]
    tester.request.assert_called_once_with(0x12, b"\x3e\x00", retries=0)
    assert result["presence"]["status"] == status
    if status == "negative":
        assert result["presence"]["nrc"] == "0x11"
    assert result["records"][0]["status"] == "no_answer"
    assert result["status"] == "unavailable"


def test_connection_lost_during_presence_stops():
    tester = Mock()
    tester.request.side_effect = core.ConnectionLost("closed")
    result = app.collect_msa(tester)
    assert result["presence"]["status"] == "connection_lost"
    tester.read_did.assert_not_called()
