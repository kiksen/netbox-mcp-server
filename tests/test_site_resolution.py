"""Tests for resolving site names and slugs."""

from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from netbox_mcp_server.adapter.netbox_adapter import NetboxAdapter

BONN: dict[str, Any] = {"id": 3, "name": "Bonn", "slug": "bonn"}
SUED: dict[str, Any] = {"id": 4, "name": "Bonn Süd", "slug": "bonn-sued"}


def page(*items: dict[str, Any]) -> dict[str, Any]:
    """Build a paginated NetBox response."""
    return {"count": len(items), "results": list(items)}


def http_error(status: int) -> requests.HTTPError:
    """Build an HTTPError with the given status code."""
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


def test_resolve_by_exact_slug(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """An exactly matching slug needs one request."""
    mock_client.get.side_effect = [page(BONN)]
    assert adapter._resolve_site("bonn") == BONN
    mock_client.get.assert_called_once_with("dcim/sites", params={"slug": "bonn", "limit": 10})


def test_resolve_uppercase_slug_keeps_case(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """The input is not lowercased, so capitalised slugs match directly."""
    site = {"id": 5, "name": "Standort Bonn", "slug": "BN-01"}
    mock_client.get.side_effect = [page(site)]
    assert adapter._resolve_site("BN-01") == site
    mock_client.get.assert_called_once_with("dcim/sites", params={"slug": "BN-01", "limit": 10})


def test_resolve_slug_ignoring_case(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """A differently cased slug is found with slug__ie."""
    mock_client.get.side_effect = [page(), page(BONN)]
    assert adapter._resolve_site("BONN") == BONN
    mock_client.get.assert_called_with("dcim/sites", params={"slug__ie": "BONN", "limit": 10})


def test_resolve_by_name(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """If the slug differs, the case-insensitive name is used."""
    mock_client.get.side_effect = [page(), page(), page(SUED)]
    assert adapter._resolve_site("bonn süd") == SUED


@pytest.mark.parametrize(
    "responses",
    [
        [page(), page(), page(), page(BONN)],
        [page(), page(), page(BONN, SUED)],
        [page(), page(), page(), page(), page(BONN)],
    ],
)
def test_resolve_never_picks_a_candidate(
    adapter: NetboxAdapter, mock_client: MagicMock, responses: list[dict[str, Any]]
) -> None:
    """Partial or ambiguous matches are listed, not chosen."""
    mock_client.get.side_effect = responses
    with pytest.raises(ValueError, match=r"Bonn \(slug: bonn\)"):
        adapter._resolve_site("bon")


def test_resolve_unknown(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """Without candidates the error names the input."""
    mock_client.get.return_value = page()
    with pytest.raises(ValueError, match="No site found for 'xyz'"):
        adapter._resolve_site("xyz")


def test_prefixes_direct_hit(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """A matching slug causes no additional lookup."""
    mock_client.get.side_effect = [page({"prefix": "10.0.0.0/24"})]
    adapter.get_site_summary_prefixes("Bonn")
    mock_client.get.assert_called_once()
    assert mock_client.get.call_args.kwargs["params"]["site"] == "Bonn"


def test_prefixes_empty_for_correct_site(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """An empty result for an existing site stays empty without a retry."""
    mock_client.get.side_effect = [page(), page(BONN)]
    assert adapter.get_site_summary_prefixes("bonn") == page()
    assert mock_client.get.call_count == 2


@pytest.mark.parametrize("first", [page(), http_error(400)])
def test_prefixes_retry_with_resolved_slug(
    adapter: NetboxAdapter, mock_client: MagicMock, first: object
) -> None:
    """Empty result or HTTP 400 triggers resolution and a retry."""
    mock_client.get.side_effect = [
        first,
        page(),
        page(),
        page(SUED),
        page({"prefix": "10.0.0.0/24"}),
    ]
    result = adapter.get_site_summary_prefixes("Bonn Süd")
    assert result == page({"prefix": "10.0.0.0/24"})
    assert mock_client.get.call_args.kwargs["params"]["site"] == "bonn-sued"


@pytest.mark.parametrize(("status", "responses"), [(500, []), (400, [page(BONN)])])
def test_prefixes_reraise_unrelated_errors(
    adapter: NetboxAdapter, mock_client: MagicMock, status: int, responses: list[dict[str, Any]]
) -> None:
    """Errors not caused by the site spelling are passed on."""
    mock_client.get.side_effect = [http_error(status), *responses]
    with pytest.raises(requests.HTTPError):
        adapter.get_site_summary_prefixes("bonn")


@pytest.mark.parametrize(
    ("extra", "expected"),
    [({"scope_type": "dcim.site", "scope": BONN}, BONN), ({}, {"slug": "Bonn"})],
)
def test_next_prefix_returns_site(
    adapter: NetboxAdapter,
    mock_client: MagicMock,
    extra: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    """The site reference is filled from the container response."""
    container = {"id": 1, "prefix": "10.0.0.0/16", **extra}
    mock_client.get.side_effect = [page(container), [{"prefix": "10.0.0.0/17"}]]
    result = adapter.get_next_available_prefix("10.0.0.0/16", "Bonn", 24)
    assert result["container"]["site"] == expected


def test_vlan_tool_accepts_name(adapter: NetboxAdapter, mock_client: MagicMock) -> None:
    """VLAN tools resolve the site before querying by id."""
    mock_client.get.side_effect = [page(BONN), page()]
    adapter.get_vlan_groups_for_site("BONN")
    assert mock_client.get.call_args.kwargs["params"]["scope_id"] == 3


def test_batch_creates_nothing_for_unclear_site(
    adapter: NetboxAdapter, mock_client: MagicMock
) -> None:
    """The write tool aborts on an ambiguous site."""
    mock_client.get.side_effect = [page(), page(), page(BONN, SUED)]
    with pytest.raises(ValueError, match="ambiguous"):
        adapter.create_vlan_prefix_batch("bon", [], confirmed=True)
    mock_client.create.assert_not_called()
