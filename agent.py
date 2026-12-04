"""
agent.py - a daily operations agent built with the Claude Agent SDK.

Run:   python agent.py                       (runs the daily morning briefing)
       python agent.py "Which vans can go out this afternoon?"   (ask anything)

Setup: pip install claude-agent-sdk
       export ANTHROPIC_API_KEY=sk-ant-...   (Windows: set ANTHROPIC_API_KEY=...)
"""
import asyncio
import json
import sys
from typing import Any

from claude_agent_sdk import (
    AssistantMessage, ClaudeAgentOptions, ResultMessage, ToolUseBlock,
    create_sdk_mcp_server, query, tool,
)

import ops_logic as ops


def _reply(data):
    """Every tool returns JSON text - Claude reads it like a report."""
    return {"content": [{"type": "text", "text": json.dumps(data, indent=2, default=str)}]}


# ---- TOOLS: name + description (Claude reads this to decide WHEN to use it) + inputs
@tool("check_inventory",
      "Check every SKU's stock vs reorder point. Returns status (STOCKOUT RISK / REORDER / OK), "
      "days of cover, safety stock and suggested order quantity.", {})
async def t_inventory(args: dict[str, Any]):
    return _reply(ops.check_inventory())


@tool("plan_routes",
      "Assign today's delivery orders to safe, available vehicles and optimise each route "
      "(nearest-neighbour + 2-opt). Input window: 'AM', 'PM' or 'ALL'.",
      {"type": "object",
       "properties": {"window": {"type": "string", "enum": ["AM", "PM", "ALL"]}},
       "required": []})
async def t_routes(args: dict[str, Any]):
    return _reply(ops.plan_routes(args.get("window", "ALL")))


@tool("optimise_layout",
      "ABC-slotting recommendation: which SKUs should sit nearest dispatch based on pick frequency.", {})
async def t_layout(args: dict[str, Any]):
    return _reply(ops.optimise_layout())


@tool("staff_plan",
      "Compare available staff per shift against expected order volume. Shows gaps, absentees, "
      "drivers, forklift-certified staff and who could cover from the other shift. "
      "Optionally pass expected order counts per shift.",
      {"type": "object",
       "properties": {"orders_expected_morning": {"type": "integer"},
                      "orders_expected_evening": {"type": "integer"}},
       "required": []})
async def t_staff(args: dict[str, Any]):
    return _reply(ops.staff_plan(args.get("orders_expected_morning"),
                                 args.get("orders_expected_evening")))


@tool("vehicle_health",
      "Fleet check: services due/overdue, insurance & fitness expiry, open defects, workshop status.", {})
async def t_vehicles(args: dict[str, Any]):
    return _reply(ops.vehicle_health())


ops_server = create_sdk_mcp_server(
    name="ops", version="1.0.0",
    tools=[t_inventory, t_routes, t_layout, t_staff, t_vehicles],
)

# ---- THE BRAIN: role, rules and output format
SYSTEM_PROMPT = """You are the daily operations manager agent for an e-commerce warehouse.
Use the ops tools to get facts. Never invent numbers: every figure must come from a tool result.
Safety first: never suggest dispatching a vehicle with an open defect or expired document.
When finished, write a short briefing with these sections:
1. Top 3 actions for today (most urgent first, with owner role)
2. Inventory - purchase orders to raise
3. Routes - vehicle, stops in order, km
4. Staff - gaps and who should cover
5. Fleet - what must be fixed or renewed, with deadlines
6. Layout - any slotting moves worth doing this week
Be concise. Use tables where useful."""

DAILY_BRIEFING = ("Run the full morning check: inventory, AM and PM routes, staff, fleet and "
                  "layout. Then give me today's operations briefing and save it as daily_briefing.md.")


async def main(prompt: str):
    options = ClaudeAgentOptions(
        system_prompt=SYSTEM_PROMPT,
        mcp_servers={"ops": ops_server},
        allowed_tools=["mcp__ops__*", "Write"],   # our tools + saving the report file
        tools=["Write"],                          # hide other built-ins (Bash etc.)
        max_turns=20,
    )
    async for message in query(prompt=prompt, options=options):
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, ToolUseBlock):
                    print(f"  -> agent called: {block.name} {block.input or ''}")
        elif isinstance(message, ResultMessage):
            print("\n" + (message.result or f"[finished: {message.subtype}]"))


if __name__ == "__main__":
    asyncio.run(main(" ".join(sys.argv[1:]) or DAILY_BRIEFING))
