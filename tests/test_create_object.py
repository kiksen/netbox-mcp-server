"""Tests for creating objects."""

from unittest.mock import MagicMock

import pytest

from netbox_mcp_server.adapter.netbox_adapter import NetboxAdapter

GROUP = {"name": "Bonn", "slug": "bonn", "scope_type": "dcim.site", "scope_id": 1}


def test_preview_does_not_write(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """Without confirmation the data is only returned."""
    assert adapter.create_object("ipam.vlangroup", GROUP)["confirmed"] is False
    mock_client.create.assert_not_called()


def test_confirmed_creates(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """A VLAN group is posted to its endpoint."""
    mock_client.create.return_value = {"id": 5, "display": "Bonn"}
    assert adapter.create_object("ipam.vlangroup", GROUP, confirmed=True)["id"] == 5
    mock_client.create.assert_called_once_with("ipam/vlan-groups", GROUP)


@pytest.mark.parametrize(
    ("object_type", "data"),
    [
        ("users.token", {"name": "x"}),
        ("ipam.ipaddress", {"address": "10.0.0.10/24"}),
        ("ipam.vlangroup", {"name": "Bonn"}),
        ("ipam.vlangroup", {**GROUP, "tags": []}),
    ],
)
def test_refused_data(
    adapter: NetboxAdapter, mock_client: MagicMock, object_type: str, data: dict[str, object]
) -> None:
    """Unlisted types or fields and missing fields are refused."""
    with pytest.raises(ValueError, match=r".+"):
        adapter.create_object(object_type, data, confirmed=True)
    mock_client.create.assert_not_called()


def test_interface_may_be_created(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """The default rules allow interfaces, which are needed for a primary IP."""
    data = {"device": 1, "name": "Vlan10", "type": "virtual"}
    mock_client.create.return_value = {"id": 13, "display": "Vlan10"}
    adapter.create_object("dcim.interface", data, confirmed=True)
    mock_client.create.assert_called_once_with("dcim/interfaces", data)
