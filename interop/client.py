"""Drives the rattle-mcp demo server over stdio with the official Python SDK (mcp==2.3.0).

usage: python client.py PATH/TO/demo TRANSCRIPT

Exits non-zero if any expectation fails. TRANSCRIPT gets the raw JSON-RPC lines.
"""

import asyncio
import os
import sys

from importlib.metadata import version

from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError

binary, transcript = sys.argv[1], sys.argv[2]
here = os.path.dirname(os.path.abspath(__file__))
failures = 0


def expect(ok: bool, label: str) -> None:
    global failures
    print(("ok   " if ok else "FAIL ") + label)
    if not ok:
        failures += 1


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(here, "tee.py"), transcript, binary])
    async with Client(params) as client:
        print(f"mcp {version('mcp')} connected:",
              client.server_info.name, client.server_info.version, "protocol", client.protocol_version)
        expect(client.protocol_version == "2025-11-25", "negotiated protocol 2025-11-25 via initialize")

        tools = await client.list_tools()
        names = [tool.name for tool in tools.tools]
        print("tools:", names)
        expect(names == ["echo", "add", "list_rounds", "post_decision", "whoami"], "tools/list returns the 5 tools in order")
        decision = next(tool for tool in tools.tools if tool.name == "post_decision")
        expect(decision.title == "Post decision" and decision.annotations.read_only_hint is False, "title and annotations come through")

        result = await client.call_tool("echo", {"text": "héllo 世界 🦀\nsecond line"})
        print("echo ->", repr(result.content[0].text), "isError", result.is_error)
        expect(result.content[0].text == "héllo 世界 🦀\nsecond line" and not result.is_error, "echo round-trips unicode and a newline")

        result = await client.call_tool("add", {"a": 40, "b": 2})
        print("add ->", result.content[0].text)
        expect(result.content[0].text == "42", "add 40 + 2 = 42")

        result = await client.call_tool("add", {"a": "40", "b": 2})
        print("add (bad) ->", result.content[0].text, "isError", result.is_error)
        expect(result.is_error and "integer" in result.content[0].text, "a string for an integer is refused with isError")

        result = await client.call_tool(
            "post_decision",
            {"round_id": 7, "recommendation": "Ship it.", "actions": [{"owner": "claude", "description": "Tag v0.1.0"}]},
        )
        print("post_decision ->", result.content[0].text)
        expect(not result.is_error and "1 action(s)" in result.content[0].text, "nested $ref items validate and reach the tool")

        result = await client.call_tool("list_rounds", {})
        print("list_rounds ->", result.content[0].text)
        expect(result.content[0].text == "No open rounds (limit 10).", "defaults are the tool's business; empty arguments pass")

        try:
            await client.call_tool("no_such_tool", {})
            expect(False, "an unknown tool raises")
        except MCPError as error:
            print("no_such_tool ->", error.error.code, error.error.message)
            expect(error.error.code == -32602, "an unknown tool is -32602")

        await client.send_ping()  # deprecated in 2026-07-28, still part of the handshake era
        expect(True, "ping")

    print("PASS" if failures == 0 else f"FAILED ({failures})")
    sys.exit(1 if failures else 0)


asyncio.run(main())
