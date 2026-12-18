# Findr

**Agents forecast, find and interview field workers, in every market you open. You decide on money and hiring.**

[![Film: it rains, twenty orders come in, and nobody is free to ride](docs/public/findr.jpg)](https://share.mwolf.dev/f3ebb1abe85ce9a17d8049ce06853049/)

*The problem and the app, in a minute and a half. Click for the film with sound.*

A food delivery service in Singapore types one sentence: *"We need 20 riders from January."*
Findr works out how many people are missing and offers three ways to find them, each with price and time. Agents search, write and interview on video. You press Hire.

An agent asks first and learns what you agree to. Then it does the small, usual things itself, up to the highest amount you agreed to, and still brings you the big and the new ones.

![The Decisions page: how to find 20 people, with three ways, each with its price, weeks and how late it would be; below, what each agent asks about](docs/public/overview.jpg)

## Why we built it

One of us runs a field-service company that sends people to customers across several regions. Every company like that faces the same choice. Cap what you accept at the people you have, and you turn away revenue. Or take every order, and then you cannot deliver it: a pizza place can sell only so many deliveries a day, or it takes them all and 50 customers wait because no rider is left.

Findr is our way out of that choice. It sees the gap coming, starts looking for people weeks earlier, and asks you where real money or a hire is at stake.

## Bring your own agent

[![Grok Build in a terminal asks for ad money, the question appears in Findr](docs/public/grok-build.jpg)](https://share.mwolf.dev/f3ebb1abe85ce9a17d8049ce06853049/grok-build.html)

*12 seconds: Grok Build, xAI's coding agent, works with Findr. Waiting is cut out, the rest is the real run.*

Grok Build looked up how many riders are missing, compared ad channels and asked for the money. It waited for the answer in **Decisions** and went on. Then it looked for a way to hire somebody and found none.
An agent from outside can neither hire, nor switch on ads, nor answer its own question.

[Connect yours over MCP](docs/mcp.md), the open protocol for giving agents tools. The panel on the **Integrations** page that shows such agents was written by Grok Build.

## Built for expansion

One company, many markets. Every city gets its own forecast, budget, search team and office, and one dashboard shows them all.

- **Expansion:** a world map, filled with example data for 44 countries and 132 markets, progress per country and market, launch dates, budgets and risks. Pick a country and the map flies there.
- **Dashboard and kiosk:** worldwide figures next to the active markets, so leadership sees the whole roll-out on one screen.
- **Demo data in nine cities:** Singapore, London, Paris, Berlin, Munich, Amsterdam, Milan, Zurich and Vienna, each with its own demand, candidates and activity.
- **One sentence opens a new market:** *"We open in Linz, 10 riders from March"* starts a forecast for Linz and leaves the other cities alone.

## How the agents work together

![One sentence goes to the forecast, you pick the budget, the search team finds people, Tom interviews them, you decide who is hired, onboarding follows; what was learned goes back into forecast and search](docs/flow/business.svg)

## The search team

Thirteen agents do the work of a recruiting department. A Search Lead plans each round and hands out missions to a Scout (market, weather, events, job boards), a Sourcer (places where the right people are, plus a memory of earlier applicants), a Checker (scores every lead), Channels (where to advertise and what it costs) and a Data Researcher (does rain really bring more orders? It checks against the company's own data). An Analyst reads the company database for patterns. After them come Mailroom, Follow-up, Partner Scout, Capacity Planner, Onboarding after the hire, and Automations that send events to Zapier, Make, n8n or Slack.

- **Full pipeline on one click:** **Taking action → More ways to run → Full run** plays all 14 steps from data feed to day-7 check-in.
- **Integrations** tab: connect a database, sheet, Notion, mailbox or MCP server; webhooks and workflows to other tools.
- Everything an agent does shows up with its cost; `LLM_MAX_USD` caps what Grok may cost.

Details: [the search agents](docs/search-agents.md).

## Start it

Needs [uv](https://docs.astral.sh/uv/), Node and make. No keys needed.

```bash
make setup
make dev
```

Open http://localhost:5173 and press **Skip setup**. (With Docker instead: `cp .env.example .env && docker compose up --build`, then http://localhost:8000.)
Go to **Taking action → More ways to run** and press **Guided run**: it plays a whole search in about a minute. Then answer what waits under **Dashboard → Decisions**.

Keys go into `.env`; each one turns a demo part into a live one:

| Key | Turns on |
| --- | --- |
| `XAI_API_KEY` | Grok: plans missions, reads your sentences, judges profiles, speaks as the Chief Agent |
| `OLOSTEP_API_KEY` | live web search. Without it the search finds no new riders, only invented past applicants; **Guided run** adds more invented people |
| `MAZED_API_KEY` and `LIVEKIT_*` | the video interview (run `make interview` as well) |

## What is real, what is invented

| Real: code that runs | Invented: demo data |
| --- | --- |
| The forecast and the cost of each way, worked out in [`auswertung_rechnen.py`](server/slices/auswertung_rechnen.py) | The company Flinkbox, its orders and its staff |
| Decisions, and the right to decide alone | All people, their replies and the sample interviews |
| The search team, with Grok and web search when the keys are there | Prices and success rates per channel: our estimates |
| The video interviewer on Mazed's Percept-1 and LiveKit, when the keys are there | Search results without keys, and everything the **Demo** buttons play |

Messages to people stay drafts. E-mail leaves only with a mail server connected and a human's yes, or the right to send that a human gave.

## Inside

![One server and one store: the web app and other agents reach it over REST and MCP; Grok, Olostep, LiveKit and Mazed need keys](docs/flow/architecture.svg)

Python and FastAPI, SQLite, React. Grok is the model behind the agents, called in [`suche_brain.py`](server/slices/suche_brain.py), [`suche_sourcing.py`](server/slices/suche_sourcing.py), [`management.py`](server/slices/management.py) and [`auswertung.py`](server/slices/auswertung.py).
Each agent's job description is a text file in [`data/agents`](data/agents). Code comments are partly in German.

Built in one day at the Grok Build Hackathon Vienna, December 18, 2026.
