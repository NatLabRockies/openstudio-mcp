"""Audit logging: every tool call and the full sim lifecycle are recorded."""
import asyncio
import json
import uuid
from pathlib import Path

import pytest
from conftest import EPW_PATH, http_server, http_session, integration_enabled, poll_until_done, unwrap


@pytest.mark.integration
def test_audit_records_tool_calls_and_sim_lifecycle():
    # Validates: AuditMiddleware logs a tool_call line per invocation, and the sim
    # dispatcher logs sim_queued/sim_launched/sim_finished — to MCP_AUDIT_FILE.
    if not integration_enabled():
        pytest.skip("Set RUN_OPENSTUDIO_INTEGRATION=1 to enable integration tests.")

    token = uuid.uuid4().hex[:8]
    audit_path = f"/runs/audit_{token}.jsonl"
    with http_server({"MCP_AUTH": "none", "MCP_AUDIT_FILE": audit_path}) as (url, _proc):
        async def _run():
            async with http_session(url) as s:
                cr = unwrap(await s.call_tool("create_example_osm", {"name": f"audit_{token}"}))
                assert cr["ok"] is True, cr
                r = unwrap(await s.call_tool(
                    "run_simulation", {"osm_path": cr["osm_path"], "epw_path": EPW_PATH}))
                assert r["ok"] is True, r
                await poll_until_done(s, r["run_id"])

        asyncio.run(_run())

        lines = [json.loads(ln) for ln in Path(audit_path).read_text().splitlines() if ln.strip()]
        events = [e["event"] for e in lines]
        tools = {e.get("tool") for e in lines if e["event"] == "tool_call"}

        # Every tool invocation is recorded.
        assert "create_example_osm" in tools, f"tool calls not audited: {tools}"
        assert "run_simulation" in tools
        # The full sim lifecycle is recorded (the background-thread events too).
        assert "sim_queued" in events, f"sim lifecycle incomplete: {sorted(set(events))}"
        assert "sim_launched" in events
        assert "sim_finished" in events

        # A tool_call line carries identity, outcome, and timing.
        tc = next(e for e in lines
                  if e["event"] == "tool_call" and e.get("tool") == "create_example_osm")
        assert tc.get("ok") is True, tc
        assert "user" in tc and "ms" in tc, tc
        fin = next(e for e in lines if e["event"] == "sim_finished")
        assert fin.get("status") in ("success", "failed"), fin


@pytest.mark.integration
def test_audit_records_code_mode_inner_calls_with_full_args():
    # Regression: #303 — calls made inside Code Mode `execute` were invisible to the
    # LLM grader. They pass through AuditMiddleware, which is now the record the
    # harness reads; MCP_AUDIT_ARGS_MAX=0 keeps long arguments (create_measure code) whole.
    if not integration_enabled():
        pytest.skip("Set RUN_OPENSTUDIO_INTEGRATION=1 to enable integration tests.")

    token = uuid.uuid4().hex[:8]
    audit_path = f"/runs/audit_cm_{token}.jsonl"
    long_id = "x" * 400  # longer than the default 300-character args preview
    env = {"MCP_AUTH": "none", "MCP_AUDIT_FILE": audit_path,
           "OSMCP_CODE_MODE": "1", "MCP_AUDIT_ARGS_MAX": "0"}
    with http_server(env) as (url, _proc):
        async def _run():
            async with http_session(url) as s:
                await s.call_tool("execute", {"code": (
                    f'await call_tool("create_example_osm", {{"name": "cm_{token}"}})\n'
                    f'return await call_tool("get_run_status", {{"run_id": "{long_id}"}})'
                )})

        asyncio.run(_run())

        calls = [e for e in (json.loads(ln) for ln in Path(audit_path).read_text().splitlines()
                             if ln.strip()) if e["event"] == "tool_call"]
        by_tool = {e["tool"]: e for e in calls}
        assert {"execute", "create_example_osm", "get_run_status"} <= set(by_tool), (
            f"inner Code Mode calls not audited: {[e['tool'] for e in calls]}")
        assert by_tool["create_example_osm"]["ok"] is True, by_tool["create_example_osm"]
        assert json.loads(by_tool["create_example_osm"]["args"]) == {"name": f"cm_{token}"}
        # Unknown run_id: the inner call's own failure is recorded, args untruncated
        assert by_tool["get_run_status"]["ok"] is False, by_tool["get_run_status"]
        assert json.loads(by_tool["get_run_status"]["args"]) == {"run_id": long_id}
