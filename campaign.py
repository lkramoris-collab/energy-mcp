"""
campaign.py — Marketing-campaign logic used by the MCP server.

Building blocks:
  1. Segmentation (real SQL): pick who to target
       - segment_high_consumption() : high electricity usage
       - segment_unpaid()           : customers with unpaid invoices
       - segment_dual_fuel_upsell() : electricity-only customers (gas cross-sell)
  2. Message drafting (templates — the slot a real LLM would fill):
       - draft_efficiency_message(), draft_payment_reminder(), draft_dual_fuel_offer()
  3. enqueue_to_sfmc() : FAITHFUL MOCK of Salesforce Marketing Cloud
  4. A campaign REGISTRY + generic run_campaign() runner that chains
     segment → draft → enqueue for any registered campaign.

The SFMC function imitates the real REST API shape so that, in production,
you'd swap its body for an actual httpx call and everything else stays the same.
Nothing here touches the network.
"""

import sqlite3
import uuid
from datetime import datetime, timezone

DB = "energy.db"

CHANNELS = ["email", "sms_rcs", "whatsapp", "push", "inbox", "inapp"]


# ---------------------------------------------------------------------------
# 0. CONSENT  (real) — which channels a customer has opted into
# ---------------------------------------------------------------------------
def consented_channels(customer_id: int):
    """Return the list of channels a customer has opted into."""
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        "SELECT channel FROM consents WHERE customer_id = ? AND opted_in = 1",
        (customer_id,),
    ).fetchall()
    conn.close()
    return [r[0] for r in rows]


def segment_by_consent(channel: str):
    """
    Return customers who have opted into a given channel.
    Targets for a channel-specific campaign (e.g. a WhatsApp broadcast).

    Returns a list of dicts: id, name, email, phone.
    """
    if channel not in CHANNELS:
        return []
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.email, c.phone
        FROM customers c
        JOIN consents co ON co.customer_id = c.id
        WHERE co.channel = ? AND co.opted_in = 1
        ORDER BY c.id
        """,
        (channel,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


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


def segment_unpaid(min_total_eur: float = 0.0):
    """
    Return customers who have at least one UNPAID invoice, with the total they
    owe. Optionally only those owing at or above min_total_eur.

    These are the targets for a collections / payment-reminder campaign.

    Returns a list of dicts: id, name, email, phone, owed_eur.
    """
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.email, c.phone,
               SUM(i.amount_eur) AS owed_eur
        FROM customers c
        JOIN invoices i ON i.customer_id = c.id
        WHERE i.status = 'unpaid'
        GROUP BY c.id
        HAVING SUM(i.amount_eur) >= ?
        ORDER BY owed_eur DESC
        """,
        (min_total_eur,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def segment_dual_fuel_upsell():
    """
    Return customers who have an electricity meter but NO gas meter — prime
    targets to cross-sell a gas plan.

    Note the query shape: this finds customers *lacking* something, using a
    NOT IN subquery, rather than customers who exceed a threshold.

    Returns a list of dicts: id, name, email, phone.
    """
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT DISTINCT c.id, c.name, c.email, c.phone
        FROM customers c
        JOIN meters m ON m.customer_id = c.id AND m.meter_type = 'electricity'
        WHERE c.id NOT IN (
            SELECT customer_id FROM meters WHERE meter_type = 'gas'
        )
        ORDER BY c.id
        """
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


def draft_payment_reminder(customer: dict):
    """
    Build a friendly payment-reminder email + WhatsApp for one customer dict
    (must contain name and owed_eur).

    Returns a dict with 'email_subject', 'email_body', 'whatsapp'.
    """
    name = customer["name"]
    owed = customer.get("owed_eur", 0)

    email_subject = f"{name}, a friendly reminder about your account balance"

    email_body = (
        f"Hello {name},\n\n"
        f"Our records show an outstanding balance of €{owed:.2f} on your "
        f"account. If you've already paid, thank you — please disregard this "
        f"message.\n\n"
        f"If not, you can settle it quickly through your online account or by "
        f"replying to arrange a payment plan. We're happy to help find an "
        f"option that works for you.\n\n"
        f"Kind regards,\n"
        f"Your Energy Team — Billing"
    )

    whatsapp = (
        f"Hi {name}, a quick reminder: your account has an open balance of "
        f"€{owed:.2f}. Already paid? Ignore this. Need to arrange payment? "
        f"Reply and we'll help. 💡"
    )

    return {
        "email_subject": email_subject,
        "email_body": email_body,
        "whatsapp": whatsapp,
    }


def draft_dual_fuel_offer(customer: dict):
    """
    Build a gas cross-sell email + WhatsApp for an electricity-only customer
    dict (must contain name).

    Returns a dict with 'email_subject', 'email_body', 'whatsapp'.
    """
    name = customer["name"]

    email_subject = f"{name}, add gas and save with a dual-fuel plan"

    email_body = (
        f"Hello {name},\n\n"
        f"You currently power your home with our electricity plan — did you "
        f"know you could add gas and manage both on a single bill?\n\n"
        f"Dual-fuel customers enjoy one simple account, one payment, and a "
        f"loyalty discount for combining services. Switching your gas to us "
        f"takes just a few minutes and there's no interruption to your supply.\n\n"
        f"Reply to this email or tap the link in our message to see your "
        f"dual-fuel quote.\n\n"
        f"Warm regards,\n"
        f"Your Energy Team"
    )

    whatsapp = (
        f"Hi {name}! 🔥 You're on our electricity plan — add gas for one bill, "
        f"one account, and a dual-fuel discount. Want your quote? Reply YES."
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
                    journey_key: str = "energy-efficiency-2024",
                    channels=("email", "whatsapp")):
    """
    Simulate injecting a contact into a Salesforce Marketing Cloud journey
    via the Journey Builder 'fire entry event' REST API — but only on the
    channels this customer has CONSENTED to.

    channels: the channels this campaign wants to use (default email + WhatsApp).
              Any the customer hasn't opted into are skipped, and if none remain
              the contact is not enqueued at all.

    Returns a response dict shaped like SFMC's real API response, plus consent
    detail. If the customer is unreachable on all requested channels, returns a
    'skipped' response with no eventInstanceId.
    """
    allowed = set(consented_channels(customer["id"]))
    requested = list(channels)
    usable = [ch for ch in requested if ch in allowed]
    skipped = [ch for ch in requested if ch not in allowed]

    # Nobody to reach — respect consent and do not enqueue.
    if not usable:
        response = {
            "status": "skipped",
            "reason": "no consent on requested channels",
            "contactKey": customer["email"],
            "requestedChannels": requested,
            "sentChannels": [],
            "skippedChannels": skipped,
            "_mock": True,
        }
        _SENT_LOG.append({"payload": None, "response": response})
        return response

    # Build the payload with ONLY the consented channels' content.
    data = {
        "FirstName": customer["name"],
        "Email": customer["email"],
        "MobilePhone": customer["phone"],
    }
    if "email" in usable:
        data["EmailSubject"] = message["email_subject"]
        data["EmailBody"] = message["email_body"]
    if "whatsapp" in usable:
        data["WhatsAppText"] = message["whatsapp"]

    # This is exactly the payload SFMC's /interaction/v1/events expects:
    payload = {
        "ContactKey": customer["email"],          # SFMC uses a unique contact key
        "EventDefinitionKey": journey_key,         # which journey to enter
        "Data": data,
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
        "sentChannels": usable,
        "skippedChannels": skipped,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "_mock": True,                             # flag so it's never mistaken for real
    }
    _SENT_LOG.append({"payload": payload, "response": response})
    return response


def get_sent_log():
    """Return everything enqueued this run (for summaries/auditing)."""
    return _SENT_LOG


# ---------------------------------------------------------------------------
# 4. CAMPAIGN REGISTRY  — ties each named campaign to its segment + drafter
# ---------------------------------------------------------------------------
# Adding a new campaign is now a one-line entry here: give it a segment
# function, a message drafter, an SFMC journey key, and a short label.
# The generic runner below works for all of them, so the server exposes one
# campaign tool instead of one per scenario.

CAMPAIGNS = {
    "efficiency": {
        "label": "Energy-efficiency offer (high electricity consumption)",
        "segment": lambda p: segment_high_consumption(p.get("threshold_kwh", 500.0)),
        "drafter": draft_efficiency_message,
        "journey_key": "energy-efficiency-2024",
        "metric": lambda c: f"avg {c.get('avg_kwh', 0):.0f} kWh",
    },
    "collections": {
        "label": "Payment reminder (customers with unpaid invoices)",
        "segment": lambda p: segment_unpaid(p.get("min_total_eur", 0.0)),
        "drafter": draft_payment_reminder,
        "journey_key": "payment-reminder-2024",
        "metric": lambda c: f"owes €{c.get('owed_eur', 0):.2f}",
    },
    "dual_fuel": {
        "label": "Dual-fuel upsell (electricity-only customers)",
        "segment": lambda p: segment_dual_fuel_upsell(),
        "drafter": draft_dual_fuel_offer,
        "journey_key": "dual-fuel-upsell-2024",
        "metric": lambda c: "electricity only",
    },
}


def run_campaign(name: str, params: dict = None, confirm: bool = False):
    """
    Generic campaign runner: segment → draft → (optionally) enqueue to SFMC.

    name:    which campaign, one of CAMPAIGNS ('efficiency', 'collections',
             'dual_fuel').
    params:  campaign-specific options, e.g. {'threshold_kwh': 500} or
             {'min_total_eur': 100}.
    confirm: False = dry run (draft only, nothing enqueued);
             True  = enqueue every target into the (mocked) SFMC journey.

    Returns a dict: label, segment (list), sent (list of SFMC responses),
    and confirmed (bool) — ready to format for a console or a UI.
    """
    params = params or {}
    if name not in CAMPAIGNS:
        raise ValueError(f"Unknown campaign '{name}'. "
                         f"Choose from: {', '.join(CAMPAIGNS)}")

    spec = CAMPAIGNS[name]
    targets = spec["segment"](params)

    sent = []
    drafts = []
    for c in targets:
        msg = spec["drafter"](c)
        drafts.append({"customer": c, "message": msg})
        if confirm:
            resp = enqueue_to_sfmc(c, msg, journey_key=spec["journey_key"])
            sent.append(resp)

    return {
        "name": name,
        "label": spec["label"],
        "journey_key": spec["journey_key"],
        "metric": spec["metric"],
        "segment": targets,
        "drafts": drafts,
        "sent": sent,
        "confirmed": confirm,
    }
