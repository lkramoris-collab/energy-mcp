"""
campaign.py — Marketing-campaign logic used by the MCP server.

Three building blocks:
  1. segment_high_consumption()  — find customers to target (real SQL)
  2. draft_efficiency_message()  — personalised email + WhatsApp (templates)
  3. enqueue_to_sfmc()           — FAITHFUL MOCK of Salesforce Marketing Cloud

The SFMC function imitates the real REST API shape so that, in production,
you'd swap its body for an actual httpx call and everything else stays the same.
Nothing here touches the network.
"""

import sqlite3
import uuid
from datetime import datetime, timezone

DB = "energy.db"


# ---------------------------------------------------------------------------
# 1. SEGMENTATION  (real)
# ---------------------------------------------------------------------------
def segment_high_consumption(threshold_kwh: float = 1000.0):
    """
    Return customers whose AVERAGE electricity reading exceeds threshold_kwh.
    These are the high-consumption customers worth an efficiency offer.

    Returns a list of dicts: id, name, email, phone, avg_kwh.
    """
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.email, c.phone,
               AVG(r.value_kwh) AS avg_kwh
        FROM customers c
        JOIN meters   m ON m.customer_id = c.id AND m.meter_type = 'electricity'
        JOIN readings r ON r.meter_id = m.id
        GROUP BY c.id
        HAVING AVG(r.value_kwh) > ?
        ORDER BY avg_kwh DESC
        """,
        (threshold_kwh,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 2. MESSAGE DRAFTING  (templates — the slot a real LLM would fill)
# ---------------------------------------------------------------------------
def draft_efficiency_message(customer: dict):
    """
    Build a personalised efficiency-offer email + WhatsApp message for one
    customer dict (must contain name and avg_kwh).

    Returns a dict with 'email_subject', 'email_body', 'whatsapp'.
    In Option B, this function's body is replaced by an LLM call; the inputs
    and outputs stay identical.
    """
    name = customer["name"]
    avg = customer.get("avg_kwh", 0)
    # rough, illustrative savings figure
    est_saving = round(avg * 0.15 * 0.32, 2)   # 15% less usage * €0.32/kWh

    email_subject = f"{name}, cut your energy bill with a free efficiency check"

    email_body = (
        f"Hello {name},\n\n"
        f"We noticed your average electricity use is around {avg:.0f} kWh per "
        f"reading — higher than most customers on your plan. Good news: a few "
        f"simple changes could lower it.\n\n"
        f"Based on your usage, an efficiency review could save you roughly "
        f"€{est_saving:.2f} per billing period. We're offering eligible "
        f"customers a free check this month.\n\n"
        f"Reply to this email or tap the link in our message to book.\n\n"
        f"Warm regards,\n"
        f"Your Energy Team"
    )

    whatsapp = (
        f"Hi {name}! ⚡ Your electricity use is a bit high (~{avg:.0f} kWh/reading). "
        f"A free efficiency check could save you about €{est_saving:.2f} per period. "
        f"Want us to book one? Reply YES."
    )

    return {
        "email_subject": email_subject,
        "email_body": email_body,
        "whatsapp": whatsapp,
    }


# ---------------------------------------------------------------------------
# 3. SALESFORCE MARKETING CLOUD  (FAITHFUL MOCK — no network)
# ---------------------------------------------------------------------------
# A real call would POST to:
#   https://{subdomain}.rest.marketingcloudapis.com/interaction/v1/events
# with an OAuth bearer token and a body like the one we build below.
# Instead of sending it, we record it in _SENT_LOG and return a mock response.

_SENT_LOG = []   # in-memory record of everything "sent" this run


def enqueue_to_sfmc(customer: dict, message: dict,
                    journey_key: str = "energy-efficiency-2024"):
    """
    Simulate injecting a contact into a Salesforce Marketing Cloud journey
    via the Journey Builder 'fire entry event' REST API.

    Returns a response dict shaped like SFMC's real API response.
    """
    # This is exactly the payload SFMC's /interaction/v1/events expects:
    payload = {
        "ContactKey": customer["email"],          # SFMC uses a unique contact key
        "EventDefinitionKey": journey_key,         # which journey to enter
        "Data": {
            "FirstName": customer["name"],
            "Email": customer["email"],
            "MobilePhone": customer["phone"],
            "EmailSubject": message["email_subject"],
            "EmailBody": message["email_body"],
            "WhatsAppText": message["whatsapp"],
        },
    }

    # --- In production, this is where the real request would go: ---
    # token = get_oauth_token(client_id, client_secret, subdomain)
    # resp = httpx.post(
    #     f"https://{subdomain}.rest.marketingcloudapis.com/interaction/v1/events",
    #     headers={"Authorization": f"Bearer {token}"},
    #     json=payload,
    # )
    # return resp.json()
    #
    # --- Mock: build a response in SFMC's real shape instead ---
    response = {
        "eventInstanceId": str(uuid.uuid4()),      # SFMC returns a GUID
        "requestId": str(uuid.uuid4()),
        "eventDefinitionKey": journey_key,
        "contactKey": customer["email"],
        "status": "queued",                        # SFMC's accepted-but-async status
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "_mock": True,                             # flag so it's never mistaken for real
    }
    _SENT_LOG.append({"payload": payload, "response": response})
    return response


def get_sent_log():
    """Return everything enqueued this run (for summaries/auditing)."""
    return _SENT_LOG
