"""Tier 0: Setup — create and save models for downstream tests.

These run first (alphabetical ordering guarantees test_01 before test_02+).
They create baseline and example models and save them to /runs/ so Tier 2+
tests can load them without redundant model creation.

Model paths (Docker-internal, shared via /runs volume mount):
  /runs/examples/llm-test-baseline/baseline_model.osm — 10-zone baseline office
  /runs/examples/llm-test-example/example_model.osm   — example SEB model

Dependency chain:
  test_01_setup (create models) → test_02+ (load models)

These tests are marked tier1 so they always run with tool selection tests.
Prompts include explicit tool names to minimize non-determinism — the agent
should call exactly these tools, not discover alternatives.
"""
from __future__ import annotations

import re

import pytest

from .conftest import (
    BASELINE_MODEL,
    fail_with_mode,
    save_retrofit_run_id,
    save_sim_run_id,
    snapshot_fixture_model,
)
from .grading import host as grading_host
from .runner import run_claude

pytestmark = [pytest.mark.llm, pytest.mark.tier1]


def test_create_baseline_model(request):
    """Create a 10-zone baseline model and save it for later tests."""
    # Validates: Claude uses create_baseline_osm (not create_example_osm or raw IDF) for baseline models
    result = run_claude(
        "Create a baseline building named 'llm-test-baseline' using "
        "create_baseline_osm. Use MCP tools only.",
        timeout=120,
    )

    tool_names = result.tool_names
    assert "create_baseline_osm" in tool_names, (
        f"create_baseline_osm not called. Tools: {tool_names}"
    )

    assert not result.is_error, f"Claude reported error: {result.final_text}"
    _grade_setup(request, "create_baseline_model")
    snapshot_fixture_model("llm-test-baseline")


def test_create_baseline_with_hvac(request):
    """Create baseline + System 7 HVAC for component inspection tests."""
    # Validates: Claude uses create_baseline_osm with ashrae_sys_num for HVAC-equipped baseline
    result = run_claude(
        "Create a baseline building named 'llm-test-baseline-hvac' using "
        "create_baseline_osm with ashrae_sys_num '07'. Use MCP tools only.",
        timeout=120,
    )
    assert "create_baseline_osm" in result.tool_names, (
        f"create_baseline_osm not called. Tools: {result.tool_names}"
    )
    assert not result.is_error, f"Claude reported error: {result.final_text}"
    _grade_setup(request, "create_baseline_with_hvac")
    snapshot_fixture_model("llm-test-baseline-hvac")


def _grade_setup(request, case_id: str):
    """Gate 2 for setup creation cases — see plan-outcome-grading.md."""
    outcome = grading_host.grade_case(case_id, "setup")
    request.node.user_properties.append(("outcome", outcome))
    if not outcome["outcome_pass"]:
        fail_with_mode(request, "outcome_mismatch",
                       f"[{case_id}] outcome: " + "; ".join(outcome["reasons"]))


def test_create_example_model():
    """Create an example SEB model for later tests."""
    # Validates: Claude uses create_example_osm (or create_baseline_osm) for example models
    result = run_claude(
        "Create an example model named 'llm-test-example' using create_example_osm. "
        "Use MCP tools only.",
        timeout=120,
    )

    tool_names = result.tool_names
    assert any(t in ("create_example_osm", "create_baseline_osm") for t in tool_names), (
        f"No creation tool called. Tools: {tool_names}"
    )
    assert not result.is_error, f"Claude reported error: {result.final_text}"
    snapshot_fixture_model("llm-test-example")


def test_load_baseline_model():
    """Verify the saved baseline model can be loaded and queried."""
    # Validates: Claude uses load_osm_model + list_thermal_zones to load and inspect saved models
    result = run_claude(
        f"Load the model at {BASELINE_MODEL} using load_osm_model, "
        "then tell me how many thermal zones it has using list_thermal_zones.",
        timeout=90,
    )

    tool_names = result.tool_names
    assert "load_osm_model" in tool_names, (
        f"load_osm_model not called. Tools: {tool_names}"
    )
    assert "list_thermal_zones" in tool_names, (
        f"list_thermal_zones not called. Tools: {tool_names}"
    )


def test_create_seed_measure():
    """Seed custom measure 'my_measure' — edit_measure/test_measure cases reference it."""
    # Validates: Claude seeds the my_measure fixture via create_measure so later
    # edit_measure/test_measure prompts refer to a measure that actually exists
    result = run_claude(
        "Create a Ruby ModelMeasure named 'my_measure' that logs the building "
        "name with runner.registerInfo. Use create_measure with name "
        "'my_measure', language Ruby. Use MCP tools only.",
        timeout=180,
    )
    assert "create_measure" in result.tool_names, (
        f"create_measure not called. Tools: {result.tool_names}"
    )
    assert result.tool_ok("create_measure") is not False, (
        "create_measure returned ok:false — seed measure missing"
    )
    assert not result.is_error, f"Claude reported error: {result.final_text}"


def test_create_ems_plugin_model():
    """Seed baseline + schedule_override Python plugin, saved for ems_edit cases."""
    # Validates: Claude seeds the EMS-plugin model (create_python_plugin +
    # save) that ems_edit progressive cases load and modify
    # Order matters: the plugin script lands in the model's companion folder <model>/files/, and
    # save_osm_model does not retarget the loaded path — so save a copy, RELOAD
    # it, then create the plugin so script + model live together under
    # /runs/examples/llm-test-ems/.
    result = run_claude(
        f"Do these steps in order: "
        f"1. Load the model at {BASELINE_MODEL} using load_osm_model. "
        "2. Save it using save_osm_model to /runs/examples/llm-test-ems/model.osm. "
        "3. Load /runs/examples/llm-test-ems/model.osm using load_osm_model. "
        "4. Create a Python EMS plugin using create_python_plugin with "
        "name 'llm-test-sched-override', template 'schedule_override', "
        "schedule_name of the model's heating setpoint schedule, "
        "default_value 21.1, and exactly these two rules (no wrap-around "
        "rules — split overnight into two): "
        "[{days: 'all', start_hour: 0, end_hour: 6, value: 15.6}, "
        "{days: 'all', start_hour: 18, end_hour: 24, value: 15.6}]. "
        "5. Save the model again with save_osm_model to the same path.",
        timeout=240,
        max_turns=25,
    )
    tool_names = result.tool_names
    assert "create_python_plugin" in tool_names, (
        f"create_python_plugin not called. Tools: {tool_names}"
    )
    assert result.tool_ok("create_python_plugin") is not False, (
        "create_python_plugin returned ok:false — EMS seed failed"
    )
    assert "save_osm_model" in tool_names, (
        f"save_osm_model not called. Tools: {tool_names}"
    )
    assert not result.is_error, f"Claude reported error: {result.final_text}"
    snapshot_fixture_model("llm-test-ems")


def test_run_baseline_simulation():
    """Set weather and run simulation on the baseline model, save run_id."""
    # Validates: Claude chains load → weather → run_simulation → get_run_status for full sim workflow
    boston_epw = (
        "/opt/comstock-measures/ChangeBuildingLocation"
        "/tests/USA_MA_Boston-Logan.Intl.AP.725090_TMY3.epw"
    )
    result = run_claude(
        f"Load the model at {BASELINE_MODEL} using load_osm_model. "
        f"Then set the weather using change_building_location with "
        f"weather_file {boston_epw}. "
        "Then run a simulation using run_simulation. "
        "Wait for it to complete by checking get_run_status. "
        "Report the run_id when done.",
        timeout=420,
        max_turns=20,
    )

    tool_names = result.tool_names
    assert "run_simulation" in tool_names, (
        f"run_simulation not called. Tools: {tool_names}"
    )

    # The run must actually SUCCEED — downstream needs_run cases consume this
    # run_id, and a failed run previously slipped through (tool-call-only
    # asserts) leaving every results case pointed at garbage.
    statuses = result.results_for("get_run_status")
    final_state = ((statuses[-1].get("run", {}).get("status") or "unknown")
                   if statuses else "unknown").lower()
    assert final_state == "success", (
        f"Baseline simulation did not succeed (last status: {final_state})"
    )

    # Extract run_id from the tool call inputs
    run_id = None
    for call in result.mcp_tool_calls:
        if call["tool"].endswith("run_simulation"):
            # run_simulation returns the run_id
            continue
        if call["tool"].endswith("get_run_status"):
            run_id = call["input"].get("run_id", "")
            break

    # Also try to extract from the final text (agent usually reports it)
    if not run_id:
        match = re.search(r"\b[a-f0-9]{32}\b", result.final_text)
        if match:
            run_id = match.group(0)

    assert run_id, "No run_id extractable from tool calls or final text"
    save_sim_run_id(run_id)

    assert not result.is_error, f"Simulation failed: {result.final_text}"


RETROFIT_LIGHTS = "Baseline Model Lights Definition"
RETROFIT_LPD_W_M2 = 8.611  # 0.8 W/ft2, 20% below the baseline's 1.0


def retrofit_run(calls) -> tuple[str | None, str | None]:
    """(run_id of the retrofit simulation, None), or (None, why there is none).

    run_simulation simulates the file on disk, so the run must use a path
    returned by a successful save after the last edit to the lights, that edit
    must leave them at RETROFIT_LPD_W_M2, and the save must come before the run.
    """
    def ok(res):
        return (res or {}).get("ok") is True

    # Only the last edit to the lights counts: a later one may revert the cut
    edits = [(i, r) for i, (n, _, r) in enumerate(calls)
             if n == "set_object_property" and ok(r) and r.get("name") == RETROFIT_LIGHTS]
    last = edits[-1][1] if edits else {}
    value = last.get("new_value")
    # new_value is the readback of whichever setter ran, so it must be the density one
    if (last.get("setter_method") != "setWattsperSpaceFloorArea"
            or not isinstance(value, (int, float)) or abs(value - RETROFIT_LPD_W_M2) >= 0.01):
        return None, (f"the last set_object_property on {RETROFIT_LIGHTS} did not "
                      f"set its density to {RETROFIT_LPD_W_M2} W/m2")
    edits = [i for i, _ in edits]
    saves = [(i, r.get("osm_path")) for i, (n, _, r) in enumerate(calls)
             if i > edits[-1] and n == "save_osm_model" and ok(r) and r.get("osm_path")]
    if not saves:
        return None, "no successful save_osm_model after the last successful edit"
    runs = [r.get("run_id") for i, (n, inp, r) in enumerate(calls)
            if n == "run_simulation" and ok(r) and r.get("run_id")
            and inp.get("osm_path") in {p for s, p in saves if s < i}]
    if not runs:
        return None, f"run_simulation never ran the saved retrofit model {sorted({p for _, p in saves})}"
    return runs[-1], None


def test_run_retrofit_simulation():
    """Run a modified simulation (lighting 1.0 → 0.8 W/ft²) for compare_runs tests."""
    # Regression: #301 — the retrofit was a cooling setpoint offset on BASELINE_MODEL,
    # which has no HVAC, so baseline and retrofit EUI were identical and every
    # compare_runs case compared two equal runs. Lighting is a real end use there.
    boston_epw = (
        "/opt/comstock-measures/ChangeBuildingLocation"
        "/tests/USA_MA_Boston-Logan.Intl.AP.725090_TMY3.epw"
    )
    result = run_claude(
        f"Load the model at {BASELINE_MODEL} using load_osm_model. "
        f"Then set the weather using change_building_location with "
        f"weather_file {boston_epw}. "
        "Then cut the lighting power density by 20% using set_object_property "
        "with object_type LightsDefinition, object_name "
        "'Baseline Model Lights Definition', property_name "
        "setWattsperSpaceFloorArea and value 8.611 (W/m2, i.e. 0.8 W/ft2). "
        "Then save the model using save_osm_model with save_name "
        "'llm-test-retrofit' (do not overwrite the baseline). "
        "Then run a simulation of the saved model using run_simulation. "
        "Wait for it to complete by checking get_run_status. "
        "Report the run_id when done.",
        timeout=420,
        max_turns=20,
    )

    tool_names = result.tool_names
    assert "run_simulation" in tool_names, (
        f"run_simulation not called. Tools: {tool_names}"
    )

    assert "set_object_property" in tool_names, (
        f"Lighting retrofit not applied. Tools: {tool_names}"
    )
    sim_paths = [c["input"].get("osm_path") for c in result.mcp_tool_calls
                 if c["tool"].endswith("run_simulation")]
    # Results inside Code Mode `execute` are not visible; check order when they are
    retrofit_id = None
    if not any(c["tool"].endswith("__execute") for c in result.mcp_tool_calls):
        retrofit_id, problem = retrofit_run(result.calls_with_results())
        assert problem is None, f"{problem}. Tools: {tool_names}"
    assert BASELINE_MODEL not in sim_paths, (
        f"Simulated the unmodified baseline file: {sim_paths}"
    )

    # Same success gate as the baseline sim — compare_runs consumes this
    # Grade the run that used the saved retrofit file, when it is known
    statuses = [r for r in result.results_for("get_run_status")
                if retrofit_id is None or r.get("run", {}).get("run_id") == retrofit_id]
    final_state = ((statuses[-1].get("run", {}).get("status") or "unknown")
                   if statuses else "unknown").lower()
    assert final_state == "success", (
        f"Retrofit simulation did not succeed (last status: {final_state})"
    )

    # Extract run_id from tool call inputs
    run_id = retrofit_id
    for call in result.mcp_tool_calls:
        if not run_id and call["tool"].endswith("get_run_status"):
            run_id = call["input"].get("run_id", "")
            break

    # Fallback: extract from final text
    if not run_id:
        match = re.search(r"\b[a-f0-9]{32}\b", result.final_text)
        if match:
            run_id = match.group(0)

    assert run_id, "No run_id extractable from tool calls or final text"
    save_retrofit_run_id(run_id)

    assert not result.is_error, f"Retrofit simulation failed: {result.final_text}"
