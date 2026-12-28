# NetBox MCP Server

> **⚠️ This is my modified version of the NetBox MCP Server**: The project structure has changed.
> - Added create VLAN and prefix tools
> - Upgraded to fastmcp 3.1.1
> - Removed all command line parameters and added `.env` support to run it in an Azure Web App
> - Docker users: rebuild images with updated CMD
> - Update Claude Desktop/Code configs to use `netbox-mcp-server` instead of `server.py`
> - Use `uv run netbox-mcp-server`

This is a [Model Context Protocol](https://modelcontextprotocol.io/) server for NetBox.  It enables you to interact with your NetBox data directly via LLMs that support MCP — including querying infrastructure objects, searching across types, and creating VLANs and prefixes.

## Tools

15 tools: 10 only read, 5 write. Writing tools change nothing without `confirmed=true`.
Without it they return a preview.

### Read

| Tool | Main parameters | What it does |
|------|-----------------|--------------|
| `netbox_get_objects` | `object_type`, `filters` | Lists objects of any supported type |
| `netbox_get_object_by_id` | `object_type`, `object_id` | Gets one object |
| `netbox_search_objects` | `query` | Full-text search across several types |
| `netbox_get_changelogs` | `filters` | Change history |
| `netbox_get_site_summary_prefixes` | `site` | Summary prefixes of a site |
| `netbox_get_next_available_prefix` | `parent_prefix`, `site`, `prefix_length` | Next free subnet in a container |
| `netbox_get_next_free_ip_address` | `prefix` | Next free IP of an active prefix |
| `netbox_get_vlan_groups_for_site` | `site` | VLAN groups of a site |
| `netbox_get_vlans_for_site` | `site` | VLANs in the site's VLAN group |
| `netbox_check_vlan_id_in_vlan_group` | `vlan_group_id`, `vid` | Is this VLAN ID taken? |

`site` accepts the name or the slug, upper or lower case.

### Write

| Tool | Main parameters | What it does |
|------|-----------------|--------------|
| `netbox_create_vlan_prefix_batch` | `site`, `entries` | VLANs with their prefixes; the preview validates them |
| `netbox_create_site_summary` | `site`, `prefix` | Summary container of a site; role, status and tenant are set for you |
| `netbox_create_ip_address` | `address` (no mask), `description` | Given IP; mask and tenant come from the prefix |
| `netbox_create_next_free_ip_address` | `prefix`, `description` | Next free IP; confirming needs `address` from the preview |
| `netbox_create_object` | `object_type`, `data` | One object of a type listed under `[create]` |
| `netbox_update_object` | `object_type`, `object_id`, `changes` | Fields listed under `[update]` |

There is no delete tool.

> Note: the set of supported object types is explicitly defined and limited to the core NetBox objects, and won't work with object types from plugins.

## Usage

1. Create a read-write API token in NetBox with sufficient permissions for the tools to access the data you want to make available via MCP.

2. Install dependencies:

    ```bash
    # Using UV (recommended)
    uv sync

    # Or using pip
    pip install -e .
    ```

3. Configure environment variables:

   The server supports multiple configuration sources with the following precedence (highest to lowest):

   1. **Environment variables** (highest priority)
   2. **`.env` file** in the project root
   3. **Default values** (lowest priority)

   | Variable | Type | Default | Required | Description |
   |----------|------|---------|----------|-------------|
   | `NETBOX_URL` | URL | — | Yes | Base URL of your NetBox instance (e.g., `https://netbox.example.com/`) |
   | `NETBOX_TOKEN` | String | — | Yes | API token for authentication |
   | `TRANSPORT` | `stdio` \| `http` | `stdio` | No | MCP transport protocol |
   | `HOST` | String | `127.0.0.1` | If HTTP | Host address for HTTP server |
   | `PORT` | Integer | `8000` | If HTTP | Port for HTTP server |
   | `VERIFY_SSL` | Boolean | `false` | No | Whether to verify SSL certificates |
   | `MCP_TOKEN` | String | — | No | Bearer token to protect the HTTP endpoint (recommended when exposed beyond localhost) |
   | `LOG_LEVEL` | `DEBUG` \| `INFO` \| `WARNING` \| `ERROR` \| `CRITICAL` | `INFO` | No | Logging verbosity |

   **Example `.env` file** — create this in the project root:

   ```env
   # Core NetBox Configuration
   NETBOX_URL=https://netbox.example.com/
   NETBOX_TOKEN=your_api_token_here

   # Transport Configuration (optional, defaults to stdio)
   TRANSPORT=stdio

   # HTTP Transport Settings (only used if TRANSPORT=http)
   # HOST=127.0.0.1
   # PORT=8000

   # MCP Endpoint Authentication (recommended when TRANSPORT=http and exposed beyond localhost)
   # MCP_TOKEN=your_mcp_bearer_token_here

   # Security (optional, defaults to false)
   VERIFY_SSL=false

   # Logging (optional, defaults to INFO)
   LOG_LEVEL=INFO
   ```

   > The server does not accept CLI arguments. All configuration is done via environment variables or the `.env` file.

4. Verify the server can run:

   ```bash
   uv run netbox-mcp-server
   ```

   > **Note:** Without `NETBOX_URL` and `NETBOX_TOKEN` set, the server will exit with an error — this is expected. Set these values in your `.env` file or environment before connecting a client.

### Claude Code

#### Stdio Transport (Default)

Add the server using the `claude mcp add` command:

```bash
claude mcp add --transport stdio netbox \
  -- uv --directory /path/to/netbox-mcp-server run netbox-mcp-server
```

**Important notes:**

- Replace `/path/to/netbox-mcp-server` with the absolute path to your local clone
- The `--` separator distinguishes Claude Code flags from the server command
- Use `--scope project` to share the configuration via `.mcp.json` in version control
- Use `--scope user` to make it available across all your projects (default is `local`)

After adding, verify with `/mcp` in Claude Code or `claude mcp list` in your terminal.

#### HTTP Transport

For HTTP transport, first start the server manually:

```bash
NETBOX_URL=https://netbox.example.com/ \
NETBOX_TOKEN=<your-api-token> \
TRANSPORT=http \
uv run netbox-mcp-server
```

Then add the running server to Claude Code:

```bash
# Without MCP_TOKEN
claude mcp add --transport http netbox http://127.0.0.1:8000/mcp

# With MCP_TOKEN (when the server is protected by a bearer token)
claude mcp add --transport http netbox \
  --header "Authorization: Bearer <your-mcp-bearer-token>" \
  http://127.0.0.1:8000/mcp
```

Or use a `.mcp.json` file to share the config in version control:

```json
{
  "mcpServers": {
    "netbox": {
      "type": "http",
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <your-mcp-bearer-token>"
      }
    }
  }
}
```

**Important notes:**

- The URL **must** include the protocol prefix (`http://` or `https://`)
- The default endpoint is `/mcp` when using HTTP transport
- The server must be running before Claude Code can connect
- Verify the connection with `claude mcp list` — you should see a ✓ next to the server name

### Claude Desktop

Add the server configuration to your Claude Desktop config file. On Mac, edit `~/Library/Application Support/Claude/claude_desktop_config.json`:

```json
{
    "mcpServers": {
        "netbox": {
            "command": "uv",
            "args": [
                "--directory",
                "/path/to/netbox-mcp-server",
                "run",
                "netbox-mcp-server"
            ],
            "env": {
                "NETBOX_URL": "https://netbox.example.com/",
                "NETBOX_TOKEN": "<your-api-token>"
            }
        }
    }
}
```

> On Windows, use full, escaped path to your instance, such as `C:\\Users\\myuser\\.local\\bin\\uv` and `C:\\Users\\myuser\\netbox-mcp-server`.
> For detailed troubleshooting, consult the [MCP quickstart](https://modelcontextprotocol.io/quickstart/user).

### Examples

Use the tools in your LLM client. For example:

```text
> Get all devices in the 'Equinix DC14' site
...
> Tell me about my IPAM utilization
...
> What Cisco devices are in my network?
...
> Who made changes to the NYC site in the last week?
...
> Show me all configuration changes to the core router in the last month
```

#### Creating VLANs and Prefixes

The server supports creating VLANs and their associated prefixes via a two-step review-and-confirm workflow:

```text
Hello,
please create two new vlans for Bonn:
/28 PLC3
/28 PLC4

Thank you
```

The LLM will:
1. Look up the site summary prefixes for Bonn to find the correct parent prefix
2. Find the next two available `/28` subnets
3. Determine the correct VLAN IDs and role
4. Call `netbox_create_vlan_prefix_batch` without `confirmed` to show you a summary table
5. Only after your explicit confirmation call it again with `confirmed=true`

> Roles, VLAN ranges and name length are enforced from the [rules file](#rules-file-rulestoml).
> The site's tenant is applied to VLAN and prefix, and existing VLAN IDs are reported.

### Rules File (`rules.toml`)

The rules file defines what the server is allowed to do. The server reads it at startup,
enforces it and puts most of it into the tool descriptions for the LLM.

- **Location:** `src/netbox_mcp_server/rules.toml`, or your own file via
  `RULES_FILE=/path/to/rules.toml` (environment or `.env`; with Docker, mount the file).
- **After a change:** restart the server and reconnect the client.
- **Errors:** with unknown keys, wrong types or invalid ranges the server does not start.
- **Your own file replaces the default completely.** Nothing is merged.

| Section | Required | If missing |
|---------|----------|------------|
| `[site_summary]`, `[vlan]`, at least one `[roles.<slug>]` | yes | server does not start |
| `[categories.<name>]` | no | no categories |
| `[update."<type>"]` | no | nothing may be changed |
| `[create."<type>"]` | no | no generic creation |
| `[ip]` | no | 10 addresses skipped, **no role excluded** |

#### `[site_summary]`

```toml
[site_summary]
role = "site-summary"
```

`role` is the slug of the IPAM role that marks the summary prefix of a site.
`netbox_get_site_summary_prefixes` searches for it. To search for free subnets inside a
summary, the summary prefix needs the status `container`.

`netbox_create_site_summary` creates such a prefix. It refuses a prefix that already exists
or overlaps another site summary.

#### `[vlan]`

```toml
[vlan]
max_name_length = 15
```

Longest allowed VLAN name (1-64). Checked by `netbox_create_vlan_prefix_batch`.

#### `[roles.<slug>]`

```toml
[roles.access]                # any VLAN ID

[roles.production]
vlan_range = [400, 499]       # only these VLAN IDs
```

Each block is a role that `netbox_create_vlan_prefix_batch` accepts. The slug must also exist
in NetBox; the preview reports it if not. `vlan_range` is optional, inclusive, within 1-4094.

#### `[categories.<name>]`

```toml
[categories.lab]
role = "access"               # stored in NetBox
vlan_range = [651, 699]       # replaces the range of the role
```

A sub-type of a role. NetBox only stores the role, not the category. `role` must be one of the
`[roles]`. Without `vlan_range` the role's range applies. A category does not reserve its range:
a plain `access` entry may still use VLAN 660 unless `access` has its own range.

#### `[update."<object_type>"]`

```toml
[update."ipam.ipaddress"]
fields = ["address", "description", "assigned_object_type", "assigned_object_id"]

[update."dcim.device"]
description = "primary_ip4 is the ID of an IP address assigned to an interface of the device."
fields = ["primary_ip4"]

[update."ipam.prefix"]
fields = ["description", "status"]
```

What `netbox_update_object` may change. Only the fields you send are changed, an empty string
clears a field. A changed IP `address` needs a mask and must not be used twice in the same VRF.

#### `[create."<object_type>"]`

```toml
[create."tenancy.tenant"]
required = ["name", "slug"]
optional = ["description"]

[create."ipam.vrf"]
required = ["name"]
optional = ["rd", "tenant", "description"]
```

What `netbox_create_object` may create. `required` fields must have a value, `optional` fields
may be given, all others are refused. `ipam.ipaddress` is not allowed here, it has its own tools.

The names in `[update]` and `[create]` are the `object_type` values of `netbox_get_objects`, the
fields are those of the NetBox REST API.
The optional `description` of a block is shown to the LLM below the type: say what the change is
for and which values the fields expect. References such as `tenant` or `scope_id` take the
numeric ID. Values are validated by NetBox. `netbox_update_object` does not apply
`max_name_length` to VLAN names.

To set the primary IP of a device, the server needs the two `[update]` blocks for
`ipam.ipaddress` and `dcim.device` above: assign the address to an interface of the device,
then set `primary_ip4`. The default rules also allow creating `dcim.interface`. With these
fields an address can be moved away from another device; the preview shows the old value.

#### `[ip]`

```toml
[ip]
skip_first = 10
excluded_roles = ["site-summary"]

[ip.skip_first_by_mask]
"26" = 6
"27" = 6
"28" = 6
```

| Key | Meaning |
|-----|---------|
| `skip_first` | How many addresses at the start of a prefix the automatic choice leaves free (default 10) |
| `skip_first_by_mask` | Exceptions per prefix length; the key is the mask in quotes |
| `excluded_roles` | Active prefixes with these roles are never used for IP addresses |

With `skip_first = 10`, the first suggestion in an empty `10.0.0.0/24` is `10.0.0.11`; in a
`/26` with the exception above it is the 7th address. If nothing is left (a `/29` has only 6
usable addresses), the automatic choice aborts.

`skip_first` only affects `netbox_get_next_free_ip_address` and
`netbox_create_next_free_ip_address`. `netbox_create_ip_address` accepts any address you give,
e.g. `.1` for a gateway. `excluded_roles` applies to all three.

Fixed behaviour of the IP tools, not configurable:

- IPv4 only, the prefix must have the status `active`
- mask and tenant come from the prefix (the smallest one that contains the address)
- creating aborts without a tenant, for a used address, or for network/broadcast address
- a description is required

### Approval Before Writing (Note, Not Set Up)

The server cannot tell whether a user really saw a preview: `confirmed=true` is set by the LLM.
An `ask` permission rule in Claude Code forces a prompt, but on every call, previews included.

Idea: a `PreToolUse` hook that only asks when `confirmed` is true. Then remove the `ask` list,
allow the writing tools and add this to `.claude/settings.local.json` (needs `jq`, not yet
tried in Claude Code):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "mcp__netbox__netbox_(create|update)_.*",
        "hooks": [
          {
            "type": "command",
            "command": "jq -c 'if .tool_input.confirmed == true then {hookSpecificOutput: {hookEventName: \"PreToolUse\", permissionDecision: \"ask\", permissionDecisionReason: \"NetBox write\"}} else empty end'"
          }
        ]
      }
    ]
  }
}
```

Antigravity (`agy`) has `PreToolUse` hooks too (decision `force_ask`), with a different format.

### Field Filtering (Token Optimization)

Both `netbox_get_objects()` and `netbox_get_object_by_id()` support an optional `fields` parameter to reduce token usage:

```python
# Without fields: ~5000 tokens for 50 devices
devices = netbox_get_objects('devices', {'site': 'datacenter-1'})

# With fields: ~500 tokens (90% reduction)
devices = netbox_get_objects(
    'devices',
    {'site': 'datacenter-1'},
    fields=['id', 'name', 'status', 'site']
)
```

**Common field patterns:**

- **Devices:** `['id', 'name', 'status', 'device_type', 'site', 'primary_ip4']`
- **IP Addresses:** `['id', 'address', 'status', 'dns_name', 'description']`
- **Interfaces:** `['id', 'name', 'type', 'enabled', 'device']`
- **Sites:** `['id', 'name', 'status', 'region', 'description']`

The `fields` parameter uses NetBox's native field filtering. See the [NetBox API documentation](https://docs.netbox.dev/en/stable/integrations/rest-api/) for details.

### Startup Log

At startup the server logs all configuration values so you can verify the correct settings are active — useful when deploying to Azure Web App or other cloud environments. Tokens are partially masked (first 3 characters visible):

```
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO - Starting NetBox MCP Server
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO - Configuration:
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   NETBOX_URL      = https://netbox.example.com/
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   NETBOX_TOKEN    = c00****
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   TRANSPORT       = http
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   HOST            = 0.0.0.0
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   PORT            = 8000
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   VERIFY_SSL      = False
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   MCP_TOKEN       = abc****
2025-01-01 12:00:00 - netbox_mcp_server.server - INFO -   LOG_LEVEL       = INFO
```

## Docker Usage

### Standard Docker Image

Build and run the NetBox MCP server in a container:

```bash
# Build the image
docker build -t netbox-mcp-server:latest .

# Run with HTTP transport (required for Docker containers)
docker run --rm \
  -e NETBOX_URL=https://netbox.example.com/ \
  -e NETBOX_TOKEN=<your-api-token> \
  -e MCP_TOKEN=<your-api-token> \
  -e TRANSPORT=http \
  -e HOST=0.0.0.0 \
  -e PORT=8000 \
  -p 8000:8000 \
  netbox-mcp-server:latest
```

> **Note:** Docker containers require `TRANSPORT=http` since stdio transport doesn't work in containerized environments.

**Connecting to NetBox on your host machine:**

If your NetBox instance is running on your host machine (not in a container), you need to use `host.docker.internal` instead of `localhost` on macOS and Windows:

```bash
# For NetBox running on host (macOS/Windows)
docker run --rm \
  -e NETBOX_URL=http://host.docker.internal:18000/ \
  -e NETBOX_TOKEN=<your-api-token> \
  -e MCP_TOKEN=<your-api-token> \
  -e TRANSPORT=http \
  -e HOST=0.0.0.0 \
  -e PORT=8000 \
  -p 8000:8000 \
  netbox-mcp-server:latest
```

> **Note:** On Linux, you can use `--network host` instead, or use the host's IP address directly.

**With additional configuration options:**

```bash
docker run --rm \
  -e NETBOX_URL=https://netbox.example.com/ \
  -e NETBOX_TOKEN=<your-api-token> \
  -e TRANSPORT=http \
  -e HOST=0.0.0.0 \
  -e LOG_LEVEL=DEBUG \
  -e VERIFY_SSL=false \
  -p 8000:8000 \
  netbox-mcp-server:latest
```

The server will be accessible at `http://localhost:8000/mcp` for MCP clients.

## Development

After cloning the repository, install dependencies and activate the pre-commit hooks:

```bash
uv sync
uv run pre-commit install
```

The pre-commit hooks run automatically on every `git commit`:

| Hook | What it does |
|------|-------------|
| `ruff-check --fix` | Lints the code and auto-fixes where possible |
| `ruff-format` | Formats the code (Black-compatible style) |
| `pytest` | Runs the full test suite |

If a hook fails, the commit is aborted. Fix the reported issues and commit again.

To run the hooks manually without committing:

```bash
uv run pre-commit run --all-files
```

## License

This project is licensed under the Apache 2.0 license.  See the LICENSE file for details.
