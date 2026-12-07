from unittest.mock import Mock

import pytest

from n63read import core


@pytest.mark.parametrize("reply", [b"", bytes.fromhex("5902"), bytes.fromhex("5904ff"),
                                   bytes.fromhex("5902ff0102")])
def test_malformed_fault_reply_is_unknown(reply):
    with pytest.raises(core.HsfzError, match="malformed"):
        core.parse_dtc_records(reply)


@pytest.mark.parametrize("payload", [bytes.fromhex(value) for value in ("19", "1901", "1982", "14ffffff")])
def test_blocked_before_sending(payload):
    transport = Mock()
    with pytest.raises(ValueError, match="refusing"):
        core.Hsfz._request(transport, 0x12, payload, 0)
    transport._send.assert_not_called()


def test_fault_report_preserves_partial_coverage(monkeypatch):
    from n63read import b47_battery

    monkeypatch.setattr(core, "SWEEP_RANGE", (0x12, 0x14))
    tester = Mock()
    tester.timeout = None
    tester.lock = None
    tester.probe.return_value = True
    tester.read_dtcs.side_effect = [[("020100", 0x2D)], core.ConnectionLost("closed")]
    tester.read_snapshots.return_value = bytes.fromhex("59040201002d01011700000321")
    tester.read_extended.return_value = bytes.fromhex("59060201002d")
    report = {}
    b47_battery.collect_faults(tester, report)
    row, = report["rows"]
    assert row["module_name"] == "DDE candidate"
    assert row["status"] == "0x2D"
    assert {"testFailed", "confirmedDTC", "pendingDTC"} <= set(row["status_flags"])
    assert row["details"]["snapshot_power_states"] == []
    assert "first_km" not in row
    assert report["scan_complete"] and not report["fault_reads_complete"]
    assert tester.read_dtcs.call_count == 2


def test_battery_record_failures(monkeypatch):
    from n63read import b47_battery

    layouts = core.record_layouts(core.load_module_catalogs())
    layouts.pop(next(iter(b47_battery.RECORDS)))
    tester = Mock()
    tester.read_did.side_effect = [b"", core.NegativeResponse(0x22, 0x31),
                                   core.ConnectionLost("closed")]
    rows = b47_battery.collect(tester, layouts)
    assert [row["status"] for row in rows] == ["missing_catalog", "size", "refused", "connection_lost"]
    assert all("candidate_values" not in row for row in rows)
