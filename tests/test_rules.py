"""Tests for the configurable rules."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from netbox_mcp_server.adapter.netbox_adapter import NetboxAdapter
from netbox_mcp_server.rules import DEFAULT_RULES_FILE, get_rules, load_rules

CUSTOM = """
[site_summary]
role = "summary"
[vlan]
max_name_length = 8
[roles.management]
vlan_range = [900, 999]
"""


@pytest.fixture
def custom_file(tmp_path: Path) -> Path:
    """Write a rules file that differs from the default."""
    path = tmp_path / "rules.toml"
    path.write_text(CUSTOM)
    return path


def test_default_file() -> None:
    """The shipped rules keep the previous behaviour."""
    rules = load_rules(DEFAULT_RULES_FILE)
    assert list(rules.roles) == ["access", "production"]
    assert rules.role_error("production", 400) is None
    assert rules.role_error("production", 500) is not None
    assert rules.role_error("access", 500) is None


def test_custom_rules_are_enforced(custom_file: Path, mock_client: MagicMock) -> None:
    """Roles, names and the summary role come from the file."""
    adapter = NetboxAdapter(netbox=mock_client, rules=load_rules(custom_file))
    mock_client.get.return_value = {
        "count": 1,
        "results": [{"id": 1, "name": "Bonn", "slug": "bonn"}],
    }
    adapter.get_site_summary_prefixes("bonn")
    assert mock_client.get.call_args.kwargs["params"]["role"] == "summary"
    result = adapter.create_vlan_prefix_batch(
        "bonn",
        [{"vlan_id": 900, "prefix": "10.0.0.0/24", "role": "management", "vlan_name": "x" * 9}],
        confirmed=True,
    )
    assert "longer than 8" in str(result["errors"])
    mock_client.create.assert_not_called()
    assert "management (VLAN ID 900-999)" in adapter.rules.describe()


@pytest.mark.parametrize(
    "content",
    [
        "not toml [",
        CUSTOM.replace("vlan_range", "vlan_rnage"),
        CUSTOM.replace("[900, 999]", "[999, 900]"),
    ],
)
def test_broken_file_is_rejected(tmp_path: Path, content: str) -> None:
    """Syntax errors, typos and bad ranges stop the server."""
    path = tmp_path / "rules.toml"
    path.write_text(content)
    with pytest.raises(ValueError, match="Cannot load rules file"):
        load_rules(path)


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    """A wrong path is reported instead of running without rules."""
    with pytest.raises(ValueError, match="Cannot load rules file"):
        load_rules(tmp_path / "nope.toml")


def test_category_range_replaces_role_range() -> None:
    """Lab entries use role access with their own VLAN range."""
    rules = load_rules(DEFAULT_RULES_FILE)
    assert rules.effective_role(None, "lab") == "access"
    assert rules.role_error("access", 660, "lab") is None
    assert rules.role_error("access", 700, "lab") is not None
    assert rules.role_error("production", 660, "lab") is not None
    assert rules.role_error("access", 660, "unknown") is not None


def test_category_creates_prefix_with_role(mock_client: MagicMock) -> None:
    """The prefix gets the id of the category's role; the plan shows the category."""
    adapter = NetboxAdapter(netbox=mock_client, rules=load_rules(DEFAULT_RULES_FILE))
    site = {"id": 1, "name": "Bonn", "slug": "bonn"}

    def fake_get(endpoint: str, **kwargs: object) -> dict[str, object]:
        """Answer site, group and role lookups; no VLAN exists yet."""
        found = {"dcim/sites": site, "ipam/vlan-groups": {"id": 2, "name": "G"}}
        found["ipam/roles"] = {"id": 7}
        return {"results": [found[endpoint]] if endpoint in found else []}

    mock_client.get.side_effect = fake_get
    mock_client.create.return_value = {"id": 9, "prefix": "10.0.0.0/24"}
    entries = [
        {
            "vlan_id": 660,
            "prefix": "10.0.0.0/24",
            "category": "lab",
            "description": "Test",
        }
    ]
    plan = adapter.create_vlan_prefix_batch("bonn", entries)
    assert plan["validation_errors"] == []
    assert "access (lab)" in plan["summary"]
    result = adapter.create_vlan_prefix_batch("bonn", entries, confirmed=True)
    assert result["errors"] == []
    assert mock_client.create.call_args.args[1]["role"] == 7


def test_category_with_unknown_role_is_rejected(tmp_path: Path) -> None:
    """A category must refer to a configured role."""
    path = tmp_path / "rules.toml"
    path.write_text(CUSTOM + '[categories.lab]\nrole = "access"\n')
    with pytest.raises(ValueError, match="unknown role"):
        load_rules(path)


def test_preview_reports_missing_group_and_role(mock_client: MagicMock) -> None:
    """The preview names what would make the creation fail and writes nothing."""
    adapter = NetboxAdapter(netbox=mock_client, rules=load_rules(DEFAULT_RULES_FILE))
    site = {"id": 1, "name": "Bonn", "slug": "bonn"}
    mock_client.get.side_effect = lambda endpoint, **_: {
        "results": [site] if endpoint == "dcim/sites" else []
    }
    entry = {"vlan_id": 100, "prefix": "10.0.0.0/24", "role": "access", "description": "T"}
    errors = str(adapter.create_vlan_prefix_batch("bonn", [entry])["validation_errors"])
    assert "no VLAN group" in errors
    assert "role 'access' does not exist" in errors
    mock_client.create.assert_not_called()


def test_descriptions_of_default_rules_reach_the_llm() -> None:
    """The explanations of the rules file are part of the tool descriptions."""
    rules = get_rules()
    assert "- dcim.device: primary_ip4\n    Set the primary IP" in rules.describe_updates()
    assert "\n    device is the device ID." in rules.describe_creates()
