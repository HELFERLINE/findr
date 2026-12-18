# Demo company: Flinkbox

Everything you can give Findr during onboarding, as a worked example. Flinkbox is a made-up food delivery company in Singapore, Vienna and Linz. No example data is hard-coded in the server: the slices read these files through `server/demo_assets.py`.

In the setup wizard (`#/welcome`) each field has a **Use example** button. It fills in the value from `GET /api/demo/examples`, and Findr then works with it end to end over the real protocols (HTTP, SQLite, CSV, MCP, IMAP/SMTP), just pointed at this folder or at a local sandbox instead of a real company.

| Asset | Served at | Onboarding field | What it is |
| --- | --- | --- | --- |
| `company-website/` | `/demo-company/` | Company → Website | The Flinkbox website: start, about, cities, careers with pay and benefits, FAQ, imprint. Findr reads it like any other site. |
| `company.sqlite` | `sqlite:///…/demo/company.sqlite` | Connect data → Database (also `POST /api/suche/connect/demo`, partner scan) | 26 weeks of orders, shifts, riders (120), applications, ratings, restaurants and weather. Read-only. Rebuild with `python demo/make.py` (fixed seed). |
| `sheet.csv` | `/demo/sheet.csv` | Connect data → Sheet or CSV | Shifts needed vs. filled per city and week, the planning sheet. Built from `company.sqlite` with `python demo/make_sheet.py`. |
| `staff.csv` | `/demo/staff.csv` | Staff list (`POST /api/suche/staff/demo`, staff check) | Current and former Flinkbox riders, written by `make.py`. |
| `inbox/*.eml` | `/demo/inbox.json` (parsed) | Connect data → E-mail (the mailroom demo) | Six mails to `jobs@flinkbox.example`: two applications (one with CV), an interview reply, a pay question, a newsletter reply, phishing. `POST /api/suche/email/demo` feeds them to the mailroom. |
| local mail sandbox | `/demo/mail`, SMTP on `localhost:2525` | Connect data → E-mail | `server/slices/demo_sandbox.py`: Findr sends real SMTP there, the applicant mailbox replies to the inbound webhook. |
| `talents.json` | `/demo/talents.json` | Talent memory (`demo=true`) | 20 invented past applicants and leavers. |
| local Slack sandbox | `/demo/slack` | Connect data → Slack | Webhook URL from `GET /api/demo/examples` (`slack_webhook_url`), also in `demo_sandbox.py`. |
| Findr's own MCP server | `/mcp/suche/` | Connect data → MCP server | Our search tools, so another agent's view of Findr can be tested. |

`cases/` holds the search fixtures for the other industries, used by `suche_fixtures.pick(region, role)` when no keys are set:

| File | Used by |
| --- | --- |
| `demo_firma_<case>.csv` | `POST /api/suche/import/demo`: weekly jobs vs. available staff per case |
| `<case>.json` | Sourcing without keys: candidates, competitors, signals per case |

Cases: Food-Rider Singapore (default), PV installer Singapore, Food-Rider Vienna, paramedic Vienna, delivery driver Waldviertel.

`GET /api/demo/examples` = `demo_assets.examples()` (the files here) plus the sandbox values from `demo_sandbox.examples()` (SMTP port via `DEMO_SMTP_PORT`, off with `DEMO_SANDBOX=0`).
