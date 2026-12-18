# Findr search: an AI recruiting department

Findr's search (`server/slices/suche*.py`) is a team of thirteen agents: a Search Lead and twelve specialists for data, sourcing, screening, mail, follow-up, partners, capacity, onboarding and automations. It turns a need ("20 riders in Singapore from January") into talent pools, scored leads, outreach drafts, follow-ups and, after a hire, onboarding. A human approves every message that leaves the system, every hire and every euro above the standing budget.

Every step is stored as a shared object (`signals`, `pools`, `candidates`, `assessments`, `missions`, `drivers`, `talents`, `staff`, `partners`, `outbox`, `onboardings`, `hooks`, ...) and logged as an `activity` with its cost. Without API keys every agent falls back to rules and demo data, so the app runs offline.

## 1. The team

```mermaid
flowchart TD
    Chief["Chief Agent (management)<br/>directives have priority"] --> Lead
    Decide["Decision layer<br/>questions, options, mandates"] <--> Lead
    Lead["Search Lead<br/>plans 1-3 missions per round"]
    Lead --> Scout["Scout<br/>market and job signals"]
    Lead --> Sourcer["Sourcer<br/>talent pools, talent memory"]
    Lead --> Checker["Checker<br/>scores every lead"]
    Lead --> Channels["Channels<br/>channels, ads, competitors"]
    Lead --> Researcher["Data Researcher<br/>demand drivers vs company data"]
    Lead --> Mailroom["Mailroom<br/>inbox, outbox, approvals"]
    Lead --> Followup["Follow-up<br/>nudges, slots, no-shows"]
    Lead --> Partner["Partner Scout<br/>restaurants where riders sit idle"]
    Lead --> Capacity["Capacity Planner<br/>base load vs peaks"]
    Lead --> Onboarding["Onboarding<br/>documents, records, check-ins"]
    Lead --> Automations["Automations<br/>webhooks, workflows, data in"]
    Feed[("Data feed<br/>signals")] --> Lead
    Memory[("Talent memory<br/>+ own staff")] --> Sourcer
    Onboarding -- "retention after 30 days" --> Trust[("Source trust,<br/>lessons")]
    Trust --> Lead
    Automations --> Out["Zapier, Make, n8n,<br/>Slack, company systems"]
```

| Agent (key) | One sentence |
| --- | --- |
| Search Lead (`chef`) | Reads the briefing, plans 1-3 missions per round (Grok or rules), runs them within the mission budget. |
| Scout (`scout`) | Refreshes market, job and public signals for the role and region (`suche_inbound`, `suche_feeds`). |
| Sourcer (`sourcer`) | Finds talent pools (not individuals) via web search, reactivates people from the talent memory before any new search. |
| Checker (`pruefer`) | Scores every lead: relevance, catchment, must-have checklist, source trust, red flags (including "already works here"), next action. |
| Channels (`kanal`) | Recommends 3-5 channels with cost and expected applications, writes the ad, finds competitors with live ads. |
| Data Researcher (`researcher`) | Tests demand drivers (rain, cold, holidays, events) against company order data and rejects chance correlations. |
| Mailroom (`mailroom`) | Reads the application inbox, links mails to people, keeps the outbox; sending needs SMTP plus an approval. |
| Follow-up (`followup`) | Drafts nudges for silent pools, interview slots, reminders, no-show handling, hand-over after hire. |
| Partner Scout (`partner`) | For marketplaces: finds zones where riders sit idle and restaurants that are not on the platform yet. |
| Capacity Planner (`capacity`) | Splits a need into base load and peaks and suggests a mix of employees, freelancers and order-based staff. |
| Onboarding (`onboarding`) | Starts on every hire: documents, employee record, welcome, first shift, check-ins on day 7, 30 and 90. |
| Automations (`automations`) | Sends events to Zapier, Make, n8n, Slack and company systems, takes data in, runs workflows. |

Each agent has a charter in `data/agents/<key>.md` (plus `_gemeinsam.md` for all). The specialists after Scout, Sourcer, Checker and Channels plug in through a try-import hook in `suche_hirn` (`PLUGINS`): a module with `AGENT` and `run_mission`, optionally `briefing_part` and `propose` (its own mission proposals, e.g. "Partner scan Orchard" when idle).

How they coordinate:

- **Missions** (`missions`): goal, instructions, budget, status, result, cost. The Search Lead creates them; humans can too (`POST /api/suche/hirn/mission`, DMs on the Board tab).
- **Briefing** (`GET /api/suche/briefing`): one shared picture of the case (directives, need, forecast, signals, funnel, assessments, source trust, lessons, budget, decisions, missions, talent memory, follow-up, partner side, onboarding). Every agent prompt is charter + current mission + briefing.
- **Above the team**: the Chief Agent sets `directives`, which override everything. The decision layer (`entscheiden`) asks humans with fixed topics (`job ad`, `standing budget`, `send email`, `install skill`, `No-show`, `workflow`, `hiring`); after three approvals in a row it proposes a mandate up to an amount. Hiring is irreversible and always asks.

## 2. Data feed

All inputs become `signals` (source, kind, region, role, metric, value, period, url, note). `GET /api/suche/feeds/coverage` reports per case what is there, what is missing ("no event data", "wage unknown", "job counts from one day only") and a quality score from 0 to 100. `refresh_all()` / `POST /api/suche/feeds/refresh` runs every feed in one call.

| Source | What it delivers |
| --- | --- |
| Company data: CSV/JSON import, Google Sheet, SQL database (read-only), Notion | Weekly orders and staff (`kind=company`), the base for the forecast and the driver tests. The database agent reads the schema and runs only `SELECT`. |
| Olostep web search and scrape | Job ads, competitor ads and pay, articles as market signals, evidence for demand drivers, platform listings of restaurants, the company website at cold start. Cost from `credits_consumed`. |
| Grok Live Search (`x_search`, `web_search`) | Trends from the last 7 days (bonuses, strikes, new depots), cached per day. |
| Weather: Open-Meteo forecast and archive | Rain, snow, cold, ice, heat days for the next 7 days (rules per role); historical daily weather for driver tests. No key. |
| Events and holidays | Austrian public and school holidays, university calendar, events from web search with date ("Demand spike <day>"). |
| Job market time series | Open positions per board (karriere.at, willhaben, Indeed, AMS), one point per day, compared with the day before. |
| OpenStreetMap (Overpass, Nominatim) | Businesses in the catchment, restaurants per zone with cuisine, website, e-mail. Three Overpass endpoints, then a cached value. |
| Statistik Austria and Singstat (`data/inbound/public_population.json`) | Population and students in the catchment. |
| E-mail (IMAP read-only, webhook) | Applications and replies, classified and linked to people or pools. |
| MCP inbound | Tools of a connected MCP server; results are stored as signals. |
| Inbound webhooks (`POST /hooks/in/{name}`) | Typeform answers, staff lists, needs from any tool, through a stored field mapping (section 7). |

## 3. Talent memory, outcomes and own staff

- **Talent memory** (`talents`, `suche_talentmemory.py`): earlier candidates with vehicle, licence, availability, district, languages, experience, last contact, outcome, reason, no-shows, interview score. `rediscover(store, need)` matches them to a new need, also across roles (paramedic → rider, delivery driver with licence → food delivery), before any paid search. Reactivated people become `candidates` with a personal draft.
- **Real outcomes** (`suche_outcomes.py`): every ending is stored as `hired | rejected | withdrew | no_show | not_hired_need_filled | on_hold` with `reason_codes`, `better_fit_roles` and `recontact_after`. Grok reads the finished interview for codes and better-fit roles (rules otherwise). When a need is filled, open candidates become `not_hired_need_filled` with a recontact date at the next expected peak and a friendly draft.
- **Who is never contacted again**: no-show twice, "do not contact", poor interviews, already hired.
- **Consent**: people from another company's case are used only with `consent_other_employers` (default false). The draft after a filled need asks for it; the Mailroom reads "ja"/"nein" replies (`set_consent`).
- **Check against own staff**: `POST /api/suche/staff/import` (CSV/JSON), a demo list or a connected database table. Candidates are matched by e-mail, phone, normalised fuzzy name and, carefully, initials plus district. A hit is a red flag for the Checker: `already_employed` ("internal transfer?") or `former_employee` with leaving reason and `rehire_ok`. Onboarding checks again before creating a record and adds every hire to `staff`.

## 4. Onboarding and quality after the hire

- Starts by itself when a candidate is `hired`. The flow per company (`onboarding_flows`) is derived by Grok from what is known about the company, else a template per role (`data/onboarding/templates.json`). Steps in `onboardings`: collect documents, create record, send message, schedule first shift, equipment.
- Actions in company systems (`system_actions`): demo system "Unity" (`create_employee`, `assign_shift`, `create_app_account`), a webhook with secret header and body template, or an MCP tool via `suche_connect`. The first run of each action asks once per hire as one bundled question; a mandate covers the bundle.
- Missing documents block the flow and get a reminder draft in the outbox.
- Quality: check-ins on day 7, 30 and 90 with rating, shifts, no-shows, feedback draft and early-churn risk. Retention after 30 days feeds back into source trust (`suche_brain.source_table`), lessons and the talent memory, so a source that brings people who stay rises.

## 5. Skills and reviews

- **Skills**: a library of 7 playbooks in `data/agents/skills/` (ad copy for gig workers, fake applications, no-show prevention, paramedic training schools, past applicants, rider university towns, seasonal demand). They are installed per agent, versioned, with rollback. The Search Lead proposes one through the decision layer (topic `install skill`).
- **Reviews** (`POST /api/suche/hirn/review`): an agent's numbers plus manager feedback produce 1-3 concrete improvements (Grok or rules), versioned with rollback. The review prompt forbids skills that scrape member lists or private data; Grok had proposed one in a test run.

## 6. Learning

- **Source trust (Bayes)**: each source has a start prior by type; hires and invitations raise it, rejections and dropped leads lower it: `(p0·K + good) / (K + good + bad)` with `K = 4` (`GET /api/suche/sources`).
- **Lessons**: hires, rejections and decisions become short rules in `lessons`, which go into the next briefing.
- **Retention**: people who are still there after 30 days raise the trust in their source (section 4).
- **Mandates**: an agent asks first and learns what the human agrees to; then the decision layer offers that it does the small, usual ones itself, up to the highest amount agreed to. Irreversible questions always go to a human.
- **Channel learning**: pass rates per channel are updated from finished interviews (`auswertung`).

## 7. Integrations and automations

Works with any field-service platform (delivery, ambulance, trades, staffing agencies): nothing is tied to one company system. `server/slices/suche_automations.py`. In the app: the **Integrations** tab (connect and test sources: database, sheet, Notion, e-mail, MCP, Slack, company system; hooks with delivery log, Zapier REST hooks, inbound webhooks, workflows on/off; MCP and API).

- **Events out:** one catalog derived from changes: `need.created`, `pool.contacted`, `candidate.found|invited|interviewed|hired|rejected|on_hold`, `interview.done`, `decision.needed|answered`, `onboarding.started|step_done|done|trigger`, `checkin.done`, `employee.left`, `budget.low`, `email.received` (`GET /hooks/events`).
- **Webhooks:** `POST /hooks {url, events, filter, payload_template, preset, secret}`. Filter by any field (`{"region": "Singapore", "score": ">=7"}`). With a secret every call carries `X-HackerTom-Signature: sha256=<HMAC-SHA256 of the body>`. 10 s timeout, 3 tries with backoff, every delivery logged in `hook_deliveries` (status, HTTP code, ms, attempts).
- **Zapier, Make, n8n, Slack, Teams:** step-by-step setup in `GET /hooks/presets` (Zapier "Webhooks by Zapier → Catch Hook", Make "Custom webhook", n8n "Webhook" node, Slack Incoming Webhook and Teams with a text template).
- **REST hooks (Zapier):** `POST /hooks/subscribe {target_url, event}`, `DELETE /hooks/{id}`, `GET /hooks/sample/{event}` for field mapping.
- **Data in:** `POST /hooks/in/{name}` with a stored mapping (`POST /hooks/inbound {name, target, field_map}`, target candidates, applications, signals, staff, needs or emails; paths like `form_response.answers[0].text`, constants `=Typeform`, joins `a + ' ' + b`; optional HMAC check). Demo mappings: `typeform_application`, `unity_staff`.
- **Workflows:** `POST /workflows {name, when_event, filter, actions}`; actions `webhook`, `system_action` (the connectors from onboarding/connect: webhook, MCP tool, or a demo target), `email_draft` (outbox), `mission` (an agent), `slack_message`, `rediscover` (talent memory). The first run of a workflow with an external effect asks a human (topic "workflow"); a mandate can cover it.
- **Demo without external services:** `POST /hooks/demo` sets up the echo receiver (`/hooks/echo`, stands in for Zapier and Slack), both mappings and three workflows: hire → employee record + Slack message, interview score ≥ 7 → sourcer mission "find similar profiles", employee left → talent memory refill.

Example payload (`candidate.hired`):

```json
{"event": "candidate.hired", "at": 1797601936.8,
 "data": {"id": "53dc0341", "name": "Lena Huber", "role": "Food-Rider", "region": "Tanjong Pagar", "source": "NUS job newsletter", "stage": "hired", "need_id": "n1"},
 "links": {"self": "/api/candidates/53dc0341", "app": "/#suche"}}
```

## 8. Safety and law

- Databases are opened read-only (`mode=ro`, `query_only`), only `SELECT` statements pass the filter.
- Secrets (DB passwords, IMAP app passwords, tokens) live in a separate table, never in shared objects or API responses.
- Nothing is sent without approval: outreach, follow-ups and partner offers are drafts in the outbox; sending needs an SMTP connection and a decision (or an active mandate). Without SMTP everything stays a draft.
- Only public, professional data: the web search creates talent pools (university job boards, clubs, groups), not profiles of private persons. People enter as applicants, replies from pools, or from our own earlier cases (talent memory). Other companies' former applicants only with consent.
- Talent memory respects earlier outcomes: no-show twice, "do not contact", poor interviews and current hires are never contacted again.
- Every euro goes through the standing budget per region (`spend()`); more than that is a question to a human.

## 9. Grok: `suche_llm`

Every agent decision runs on Grok through one module, `server/slices/suche_llm.py`: `chat(system, user)`, `chat_json(...)` and `complete(messages, tools=...)` with OpenAI-style tool calling. The forecast (`auswertung.py`) and the Chief Agent (`management.py`) call the xAI API in their own modules.

- **Route 1, xAI API**: `XAI_API_KEY` → `api.x.ai/v1/chat/completions`, model from `XAI_MODEL` (default `grok-4.7`; the live demo uses `grok-4.20-0309-non-reasoning` for speed). Real cost from `usage.cost_in_usd_ticks`, hard cap `LLM_MAX_USD`.
- **Route 2, Grok Build CLI**: on an API error or rate limit, the same prompt goes to the `grok` CLI headless with the user's grok.com login (`grok-4.7-medium-fast`, `GROK_CLI_MODEL` overrides it; if the CLI rejects a model it retries once with `default`): empty temp folder, no tools, 2 in parallel, cache by prompt hash, tool calling emulated as a JSON protocol. `GROK_PREFER_CLI=1` swaps the order, `LLM_API=0` uses only the CLI.
- **Route 3, rules**: without either, `None` comes back and each agent uses its rule fallback.
- **Live search**: the Scout calls Grok with `x_search` and `web_search` for trends of the last 7 days.
- `GET /api/suche/llm/stats`: calls per route, cache hits, errors, real USD.

## 10. Value and health

- `GET /api/suche/value`: what the search cost so far (Grok, Olostep, ads from the standing budget) and what it produced (pools, reach, candidates, invites, hires), against classic hiring. Assumptions are shown as assumptions: an agency takes 15-25 % of a yearly salary per hire, an in-house recruiter 8 hours at €45 per hire.
- `GET /api/suche/health`: per agent a traffic light, last activity, whether Grok ran live or the rule fallback, and the last error.
- `POST /api/suche/cases/run`: three cold starts in parallel across industries (food riders Singapore, paramedics Vienna, parcel delivery Waldviertel).

## 11. Full pipeline on one click

**Taking action → More ways to run → Full run** (`POST /api/suche/demo/pipeline`) runs the whole story across all parts of Findr in 14 steps, each with a timeout and continue-on-error, and shows them as a stepper:

1. Data feed: company data, weather, events, job market, drivers
2. Cold start from one sentence
3. Capacity plan: base load vs peaks
4. Search Lead round
5. Messages to the top places drafted, not sent
6. Simulated replies come in
7. Checker scores the leads
8. Best person invited
9. Interview done (fallback interview unless a live call runs)
10. Hire decision (the recommendation is taken after 15 s)
11. Onboarding with bundled approval
12. Unity employee + Slack echo via automations
13. Check-in day 7
14. Learning: trust and lesson

Live run with Grok and Olostep on 18 Dec (15:35, fresh database): all 14 steps done in 200 s, about $0.26 for 30 Grok calls (`/llm/stats` before and after). The run hired A. H. from AMS after an interview score of 8, onboarded the person in 5 of 5 steps, sent 22 events to the Slack/Zapier echo and raised the trust in jobs.ams.at from 90 to 93. The shorter search-only demo (`POST /api/suche/demo/start`) finished in 142 s.

## 12. Test runs (real APIs, 18 Dec 2026, with Graz as the example city, before the demo moved to Singapore)

| Run | Result | Cost |
| --- | --- | --- |
| Data feed `refresh_all` | 31 signals: 6 holidays, 4 job board counts, 4 job ads, 2 live trends, rain forecast, 1 event, population per town; Overpass timed out, cached OSM value used | €0.35 |
| Data Researcher (16 weeks of orders vs Open-Meteo archive) | Rain confirmed: +5.1 % orders in rainier weeks after removing the trend (t = 2.4, 7 vs 8 weeks; raw −3.3 %). Big events confirmed +5.8 % (t = 2.3). Cold weeks spurious: +39 % raw, +3 % after trend ("both rise since October"). Short daylight spurious (no mechanism). Holidays plausible, only 2 weeks of data. Forecast input: `demand_factor` 1.026. | €0.05 |
| Talent memory `rediscover` | 9 matches from 20 earlier people; 5 reactivated (interviewed rider 93, rider back in town 78, delivery driver 73, two paramedics whose shifts did not fit 63), all scored "invite"; 4 blocked (no-show twice, rude, do not contact, already hired) | €0 |
| Partner acquisition | Riders idle in Orchard (0.90 orders per rider hour, 31 min delivery), Innere Stadt, Tampines, Bugis, Jurong East → recruit partners; Seiersberg, Gratkorn (about 41 min) → recruit riders. 40 restaurants in Orchard, 10 checked: 3 not listed, 6 only on foodora/Lieferando/Wolt, 1 own delivery; 5 German offer drafts | €0.07 |

## 13. Interfaces

REST under `/api/suche` (full list with schemas at `/docs`):

| Area | Endpoints |
| --- | --- |
| Team | `GET /briefing`, `GET /agents`, `GET /agents/{agent}/prompt`, `POST /hirn/mission`, `POST /hirn/runde`, `GET /hirn/skills`, `POST /hirn/skills/install`, `POST /hirn/review`, `GET/POST /autopilot` |
| Cold start | `POST /kaltstart {text, url?}`, `POST /feasibility` |
| Data feed | `POST /import`, `POST /import/demo`, `POST /signals/refresh`, `GET /signals/summary`, `POST /feeds/refresh`, `POST /feeds/weather`, `POST /feeds/events`, `POST /feeds/jobs`, `POST /feeds/connect`, `GET /feeds/coverage` |
| Connect | `GET /connect/kinds`, `POST /connect`, `GET /connect`, `POST /connect/{id}/sync`, `GET /connect/tools`, `POST /connect/{id}/tool`, `POST /connect/demo` |
| Sourcing and screening | `POST /run`, `GET /status`, `POST /assess`, `GET /sources`, `GET /memory`, `POST /memory/rediscover`, `POST /inbound/application` |
| Channels | `GET /channels/catalog`, `POST /channels/plan`, `GET /channels/assumptions` |
| Research and capacity | `GET /research/drivers`, `POST /research/run`, `GET /research/changes`, `GET /capacity` |
| Mail and follow-up | `GET /email/inbox`, `GET /email/outbox`, `POST /email/inbound`, `POST /email/outbox/{id}/send`, `GET /followup/queue`, `POST /followup/reply`, `POST /followup/tick`, `GET /followup/stats` |
| Partners | `GET /partners`, `GET /partners/utilization`, `POST /partners/scan {region, zone?}` |
| Outcomes and staff | `POST /staff/import`, `POST /staff/demo`, `GET /staff/check`, `POST /outcomes/consent`, `POST /outcomes/need-filled` |
| Onboarding | `GET /onboarding`, `POST /onboarding/{id}/document`, `POST /onboarding/mock/unity/{action}` |
| Automations | `GET /hooks/events`, `GET /hooks/presets`, `POST /hooks`, `POST /hooks/subscribe`, `DELETE /hooks/{id}`, `GET /hooks/sample/{event}`, `POST /hooks/inbound`, `POST /hooks/in/{name}`, `POST /workflows`, `POST /hooks/demo` |
| Grok, value, demo | `GET /llm/stats`, `GET /value`, `GET /health`, `POST /cases/run`, `POST /demo/start`, `POST /demo/pipeline`, `GET /demo` |

MCP: the curated server `http://<host>:8000/mcp/suche/` has 10 tools; the full server at `/mcp/` exposes every endpoint. Setup for Grok (xAI API), Cursor and any MCP client in `docs/mcp.md`.

| MCP tool (`/mcp/suche/`) | What it does |
| --- | --- |
| `get_briefing` | The case as one briefing (also as markdown) |
| `start_cold_start` | One sentence → profile, company, plan, signals, feasibility, search |
| `find_talent` | Start a sourcing round for a region and role |
| `get_talent_pools` | Pools with reach, how to reach them and draft message |
| `get_candidates` | People by stage |
| `refresh_market_data` | Run the data feeds |
| `get_data_coverage` | Data quality and gaps per case |
| `get_demand_drivers` | Checked demand drivers and forecast changes |
| `connect_data_source` | Plug in a database, MCP server, Notion or sheet |
| `give_instruction` | Give an agent a mission |
