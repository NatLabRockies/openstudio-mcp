"""Option checks in scripts/benchmark_sweep.py that must abort before any leg runs."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import benchmark_sweep
from benchmark_sweep import http_unsupported, parse_model_spec

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("transport", "arms", "env", "providers", "expected"), [
    ("http", ["full"], {}, ["claude"], None),
    ("http", ["full"], {"LLM_TESTS_CODE_MODE": "0"}, ["claude"], None),
    ("http", ["nohost", "nodiscovery"], {}, ["claude"], None),  # client-side arms
    ("stdio", ["full", "noskills"], {"LLM_TESTS_CODE_MODE": "1"}, ["codex"], None),
    ("http", ["full", "noskills"], {}, ["claude"], "noskills arm(s) ['noskills']"),
    ("http", ["nodiscovery-noskills"], {}, ["claude"], "['nodiscovery-noskills']"),
    ("http", ["full"], {"LLM_TESTS_CODE_MODE": "1"}, ["claude"], "code mode off"),
    ("http", ["full"], {}, ["claude", "codex"], "claude backend only, not ['codex']"),
])
def test_http_sweeps_refuse_options_the_leg_server_does_not_receive(
        transport, arms, env, providers, expected):
    # Regression: review of #238 — start_http_server never passes
    # OSMCP_DISABLE_KNOWLEDGE_SKILLS or OSMCP_CODE_MODE, and codex has no HTTP
    # branch, so such a leg would have run as full/stdio and been saved as noskills/http
    reason = http_unsupported(transport, arms, env, providers)
    if expected is None:
        assert reason is None
    else:
        assert expected in reason


@pytest.mark.parametrize(("spec", "expected"), [
    ("sonnet", ("sonnet", "claude")),
    ("gpt-5:codex", ("gpt-5", "codex")),
    ("sonnet:", ("sonnet", "claude")),
    ("openrouter/nvidia/nemotron-3.5-super-vl:free:opencode",
     ("openrouter/nvidia/nemotron-3.5-super-vl:free", "opencode")),
])
def test_parse_model_spec_splits_on_last_colon(spec, expected):
    # Regression: splitting on the FIRST colon turned the OpenRouter id
    # "...nemotron-3.5-super-vl:free" + ":opencode" into provider "free:opencode".
    assert parse_model_spec(spec) == expected


def test_http_leg_server_receives_osmcp_sandbox(monkeypatch, tmp_path):
    # Regression: review of #297 — the stdio harness forwarded OSMCP_SANDBOX but
    # start_http_server did not, so an HTTP leg on Docker Desktop for Mac ran
    # Landlock ("auto") while its benchmark row recorded "posix"
    calls = []
    monkeypatch.setenv("OSMCP_SANDBOX", "posix")
    monkeypatch.setattr(benchmark_sweep.subprocess, "run",
                        lambda args, **_: calls.append(args))
    monkeypatch.setattr(benchmark_sweep, "_wait_for_http", lambda *_, **__: None)
    benchmark_sweep.start_http_server(image="img", leg_dir=tmp_path,
                                      measures_dir=tmp_path, port=1, name="n")
    run_args = calls[-1]
    assert run_args[run_args.index("img") - 2:run_args.index("img")] == [
        "-e", "OSMCP_SANDBOX=posix"], f"docker run args: {run_args}"
    # An empty value is the server's "off" alias, not "unset"
    monkeypatch.setenv("OSMCP_SANDBOX", "")
    benchmark_sweep.start_http_server(image="img", leg_dir=tmp_path,
                                      measures_dir=tmp_path, port=1, name="n")
    assert "OSMCP_SANDBOX=" in calls[-1], f"docker run args: {calls[-1]}"
