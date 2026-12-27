"""Tests for the IP address tools."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from netbox_mcp_server.adapter.netbox_adapter import NetboxAdapter

TENANT = {"id": 1, "name": "Bonn"}


def fake_netbox(
    client: MagicMock,
    prefix: str = "10.0.0.0/24",
    tenant: dict[str, Any] | None = TENANT,
    taken: bool = False,
) -> None:
    """Answer prefix, available address and duplicate lookups."""

    def get(endpoint: str, **kwargs: object) -> object:
        """Return the fake response for one endpoint."""
        if endpoint == "ipam/prefixes":
            return {"results": [{"id": 4, "prefix": prefix, "tenant": tenant}]}
        if endpoint.endswith("available-ips"):
            return [{"address": f"10.0.0.{host}/24"} for host in range(1, 30)]
        return {"results": [{"id": 9, "address": "10.0.0.20/24"}] if taken else []}

    client.get.side_effect = get
    client.create.return_value = {"id": 7}


@pytest.mark.parametrize(("mask", "first"), [(24, "10.0.0.11/24"), (27, "10.0.0.7/27")])
def test_next_free_skips_by_mask(
    adapter: NetboxAdapter, mock_client: MagicMock, mask: int, first: str
) -> None:
    """The number of skipped addresses depends on the prefix length."""
    fake_netbox(mock_client, prefix=f"10.0.0.0/{mask}")
    assert adapter.get_next_free_ip_address(f"10.0.0.0/{mask}")["address"] == first
    mock_client.create.assert_not_called()


def test_create_takes_mask_and_tenant_from_prefix(
    adapter: NetboxAdapter, mock_client: MagicMock
) -> None:
    """A low address given by the user is allowed."""
    fake_netbox(mock_client)
    adapter.create_ip_address("10.0.0.1", "Gateway", confirmed=True)
    data = mock_client.create.call_args.args[1]
    assert (data["address"], data["tenant"]) == ("10.0.0.1/24", 1)


@pytest.mark.parametrize(
    ("address", "tenant", "taken"),
    [
        ("10.0.0.20", TENANT, True),
        ("10.0.0.20", None, False),
        ("10.0.0.20/24", TENANT, False),
        ("10.0.0.255", TENANT, False),
    ],
)
def test_create_aborts(
    adapter: NetboxAdapter,
    mock_client: MagicMock,
    address: str,
    tenant: dict[str, Any] | None,
    taken: bool,
) -> None:
    """Taken address, missing tenant, given mask and broadcast address are refused."""
    fake_netbox(mock_client, tenant=tenant, taken=taken)
    with pytest.raises(ValueError, match=r".+"):
        adapter.create_ip_address(address, "x", confirmed=True)
    mock_client.create.assert_not_called()


def test_create_next_free_only_creates_the_previewed_address(
    adapter: NetboxAdapter, mock_client: MagicMock
) -> None:
    """A different address than the next free one aborts."""
    fake_netbox(mock_client)
    with pytest.raises(ValueError, match="Nothing created"):
        adapter.create_next_free_ip_address(
            "10.0.0.0/24", "x", address="10.0.0.12/24", confirmed=True
        )
    mock_client.create.assert_not_called()
    result = adapter.create_next_free_ip_address(
        "10.0.0.0/24", "x", address="10.0.0.11/24", confirmed=True
    )
    assert result["address"] == "10.0.0.11/24"


def test_excluded_role_is_not_used(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """An active site summary never holds addresses."""
    summary = {"id": 1, "prefix": "172.16.0.0/16", "role": {"slug": "site-summary"}}
    mock_client.get.return_value = {"results": [summary]}
    with pytest.raises(ValueError, match="No active prefix"):
        adapter.create_ip_address("172.16.5.20", "x", confirmed=True)
    mock_client.create.assert_not_called()
