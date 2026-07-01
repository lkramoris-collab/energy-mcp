"""
test_tools.py — Quick verification that every server tool works.

Run with the server STOPPED (Ctrl+C first):  py test_tools.py

This imports the tool functions directly and calls them — no MCP
protocol involved yet. It's just to confirm the database logic is sound
before we wire up the real client.
"""

import server

def show(title, result):
    print("=" * 60)
    print(title)
    print("-" * 60)
    print(result)
    print()

show("list_customers() — everyone",
     server.list_customers())

show("list_customers('commercial') — filtered",
     server.list_customers("commercial"))

show("get_customer(2) — Café Mozart, should have 2 meters",
     server.get_customer(2))

show("get_customer(999) — missing, should say not found",
     server.get_customer(999))

show("get_readings(2) — all readings for meter 2",
     server.get_readings(2))

show("get_readings(2, '2024-01-01', '2024-03-01') — date range",
     server.get_readings(2, "2024-01-01", "2024-03-01"))

show("consumption_summary(2) — electricity + gas breakdown",
     server.consumption_summary(2))

show("unpaid_invoices(200) — only big ones",
     server.unpaid_invoices(200))

show("unpaid_invoices() — all unpaid",
     server.unpaid_invoices())

print("All tool calls completed without errors.")