# Connecting agents to Findr (MCP)

There are two MCP servers, both over Streamable HTTP (trailing slash matters):

- **`http://<host>:8000/mcp/suche/` — start here.** The curated search server: 10 tools, compact JSON, made for outside agents.
- `http://<host>:8000/mcp/` — every API endpoint as a tool (about 120). For power users and debugging.

## The curated search server

Any MCP client that speaks Streamable HTTP works: give it the URL, or this JSON in its `mcp.json`:

```json
{ "mcpServers": { "findr-search": { "url": "http://<host>:8000/mcp/suche/" } } }
```

Clients we use, in this order: **Grok over the xAI API** (its `mcp` tool, example below), **Cursor** (`.cursor/mcp.json`), then any other MCP client.

Example prompt:

> Find 20 riders in Singapore, what does the market look like?

The agent will typically call `get_briefing`, `refresh_market_data`, `find_talent` and later `get_candidates` / `get_talent_pools`.

| Tool | What it does |
| --- | --- |
| `get_briefing(region, role)` | Everything known about a hiring case: need, company, signals, competitors, funnel, budget, missions. Call first. |
| `start_cold_start(text, website?)` | Sets up a whole case from one sentence ("Delivery service in Singapore needs 20 riders from January") |
| `find_talent(region, role, goal?)` | Sends the sourcer agent to find people and talent pools (background, standing budget) |
| `get_talent_pools(region?)` | Unis, clubs, groups, job boards where suitable people are, with reach |
| `get_candidates(stage?, region?)` | People found, with source, reason and stage |
| `refresh_market_data(region, role)` | Fresh market, job-market and public signals |
| `get_data_coverage(region?)` | Which data the agents have, connected sources, what is missing |
| `get_demand_drivers(region, role)` | What drives demand (market signals, competitors hiring) |
| `connect_data_source(kind, config, name?, secret?, region?)` | Plug in a read-only database, MCP server, Notion or sheet |
| `give_instruction(agent, text, region?, role?)` | Mission for a search agent: chef, scout, sourcer, pruefer, kanal |

The xAI API and Cursor examples below work the same way; use `/mcp/suche/` as the URL.

# The full server (/mcp/)

## xAI API (Grok calls our tools itself)

The xAI servers call the URL, so it must be reachable from the internet (deploy it, or `ngrok http 8000` and use the https URL).

```bash
curl https://api.x.ai/v1/responses -H "Authorization: Bearer $XAI_API_KEY" -H "Content-Type: application/json" -d '{
  "model": "grok-4.7",
  "input": "Give the sourcer in Singapore a mission to find 10 food riders near the universities.",
  "tools": [{ "type": "mcp", "server_url": "https://<public-host>/mcp/", "server_label": "findr",
              "allowed_tools": ["suche_briefing", "suche_add_mission", "kaltstart", "refresh_signals"] }]
}'
```


## Cursor

Ask, for example: "Use findr suche_briefing for Singapore and tell me what is missing."


`~/.cursor/mcp.json` (or `.cursor/mcp.json` in a project):

```json
{ "mcpServers": { "findr": { "url": "http://<host>:8000/mcp/" } } }
```

## Search tools worth knowing

| Tool | What it does |
| --- | --- |
| `suche_briefing` | Everything the system knows about a case (region, role): company, need, signals, competitors, funnel, budget, missions |
| `kaltstart` | Starts a whole search from one sentence, e.g. "Delivery service in Singapore needs 20 riders from January" |
| `suche_run` | Starts sourcing (people and competitors) for a need |
| `refresh_signals`, `signals_summary` | Fetch and summarise market, job and public signals |
| `suche_add_mission`, `suche_chef_runde` | Give a search agent (chef, scout, sourcer, pruefer, kanal) a mission; run a Search Lead round |
| `suche_channels_plan` | Recommends recruiting channels with cost and expected applications |
| `connect_kinds`, `connect_data_source`, `sync_connection` | Plug in a company data source (read-only database, MCP server, Notion) |
| `connect_demo_database` | Connects the demo database of a Singapore delivery company and lets the agent read it |
| `connected_mcp_tools`, `use_connected_tool` | Tools of MCP servers a company plugged in, and calling them |
| `ask_decision`, `wait_for_decision` | Ask a human for a decision and wait for it |
| `list_*`, `add_*`, `update_*` | Plain access to most objects (signals, needs, interviews, ...). Answering decisions, granting mandates and changing candidates is left out: only a human does that, in the web app |

## The other way round: plugging an MCP server into us

```bash
curl -X POST http://localhost:8000/api/suche/connect -H 'content-type: application/json' \
  -d '{"kind": "mcp", "name": "Company HR system", "config": {"url": "https://hr.example.com/mcp/"}, "secret": "<bearer token>"}'
```

The server lists the tools at once; `GET /api/suche/connect/tools` shows them, `POST /api/suche/connect/<id>/tool {tool, args}` calls one and stores the result as a signal.
Tokens and database passwords are kept server-side and never returned by the API.
