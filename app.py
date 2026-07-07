"""
app.py — Web UI backed by a REAL MCP client.

Run with the server STOPPED:  py app.py
Then open the printed URL (http://127.0.0.1:5000) in your browser.

How it works:
  - Flask serves the single-page UI (index.html).
  - When you click a step, the browser calls a Flask endpoint.
  - That endpoint is a genuine MCP client: it launches server.py, performs
    the MCP handshake, discovers tools, and calls the requested tool over
    the MCP protocol — then returns the result as JSON to the page.

So the buttons in the browser drive your MCP server live, over the protocol.
Nothing is sent anywhere external — the Salesforce step is mocked in the server.
"""

import asyncio
import sys
from flask import Flask, jsonify, request, send_from_directory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

app = Flask(__name__)

# Use "py" on Windows, "python" elsewhere, to launch the server
PY = "py" if sys.platform.startswith("win") else "python"


async def _call_tool(tool_name: str, args: dict):
    """Launch the server, handshake, discover, call one tool, return its text."""
    server_params = StdioServerParameters(command=PY, args=["server.py"])
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            tool_names = [t.name for t in tools.tools]
            result = await session.call_tool(tool_name, args)
            text = result.content[0].text if result.content else ""
            return {"tools_discovered": tool_names, "result": text}


def call_tool(tool_name: str, args: dict):
    """Synchronous wrapper so Flask routes can use the async MCP client."""
    return asyncio.run(_call_tool(tool_name, args))


# ---- Routes ----

@app.route("/")
def index():
    return send_from_directory(".", "index.html")


@app.route("/api/campaigns", methods=["GET"])
def api_campaigns():
    data = call_tool("list_campaigns", {})
    return jsonify(data)


@app.route("/api/segment", methods=["POST"])
def api_segment():
    campaign_name = request.json.get("campaign", "efficiency")
    threshold = float(request.json.get("threshold", 500))
    min_total = float(request.json.get("min_total_eur", 0))
    if campaign_name == "collections":
        data = call_tool("segment_unpaid", {"min_total_eur": min_total})
    elif campaign_name == "dual_fuel":
        data = call_tool("segment_dual_fuel_upsell", {})
    else:
        data = call_tool("segment_high_consumption", {"threshold_kwh": threshold})
    return jsonify(data)


@app.route("/api/draft", methods=["POST"])
def api_draft():
    customer_id = int(request.json.get("customer_id"))
    campaign_name = request.json.get("campaign", "efficiency")
    data = call_tool("draft_message",
                     {"customer_id": customer_id, "campaign_name": campaign_name})
    return jsonify(data)


@app.route("/api/consents", methods=["POST"])
def api_consents():
    customer_id = int(request.json.get("customer_id"))
    data = call_tool("get_consents", {"customer_id": customer_id})
    return jsonify(data)


@app.route("/api/campaign", methods=["POST"])
def api_campaign():
    campaign_name = request.json.get("campaign", "efficiency")
    threshold = float(request.json.get("threshold", 500))
    min_total = float(request.json.get("min_total_eur", 0))
    confirm = bool(request.json.get("confirm", False))
    data = call_tool("run_campaign", {
        "name": campaign_name,
        "threshold_kwh": threshold,
        "min_total_eur": min_total,
        "confirm": confirm,
    })
    return jsonify(data)


if __name__ == "__main__":
    print("Energy MCP demo UI")
    print("Open http://127.0.0.1:5000 in your browser")
    print("(Each button click drives the MCP server live over the protocol.)")
    app.run(debug=False, port=5000)
