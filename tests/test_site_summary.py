"""Tests for creating site summaries."""

from typing import Any
from unittest.mock import MagicMock

import pytest

from netbox_mcp_server.adapter.netbox_adapter import NetboxAdapter

SITE: dict[str, Any] = {"id": 2, "name": "Dahn", "slug": "dahn", "tenant": {"id": 7, "name": "D"}}


def answer(
    role: bool = True, same: bool = False, summaries: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    """Responses for site, role, exact prefix and existing summaries."""
    return [
        {"results": [SITE]},
        {"results": [{"id": 3}] if role else []},
        {"results": [{"prefix": "10.10.0.0/16"}] if same else []},
        {"results": [{"prefix": prefix} for prefix in summaries]},
    ]


def test_preview_does_not_write(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """Without confirmation the data is only returned."""
    mock_client.get.side_effect = answer(summaries=("10.20.0.0/16",))
    result = adapter.create_site_summary("Dahn", "10.10.0.0/16")
    assert result["confirmed"] is False
    assert result["tenant"] == "D"
    mock_client.create.assert_not_called()


def test_confirmed_creates_container(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """Status, role, scope and tenant are set by the server."""
    mock_client.get.side_effect = answer()
    mock_client.create.return_value = {"id": 9}
    assert adapter.create_site_summary("Dahn", "10.10.0.0/16", confirmed=True)["id"] == 9
    mock_client.create.assert_called_once_with(
        "ipam/prefixes",
        {
            "prefix": "10.10.0.0/16",
            "scope_type": "dcim.site",
            "scope_id": 2,
            "role": 3,
            "status": "container",
            "description": "",
            "tenant": 7,
        },
    )


@pytest.mark.parametrize(
    ("prefix", "responses", "message"),
    [
        ("10.10.0.1/16", answer(), "host bits"),
        ("10.10.0.0/16", answer(role=False), "does not exist"),
        ("10.10.0.0/16", answer(same=True), "already exists"),
        ("10.10.0.0/16", answer(summaries=("10.0.0.0/8",)), "overlaps"),
    ],
)
def test_refused_summary(
    adapter: NetboxAdapter,
    mock_client: MagicMock,
    prefix: str,
    responses: list[dict[str, Any]],
    message: str,
) -> None:
    """Invalid, duplicate or overlapping prefixes and a missing role are refused."""
    mock_client.get.side_effect = responses
    with pytest.raises(ValueError, match=message):
        adapter.create_site_summary("Dahn", prefix, confirmed=True)
    mock_client.create.assert_not_called()
