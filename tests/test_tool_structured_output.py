"""Unit tests for MCP structured tool output (issue #287).

Tools declared ``-> str`` and returning ``json.dumps(...)`` made FastMCP wrap
their result in ``{"result": "<json string>"}`` (output schema marked
``x-fastmcp-wrap-result``), so clients saw no top-level ``ok`` in
structuredContent.
"""
from __future__ import annotations

import asyncio

import pytest

from mcp_server.skills import register_all_skills

pytestmark = pytest.mark.unit


def _registered_tools():
    from fastmcp import FastMCP

    mcp = FastMCP("structured-output-check")
    register_all_skills(mcp)
    return asyncio.run(mcp.list_tools())


def test_no_tool_advertises_wrapped_string_output_schema():
    # Regression: #287 — 32 tools declared -> str and returned json.dumps, so
    # FastMCP advertised x-fastmcp-wrap-result and double-encoded structuredContent
    wrapped = sorted(
        t.name for t in _registered_tools()
        if (t.output_schema or {}).get("x-fastmcp-wrap-result")
    )
    assert wrapped == [], (
        f"{len(wrapped)} tools advertise a wrapped string output schema: {wrapped}"
    )


def test_invalid_json_properties_returns_dict_structured_content():
    # Regression: #287 — set_* tools json.dumps'ed the invalid-JSON error too,
    # double-encoding {"ok": False, "error": ...} inside structuredContent["result"]
    from fastmcp import Client, FastMCP

    mcp = FastMCP("structured-output-call-check")
    register_all_skills(mcp)

    async def _call():
        async with Client(mcp) as client:
            return await client.call_tool(
                "set_component_properties",
                {"component_name": "Any Coil", "properties": "{not valid json"},
            )

    result = asyncio.run(_call())
    assert result.structured_content["ok"] is False
    assert result.structured_content["error"].startswith("Invalid JSON:")
    assert "result" not in result.structured_content
