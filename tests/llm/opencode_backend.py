"""opencode backend for the LLM harness (verified 2026-12-15, opencode v2.4.5).

opencode is the harness's client WITHOUT built-in MCP tool discovery: with
``"codemode": false`` on the server entry every openstudio tool schema is
sent up front, as plain API clients do. claude (ToolSearch) and codex
(>= 0.16x defers MCP tools) both hide the roster behind client discovery,
which confounded the 2026-04 CodeMode benchmark.

- Config lives in a throwaway XDG_CONFIG_HOME, so the user's global
  opencode servers, plugins and skills never load; auth still comes from
  opencode's data dir (``opencode auth login`` / provider env keys).
- ``--standalone`` runs a private server: the shared background service
  ignores per-call env and would merge in the user's config.
- Host shell and file-edit tools are always denied, so every opencode leg is
  effectively the claude "nohost" arm.
- No system-prompt flag: the system prompt is prepended to the user prompt
  (same as codex). allowed_tools/max_turns have no equivalent and are ignored.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from . import runner

# opencode built-in tool names -> harness names, so host_tool_counts and
# BUILTIN_TOOLS treat them like claude's Bash/Read/... calls.
_HOST_TOOL_NAMES = {
    "shell": "Bash", "bash": "Bash", "read": "Read", "write": "Write",
    "edit": "Edit", "patch": "Edit", "glob": "Glob", "grep": "Grep",
    "webfetch": "WebFetch", "websearch": "WebSearch", "subagent": "Task",
    "task": "Task", "todowrite": "TodoWrite", "question": "AskUserQuestion",
    "skill": "Skill",
}
_SERVER = "openstudio"


def write_config(config_home: Path) -> None:
    """Write the opencode config with only the openstudio server, direct tools."""
    server = {"type": "local", "enabled": True, "codemode": False,
              "command": ["docker", *runner._docker_mcp_args()]}
    cfg_dir = config_home / "opencode"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    # No host shell or file writes: in the 2026-12-15 smoke run a broken CodeMode
    # sandbox led the agent to pip-install packages into the host's Python.
    (cfg_dir / "opencode.json").write_text(json.dumps(
        {"$schema": "https://opencode.ai/config.json", "mcp": {_SERVER: server},
         "permission": {"shell": "deny", "edit": "deny"}}))


def parse_opencode_jsonl(raw: str | None) -> runner.AgentResult:
    """Map ``opencode run --format json`` events onto the claude-shaped AgentResult."""
    messages: list[dict] = []
    texts: list[str] = []
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    cost = 0.0
    is_error = False
    retries = 0

    for line in (raw or "").strip().splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype, part = obj.get("type", ""), obj.get("part") or {}
        if etype == "tool_use":
            state = part.get("state") or {}
            tool = part.get("tool", "")
            if tool.startswith(f"{_SERVER}_"):
                name = f"mcp__{_SERVER}__{tool.removeprefix(f'{_SERVER}_')}"
            else:
                name = _HOST_TOOL_NAMES.get(tool, tool)
            if state.get("status") == "completed":
                text = state.get("output", "")
            else:  # error / interrupted calls -> same ok:false shape codex uses
                text = json.dumps({"ok": False, "error": str(state.get("error", ""))})
            call_id = part.get("id", "")
            messages.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": call_id, "name": name,
                 "input": state.get("input") or {}}]}})
            messages.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call_id, "content": text}]}})
        elif etype == "text":
            texts.append(part.get("text", ""))
        elif etype == "step_finish":
            tokens = part.get("tokens") or {}
            usage["input_tokens"] += tokens.get("input", 0)
            usage["output_tokens"] += tokens.get("output", 0)
            usage["cache_read_input_tokens"] += (tokens.get("cache") or {}).get("read", 0)
            cost += part.get("cost", 0) or 0
        elif etype == "retry":  # opencode waits out 429/5xx itself; count it
            retries += 1
        elif etype == "error":
            is_error = True
            texts.append(json.dumps(obj.get("error", {})))

    result = {
        "result": texts[-1] if texts else "",
        "is_error": is_error,
        "usage": usage,
        "total_cost_usd": cost,
        "num_turns": sum(1 for m in messages if m["type"] == "assistant"),
        "provider_retries": retries,
    }
    return runner.AgentResult(messages=messages, result=result, raw_ndjson=raw or "")


def run_opencode(
    prompt: str,
    model: str | None = None,
    timeout: int = 120,
    allowed_tools: str = "mcp__openstudio__*",
    system_prompt: str | None = None,
    max_turns: int | None = None,
    use_mcp: bool = True,
) -> runner.AgentResult:
    """``opencode run`` backend; model is ``provider/model`` (e.g. google/gemini-3.6-flash)."""
    model = model or os.environ.get("LLM_TESTS_MODEL")
    if not model or "/" not in model:
        raise ValueError(f"opencode needs LLM_TESTS_MODEL as provider/model, got {model!r}")
    full_prompt = f"{system_prompt or runner.DEFAULT_SYSTEM_PROMPT}\n\n{prompt}"

    config_home = Path(tempfile.mkdtemp(prefix="opencode-cfg-"))
    if use_mcp:
        write_config(config_home)
    env = os.environ | {"XDG_CONFIG_HOME": str(config_home)}
    cmd = ["opencode", "run", "--standalone", "--archived", "--format", "json",
           "-m", model, full_prompt]
    agent_cwd = runner._agent_cwd()
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False,
            stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
            cwd=agent_cwd, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout if isinstance(exc.stdout, str) else (
            exc.stdout.decode("utf-8", "replace") if exc.stdout else "")
        parsed = parse_opencode_jsonl(partial)
        parsed.result["is_error"] = True
        parsed.result["result"] = f"Timed out after {timeout}s"
    else:
        if proc.returncode != 0 and not proc.stdout:
            raise RuntimeError(
                f"opencode CLI failed (rc={proc.returncode}):\nstderr: {proc.stderr[:2000]}")
        parsed = parse_opencode_jsonl(proc.stdout)
    parsed.agent_cwd = agent_cwd
    runner._last_result = parsed
    return parsed
