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
