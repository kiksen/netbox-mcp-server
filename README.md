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

Default: `src/netbox_mcp_server/rules.toml`. To use your own file, set
`RULES_FILE=/path/to/rules.toml` in the environment or `.env` (with Docker, mount the file).
The server enforces the rules and puts them into the tool descriptions. Restart the server and
reconnect the client after a change. It does not start if the file has unknown keys or
invalid values.

| Section | Keys | Meaning |
|---------|------|---------|
| `[site_summary]` | `role` | Role slug that marks summary prefixes (required) |
| `[vlan]` | `max_name_length` | Longest allowed VLAN name (required) |
| `[roles.<slug>]` | `vlan_range` (optional) | Allowed role, at least one; without a range any VLAN ID is fine |
| `[categories.<name>]` | `role`, `vlan_range` (optional) | Sub-type of a role (e.g. lab); NetBox stores the role, the range replaces the role's |
| `[update."<object_type>"]` | `fields` | What `netbox_update_object` may change |
| `[create."<object_type>"]` | `required`, `optional` | What `netbox_create_object` may create; not allowed for `ipam.ipaddress` |
| `[ip]` | `skip_first` (default 10) | Addresses left free at the start of a prefix by the automatic choice |
| `[ip]` | `excluded_roles` | Prefixes with these roles never hold IP addresses (default file: `site-summary`) |
| `[ip.skip_first_by_mask]` | `"<mask>" = <number>` | Exceptions per prefix length |

Example:

```toml
[roles.access]
vlan_range = [900, 999]

[categories.lab]
role = "access"
vlan_range = [651, 699]

[update."ipam.prefix"]
fields = ["description"]

[ip.skip_first_by_mask]
"26" = 6
```

Roles must also exist in NetBox. A `/29` has 6 usable addresses, so with `skip_first = 10` the
automatic choice finds none there; `netbox_create_ip_address` still works.

`netbox_update_object` changes only the fields you send. IP addresses need a mask when changed
and must not be used twice in the same VRF. The API token needs write permission.

#### Examples for `[create]` and `[update]`

One block per object type. The names are the `object_type` values of `netbox_get_objects`, the
fields are those of the NetBox REST API.

```toml
# create: "required" must be given, "optional" may be given, anything else is refused
[create."tenancy.tenant"]
required = ["name", "slug"]
optional = ["description"]

[create."ipam.role"]
required = ["name", "slug"]

[create."ipam.vrf"]
required = ["name"]
optional = ["rd", "tenant", "description"]

# update: only these fields may be changed
[update."ipam.prefix"]
fields = ["description", "status"]

[update."ipam.vlan"]
fields = ["name", "description"]

[update."dcim.site"]
fields = ["description"]
```

The matching tool calls, first without `confirmed` for the preview:

```python
netbox_create_object("tenancy.tenant", {"name": "Acme", "slug": "acme"}, confirmed=True)
netbox_update_object("ipam.prefix", 5, {"description": "Office EG"}, confirmed=True)
```

References such as `tenant` or `scope_id` take the numeric ID. Only `ipam.ipaddress` has extra
checks (mask, duplicates); everything else is validated by NetBox. `netbox_update_object` does
not check VLAN names against `max_name_length`.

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
