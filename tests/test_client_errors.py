"""Tests for error messages of write requests."""

from unittest.mock import patch

import pytest
import requests

from netbox_mcp_server.client.netbox_client import NetBoxRestClient


@pytest.mark.parametrize(("method", "verb"), [("create", "post"), ("update", "patch")])
def test_reason_of_netbox_is_kept(method: str, verb: str) -> None:
    """The response body of a refused write is part of the error."""
    client = NetBoxRestClient(url="http://netbox.invalid", token="x")
    response = requests.Response()
    response.status_code = 400
    response.url = "http://netbox.invalid/api/ipam/prefixes/"
    response._content = b'{"prefix": ["Duplicate prefix found"]}'
    args = ("ipam/prefixes", {}) if method == "create" else ("ipam/prefixes", 1, {})
    with (
        patch.object(client.session, verb, return_value=response),
        pytest.raises(requests.HTTPError, match="Duplicate prefix found"),
    ):
        getattr(client, method)(*args)
