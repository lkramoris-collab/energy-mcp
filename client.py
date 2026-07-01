"""
client.py — A real MCP client for the energy server.

Unlike test_tools.py (which imported the functions directly), THIS talks to
the server over the actual MCP protocol:
  1. It launches server.py as a subprocess.
  2. It performs the MCP handshake (initialize).
  3. It asks the server what tools exist (discovery).
  4. It calls tools by name and reads the results.

Run with the server STOPPED:  py client.py
(The client starts the server itself — you don't run server.py separately.)
"""

import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    # Tell the client HOW to launch the server: run "py server.py"
    server_params = StdioServerParameters(
        command="py",              # on Windows; use "python" on Mac/Linux
        args=["server.py"],
    )

    # stdio_client launches the server and gives us read/write channels
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:

            # 1. Handshake — both sides agree on protocol version
            await session.initialize()
            print("Connected to the server.\n")

            # 2. Discovery — ask what tools the server offers
            tools = await session.list_tools()
            print("Tools the server exposes:")
            for t in tools.tools:
                # first line of each tool's description
                summary = (t.description or "").strip().split("\n")[0]
                print(f"  - {t.name}: {summary}")
            print()

            # 3. Call tools by name, passing arguments as a dict.
            #    Each result comes back as content; we read the text part.

            async def call(name, args):
                result = await session.call_tool(name, args)
                text = result.content[0].text
                print(f">>> {name}({args})")
                print(text)
                print()

            await call("list_customers", {"account_type": "commercial"})
            await call("get_customer", {"customer_id": 4})
            await call("consumption_summary", {"customer_id": 4})
            await call("unpaid_invoices", {"min_amount": 1000})

            # The power tool — Claude-style free-form (read-only) SQL
            await call("run_query", {
                "sql": "SELECT name, account_type FROM customers WHERE join_date < '2022-01-01'"
            })

            # Show a guardrail rejecting a dangerous query
            await call("run_query", {"sql": "DELETE FROM customers"})

            print("Done — the client drove the server entirely over MCP.")


if __name__ == "__main__":
    asyncio.run(main())