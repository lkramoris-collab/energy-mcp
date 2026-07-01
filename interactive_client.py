"""
interactive_client.py — Type a request, it picks a tool and runs it over MCP.

This is a REAL MCP client: it launches server.py, handshakes, discovers the
tools, and calls them. The only "fake" part is the routing — instead of an
LLM deciding which tool to use, simple keyword rules do. That's the slot a
real LLM would fill (see Option B).

Run with the server STOPPED:  py interactive_client.py
Type 'help' to see examples, 'quit' to exit.
"""

import asyncio
import re
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def first_int(text, default=None):
    """Pull the first whole number out of a string, if any."""
    m = re.search(r"\d+", text)
    return int(m.group()) if m else default


def first_float(text, default=0.0):
    """Pull the first number (incl. decimals) out of a string."""
    m = re.search(r"\d+(\.\d+)?", text)
    return float(m.group()) if m else default


def route(text):
    """
    Decide which tool to call based on keywords in the user's text.
    Returns (tool_name, arguments_dict) or None if nothing matches.

    THIS is the function a real LLM would replace. Everything around it
    (launching, discovery, calling) stays identical.
    """
    t = text.lower()

    # raw SQL escape hatch — checked FIRST so keywords inside the SQL
    # (like 'residential') don't accidentally match a rule below.
    if t.startswith("sql:"):
        return "run_query", {"sql": text[4:].strip()}

    # consumption / usage summary
    if "consumption" in t or "usage" in t or "summary" in t:
        return "consumption_summary", {"customer_id": first_int(t, 1)}

    # unpaid invoices / outstanding / owed
    if "unpaid" in t or "invoice" in t or "outstanding" in t or "owe" in t:
        return "unpaid_invoices", {"min_amount": first_float(t, 0.0)}

    # readings for a meter
    if "reading" in t or "meter" in t:
        return "get_readings", {"meter_id": first_int(t, 1)}

    # detail on one customer (needs a number)
    if ("customer" in t or "detail" in t) and first_int(t) is not None:
        return "get_customer", {"customer_id": first_int(t)}

    # list customers (optionally filtered)
    if "commercial" in t:
        return "list_customers", {"account_type": "commercial"}
    if "residential" in t:
        return "list_customers", {"account_type": "residential"}
    if "customer" in t or "list" in t:
        return "list_customers", {"account_type": ""}

    return None


HELP = """
Try things like:
  list all customers
  show commercial customers
  customer 4
  consumption for customer 2
  readings for meter 6
  unpaid invoices over 1000
  sql: SELECT name FROM customers WHERE account_type = 'residential'

Commands:  help   quit
"""


async def main():
    server_params = StdioServerParameters(command="py", args=["server.py"])

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("Connected. The server offers these tools:")
            for tool in tools.tools:
                print(f"  - {tool.name}")
            print(HELP)

            while True:
                try:
                    text = input("you> ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    break

                if not text:
                    continue
                if text.lower() in ("quit", "exit"):
                    break
                if text.lower() == "help":
                    print(HELP)
                    continue

                decision = route(text)
                if decision is None:
                    print("  (couldn't match that to a tool — type 'help')\n")
                    continue

                tool_name, args = decision
                print(f"  -> calling {tool_name}({args})")
                result = await session.call_tool(tool_name, args)
                print(result.content[0].text)
                print()

            print("Bye.")


if __name__ == "__main__":
    asyncio.run(main())