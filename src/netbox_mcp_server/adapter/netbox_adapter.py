import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any, cast

import requests

from netbox_mcp_server import constants as CONST
from netbox_mcp_server.client.netbox_client import NetBoxRestClient
from netbox_mcp_server.netbox_types import NETBOX_OBJECT_TYPES
from netbox_mcp_server.port.netbox_port import NetboxPort
from netbox_mcp_server.rules import Rules, get_rules


@dataclass
class NetboxAdapter(NetboxPort):
    netbox: NetBoxRestClient
    rules: Rules = field(default_factory=get_rules)

    def validate_filters(self, filters: dict[str, Any]) -> None:
        """
        Validate that filters don't use multi-hop relationship traversal.

        NetBox API does not support nested relationship queries like:
        - device__site_id (filtering by related object's field)
        - interface__device__site (multiple relationship hops)

        Valid patterns:
        - Direct field filters: site_id, name, status
        - Lookup expressions: name__ic, status__in, id__gt

        Args:
            filters: Dictionary of filter parameters

        Raises:
            ValueError: If filter uses invalid multi-hop relationship traversal
        """
        valid_suffixes = {
            "n",
            "ic",
            "nic",
            "isw",
            "nisw",
            "iew",
            "niew",
            "ie",
            "nie",
            "empty",
            "regex",
            "iregex",
            "lt",
            "lte",
            "gt",
            "gte",
            "in",
        }

        for filter_name in filters:
            # Skip special parameters
            if filter_name in ("limit", "offset", "fields", "q"):
                continue

            if "__" not in filter_name:
                continue

            parts = filter_name.split("__")

            # Allow field__suffix pattern (e.g., name__ic, id__gt)
            if len(parts) == 2 and parts[-1] in valid_suffixes:
                continue
            # Block multi-hop patterns and invalid suffixes
            raise ValueError(
                f"Invalid filter '{filter_name}': Multi-hop relationship "
                f"traversal or invalid lookup suffix not supported. Use direct field filters like "
                f"'site_id' or two-step queries."
            )

    def get_objects(
        self,
        object_type: str,
        filters: dict[str, Any],
        fields: list[str] | None = None,
        brief: bool = False,
        limit: int = 5,
        offset: int = 0,
        ordering: str | list[str] | None = None,
    ) -> dict[str, Any] | list[dict[str, Any]]:
        """
        Get objects from NetBox based on their type and filters
        """
        # Validate object_type exists in mapping
        if object_type not in NETBOX_OBJECT_TYPES:
            valid_types = "\n".join(f"- {t}" for t in sorted(NETBOX_OBJECT_TYPES.keys()))
            raise ValueError(f"Invalid object_type. Must be one of:\n{valid_types}")

        # Validate filter patterns
        self.validate_filters(filters)

        # Get API endpoint and fallback from mapping
        endpoint, fallback = self._get_endpoint_info(object_type)

        # Build params with pagination (parameters override filters dict)
        params = filters.copy()
        params["limit"] = limit
        params["offset"] = offset

        if fields:
            params["fields"] = ",".join(fields)

        if brief:
            params["brief"] = "1"

        if ordering:
            if isinstance(ordering, list):
                ordering = ",".join(ordering)
            if ordering.strip() != "":
                params["ordering"] = ordering

        # Make API call
        return self.netbox.get(endpoint, params=params, fallback_endpoint=fallback)

    def get_object_by_id(
        self,
        object_type: str,
        object_id: int,
        fields: list[str] | None = None,
        brief: bool = False,
    ) -> dict[str, Any] | list[dict[str, Any]]:
        """
        Get detailed information about a specific NetBox object by its ID.

        Args:
            object_type: String representing the NetBox object type (e.g. "dcim.device", "ipam.ipaddress")
            object_id: The numeric ID of the object
            fields: Optional list of specific fields to return
                    **IMPORTANT: ALWAYS USE THIS PARAMETER TO MINIMIZE TOKEN USAGE**
                    Field filtering reduces response payload by 80-90% and is critical for performance.

                    - None or [] = returns all fields (NOT RECOMMENDED - use only when you need complete objects)
                    - ['id', 'name'] = returns only specified fields (RECOMMENDED)

                    Examples:
                    - For basic info: ['id', 'name', 'status']
                    - For devices: ['id', 'name', 'status', 'site']
                    - For IP addresses: ['address', 'dns_name', 'vrf', 'status']

                    Uses NetBox's native field filtering via ?fields= parameter.
                    **Always specify only the fields you actually need.**
            brief: returns only a minimal representation of the object in the response.
                This is useful when you need only a summary of the object without any related data.

        Returns:
            Object dict (complete or with only requested fields based on fields parameter)
        """
        # Validate object_type exists in mapping
        if object_type not in NETBOX_OBJECT_TYPES:
            valid_types = "\n".join(f"- {t}" for t in sorted(NETBOX_OBJECT_TYPES.keys()))
            raise ValueError(f"Invalid object_type. Must be one of:\n{valid_types}")

        # Get API endpoint and fallback from mapping
        endpoint, fallback = self._get_endpoint_info(object_type)
        full_endpoint = f"{endpoint}/{object_id}"
        full_fallback = f"{fallback}/{object_id}" if fallback else None

        params: dict[str, Any] = {}
        if fields:
            params["fields"] = ",".join(fields)

        if brief:
            params["brief"] = "1"

        return self.netbox.get(full_endpoint, params=params, fallback_endpoint=full_fallback)

    def get_changelogs(self, filters: dict[str, Any]) -> dict[str, Any] | list[dict[str, Any]]:
        """
        Get object change records (changelogs) from NetBox based on filters.

        Args:
            filters: dict of filters to apply to the API call based on the NetBox API filtering options

        Returns:
            Paginated response dict with the following structure:
                - count: Total number of changelog entries matching the query
                        ALWAYS REFER TO THIS FIELD FOR THE TOTAL NUMBER OF CHANGELOG ENTRIES MATCHING THE QUERY
                - next: URL to next page (or null if no more pages)
                        ALWAYS REFER TO THIS FIELD FOR THE NEXT PAGE OF RESULTS
                - previous: URL to previous page (or null if on first page)
                            ALWAYS REFER TO THIS FIELD FOR THE PREVIOUS PAGE OF RESULTS
                - results: Array of changelog entries for this page
                        ALWAYS REFER TO THIS FIELD FOR THE CHANGELOG ENTRIES ON THIS PAGE

        Filtering options include:
        - user_id: Filter by user ID who made the change
        - user: Filter by username who made the change
        - changed_object_type_id: Filter by numeric ContentType ID (e.g., 21 for dcim.device)
                                Note: This expects a numeric ID, not an object type string
        - changed_object_id: Filter by ID of the changed object
        - object_repr: Filter by object representation (usually contains object name)
        - action: Filter by action type (created, updated, deleted)
        - time_before: Filter for changes made before a given time (ISO 8601 format)
        - time_after: Filter for changes made after a given time (ISO 8601 format)
        - q: Search term to filter by object representation

        Examples:
        To find all changes made to a specific object by ID:
        {"changed_object_id": 123}

        To find changes by object name pattern:
        {"object_repr": "router-01"}

        To find all deletions in the last 24 hours:
        {"action": "delete", "time_after": "2023-01-01T00:00:00Z"}

        Each changelog entry contains:
        - id: The unique identifier of the changelog entry
        - user: The user who made the change
        - user_name: The username of the user who made the change
        - request_id: The unique identifier of the request that made the change
        - action: The type of action performed (created, updated, deleted)
        - changed_object_type: The type of object that was changed
        - changed_object_id: The ID of the object that was changed
        - object_repr: String representation of the changed object
        - object_data: The object's data after the change (null for deletions)
        - object_data_v2: Enhanced data representation
        - prechange_data: The object's data before the change (null for creations)
        - postchange_data: The object's data after the change (null for deletions)
        - time: The timestamp when the change was made
        """
        endpoint = "core/object-changes"

        # Apply default limit if not set by caller
        params = filters.copy()
        params.setdefault("limit", 50)

        return self.netbox.get(endpoint, params=params)

    def search_objects(
        self,
        query: str,
        object_types: list[str] | None = None,
        fields: list[str] | None = None,
        limit: int = 5,
    ) -> dict[str, list[dict[str, Any]]]:
        """
        Perform global search across NetBox infrastructure.
        """
        search_types = object_types if object_types is not None else CONST.DEFAULT_SEARCH_TYPES

        # Validate all object types exist in mapping
        for obj_type in search_types:
            if obj_type not in NETBOX_OBJECT_TYPES:
                valid_types = "\n".join(f"- {t}" for t in sorted(NETBOX_OBJECT_TYPES.keys()))
                raise ValueError(
                    f"Invalid object_type '{obj_type}'. Must be one of:\n{valid_types}"
                )

        results: dict[str, list[dict[str, Any]]] = {obj_type: [] for obj_type in search_types}

        # Build results dictionary (error-resilient)
        for obj_type in search_types:
            try:
                endpoint, fallback = self._get_endpoint_info(obj_type)
                params: dict[str, Any] = {"q": query, "limit": limit}
                if fields:
                    params["fields"] = ",".join(fields)
                response = cast(
                    dict[str, Any],
                    self.netbox.get(
                        endpoint,
                        params=params,
                        fallback_endpoint=fallback,
                    ),
                )
                # Extract results array from paginated response
                results[obj_type] = response.get("results", [])
            except Exception:  # noqa: S112 - intentional error-resilient search
                # Continue searching other types if one fails
                # results[obj_type] already has empty list
                continue

        return results

    @staticmethod
    def _slug_form(site: str) -> str:
        """Turn user input into slug spelling (hyphens for spaces), keeping its case."""
        return re.sub(r"\s+", "-", site.strip())

    def _find_sites(self, lookup: str, value: str) -> list[dict[str, Any]]:
        """Return up to ten sites matching a single NetBox site filter."""
        response = cast(
            dict[str, Any],
            self.netbox.get("dcim/sites", params={lookup: value, "limit": 10}),
        )
        return response.get("results", [])

    def _resolve_site(self, site: str) -> dict[str, Any]:
        """
        Resolve a site name or slug to exactly one NetBox site object.

        Tries the exact slug first, then the slug and the name ignoring case.

        Raises:
            ValueError: If no or several sites match; lists the candidates and never picks one.
        """
        name = site.strip()
        if not name:
            raise ValueError("Site must not be empty")

        slug = self._slug_form(name)
        matches = (
            self._find_sites("slug", slug)
            or self._find_sites("slug__ie", slug)
            or self._find_sites("name__ie", name)
        )
        if len(matches) == 1:
            return matches[0]

        candidates = matches or self._find_sites("name__ic", name) or self._find_sites("q", name)
        if not candidates:
            raise ValueError(f"No site found for '{site}'")
        listed = ", ".join(f"{c['name']} (slug: {c['slug']})" for c in candidates)
        problem = "is ambiguous" if matches else "was not found"
        raise ValueError(
            f"Site '{site}' {problem}. Candidates: {listed}. "
            "Ask the user which site is meant and call again with its slug."
        )

    def _get_site_prefixes(
        self, site: str, params: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        Query ipam/prefixes for a site, resolving the site only if the direct query fails.

        Returns:
            Tuple of the paginated response and the site reference. The reference holds only
            'slug' if the site did not have to be resolved.
        """
        slug = self._slug_form(site)
        error: requests.HTTPError | None = None
        response: dict[str, Any] = {}
        try:
            response = cast(
                dict[str, Any],
                self.netbox.get("ipam/prefixes", params={**params, "site": slug}),
            )
        except requests.HTTPError as err:
            if err.response is None or err.response.status_code != 400:
                raise
            error = err
        if response.get("count") or response.get("results"):
            return response, {"slug": slug}

        resolved = self._resolve_site(site)
        site_ref = {key: resolved[key] for key in ("id", "name", "slug")}
        if resolved["slug"] == slug:
            if error:
                raise error
            return response, site_ref

        response = cast(
            dict[str, Any],
            self.netbox.get("ipam/prefixes", params={**params, "site": resolved["slug"]}),
        )
        return response, site_ref

    def get_next_available_prefix(
        self,
        parent_prefix: str,
        site: str,
        prefix_length: int,
    ) -> dict[str, Any]:
        if not (1 <= prefix_length <= 128):
            raise ValueError(f"prefix_length must be between 1 and 128, got {prefix_length}")

        # Step 1: Find the container prefix
        response, site_ref = self._get_site_prefixes(
            site, {"prefix": parent_prefix, "status": "container", "limit": 1}
        )
        results = response.get("results", [])
        if not results:
            raise ValueError(
                f"No container prefix found for prefix='{parent_prefix}', site='{site}'"
            )
        container = results[0]
        container_id = container["id"]
        # Take id and name from the nested site object (scope since NetBox 4.2)
        nested = (
            container.get("scope")
            if container.get("scope_type") == "dcim.site"
            else container.get("site")
        )
        if nested:
            site_ref.update({k: nested[k] for k in ("id", "name", "slug") if k in nested})
        container_network = ipaddress.ip_network(container["prefix"], strict=False)

        # Step 2: Validate requested prefix length
        if prefix_length <= container_network.prefixlen:
            raise ValueError(
                f"prefix_length {prefix_length} must be greater than the container's "
                f"prefix length {container_network.prefixlen}"
            )

        # Step 3: Fetch available blocks from NetBox
        available = cast(
            list[dict[str, Any]],
            self.netbox.get(f"ipam/prefixes/{container_id}/available-prefixes"),
        )
        if not available:
            raise ValueError(
                f"No available prefixes in container '{parent_prefix}' at site '{site}'"
            )

        # Step 4: Find the first block large enough
        for block in available:
            block_network = ipaddress.ip_network(block["prefix"], strict=False)
            if block_network.prefixlen <= prefix_length:
                subnet = next(block_network.subnets(new_prefix=prefix_length))
                return {
                    "next_available_prefix": str(subnet),
                    "container": {
                        "id": container_id,
                        "prefix": container["prefix"],
                        "site": site_ref,
                        "status": container.get("status", {}).get("value", "container"),
                    },
                    "available_block": block["prefix"],
                }

        raise ValueError(
            f"No available block large enough for /{prefix_length} in container "
            f"'{parent_prefix}' at site '{site}'"
        )

    def get_site_summary_prefixes(
        self,
        site: str,
        fields: list[str] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any] | list[dict[str, Any]]:
        """
        Get all site summary prefixes for a specific site.
        """
        params: dict[str, Any] = {
            "role": self.rules.site_summary.role,
            "limit": limit,
            "offset": offset,
        }

        if fields:
            params["fields"] = ",".join(fields)

        response, _ = self._get_site_prefixes(site, params)
        return response

    def create_site_summary(
        self,
        site: str,
        prefix: str,
        description: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """
        Create a site summary container; without confirmation only preview.

        Args:
            site: Name or slug of the site.
            prefix: Summary prefix in CIDR notation without host bits.
            description: Optional description.
            confirmed: False returns the preview, True creates.

        Returns:
            The data of the summary, with its ID once created.

        Raises:
            ValueError: If the prefix is invalid, exists already or overlaps another summary,
                or the site or role is unknown.
        """
        network = ipaddress.ip_network(prefix.strip())
        site_obj = self._resolve_site(site)
        slug = self.rules.site_summary.role
        roles = cast(dict[str, Any], self.netbox.get("ipam/roles", params={"slug": slug}))
        if not roles.get("results"):
            raise ValueError(f"IPAM role '{slug}' does not exist in NetBox")
        self._check_summary_is_free(network)

        tenant = site_obj.get("tenant")
        result = {
            "prefix": str(network),
            "site": site_obj["name"],
            "tenant": tenant["name"] if tenant else None,
            "role": slug,
            "status": "container",
            "description": description,
        }
        if not confirmed:
            return {"confirmed": False, **result}
        payload: dict[str, Any] = {
            "prefix": str(network),
            "scope_type": "dcim.site",
            "scope_id": site_obj["id"],
            "role": roles["results"][0]["id"],
            "status": "container",
            "description": description,
        }
        if tenant:
            payload["tenant"] = tenant["id"]
        created = self.netbox.create("ipam/prefixes", payload)
        return {"confirmed": True, "id": created["id"], **result}

    def _check_summary_is_free(
        self, network: ipaddress.IPv4Network | ipaddress.IPv6Network
    ) -> None:
        """
        Require that the prefix is new and overlaps no existing site summary.

        Raises:
            ValueError: If the prefix exists or overlaps a site summary.
        """
        same = cast(
            dict[str, Any],
            self.netbox.get("ipam/prefixes", params={"prefix": str(network), "limit": 1}),
        )
        if same.get("results"):
            raise ValueError(f"Prefix {network} already exists")
        summaries = cast(
            dict[str, Any],
            self.netbox.get(
                "ipam/prefixes",
                params={"role": self.rules.site_summary.role, "limit": 1000},
            ),
        )
        for summary in summaries.get("results", []):
            other = ipaddress.ip_network(summary["prefix"])
            if network.overlaps(other):
                raise ValueError(f"Prefix {network} overlaps the site summary {other}")

    def get_vlan_groups_for_site(
        self,
        site: str,
        fields: list[str] | None = None,
    ) -> dict[str, Any] | list[dict[str, Any]]:
        """
        Get all VLAN groups scoped to a specific site.
        """
        # Step 1: resolve site name or slug -> site id
        site_obj = self._resolve_site(site)
        site_id = site_obj["id"]

        # Step 2: fetch VLAN groups scoped to this site
        params: dict[str, Any] = {
            "scope_type": "dcim.site",
            "scope_id": site_id,
        }
        if fields:
            params["fields"] = ",".join(fields)

        return self.netbox.get("ipam/vlan-groups", params=params)

    def get_vlans_for_site(
        self,
        site: str,
    ) -> dict[str, Any]:
        """
        Get all VLANs for a specific site by resolving the site's VLAN group.
        """
        # Step 1: resolve site name or slug -> site id
        site_obj = self._resolve_site(site)
        site_id = site_obj["id"]

        # Step 2: fetch VLAN group scoped to this site
        group_response = cast(
            dict[str, Any],
            self.netbox.get(
                "ipam/vlan-groups",
                params={"scope_type": "dcim.site", "scope_id": site_id, "limit": 1},
            ),
        )
        group_results = group_response.get("results", [])
        if not group_results:
            raise ValueError(f"No VLAN group found for site '{site}'")
        vlan_group = group_results[0]

        # Step 3: fetch all VLANs in this group, only id/vid/name
        vlan_response = cast(
            dict[str, Any],
            self.netbox.get(
                "ipam/vlans",
                params={
                    "group_id": vlan_group["id"],
                    "fields": "id,vid,name",
                    "limit": 1000,
                    "ordering": "vid",
                },
            ),
        )

        total = vlan_response.get("count", 0)
        results = vlan_response.get("results", [])
        truncated = total > len(results)

        return {
            "count": total,
            "vlan_group": {"id": vlan_group["id"], "name": vlan_group["name"]},
            "results": results,
            **(
                {
                    "warning": f"Results truncated: {len(results)} of {total} VLANs returned. Use netbox_get_objects with offset for full pagination."
                }
                if truncated
                else {}
            ),
        }

    def check_vlan_id_in_vlan_group(
        self,
        vlan_group_id: int,
        vid: int,
    ) -> dict[str, Any]:
        """
        Check whether a VLAN ID already exists within a specific VLAN group.
        """
        response = cast(
            dict[str, Any],
            self.netbox.get(
                "ipam/vlans",
                params={"group_id": vlan_group_id, "vid": vid, "limit": 1},
            ),
        )
        results = response.get("results", [])
        return {
            "exists": len(results) > 0,
            "vlan": results[0] if results else None,
        }

    def _review_vlan_prefix_plan(
        self,
        site: str,
        entries: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """
        Present a plan of VLANs and prefixes for user confirmation before creation.
        """
        # Step 1: Resolve site
        site_obj = self._resolve_site(site)

        site_id = site_obj["id"]
        site_info: dict[str, Any] = {
            "id": site_id,
            "name": site_obj["name"],
            "slug": site_obj["slug"],
            "tenant": (site_obj.get("tenant", {}).get("name") if site_obj.get("tenant") else None),
        }

        # Step 2: Resolve VLAN group for site
        vlan_group_response = cast(
            dict[str, Any],
            self.netbox.get(
                "ipam/vlan-groups",
                params={"scope_type": "dcim.site", "scope_id": site_id, "limit": 1},
            ),
        )
        vlan_group_results = vlan_group_response.get("results", [])
        vlan_group_id = vlan_group_results[0]["id"] if vlan_group_results else None
        vlan_group_name = vlan_group_results[0]["name"] if vlan_group_results else None
        site_info["vlan_group"] = vlan_group_name

        # Step 3: Validate each entry and detect conflicts
        validation_errors: list[str] = []
        conflicts: list[dict[str, Any]] = []
        plan: list[dict[str, Any]] = []

        for i, entry in enumerate(entries):
            vlan_id = entry.get("vlan_id")
            prefix = entry.get("prefix")
            category = entry.get("category")
            role = self.rules.effective_role(entry.get("role"), category)
            description = entry.get("description", "")
            warnings: list[str] = []

            # Validate required fields
            if vlan_id is None:
                validation_errors.append(f"Entry {i + 1}: missing 'vlan_id'")
            if not prefix:
                validation_errors.append(f"Entry {i + 1}: missing 'prefix'")
            if not role:
                validation_errors.append(f"Entry {i + 1}: missing 'role'")
                role = None
            if not description:
                validation_errors.append(f"Entry {i + 1} (VLAN {vlan_id}): missing 'description'")

            # Validate role and name against the rules
            if role and (error := self.rules.role_error(role, vlan_id, category)):
                validation_errors.append(f"Entry {i + 1} (VLAN {vlan_id}): {error}")
            if error := self.rules.name_error(entry.get("vlan_name") or f"VLAN-{vlan_id}"):
                validation_errors.append(f"Entry {i + 1} (VLAN {vlan_id}): {error}")

            # Check for existing VLAN conflict
            existing_vlan: dict[str, Any] | None = None
            if vlan_id is not None and vlan_group_id is not None:
                existing_resp = cast(
                    dict[str, Any],
                    self.netbox.get(
                        "ipam/vlans",
                        params={"group_id": vlan_group_id, "vid": vlan_id, "limit": 1},
                    ),
                )
                existing_results = existing_resp.get("results", [])
                if existing_results:
                    ev = existing_results[0]
                    # Fetch existing prefixes linked to this VLAN
                    existing_prefixes_resp = cast(
                        dict[str, Any],
                        self.netbox.get(
                            "ipam/prefixes",
                            params={"vlan_id": ev["id"], "limit": 10},
                        ),
                    )
                    existing_prefix_list = [
                        p["prefix"] for p in existing_prefixes_resp.get("results", [])
                    ]
                    existing_vlan: dict[str, Any] = {
                        "id": ev["id"],
                        "vid": ev["vid"],
                        "name": ev.get("name", ""),
                        "description": ev.get("description", ""),
                        "existing_prefixes": existing_prefix_list,
                    }
                    conflicts.append(existing_vlan)
                    warnings.append(
                        f"VLAN {vlan_id} already exists: name='{ev.get('name')}', "
                        f"description='{ev.get('description')}', "
                        f"prefixes={existing_prefix_list or 'none'}"
                    )

            # Check for duplicate description within the same VLAN group
            description_conflict = None
            if description and vlan_group_id is not None:
                desc_resp = cast(
                    dict[str, Any],
                    self.netbox.get(
                        "ipam/vlans",
                        params={
                            "group_id": vlan_group_id,
                            "description": description,
                            "limit": 10,
                        },
                    ),
                )
                desc_results = desc_resp.get("results", [])
                # Exclude the current VLAN ID (to avoid false positive when overwriting)
                desc_results = [v for v in desc_results if v.get("vid") != vlan_id]
                if desc_results:
                    dv = desc_results[0]
                    description_conflict = {
                        "id": dv["id"],
                        "vid": dv["vid"],
                        "name": dv.get("name", ""),
                        "description": dv.get("description", ""),
                    }
                    warnings.append(
                        f"Description '{description}' already used by VLAN {dv['vid']} "
                        f"(name='{dv.get('name')}')"
                    )

            plan.append(
                {
                    "vlan_id": vlan_id,
                    "prefix": prefix,
                    "role": role,
                    "category": category,
                    "description": description,
                    "warnings": warnings,
                    "existing_vlan": existing_vlan,
                    "description_conflict": description_conflict,
                }
            )

        # Report what would make the creation fail
        if vlan_group_id is None:
            validation_errors.append(
                f"Site '{site_info['name']}' has no VLAN group. "
                "Create one first (netbox_create_object 'ipam.vlangroup')."
            )
        for slug in sorted({e["role"] for e in plan if e["role"] in self.rules.roles}):
            response = cast(
                dict[str, Any],
                self.netbox.get("ipam/roles", params={"slug": slug, "limit": 1}),
            )
            if not response.get("results"):
                validation_errors.append(f"IPAM role '{slug}' does not exist in NetBox")

        # Step 4: Build summary table
        table_rows: list[str] = []
        for entry in plan:
            conflict_marker = " ⚠" if entry["existing_vlan"] else ""
            role_label = entry["role"]
            if entry["category"]:
                role_label = f"{role_label} ({entry['category']})"
            table_rows.append(
                f"| {entry['vlan_id']}{conflict_marker} | {entry['prefix']} | {role_label} | {entry['description']} |"
            )

        summary = (
            f"Site: {site_info['name']} ({site_info['slug']})"
            + (f"  |  Tenant: {site_info['tenant']}" if site_info["tenant"] else "")
            + (f"  |  VLAN Group: {site_info['vlan_group']}" if site_info["vlan_group"] else "")
            + "\n\n"
            + "| VLAN ID | Prefix | IPAM Role | Description |\n"
            + "|---------|--------|-----------|-------------|\n"
            + "\n".join(table_rows)
        )

        if conflicts:
            summary += "\n\n**⚠ Conflicts - these VLANs already exist:**\n"
            for c in conflicts:
                summary += (
                    f"- VLAN {c['vid']}: name=`{c['name']}`, "
                    f"description=`{c['description']}`, "
                    f"prefixes={c['existing_prefixes'] or 'none'}\n"
                )
            summary += (
                "\nTo overwrite existing VLANs, set `overwrite_existing_vlans=true` "
                "in `netbox_create_vlan_prefix_batch`."
            )

        if any(e.get("description_conflict") for e in plan):
            summary += "\n\n**⚠ Description already in use:**\n"
            for e in plan:
                dc = e.get("description_conflict")
                if dc:
                    summary += (
                        f"- Description '{e['description']}' already used by "
                        f"VLAN {dc['vid']} (name=`{dc['name']}`)\n"
                    )

        if validation_errors:
            summary += "\n\n**Validation errors:**\n" + "\n".join(
                f"- {e}" for e in validation_errors
            )

        return {
            "confirmed": False,
            "site": site_info,
            "plan": plan,
            "conflicts": conflicts,
            "description_conflicts": [
                e["description_conflict"] for e in plan if e.get("description_conflict")
            ],
            "validation_errors": validation_errors,
            "summary": summary,
        }

    def create_vlan_prefix_batch(
        self,
        site: str,
        entries: list[dict[str, Any]],
        confirmed: bool = False,
        overwrite_existing_vlans: bool = False,
    ) -> dict[str, Any]:
        """
        Create VLANs and prefixes; without confirmation only return the validated plan.
        """
        if not confirmed:
            return self._review_vlan_prefix_plan(site, entries)

        # Step 1: Resolve site
        site_obj = self._resolve_site(site)
        site_id = site_obj["id"]
        tenant_id = site_obj.get("tenant", {}).get("id") if site_obj.get("tenant") else None

        # Step 2: Resolve VLAN group for site
        vlan_group_response = cast(
            dict[str, Any],
            self.netbox.get(
                "ipam/vlan-groups",
                params={"scope_type": "dcim.site", "scope_id": site_id, "limit": 1},
            ),
        )
        vlan_group_results = vlan_group_response.get("results", [])
        if not vlan_group_results:
            raise ValueError(f"No VLAN group found scoped to site '{site}'")
        vlan_group_id = vlan_group_results[0]["id"]

        # Step 3: Pre-resolve all unique role slugs to IDs
        role_slugs = {
            role
            for entry in entries
            if (role := self.rules.effective_role(entry.get("role"), entry.get("category")))
        }
        role_id_map: dict[str, int] = {}
        for slug in role_slugs:
            role_response = cast(
                dict[str, Any],
                self.netbox.get("ipam/roles", params={"slug": slug, "limit": 1}),
            )
            role_results = role_response.get("results", [])
            if not role_results:
                raise ValueError(
                    f"IPAM role '{slug}' not found in NetBox. Please create the role first."
                )
            role_id_map[slug] = role_results[0]["id"]

        created = []
        errors = []

        for entry in entries:
            try:
                vlan_id = entry["vlan_id"]
                prefix_cidr = entry["prefix"]
                category = entry.get("category")
                role = self.rules.effective_role(entry.get("role"), category)
                description = entry.get("description", "")
                vlan_name = entry.get("vlan_name") or f"VLAN-{vlan_id}"

                if not role:
                    errors.append(
                        {"vlan_id": vlan_id, "prefix": prefix_cidr, "error": "missing 'role'"}
                    )
                    continue

                # Validate role and name against the rules
                if error := self.rules.role_error(role, vlan_id, category) or self.rules.name_error(
                    vlan_name
                ):
                    errors.append({"vlan_id": vlan_id, "prefix": prefix_cidr, "error": error})
                    continue

                # Step 4: Check if VLAN already exists
                existing_resp = cast(
                    dict[str, Any],
                    self.netbox.get(
                        "ipam/vlans",
                        params={"group_id": vlan_group_id, "vid": vlan_id, "limit": 1},
                    ),
                )
                existing_vlans = existing_resp.get("results", [])

                if existing_vlans:
                    if not overwrite_existing_vlans:
                        existing = existing_vlans[0]
                        errors.append(
                            {
                                "vlan_id": vlan_id,
                                "prefix": prefix_cidr,
                                "error": (
                                    f"VLAN {vlan_id} already exists "
                                    f"(name='{existing.get('name')}', description='{existing.get('description')}'). "
                                    f"Set overwrite_existing_vlans=True to reuse it."
                                ),
                            }
                        )
                        continue
                    # Overwrite: update name and description on existing VLAN
                    existing_vlan_id = existing_vlans[0]["id"]
                    updated_vlan = self.netbox.update(
                        "ipam/vlans",
                        existing_vlan_id,
                        {"name": vlan_name, "description": description},
                    )
                    created_vlan = updated_vlan
                else:
                    # Create new VLAN
                    vlan_payload: dict[str, Any] = {
                        "vid": vlan_id,
                        "name": vlan_name,
                        "group": vlan_group_id,
                        "status": "active",
                        "description": description,
                    }
                    if tenant_id:
                        vlan_payload["tenant"] = tenant_id
                    created_vlan = self.netbox.create("ipam/vlans", vlan_payload)

                # Step 5: Create Prefix linked to VLAN (role must be numeric ID)
                prefix_payload: dict[str, Any] = {
                    "prefix": prefix_cidr,
                    "scope_type": "dcim.site",
                    "scope_id": site_id,
                    "vlan": created_vlan["id"],
                    "role": role_id_map[role],
                    "status": "active",
                    "description": description,
                }
                if tenant_id:
                    prefix_payload["tenant"] = tenant_id

                created_prefix = self.netbox.create("ipam/prefixes", prefix_payload)

                created.append(
                    {
                        "vlan": {
                            "id": created_vlan["id"],
                            "vid": vlan_id,
                            "name": created_vlan.get("name", vlan_name),
                        },
                        "prefix": {
                            "id": created_prefix["id"],
                            "prefix": created_prefix["prefix"],
                            "role": role,
                        },
                    }
                )

            except Exception as e:
                errors.append(
                    {
                        "vlan_id": entry.get("vlan_id"),
                        "prefix": entry.get("prefix"),
                        "error": str(e),
                    }
                )

        return {
            "created": created,
            "errors": errors,
        }

    def update_object(
        self,
        object_type: str,
        object_id: int,
        changes: dict[str, Any],
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """
        Change allowed fields of one object; without confirmation only preview.

        Raises:
            ValueError: If the type, a field or a value is not allowed.
        """
        rule = self.rules.update.get(object_type)
        if rule is None or object_type not in NETBOX_OBJECT_TYPES:
            raise ValueError(f"'{object_type}' may not be changed. {self.rules.describe_updates()}")
        refused = sorted(set(changes) - set(rule.fields))
        if refused or not changes:
            raise ValueError(
                f"Fields not allowed or missing: {refused}. {self.rules.describe_updates()}"
            )

        endpoint, _ = self._get_endpoint_info(object_type)
        current = cast(dict[str, Any], self.netbox.get(endpoint, id=object_id))
        if object_type == "ipam.ipaddress" and "address" in changes:
            self._check_address(changes["address"], current)

        preview = {
            name: {"old": current.get(name), "new": value} for name, value in changes.items()
        }
        result = {"id": object_id, "object": current.get("display"), "changes": preview}
        if not confirmed:
            return {"confirmed": False, **result}
        self.netbox.update(endpoint, object_id, changes)
        return {"confirmed": True, **result}

    def create_object(
        self,
        object_type: str,
        data: dict[str, Any],
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """
        Create one object of an allowed type; without confirmation only preview.

        Raises:
            ValueError: If the type, a field or a value is not allowed.
        """
        rule = self.rules.create.get(object_type)
        if rule is None or object_type not in NETBOX_OBJECT_TYPES:
            raise ValueError(f"'{object_type}' may not be created. {self.rules.describe_creates()}")
        refused = sorted(set(data) - set(rule.required) - set(rule.optional))
        missing = sorted(name for name in rule.required if data.get(name) in (None, ""))
        if refused or missing:
            raise ValueError(
                f"Fields not allowed: {refused}, missing: {missing}. "
                f"{self.rules.describe_creates()}"
            )
        if not confirmed:
            return {"confirmed": False, "object_type": object_type, "data": data}
        endpoint, _ = self._get_endpoint_info(object_type)
        created = self.netbox.create(endpoint, data)
        return {"confirmed": True, "id": created["id"], "object": created.get("display")}

    def get_next_free_ip_address(self, prefix: str) -> dict[str, Any]:
        """
        Return the next free address of an active prefix without creating it.

        Raises:
            ValueError: If there is no such active prefix or no free address.
        """
        found = self._active_prefixes({"prefix": prefix})
        if len(found) != 1:
            raise ValueError(f"Expected one active prefix '{prefix}', found {len(found)}")
        network = ipaddress.ip_network(found[0]["prefix"])
        skipped = self.rules.ip.skipped(network.prefixlen)
        available = cast(
            list[dict[str, Any]],
            self.netbox.get(
                f"ipam/prefixes/{found[0]['id']}/available-ips", params={"limit": 1000}
            ),
        )
        for entry in available:
            address = ipaddress.ip_interface(entry["address"]).ip
            if int(address) - int(network.network_address) > skipped:
                return {"address": f"{address}/{network.prefixlen}", "prefix": prefix}
        raise ValueError(f"No free address in '{prefix}' after the first {skipped}")

    def create_ip_address(
        self,
        address: str,
        description: str,
        dns_name: str = "",
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """
        Create an address; mask and tenant come from its active prefix.

        Raises:
            ValueError: If the address is invalid or taken, or prefix or tenant is missing.
        """
        if "/" in address:
            raise ValueError("Pass the address without mask, it comes from the prefix")
        if not description.strip():
            raise ValueError("A description is required")
        host = ipaddress.IPv4Address(address)
        found = self._active_prefixes({"contains": address})
        if not found:
            raise ValueError(f"No active prefix contains {address}")
        prefix = max(found, key=lambda p: ipaddress.ip_network(p["prefix"]).prefixlen)
        network = ipaddress.ip_network(prefix["prefix"])
        if network.prefixlen < 31 and host in (
            network.network_address,
            network.broadcast_address,
        ):
            raise ValueError(f"{address} is the network or broadcast address of {network}")
        tenant = prefix.get("tenant")
        if not tenant:
            raise ValueError(f"Prefix {network} has no tenant")

        full = f"{address}/{network.prefixlen}"
        self._check_address(full, {})
        result = {
            "address": full,
            "prefix": prefix["prefix"],
            "tenant": tenant["name"],
            "description": description,
            "dns_name": dns_name,
        }
        if not confirmed:
            return {"confirmed": False, **result}
        created = self.netbox.create(
            "ipam/ip-addresses",
            {
                "address": full,
                "tenant": tenant["id"],
                "status": "active",
                "description": description,
                "dns_name": dns_name,
            },
        )
        return {"confirmed": True, "id": created["id"], **result}

    def create_next_free_ip_address(
        self,
        prefix: str,
        description: str,
        dns_name: str = "",
        address: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        """
        Create the next free address of a prefix, but only the one the user has seen.

        Raises:
            ValueError: If the previewed address is not the next free one anymore.
        """
        free = self.get_next_free_ip_address(prefix)["address"]
        if confirmed and address != free:
            raise ValueError(
                f"Nothing created: address '{address}' is not the next free one ({free}). "
                "Show the user a new preview."
            )
        return self.create_ip_address(free.split("/")[0], description, dns_name, confirmed)

    def _active_prefixes(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        """Return active prefixes matching the filter that may hold IP addresses."""
        response = cast(
            dict[str, Any],
            self.netbox.get("ipam/prefixes", params={**params, "status": "active", "limit": 100}),
        )
        return [
            prefix
            for prefix in response.get("results", [])
            if (prefix.get("role") or {}).get("slug") not in self.rules.ip.excluded_roles
        ]

    def _check_address(self, address: object, current: dict[str, Any]) -> None:
        """
        Require a valid address with mask that no other object in the same VRF uses.

        Raises:
            ValueError: If the mask is missing, the address is invalid or already taken.
        """
        old = current.get("address")
        if not isinstance(address, str) or "/" not in address:
            raise ValueError(
                f"Address '{address}' has no subnet mask (current: {old or 'none'}). "
                "Ask the user for the mask, e.g. /24."
            )
        host = str(ipaddress.ip_interface(address).ip)
        response = cast(
            dict[str, Any],
            self.netbox.get("ipam/ip-addresses", params={"address": host, "limit": 50}),
        )
        vrf = (current.get("vrf") or {}).get("id")
        for other in response.get("results", []):
            if other["id"] != current.get("id") and (other.get("vrf") or {}).get("id") == vrf:
                raise ValueError(f"Address {host} is already used by {other['address']}")

    def _get_endpoint_info(self, object_type: str) -> tuple[str, str | None]:
        """
        Returns (endpoint, fallback_endpoint) for the given object type.

        The fallback_endpoint is used for NetBox version compatibility when
        an endpoint path has changed between versions.

        Args:
            object_type: The NetBox object type (e.g., "dcim.device")

        Returns:
            Tuple of (endpoint, fallback_endpoint). fallback_endpoint is None
            if no fallback is needed for this object type.
        """
        type_info = NETBOX_OBJECT_TYPES[object_type]
        return type_info["endpoint"], type_info.get("fallback_endpoint")
