"""Configurable VLAN and prefix rules, loaded from a TOML file."""

import tomllib
from functools import cache
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_RULES_FILE = Path(__file__).with_name("rules.toml")


class _Strict(BaseModel):
    """Base model that rejects unknown keys, so that typos do not go unnoticed."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class _Ranged(_Strict):
    """Base model with an optional VLAN ID range."""

    vlan_range: tuple[int, int] | None = None

    @model_validator(mode="after")
    def _check_range(self) -> Self:
        """Ensure the VLAN range is ordered and within 1-4094."""
        if self.vlan_range and not 1 <= self.vlan_range[0] <= self.vlan_range[1] <= 4094:
            raise ValueError(f"invalid vlan_range {list(self.vlan_range)}")
        return self


class Role(_Ranged):
    """Rules for one allowed IPAM role."""


class Category(_Ranged):
    """A sub-type of a role, e.g. lab networks, with its own VLAN range."""

    role: str


class UpdateRule(_Strict):
    """Which fields of one object type may be changed."""

    fields: list[str] = Field(min_length=1)
    description: str = ""


class CreateRule(_Strict):
    """Which fields are needed and allowed when creating one object type."""

    required: list[str] = Field(min_length=1)
    optional: list[str] = Field(default_factory=list)
    description: str = ""


class IpRules(_Strict):
    """Addresses kept free at the start of a prefix."""

    skip_first: int = Field(default=10, ge=0)
    skip_first_by_mask: dict[int, int] = Field(default_factory=dict)
    excluded_roles: list[str] = Field(default_factory=list)

    def skipped(self, mask: int) -> int:
        """Return how many addresses stay free for a prefix length."""
        return self.skip_first_by_mask.get(mask, self.skip_first)


class SiteSummary(_Strict):
    """How site summary prefixes are found."""

    role: str = Field(min_length=1)


class VlanRules(_Strict):
    """Rules that apply to every VLAN."""

    max_name_length: int = Field(ge=1, le=64)


def _explained(line: str, description: str) -> str:
    """Append the description of a rule, indented below its line."""
    text = [f"    {part.strip()}" for part in description.strip().splitlines()]
    return "\n".join([line, *text])


class Rules(_Strict):
    """All configurable rules."""

    site_summary: SiteSummary
    vlan: VlanRules
    roles: dict[str, Role] = Field(min_length=1)
    categories: dict[str, Category] = Field(default_factory=dict)
    update: dict[str, UpdateRule] = Field(default_factory=dict)
    create: dict[str, CreateRule] = Field(default_factory=dict)
    ip: IpRules = Field(default_factory=IpRules)

    @model_validator(mode="after")
    def _check_no_generic_ip_create(self) -> Self:
        """Keep IP addresses on their own tools, which derive mask and tenant."""
        if "ipam.ipaddress" in self.create:
            raise ValueError("'ipam.ipaddress' has its own tools, remove it from [create]")
        return self

    @model_validator(mode="after")
    def _check_category_roles(self) -> Self:
        """Ensure every category refers to a configured role."""
        for name, category in self.categories.items():
            if category.role not in self.roles:
                raise ValueError(f"category '{name}' uses unknown role '{category.role}'")
        return self

    def effective_role(self, role: str | None, category: str | None) -> str | None:
        """Return the given role, or the role of the category if none is given."""
        if role or category not in self.categories:
            return role
        return self.categories[category].role

    def role_error(self, role: str, vlan_id: int | None, category: str | None = None) -> str | None:
        """Return why role, category and VLAN ID do not fit together, or None."""
        if category and category not in self.categories:
            known = ", ".join(self.categories) or "none"
            return f"invalid category '{category}'. Must be one of: {known}"
        if role not in self.roles:
            return f"invalid role '{role}'. Must be one of: {', '.join(self.roles)}"
        vlan_range = self.roles[role].vlan_range
        label = f"role '{role}'"
        if category:
            expected = self.categories[category].role
            if role != expected:
                return f"category '{category}' requires role '{expected}', got '{role}'"
            vlan_range = self.categories[category].vlan_range or vlan_range
            label = f"category '{category}'"
        if vlan_range and vlan_id is not None and not vlan_range[0] <= vlan_id <= vlan_range[1]:
            return (
                f"{label} requires a VLAN ID between {vlan_range[0]} and "
                f"{vlan_range[1]}, got {vlan_id}"
            )
        return None

    def name_error(self, name: str) -> str | None:
        """Return why a VLAN name is not allowed, or None."""
        limit = self.vlan.max_name_length
        if len(name) > limit:
            return f"VLAN name '{name}' is longer than {limit} characters"
        return None

    def describe_updates(self) -> str:
        """Render the changeable fields as text for the LLM."""
        lines = ["Changeable object types and fields:"]
        for object_type, rule in self.update.items():
            line = f"- {object_type}: {', '.join(rule.fields)}"
            lines.append(_explained(line, rule.description))
        return "\n".join(lines) if self.update else "No object type may be changed."

    def describe_creates(self) -> str:
        """Render the creatable object types as text for the LLM."""
        lines = ["Creatable object types and fields:"]
        for object_type, rule in self.create.items():
            optional = f"; optional: {', '.join(rule.optional)}" if rule.optional else ""
            line = f"- {object_type}: required: {', '.join(rule.required)}{optional}"
            lines.append(_explained(line, rule.description))
        return "\n".join(lines) if self.create else "No object type may be created."

    def describe(self) -> str:
        """Render the rules as text for the LLM."""
        lines = ["Allowed IPAM roles:"]
        for slug, role in self.roles.items():
            limit = (
                f" (VLAN ID {role.vlan_range[0]}-{role.vlan_range[1]})" if role.vlan_range else ""
            )
            lines.append(f"- {slug}{limit}")
        if self.categories:
            lines.append("Categories (set 'category' on the entry if the user names one):")
        for name, category in self.categories.items():
            vlan_range = category.vlan_range or self.roles[category.role].vlan_range
            limit = f", VLAN ID {vlan_range[0]}-{vlan_range[1]}" if vlan_range else ""
            lines.append(f"- {name} (role {category.role}{limit})")
        lines.append(f"VLAN names: at most {self.vlan.max_name_length} characters.")
        return "\n".join(lines)


class _RulesLocation(BaseSettings):
    """Where to read the rules from (environment variable or .env)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    rules_file: Path = DEFAULT_RULES_FILE


def load_rules(path: Path) -> Rules:
    """
    Read and validate a rules file.

    Raises:
        ValueError: If the file is missing, not valid TOML or violates the schema.
    """
    try:
        return Rules.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as err:
        raise ValueError(f"Cannot load rules file '{path}': {err}") from err


@cache
def get_rules() -> Rules:
    """Return the configured rules, loading them once."""
    return load_rules(_RulesLocation().rules_file)
