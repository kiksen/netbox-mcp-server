"""Tests for changing objects."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from netbox_mcp_server.adapter.netbox_adapter import NetboxAdapter

CURRENT: dict[str, Any] = {
    "id": 42,
    "display": "10.0.1.10/24",
    "address": "10.0.1.10/24",
    "description": "old",
    "vrf": None,
}


def answer(*others: dict[str, Any]) -> list[dict[str, Any]]:
    """Responses for reading the object and searching duplicates."""
    return [CURRENT, {"results": list(others)}]


def test_preview_does_not_write(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """Without confirmation only old and new values are returned."""
    mock_client.get.side_effect = answer()
    result = adapter.update_object("ipam.ipaddress", 42, {"address": "10.0.1.20/24"})
    assert result["changes"]["address"] == {"old": "10.0.1.10/24", "new": "10.0.1.20/24"}
    mock_client.update.assert_not_called()


def test_confirmed_sends_only_given_fields(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """A description change needs no address."""
    mock_client.get.return_value = CURRENT
    adapter.update_object("ipam.ipaddress", 42, {"description": "new"}, confirmed=True)
    mock_client.update.assert_called_once_with("ipam/ip-addresses", 42, {"description": "new"})


@pytest.mark.parametrize(
    ("object_type", "changes"),
    [
        ("dcim.site", {"description": "x"}),
        ("ipam.ipaddress", {"status": "reserved"}),
        ("ipam.ipaddress", {}),
        ("ipam.ipaddress", {"address": "10.0.1.20"}),
        ("ipam.ipaddress", {"address": "abc/24"}),
    ],
)
def test_refused_changes(
    adapter: NetboxAdapter, mock_client: MagicMock, object_type: str, changes: dict[str, str]
) -> None:
    """Unlisted types or fields and addresses without a mask are refused."""
    mock_client.get.return_value = CURRENT
    with pytest.raises(ValueError, match=r".+"):
        adapter.update_object(object_type, 42, changes, confirmed=True)
    mock_client.update.assert_not_called()


def test_duplicate_address_is_refused(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """The same host in the same VRF counts as taken, whatever the mask."""
    mock_client.get.side_effect = answer({"id": 7, "address": "10.0.1.20/32", "vrf": None})
    with pytest.raises(ValueError, match="already used"):
        adapter.update_object("ipam.ipaddress", 42, {"address": "10.0.1.20/24"}, confirmed=True)
    mock_client.update.assert_not_called()


@pytest.mark.parametrize(
    ("object_type", "endpoint", "changes"),
    [
        (
            "ipam.ipaddress",
            "ipam/ip-addresses",
            {"assigned_object_type": "dcim.interface", "assigned_object_id": 13},
        ),
        ("dcim.device", "dcim/devices", {"primary_ip4": 3}),
    ],
)
def test_primary_ip_fields(
    adapter: NetboxAdapter,
    mock_client: MagicMock,
    object_type: str,
    endpoint: str,
    changes: dict[str, object],
) -> None:
    """The default rules allow assigning an address and setting the primary IP."""
    mock_client.get.return_value = CURRENT
    adapter.update_object(object_type, 42, changes, confirmed=True)
    mock_client.update.assert_called_once_with(endpoint, 42, changes)
