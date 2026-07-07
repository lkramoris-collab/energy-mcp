"""
server.py — Energy company MCP server.

Demonstrates all three MCP primitives:

  TOOLS  (active — do things)
    Data tools
      - list_customers           : browse customers, optionally filtered by account type
      - get_customer             : full detail for one customer, including their meters
      - get_readings             : meter readings (kWh), optionally by date range
      - consumption_summary      : total/average usage, split by electricity/gas
      - unpaid_invoices          : outstanding bills above a threshold
      - run_query                : guarded, read-only free-form SQL
      - get_consents             : channel opt-in flags for one customer
      - segment_by_consent       : customers who have opted in to a given channel

    Campaign tools
      - segment_high_consumption : high-consumption customers (efficiency targets)
      - draft_message            : personalised email + WhatsApp copy for one customer
      - run_efficiency_campaign  : full pipeline — segment, draft, enqueue to SFMC (mock)

  RESOURCES  (passive — read-only data that clients can browse and fetch)
      - energy://customers/{id}  : full customer profile as JSON
      - energy://tariffs         : current tariff catalogue as JSON
      - energy://report/unpaid   : live unpaid-invoices snapshot as JSON

  PROMPT TEMPLATES  (conversation starters — predefined prompts with parameters)
      - efficiency_campaign_brief  : brief an LLM to plan a campaign for one customer
      - invoice_chaser             : ask an LLM to draft a payment-reminder message
      - consumption_analysis       : ask an LLM to analyse a customer's usage trends

Run it directly to check it starts:  py server.py
(It will wait silently for a client — that's correct. Ctrl+C to stop.)
"""

import json
import sqlite3

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.prompts.base import UserMessage

import campaign

# The server's name — clients show this to identify it
mcp = FastMCP("energy-company")

DB = "energy.db"


# ─────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────

def query(sql, params=()):
    """Run a SELECT and return rows as a list of dicts."""
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _customer_dict(customer_id: int) -> dict | None:
    """Return a customer + their meters as a dict, or None if not found."""
    customers = query("SELECT * FROM customers WHERE id = ?", (customer_id,))
    if not customers:
        return None
    c = dict(customers[0])
    c["meters"] = query("SELECT * FROM meters WHERE customer_id = ?", (customer_id,))
    return c


# ─────────────────────────────────────────────────────────────
# RESOURCES — passive, read-only data the client can browse
# ─────────────────────────────────────────────────────────────

@mcp.resource(
    "energy://customers/{customer_id}",
    name="customer-profile",
    description="Full customer profile (personal details + meters) as JSON. "
                "URI: energy://customers/{id}",
    mime_type="application/json",
)
def resource_customer(customer_id: str) -> str:
    """
    Expose one customer's record as a browsable MCP resource.

    MCP CONCEPT — RESOURCE:
        Unlike a tool (which performs an action and returns a result), a resource
        is a named data item that clients can list and read directly, similar to
        a file in a filesystem or a row in a database exposed over HTTP.
        The URI scheme  energy://customers/{id}  is the stable address for the data.

    Returns JSON so clients can parse it structurally, not just display it.
    """
    c = _customer_dict(int(customer_id))
    if not c:
        return json.dumps({"error": f"No customer with id {customer_id}"})
    return json.dumps(c, indent=2)


@mcp.resource(
    "energy://tariffs",
    name="tariff-catalogue",
    description="Current tariff catalogue — all pricing plans with rates and standing charges.",
    mime_type="application/json",
)
def resource_tariffs() -> str:
    """
    Expose the full tariff catalogue as a read-only resource.

    MCP CONCEPT — RESOURCE (static list):
        Tariffs don't change at runtime, making them a natural resource rather than
        a tool. Clients that need to display or reason about pricing can read this
        resource once and cache it, rather than calling a tool every time.
    """
    rows = query("SELECT * FROM tariffs ORDER BY valid_from")
    return json.dumps(rows, indent=2)


@mcp.resource(
    "energy://report/unpaid",
    name="unpaid-invoices-report",
    description="Live snapshot of all unpaid invoices, sorted by amount descending.",
    mime_type="application/json",
)
def resource_unpaid_report() -> str:
    """
    Expose the unpaid-invoices report as a resource (live data, re-read on each fetch).

    MCP CONCEPT — RESOURCE (dynamic / live):
        Resources can be dynamic — re-fetched on demand — not just static files.
        This resource returns a fresh snapshot every time a client reads it,
        making it suitable for a dashboard widget or monitoring tool.
    """
    rows = query(
        """
        SELECT i.id, i.customer_id, c.name, i.amount_eur,
               i.period_start, i.period_end, i.status
        FROM invoices i
        JOIN customers c ON c.id = i.customer_id
        WHERE i.status = 'unpaid'
        ORDER BY i.amount_eur DESC
        """
    )
    total = sum(r["amount_eur"] for r in rows)
    return json.dumps({"total_outstanding_eur": round(total, 2), "invoices": rows}, indent=2)


# ─────────────────────────────────────────────────────────────
# PROMPT TEMPLATES — predefined conversation starters
# ─────────────────────────────────────────────────────────────

@mcp.prompt(
    name="efficiency_campaign_brief",
    description="Brief an LLM to plan an energy-efficiency campaign for a specific customer. "
                "Fetches live consumption data and embeds it in the prompt.",
)
def prompt_efficiency_brief(customer_id: str) -> list[UserMessage]:
    """
    Generate a filled-in campaign-brief prompt for one customer.

    MCP CONCEPT — PROMPT TEMPLATE:
        A prompt template is a reusable conversation starter that an MCP client can
        discover, parameterise, and inject into a chat. Unlike a tool (which returns
        data), a prompt template returns a list of messages that seed the LLM's
        context — giving it everything it needs to start a structured task without
        the human having to copy/paste background information.

        Parameters surface in the MCP client's UI as a small form; the user fills
        them in and the client constructs the messages automatically.

    customer_id: numeric id of the customer to build the brief for.
    """
    cid = int(customer_id)
    c = _customer_dict(cid)
    if not c:
        return [UserMessage(f"No customer found with id {customer_id}.")]

    # Pull live consumption data to embed in the prompt
    summary = query(
        """
        SELECT m.meter_type,
               ROUND(AVG(r.value_kwh), 1) AS avg_kwh,
               ROUND(SUM(r.value_kwh), 1) AS total_kwh,
               COUNT(r.id)                 AS n_readings
        FROM meters m
        JOIN readings r ON r.meter_id = m.id
        WHERE m.customer_id = ?
        GROUP BY m.meter_type
        """,
        (cid,),
    )

    summary_text = "\n".join(
        f"  - {s['meter_type']}: avg {s['avg_kwh']} kWh/reading, "
        f"total {s['total_kwh']} kWh across {s['n_readings']} readings"
        for s in summary
    ) or "  (no consumption data available)"

    prompt_text = f"""
You are an energy company campaign strategist. A customer needs an energy-efficiency outreach plan.

CUSTOMER PROFILE
  Name:         {c['name']}
  Account type: {c['account_type']}
  Address:      {c['address']}
  Email:        {c['email']}
  Phone:        {c['phone']}
  Customer since: {c['join_date']}

CONSUMPTION DATA
{summary_text}

YOUR TASK
1. Summarise this customer's energy usage in plain language.
2. Identify the top two efficiency improvements they could make.
3. Draft a short (3–4 sentence) outreach email subject line and opening paragraph.
4. Suggest one follow-up action if they don't respond within 7 days.

Keep the tone helpful and non-pushy. Use the customer's name.
""".strip()

    return [UserMessage(prompt_text)]


@mcp.prompt(
    name="invoice_chaser",
    description="Ask an LLM to draft a payment-reminder message for a specific unpaid invoice.",
)
def prompt_invoice_chaser(invoice_id: str) -> list[UserMessage]:
    """
    Generate a filled-in payment-chaser prompt for one invoice.

    MCP CONCEPT — PROMPT TEMPLATE with live data injection:
        The template fetches the invoice and customer from the database at call time,
        so the LLM receives accurate figures (amount, due period, customer name)
        without the user having to look them up manually.

    invoice_id: numeric id of the unpaid invoice.
    """
    rows = query(
        """
        SELECT i.id, i.amount_eur, i.period_start, i.period_end, i.status,
               c.name, c.email, c.account_type
        FROM invoices i
        JOIN customers c ON c.id = i.customer_id
        WHERE i.id = ?
        """,
        (int(invoice_id),),
    )
    if not rows:
        return [UserMessage(f"No invoice found with id {invoice_id}.")]

    inv = rows[0]

    prompt_text = f"""
You are a polite but firm accounts-receivable specialist for an energy company.

INVOICE DETAILS
  Invoice #:    {inv['id']}
  Customer:     {inv['name']} ({inv['account_type']})
  Email:        {inv['email']}
  Amount due:   €{inv['amount_eur']:.2f}
  Period:       {inv['period_start']} to {inv['period_end']}
  Status:       {inv['status']}

YOUR TASK
Draft a short payment-reminder email to {inv['name']}.
- Subject line: clear, direct, includes the amount
- Opening: acknowledge they may have already paid (give benefit of the doubt)
- Middle: state the amount (€{inv['amount_eur']:.2f}) and the billing period
- Closing: provide a clear call to action (pay online / call us / reply to this email)
- Tone: professional and courteous — never aggressive

Keep it under 150 words.
""".strip()

    return [UserMessage(prompt_text)]


@mcp.prompt(
    name="consumption_analysis",
    description="Ask an LLM to analyse energy consumption trends for a customer "
                "across a date range.",
)
def prompt_consumption_analysis(
    customer_id: str,
    start_date: str = "2024-01-01",
    end_date: str = "2024-12-31",
) -> list[UserMessage]:
    """
    Generate a consumption-analysis prompt with embedded readings data.

    MCP CONCEPT — PROMPT TEMPLATE with multiple parameters:
        Prompt templates can expose multiple parameters (here: customer_id, start_date,
        end_date). The MCP client renders these as a small form. When submitted, the
        template fetches the relevant data and builds a rich, data-filled prompt —
        turning what would be a manual copy-paste task into a single click.

    customer_id: numeric id of the customer.
    start_date:  analysis window start (YYYY-MM-DD). Default: 2024-01-01.
    end_date:    analysis window end   (YYYY-MM-DD). Default: 2024-12-31.
    """
    cid = int(customer_id)
    c = _customer_dict(cid)
    if not c:
        return [UserMessage(f"No customer found with id {customer_id}.")]

    readings = query(
        """
        SELECT m.meter_type, r.reading_date, r.value_kwh
        FROM readings r
        JOIN meters m ON m.id = r.meter_id
        WHERE m.customer_id = ?
          AND r.reading_date >= ?
          AND r.reading_date <= ?
        ORDER BY m.meter_type, r.reading_date
        """,
        (cid, start_date, end_date),
    )

    if readings:
        readings_text = "\n".join(
            f"  {r['reading_date']} | {r['meter_type']:13} | {r['value_kwh']:8.1f} kWh"
            for r in readings
        )
    else:
        readings_text = "  (no readings in this date range)"

    prompt_text = f"""
You are an energy data analyst. Analyse the following consumption data and provide insights.

CUSTOMER
  Name:         {c['name']}
  Account type: {c['account_type']}
  Address:      {c['address']}

ANALYSIS WINDOW
  From: {start_date}
  To:   {end_date}

RAW READINGS
  Date       | Meter type    |      Usage
  -----------|---------------|----------
{readings_text}

YOUR TASK
1. Identify any notable trends (seasonal spikes, consistent high usage, anomalies).
2. Compare electricity vs gas usage if both are present.
3. Calculate the highest and lowest monthly averages and name the months.
4. Give two actionable recommendations based on the pattern you see.

Be concise. Use bullet points for recommendations. Show any key numbers.
""".strip()

    return [UserMessage(prompt_text)]


# ─────────────────────────────────────────────────────────────
# TOOLS — active, perform actions or queries
# ─────────────────────────────────────────────────────────────

@mcp.tool()
def list_customers(account_type: str = "") -> str:
    """
    List energy customers.

    account_type: optional filter — 'residential' or 'commercial'.
                  Leave empty to list everyone.
    """
    if account_type:
        rows = query(
            "SELECT id, name, account_type, address FROM customers WHERE account_type = ?",
            (account_type,),
        )
    else:
        rows = query("SELECT id, name, account_type, address FROM customers")

    if not rows:
        return "No customers found."

    lines = [f"#{r['id']} {r['name']} — {r['account_type']} — {r['address']}" for r in rows]
    return "\n".join(lines)


@mcp.tool()
def get_customer(customer_id: int) -> str:
    """
    Get full detail for one customer, including their meters.

    customer_id: the numeric id of the customer.
    """
    c = _customer_dict(customer_id)
    if not c:
        return f"No customer with id {customer_id}."

    out = [
        f"Customer #{c['id']}: {c['name']}",
        f"  Type:    {c['account_type']}",
        f"  Address: {c['address']}",
        f"  Email:   {c['email']}",
        f"  Phone:   {c['phone']}",
        f"  Joined:  {c['join_date']}",
        f"  Meters:  {len(c['meters'])}",
    ]
    for m in c["meters"]:
        out.append(f"    - Meter #{m['id']}: {m['meter_type']} in {m['location']}")
    return "\n".join(out)


@mcp.tool()
def get_readings(meter_id: int, start_date: str = "", end_date: str = "") -> str:
    """
    Get meter readings (in kWh), optionally within a date range.

    meter_id:   the numeric id of the meter.
    start_date: optional 'YYYY-MM-DD' lower bound (inclusive).
    end_date:   optional 'YYYY-MM-DD' upper bound (inclusive).
    """
    sql = "SELECT reading_date, value_kwh FROM readings WHERE meter_id = ?"
    params = [meter_id]
    if start_date:
        sql += " AND reading_date >= ?"
        params.append(start_date)
    if end_date:
        sql += " AND reading_date <= ?"
        params.append(end_date)
    sql += " ORDER BY reading_date"

    rows = query(sql, tuple(params))
    if not rows:
        return f"No readings for meter {meter_id} in that range."

    lines = [f"{r['reading_date']}: {r['value_kwh']} kWh" for r in rows]
    return f"Readings for meter #{meter_id}:\n" + "\n".join(lines)


@mcp.tool()
def consumption_summary(customer_id: int) -> str:
    """
    Summarise a customer's total and average energy consumption (kWh),
    broken down by meter type (electricity / gas).

    customer_id: the numeric id of the customer.
    """
    rows = query(
        """
        SELECT m.meter_type,
               COUNT(r.id)      AS n_readings,
               SUM(r.value_kwh) AS total_kwh,
               AVG(r.value_kwh) AS avg_kwh
        FROM meters m
        JOIN readings r ON r.meter_id = m.id
        WHERE m.customer_id = ?
        GROUP BY m.meter_type
        """,
        (customer_id,),
    )
    if not rows:
        return f"No consumption data for customer {customer_id}."

    out = [f"Consumption summary for customer #{customer_id}:"]
    for r in rows:
        out.append(
            f"  {r['meter_type']}: total {r['total_kwh']:.1f} kWh "
            f"over {r['n_readings']} readings (avg {r['avg_kwh']:.1f} kWh)"
        )
    return "\n".join(out)


@mcp.tool()
def unpaid_invoices(min_amount: float = 0.0) -> str:
    """
    List all unpaid invoices, optionally only those above a minimum amount.

    min_amount: optional euro threshold; only invoices at or above it are shown.
    """
    rows = query(
        """
        SELECT i.id, i.amount_eur, i.period_start, i.period_end, c.name
        FROM invoices i
        JOIN customers c ON c.id = i.customer_id
        WHERE i.status = 'unpaid' AND i.amount_eur >= ?
        ORDER BY i.amount_eur DESC
        """,
        (min_amount,),
    )
    if not rows:
        return "No matching unpaid invoices."

    total = sum(r["amount_eur"] for r in rows)
    lines = [
        f"Invoice #{r['id']} — {r['name']} — €{r['amount_eur']:.2f} "
        f"({r['period_start']} to {r['period_end']})"
        for r in rows
    ]
    return "\n".join(lines) + f"\n\nTotal outstanding: €{total:.2f}"


@mcp.tool()
def run_query(sql: str) -> str:
    """
    Run a READ-ONLY SQL query against the energy database and return the rows.

    Use this for questions the other tools don't cover. Only SELECT queries
    are allowed — anything that would modify data is rejected.

    Tables available:
      customers(id, name, address, account_type, join_date, email, phone)
      meters(id, customer_id, meter_type, install_date, location)
      readings(id, meter_id, reading_date, value_kwh)
      tariffs(id, name, rate_per_kwh, standing_charge, valid_from)
      invoices(id, customer_id, period_start, period_end, amount_eur, status)

    sql: a single SELECT statement.
    """
    cleaned = sql.strip().rstrip(";").strip()
    lowered = cleaned.lower()

    if not lowered.startswith("select"):
        return "Rejected: only SELECT queries are allowed."

    forbidden = ["insert", "update", "delete", "drop", "alter",
                 "create", "replace", "attach", "pragma"]
    for word in forbidden:
        if word in lowered.split():
            return f"Rejected: the keyword '{word}' is not allowed."

    if ";" in cleaned:
        return "Rejected: only a single statement is allowed."

    try:
        conn = sqlite3.connect(DB)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(cleaned).fetchmany(50)
        conn.close()
    except sqlite3.Error as e:
        return f"SQL error: {e}"

    if not rows:
        return "Query ran successfully but returned no rows."

    headers = rows[0].keys()
    out = [" | ".join(headers)]
    out.append("-" * len(out[0]))
    for r in rows:
        out.append(" | ".join(str(r[h]) for h in headers))
    return "\n".join(out)


@mcp.tool()
def get_consents(customer_id: int) -> str:
    """
    Get the channel consent flags for one customer.

    Returns which marketing channels (email, sms_rcs, whatsapp, push, inbox, inapp)
    the customer has opted in to.

    customer_id: the numeric id of the customer.
    """
    rows = query(
        "SELECT channel, opted_in, updated_at FROM consents WHERE customer_id = ? ORDER BY channel",
        (customer_id,),
    )
    if not rows:
        return f"No consent records for customer {customer_id}."

    lines = [f"  {r['channel']:12} {'✓ opted in' if r['opted_in'] else '✗ opted out'}  (updated {r['updated_at']})"
             for r in rows]
    return f"Consents for customer #{customer_id}:\n" + "\n".join(lines)


@mcp.tool()
def segment_by_consent(channel: str) -> str:
    """
    Find customers who have opted in to a specific marketing channel.

    channel: one of email, sms_rcs, whatsapp, push, inbox, inapp.
    """
    rows = query(
        """
        SELECT c.id, c.name, c.account_type
        FROM customers c
        JOIN consents con ON con.customer_id = c.id
        WHERE con.channel = ? AND con.opted_in = 1
        ORDER BY c.id
        """,
        (channel,),
    )
    if not rows:
        return f"No customers opted in to '{channel}'."

    lines = [f"#{r['id']} {r['name']} ({r['account_type']})" for r in rows]
    return f"{len(rows)} customer(s) opted in to {channel}:\n" + "\n".join(lines)


@mcp.tool()
def segment_high_consumption(threshold_kwh: float = 1000.0) -> str:
    """
    Find HIGH-CONSUMPTION customers: those whose average electricity reading
    exceeds threshold_kwh. These are the targets for an energy-efficiency offer.

    threshold_kwh: average-kWh cutoff (default 1000).
    """
    targets = campaign.segment_high_consumption(threshold_kwh)
    if not targets:
        return f"No customers above {threshold_kwh} kWh average."
    lines = [
        f"#{t['id']} {t['name']} — avg {t['avg_kwh']:.0f} kWh — {t['email']} / {t['phone']}"
        for t in targets
    ]
    return f"{len(targets)} high-consumption customer(s):\n" + "\n".join(lines)


@mcp.tool()
def draft_message(customer_id: int) -> str:
    """
    Draft a personalised energy-efficiency email + WhatsApp message for one
    customer. Returns both, ready to review before sending.

    customer_id: the numeric id of the customer.
    """
    rows = query(
        """
        SELECT c.id, c.name, c.email, c.phone, AVG(r.value_kwh) AS avg_kwh
        FROM customers c
        JOIN meters   m ON m.customer_id = c.id AND m.meter_type = 'electricity'
        JOIN readings r ON r.meter_id = m.id
        WHERE c.id = ?
        GROUP BY c.id
        """,
        (customer_id,),
    )
    if not rows:
        return f"No customer/usage data for id {customer_id}."
    msg = campaign.draft_efficiency_message(rows[0])
    return (
        f"--- EMAIL ---\n"
        f"Subject: {msg['email_subject']}\n\n"
        f"{msg['email_body']}\n\n"
        f"--- WHATSAPP ---\n"
        f"{msg['whatsapp']}"
    )


@mcp.tool()
def run_efficiency_campaign(threshold_kwh: float = 1000.0,
                            confirm: bool = False) -> str:
    """
    Run the full campaign: segment high-consumption customers, draft a
    personalised message for each, and enqueue them into the Salesforce
    Marketing Cloud journey (MOCKED — nothing is actually sent).

    threshold_kwh: average-kWh cutoff for who gets targeted.
    confirm:       must be True to 'send'. If False, does a dry run (drafts
                   only, nothing enqueued) — a safety check before sending.
    """
    targets = campaign.segment_high_consumption(threshold_kwh)
    if not targets:
        return f"No customers above {threshold_kwh} kWh — nothing to do."

    out = [f"Campaign: energy-efficiency offer (threshold {threshold_kwh:.0f} kWh)"]
    out.append(f"Segment size: {len(targets)} customer(s)\n")

    for t in targets:
        msg = campaign.draft_efficiency_message(t)
        if confirm:
            resp = campaign.enqueue_to_sfmc(t, msg)
            out.append(
                f"✓ {t['name']:<20} → SFMC journey '{resp['eventDefinitionKey']}' "
                f"| status={resp['status']} | id={resp['eventInstanceId'][:8]}…"
            )
        else:
            out.append(
                f"• {t['name']:<20} → would send email + WhatsApp "
                f"(dry run; pass confirm=true to enqueue)"
            )

    if confirm:
        out.append(f"\nEnqueued {len(targets)} contact(s) to SFMC (mock). "
                   f"No real messages were sent.")
    else:
        out.append(f"\nDry run complete. Re-run with confirm=true to enqueue.")
    return "\n".join(out)


if __name__ == "__main__":
    mcp.run(transport="stdio")
