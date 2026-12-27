"""Tests for the Authorization header of the NetBox client."""

import pytest

from netbox_mcp_server.client.netbox_client import NetBoxRestClient


@pytest.mark.parametrize(
    ("token", "header"),
    [
        ("0123456789abcdef", "Token 0123456789abcdef"),
        ("nbt_abc.secret", "Bearer nbt_abc.secret"),
    ],
)
def test_authorization_scheme_follows_token_version(token: str, header: str) -> None:
    """v1 tokens are sent as 'Token', v2 tokens as 'Bearer'."""
    client = NetBoxRestClient(url="http://netbox.invalid", token=token)
    assert client.session.headers["Authorization"] == header
