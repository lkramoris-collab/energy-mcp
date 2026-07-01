"""
server.py — Energy company MCP server.

Exposes nine tools over MCP:

  Data tools
    - list_customers        : browse customers, optionally filtered by account type
    - get_customer          : full detail for one customer, including their meters
    - get_readings          : meter readings (kWh), optionally by date range
    - consumption_summary   : total/average usage, split by electricity/gas
    - unpaid_invoices       : outstanding bills above a threshold
    - run_query             : guarded, read-only free-form SQL

  Campaign tools
    - segment_high_consumption : high-consumption customers (efficiency targets)
    - draft_message            : personalised email + WhatsApp copy for one customer
    - run_efficiency_campaign  : full pipeline — segment, draft, enqueue to SFMC (mock)

Run it directly to check it starts:  py server.py
(It will wait silently for a client — that's correct. Ctrl+C to stop.)
"""

import sqlite3
import json
from mcp.server.fastmcp import FastMCP
import campaign

# The server's name — clients show this to identify it
mcp = FastMCP("energy-company")

DB = "energy.db"


def query(sql, params=()):
    """Helper: run a SELECT and return rows as a list of dicts."""
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row          # lets us access columns by name
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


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

    lines = [f"#{r['id']} — {r['name']} ({r['account_type']}) — {r['address']}" for r in rows]
    return "\n".join(lines)


@mcp.tool()
def get_customer(customer_id: int) -> str:
    """
    Get full detail for one customer, including their meters.

    customer_id: the numeric id of the customer.
    """
    customers = query("SELECT * FROM customers WHERE id = ?", (customer_id,))
    if not customers:
        return f"No customer with id {customer_id}."
    c = customers[0]

    meters = query("SELECT * FROM meters WHERE customer_id = ?", (customer_id,))

    out = [
        f"Customer #{c['id']}: {c['name']}",
        f"  Type:    {c['account_type']}",
        f"  Address: {c['address']}",
        f"  Joined:  {c['join_date']}",
        f"  Meters:  {len(meters)}",
    ]
    for m in meters:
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

    # --- Guardrails: the server is the safety layer ---
    # 1. Must start with SELECT
    if not lowered.startswith("select"):
        return "Rejected: only SELECT queries are allowed."

    # 2. Block any keyword that could modify data or schema
    forbidden = ["insert", "update", "delete", "drop", "alter",
                 "create", "replace", "attach", "pragma"]
    for word in forbidden:
        if word in lowered.split():        # whole-word match
            return f"Rejected: the keyword '{word}' is not allowed."

    # 3. Only one statement (no chaining with ';')
    if ";" in cleaned:
        return "Rejected: only a single statement is allowed."

    # --- Run it, with a safety limit on rows returned ---
    try:
        conn = sqlite3.connect(DB)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(cleaned).fetchmany(50)   # cap at 50 rows
        conn.close()
    except sqlite3.Error as e:
        return f"SQL error: {e}"

    if not rows:
        return "Query ran successfully but returned no rows."

    # Format as a simple text table
    headers = rows[0].keys()
    out = [" | ".join(headers)]
    out.append("-" * len(out[0]))
    for r in rows:
        out.append(" | ".join(str(r[h]) for h in headers))
    return "\n".join(out)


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
    # Start the server speaking MCP over stdio (standard input/output)
    mcp.run(transport="stdio")
