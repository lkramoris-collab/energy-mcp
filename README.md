# Energy Company MCP — Demo Project

A self-contained demo of the **Model Context Protocol (MCP)**, built around a
fictional energy company. It shows all three MCP primitives in one server:

- **Tools** — active functions a client calls to do things (query data, run a campaign)
- **Resources** — passive read-only data items a client can browse and fetch (customer profiles, tariffs, reports)
- **Prompt Templates** — predefined, parameterised conversation starters that an LLM client can discover and use to kick off structured tasks

Any **client** — a script, an interactive console, or an LLM — can connect,
discover all three primitive types, and drive them through one consistent interface.

The demo runs entirely on a local machine. No cloud accounts, no API keys,
no internet access required. A marketing campaign at the end shows the whole
pipeline — segment customers → draft messages → push to Salesforce Marketing
Cloud — with the Salesforce step faithfully **mocked** so nothing is ever
actually sent.

---

## What MCP is (in one paragraph)

MCP is a standard way to expose **tools** (functions), **resources** (data),
and **prompts** to an LLM or any other client. You build a server once; any
MCP-compatible client can connect to it, ask what tools exist (**discovery**),
and call them — without hard-coding anything about your systems in advance.
Think of it as "USB-C for AI tools": one connector, many devices. The value
for a team is that you wrap your real systems (database, CRM, messaging) as
MCP tools **once**, and then any automation or AI assistant can use them, with
all the guardrails living in the server where they belong.

---

## The pieces, and how real each one is

| Stage | File / tool | Status |
|-------|-------------|--------|
| Database + schema | `schema.py`, `seed.py` | **Real** (synthetic data) |
| Data tools (browse, search, summarise) | `server.py` | **Real** |
| Guarded free-form SQL | `run_query` | **Real**, read-only with guardrails |
| Customer segmentation | `segment_high_consumption` | **Real** SQL |
| Email / WhatsApp copy | `draft_message` | **Template** (LLM-ready slot) |
| Salesforce Marketing Cloud send | `enqueue_to_sfmc` | **Faithful mock** (no network) |

The honest framing for any audience: the **plumbing is real**, the **brain**
(message generation) is a template standing in for an LLM, and the **external
send** is a mock shaped exactly like the real Salesforce API.

---

## Files

- **`schema.py`** — creates `energy.db` and its 5 tables.
- **`seed.py`** — fills the database with realistic sample data.
- **`server.py`** — the MCP server. Exposes all the tools.
- **`campaign.py`** — segmentation, message templates, and the SFMC mock.
- **`test_tools.py`** — calls every tool *directly* (no protocol) to verify logic.
- **`client.py`** — a scripted MCP client: launches the server, discovers tools, calls them.
- **`interactive_client.py`** — type a request, keyword routing picks a tool and runs it.
- **`app.py`** — a Flask web UI backed by a real MCP client (the step-by-step demo).
- **`index.html`** — the single-page UI served by `app.py`.
- **`energy.db`** — the SQLite database (created by `schema.py`; not tracked in Git).

---

## Data model

Five tables telling the story of an energy utility:

- **customers** — id, name, address, account_type (residential/commercial), join_date, email, phone
- **meters** — id, customer_id, meter_type (electricity/gas), install_date, location
- **readings** — id, meter_id, reading_date, value_kwh
- **tariffs** — id, name, rate_per_kwh, standing_charge, valid_from
- **invoices** — id, customer_id, period_start, period_end, amount_eur, status (paid/unpaid)

Customers have meters; meters produce readings; readings plus tariffs drive
invoices. Money is in euros (€), consumption in kWh.

---

## MCP primitives exposed by the server

### Tools — active, perform actions or queries

**Data tools**
- `list_customers(account_type)` — browse customers, optionally filtered.
- `get_customer(customer_id)` — full detail for one customer, including meters.
- `get_readings(meter_id, start_date, end_date)` — readings, optionally by date range.
- `consumption_summary(customer_id)` — total/average usage, split by electricity/gas.
- `unpaid_invoices(min_amount)` — outstanding bills above a threshold.
- `run_query(sql)` — **read-only** free-form SQL. Rejects anything that isn't a
  single `SELECT`; this is the server acting as the safety layer between an
  untrusted caller and the database.
- `get_consents(customer_id)` — channel opt-in flags for one customer.
- `segment_by_consent(channel)` — customers who have opted in to a given channel.

**Campaign tools**
- `segment_high_consumption(threshold_kwh)` — customers whose average electricity
  reading exceeds a threshold (the efficiency-offer target list).
- `draft_message(customer_id)` — personalised email + WhatsApp copy for one customer.
- `run_efficiency_campaign(threshold_kwh, confirm)` — the full pipeline: segment,
  draft, and enqueue to the SFMC journey. With `confirm=false` it does a **dry run**
  (drafts only, nothing enqueued) — a guardrail against accidental mass-sends.

### Resources — passive, read-only data a client can browse and fetch

Resources are a distinct MCP primitive from tools. A tool *does* something; a
resource *is* something — a named data item with a stable URI that clients can
list and read, like a file in a filesystem. Resources are ideal for reference data
that callers want to inspect or cache without triggering side effects.

- `energy://customers/{id}` *(parametrised template)* — full customer profile as
  JSON, including their meters. Replace `{id}` with a numeric customer id.
- `energy://tariffs` — current tariff catalogue (all pricing plans with rates and
  standing charges). Read once, cache; it doesn't change at runtime.
- `energy://report/unpaid` — live snapshot of all unpaid invoices, sorted by amount
  descending. Re-fetched on every read, suitable for a monitoring dashboard.

### Prompt Templates — predefined conversation starters with parameters

Prompt templates are the third MCP primitive. They are reusable, parameterised
prompts that an MCP client can discover and surface to the user (typically as a
small form). When the user fills in the parameters and submits, the template fetches
live data from the database, builds a rich, data-filled prompt, and injects it into
the LLM's context — turning what would be a copy-paste task into a single click.

- `efficiency_campaign_brief(customer_id)` — briefs an LLM to plan an energy-efficiency
  campaign for one customer. Embeds live consumption data in the prompt.
- `invoice_chaser(invoice_id)` — asks an LLM to draft a polite payment-reminder email
  for one unpaid invoice. Includes the customer name, amount, and billing period.
- `consumption_analysis(customer_id, start_date, end_date)` — asks an LLM to analyse
  a customer's usage trends over a date window. Embeds all raw readings in the prompt.

---

## Setup

Requires Python 3.10+. Install dependencies:

```bash
pip install -r requirements.txt      # on Windows:  py -m pip install -r requirements.txt
```

(`mcp` is needed for everything; `flask` is only needed for the web UI in step 5.)

Build the database:

```bash
py schema.py           # creates energy.db with 5 tables
py seed.py             # fills it with sample data
```

---

## How to run it

**1. Verify the tool logic (no protocol involved):**
```bash
py test_tools.py
```
Calls every data tool directly and prints results. Good first sanity check.

**2. Drive the server over the real MCP protocol (scripted):**
```bash
py client.py
```
Launches `server.py` as a subprocess, performs the MCP handshake, **discovers**
the tools, and calls a sequence of them. This is MCP as a *protocol*, not just
function calls. (You do **not** run `server.py` yourself — the client launches it.)

**3. Interactive console:**
```bash
py interactive_client.py
```
Type requests like `show commercial customers`, `consumption for customer 2`,
`unpaid invoices over 1000`, or `sql: SELECT ...`. A small keyword router picks
the tool. **That router is the slot a real LLM would fill** — everything around
it (launch, discovery, call) is identical to a production setup.

**4. Run the marketing campaign:**
```bash
py -c "import server; print(server.run_efficiency_campaign(500, confirm=False))"   # dry run
py -c "import server; print(server.run_efficiency_campaign(500, confirm=True))"    # mock send
```
At threshold 500 kWh, two commercial customers are segmented, each gets a
personalised email + WhatsApp draft, and each is enqueued into the (mocked)
Salesforce journey with a unique event ID.

**5. Web UI (the visual, step-by-step demo):**
```bash
py -m pip install flask     # one-time
py app.py
```
Then open `http://127.0.0.1:5000` in your browser. Click through the three
stages — Segment → Personalize → Send. Each button click makes the Flask
backend act as a **real MCP client**: it launches `server.py`, performs the
handshake, discovers the tools, and calls the relevant one over the protocol,
then shows the result. The "tools discovered" line on the page is proof the UI
is talking to the live server, not showing canned output. (You do **not** run
`server.py` separately — `app.py` launches it per request.)

> Note: each click spins up a fresh server connection, so there's a ~1s delay
> per action. That's fine for a demo and illustrates the protocol; a production
> setup would keep one persistent session open instead.

---

## The marketing pipeline explained

The campaign is three MCP tools chained together:

1. **Segment** (`segment_high_consumption`) — *real* SQL. Finds customers whose
   average electricity reading is above the threshold.
2. **Draft** (`draft_message` / `draft_efficiency_message`) — *template*.
   Personalises name, the customer's actual usage figure, and an estimated saving.
   In a production version this function's body becomes a single LLM call; its
   inputs and outputs stay the same.
3. **Send** (`enqueue_to_sfmc`) — *faithful mock*. Builds the exact payload
   Salesforce Marketing Cloud's Journey Builder REST API expects
   (`ContactKey`, `EventDefinitionKey`, a `Data` block) and returns a response
   in SFMC's real shape (a GUID event id, `status: queued`). The commented block
   inside `campaign.py` shows exactly where the real `httpx.post` to
   `marketingcloudapis.com` would go. Going live means replacing the mock body
   with that call plus OAuth credentials — **in a controlled environment, not a
   laptop** — and nothing else changes.

Two safety touches worth noting in a demo: the **dry-run** (`confirm=false`)
prevents accidental sends, and every mock response carries a `_mock: true` flag
so a simulated send can never be mistaken for a real one.

---

## From demo to production

What would change to make this real:

- **Database** → point at the real data warehouse instead of SQLite.
- **Message drafting** → replace the template with an LLM call (the Anthropic
  API, for example). The tool's signature doesn't change.
- **Tool selection** → replace the keyword router with an LLM that reads the
  user's request plus the discovered tool list and decides which tool to call.
  This is exactly what an MCP-aware assistant does internally.
- **Salesforce send** → swap the mock body for the real REST call with OAuth,
  run from a secured server with approved credentials and network access.
- **Messaging** → wire the WhatsApp text to the WhatsApp Business API (or let
  the SFMC journey handle it).

The shape of the system — one MCP server exposing uniform tools, clients
discovering and orchestrating them, guardrails in the server — stays identical
from demo to production. That's the point of MCP.

---

## Security notes

- `run_query` is read-only by keyword-blocking. Good for a demo; for production,
  open the SQLite connection in read-only mode (or use a read-only DB role) for
  a guarantee that doesn't depend on keyword filtering.
- No secrets live in this project. When real SFMC/API credentials are added,
  they belong in environment variables or a secrets manager, never in code.
- The SFMC step is mocked precisely so this can run on a locked-down machine
  without sending anything or needing network access.
