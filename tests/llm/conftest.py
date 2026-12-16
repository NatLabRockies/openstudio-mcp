"""Conftest for LLM agent tests — markers, guards, fixtures, retry, and benchmarks.

This conftest provides:
  1. Custom pytest markers (llm, tier1-4, stable, flaky) for selective test execution
  2. Guard fixture that skips tests unless LLM_TESTS_ENABLED=1
  3. Prompt budget tracking to prevent runaway test runs
  4. Shared model paths (Docker-internal) used across all tiers
  5. Retry logic for non-deterministic LLM test failures
  6. Benchmark results written to LLM_TESTS_RUNS_DIR/benchmark.json
  7. Auto-tagging tests as "stable" or "flaky" based on historical pass rates

Environment variables:
  LLM_TESTS_ENABLED  — set to "1" to enable LLM tests (default: disabled)
  LLM_TESTS_MAX_PROMPTS — hard cap on Claude invocations per run (default: 300)
  LLM_TESTS_TIER — filter to run specific tier: "1", "2", "3", "4", or "all"
  LLM_TESTS_RETRIES — retry count for failed tests (default: 0)
  LLM_TESTS_MODEL — model to use: "sonnet", "haiku", "opus" (default: "sonnet")
  LLM_TESTS_RUNS_DIR — host path for /runs volume mount (default: /tmp/llm-test-runs)

Usage:
  pytest tests/llm/ -m smoke        # ~12 tests, fast validation (~10 min)
  pytest tests/llm/ -m generic      # ~12 tests, generic access tools only
  pytest tests/llm/ -m progressive  # ~102 tests, all L1/L2/L3
  pytest tests/llm/ -m stable       # ~140 tests, always pass
  pytest tests/llm/ -m flaky        # ~18 tests, sometimes fail
  pytest tests/llm/                 # all ~160 tests
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from .fixtures import restore_fixtures, snapshot_fixture
from .transport import transport_name


def pytest_configure(config):
    config.addinivalue_line("markers", "llm: marks LLM agent tests (require Claude CLI + Docker)")
    config.addinivalue_line("markers", "tier1: tool selection tests")
    config.addinivalue_line("markers", "tier2: multi-step workflow tests")
    config.addinivalue_line("markers", "tier3: end-to-end simulation tests")
    config.addinivalue_line("markers", "tier4: guardrail regression tests")
    config.addinivalue_line("markers", "needs_baseline: requires baseline model from test_01")
    config.addinivalue_line("markers", "needs_hvac: requires baseline+HVAC model from test_01")
    config.addinivalue_line("markers", "stable: tests that pass consistently (Runs 2-4)")
    config.addinivalue_line("markers", "flaky: tests that fail intermittently or structurally")
    config.addinivalue_line("markers", "progressive: L1/L2/L3 prompt specificity tests")
    config.addinivalue_line("markers", "generic: generic object access tool tests")
    config.addinivalue_line("markers", "smoke: fast validation subset (~10 tests)")


# ---------------------------------------------------------------------------
# Stable vs flaky classification
# ---------------------------------------------------------------------------
# Tests that failed in ANY of Runs 2-4 (after infrastructure fixes).
# Substring-matched against the test nodeid. Keep sorted for readability.
# Update this list as tests stabilize or new flaky patterns emerge.
FLAKY_TESTS = frozenset({
    # Structural L1 failures (prompt too vague — by design)
    "import_floorplan_L1",
    "thermostat_L1",
    "add_hvac_L1",
    # New cases — L1 prompts may trigger wrong tool
    "save_model_L1",
    "schedule_details_L1",
    "create_loads_L1",
    "set_wwr_L1",
    "ideal_air_L1",
    # Measure authoring — L1 may trigger related tools instead
    "test_measure_L1",
    "edit_measure_L1",
    # Phase 3 coverage cases — quarantined until 3 stable runs ("_L" suffix
    # matches all levels of the case without matching other tests)
    "sim_errors_L",
    "compare_runs_L",
    "output_variables_L",
    "timeseries_L",
    "air_loop_details_L",
    "plant_loop_details_L",
    "zone_hvac_L",
    "economizer_L",
    "setpoint_manager_L",
    "roof_insulation_L",
    "infiltration_L",
    "plug_loads_L",
    "shift_schedule_L",
    "bcl_search_L",
    "ems_edit_L",
    "run_lifecycle_L",
    # Phase 3 seed steps + confusion pair — same quarantine window
    "test_create_seed_measure",
    "test_create_ems_plugin_model",
    "test_search_before_create_measure",
})


def llm_enabled() -> bool:
    return os.environ.get("LLM_TESTS_ENABLED", "").lower() in ("1", "true")


def claude_cli_available() -> bool:
    return shutil.which("claude") is not None


# ---------------------------------------------------------------------------
# Model paths — shared across tiers
# ---------------------------------------------------------------------------
# These are Docker-internal paths (/runs/...). The host path is controlled
# by LLM_TESTS_RUNS_DIR env var (default /tmp/llm-test-runs).
# test_01_setup creates these models; all subsequent tests load them.
BASELINE_MODEL = "/runs/examples/llm-test-baseline/baseline_model.osm"
BASELINE_HVAC_MODEL = "/runs/examples/llm-test-baseline-hvac/baseline_model.osm"
EXAMPLE_MODEL = "/runs/examples/llm-test-example/example_model.osm"
# Baseline + seeded schedule_override Python plugin (for ems_edit cases)
EMS_MODEL = "/runs/examples/llm-test-ems/model.osm"

# Host-side runs dir — used to verify model files exist before tests.
# On Windows, Python Path("/tmp") resolves to C:\tmp, not the real temp dir.
# Use tempfile.gettempdir() to get the correct platform-specific temp path.
import tempfile as _tempfile
_DEFAULT_RUNS_DIR = str(Path(_tempfile.gettempdir()) / "llm-test-runs")
_RUNS_DIR = Path(os.environ.get("LLM_TESTS_RUNS_DIR", _DEFAULT_RUNS_DIR))


def baseline_model_exists() -> bool:
    """Check if the baseline model exists on the host filesystem."""
    host_path = _RUNS_DIR / "examples" / "llm-test-baseline" / "baseline_model.osm"
    return host_path.exists()


def baseline_hvac_model_exists() -> bool:
    """Check if the baseline+HVAC model exists on the host filesystem."""
    host_path = _RUNS_DIR / "examples" / "llm-test-baseline-hvac" / "baseline_model.osm"
    return host_path.exists()


def ems_model_exists() -> bool:
    """Check if the EMS-plugin-seeded model exists on the host filesystem."""
    return (_RUNS_DIR / "examples" / "llm-test-ems" / "model.osm").exists()


# File where test_01_setup saves the simulation run_id for troubleshoot tests
_SIM_RUN_ID_FILE = _RUNS_DIR / "llm-test-sim-run-id.txt"

# Docker-internal path to the run_id file
SIM_RUN_ID_FILE = "/runs/llm-test-sim-run-id.txt"


def save_sim_run_id(run_id: str) -> None:
    """Save the simulation run_id to disk for troubleshoot tests."""
    _SIM_RUN_ID_FILE.write_text(run_id.strip())


def get_sim_run_id() -> str | None:
    """Read the saved simulation run_id, or None if not available."""
    if _SIM_RUN_ID_FILE.exists():
        return _SIM_RUN_ID_FILE.read_text().strip() or None
    return None


def sim_run_exists() -> bool:
    """Check if a simulation run_id has been saved."""
    return get_sim_run_id() is not None


def summary_metric_euis(result) -> list[float]:
    """EUI values (kBtu/ft2) from extract_summary_metrics calls, in call order.

    Reads actual tool RESULTS (ClaudeResult.results_for), not the agent's
    prose — a failed sim yields null metrics and is excluded, so callers can
    assert real simulation outcomes.
    """
    euis = []
    for r in result.results_for("extract_summary_metrics"):
        metrics = r.get("metrics")
        eui = metrics.get("eui_kBtu_ft2") if isinstance(metrics, dict) else None
        if isinstance(eui, (int, float)):
            euis.append(float(eui))
    return euis


def _run_records():
    for rec in _RUNS_DIR.glob("run_*/run_record.json"):
        try:
            data = json.loads(rec.read_text())
        except (OSError, ValueError):
            continue
        if data.get("run_id"):
            yield data


def existing_run_ids() -> set[str]:
    """run_ids already on disk; snapshot before a test so its own runs stand out."""
    return {d["run_id"] for d in _run_records()}


def successful_new_run(before: set[str]) -> str | None:
    """run_id of the newest run not in `before`, if that run succeeded.

    Code Mode hides get_run_status results inside `execute` output, so setup
    reads the server's own run_record.json instead. Only runs created during
    the test count (no host/container clock comparison), and only the newest:
    an earlier success must not stand in for a later failed or running one.
    """
    new = [d for d in _run_records() if d["run_id"] not in before]
    newest = max(new, key=lambda d: d.get("created_at") or 0, default=None)
    return newest["run_id"] if newest and newest.get("status") == "success" else None


# File where test_01_setup saves the retrofit run_id for compare_runs tests
_RETROFIT_RUN_ID_FILE = _RUNS_DIR / "llm-test-retrofit-run-id.txt"
RETROFIT_RUN_ID_FILE = "/runs/llm-test-retrofit-run-id.txt"


def save_retrofit_run_id(run_id: str) -> None:
    """Save the retrofit simulation run_id to disk."""
    _RETROFIT_RUN_ID_FILE.write_text(run_id.strip())


def get_retrofit_run_id() -> str | None:
    """Read the saved retrofit run_id, or None if not available."""
    if _RETROFIT_RUN_ID_FILE.exists():
        return _RETROFIT_RUN_ID_FILE.read_text().strip() or None
    return None


# ---------------------------------------------------------------------------
# Prompt budget tracking
# ---------------------------------------------------------------------------
# Prevents runaway test runs from burning through too many Claude invocations.
# Each test_* function consumes 1 prompt. Retries also consume prompts.
MAX_PROMPTS = int(os.environ.get("LLM_TESTS_MAX_PROMPTS", "300"))
_prompt_count = 0


@pytest.fixture(autouse=True)
def llm_test_guard():
    """Skip if LLM tests not enabled; enforce prompt budget.

    This fixture runs before every LLM test. It checks:
      1. LLM_TESTS_ENABLED is set (tests are opt-in, not default)
      2. claude CLI binary is available in PATH
      3. Prompt budget not exhausted (prevents runaway costs)
    """
    if not llm_enabled():
        pytest.skip("Set LLM_TESTS_ENABLED=1 to run LLM tests")
    if not claude_cli_available():
        pytest.skip("claude CLI not found in PATH")

    global _prompt_count
    _prompt_count += 1
    if _prompt_count > MAX_PROMPTS:
        pytest.skip(f"Prompt budget exhausted ({MAX_PROMPTS} max)")


# test_01_setup creation test -> the fixture it builds. These are the only tests
# that run without a restore first (they replace the fixture anyway) and the
# only places a snapshot is taken (explicitly, after the test's own asserts).
FIXTURE_CREATION_TESTS = {
    "test_create_baseline_model": "llm-test-baseline",
    "test_create_baseline_with_hvac": "llm-test-baseline-hvac",
    "test_create_example_model": "llm-test-example",
    "test_create_ems_plugin_model": "llm-test-ems",
}


def snapshot_fixture_model(name: str) -> None:
    """Called by a creation test once its fixture is known good."""
    assert name in FIXTURE_CREATION_TESTS.values(), name
    assert snapshot_fixture(_RUNS_DIR, name), f"fixture {name} not found under {_RUNS_DIR}"


@pytest.fixture(autouse=True)
def _fresh_fixture_models(request, llm_test_guard):
    """Every test starts from the fixture models test_01_setup produced (#235).

    save_osm_model with no path writes over the loaded file, so without this
    one agent's save changed the shared model for every later test in the run.
    Restored before every test except the creation tests themselves, so the
    later setup tests (simulations on the baseline) see a pristine model too.
    """
    if request.node.originalname not in FIXTURE_CREATION_TESTS:
        restore_fixtures(_RUNS_DIR)


@pytest.fixture(autouse=True)
def _check_baseline_model(request):
    """Skip tests that need the baseline model if it doesn't exist on disk."""
    if "needs_baseline" in [m.name for m in request.node.iter_markers()]:
        if not baseline_model_exists():
            pytest.skip(
                f"Baseline model not found at {_RUNS_DIR / 'llm-test-baseline/model.osm'}. "
                "Run test_01_setup first."
            )
    if "needs_hvac" in [m.name for m in request.node.iter_markers()]:
        if not baseline_hvac_model_exists():
            pytest.skip(
                "Baseline+HVAC model not found. Run test_01_setup first."
            )


def get_tier() -> str:
    """Get the tier filter from env. Returns 'all' or '1'/'2'/'3'/'4'."""
    return os.environ.get("LLM_TESTS_TIER", "all").lower()


# ---------------------------------------------------------------------------
# Retry logic for non-deterministic LLM tests
# ---------------------------------------------------------------------------
# LLM outputs vary between runs. A test that passes 80% of the time should
# not block the suite. The retry hook re-runs failed tests up to MAX_RETRIES
# times before reporting a final failure. This is similar to pytest-rerunfailures
# but implemented as a custom hook to avoid an extra dependency.
MAX_RETRIES = int(os.environ.get("LLM_TESTS_RETRIES", "0"))


def fail_with_mode(request, mode: str, msg: str) -> None:
    """Tag the test with an explicit failure-mode classification, then fail.

    Modes: wrong_tool | no_mcp_tool | timeout | tool_error | wrong_args |
    outcome_mismatch. pytest_runtest_logreport reads the tag from
    report.user_properties, falling back to the _last_result heuristics for
    untagged failures.
    """
    request.node.user_properties.append(("failure_mode", mode))
    pytest.fail(msg)


def _is_flaky(nodeid: str) -> bool:
    """Check if a test nodeid matches any known flaky pattern."""
    return any(pattern in nodeid for pattern in FLAKY_TESTS)


def _is_setup(nodeid: str) -> bool:
    """Check if a test is a setup test (test_01_setup)."""
    return "test_01_setup" in nodeid


# Generic access case IDs — used for auto-tagging with `generic` marker
_GENERIC_CASE_IDS = {"inspect_component", "modify_component", "list_dynamic_type"}

# Smoke subset — fast validation of key tools (~10 tests)
# L2 ids (not L3): most L3 rows were trimmed via L3_KEEP in test_06.
_SMOKE_IDS = {
    # setup
    "test_create_baseline_model", "test_create_baseline_with_hvac",
    # progressive L2
    "list_spaces_L2", "add_hvac_L2", "view_model_L2",
    "inspect_component_L2", "list_dynamic_type_L2",
    "get_eui_L2", "set_wwr_L2", "save_model_L2",
    # workflow
    "inspect_and_modify_boiler",
    # guardrail
    "test_inspect_component_uses_mcp_not_script",
}


def pytest_collection_modifyitems(config, items):
    """Tag LLM tests with retry count and stable/flaky/generic/smoke markers.

    Setup tests (test_01_setup) get BOTH stable+flaky so they run with either
    -m stable or -m flaky — downstream tests depend on them.
    """
    for item in items:
        if "llm" not in [m.name for m in item.iter_markers()]:
            continue
        item._llm_retries = MAX_RETRIES

        # stable / flaky
        if _is_setup(item.nodeid):
            item.add_marker(pytest.mark.stable)
            item.add_marker(pytest.mark.flaky)
        elif _is_flaky(item.nodeid):
            item.add_marker(pytest.mark.flaky)
        else:
            item.add_marker(pytest.mark.stable)

        # generic marker for generic access cases
        if any(gid in item.nodeid for gid in _GENERIC_CASE_IDS):
            item.add_marker(pytest.mark.generic)

        # smoke marker
        if any(sid in item.nodeid for sid in _SMOKE_IDS):
            item.add_marker(pytest.mark.smoke)


def pytest_runtest_protocol(item, nextitem):
    """Retry failed LLM tests up to MAX_RETRIES times.

    On failure, re-runs the full test protocol (setup → call → teardown).
    If any attempt passes, the test is reported as passed (with a note
    about which attempt succeeded). If all attempts fail, the final failure
    is reported with "FAILED after N attempts" prefix.

    Note: each retry consumes a prompt from the budget (_prompt_count).
    """
    retries = getattr(item, "_llm_retries", 0)
    if retries <= 0:
        return None  # defer to default protocol

    from _pytest.runner import runtestprotocol

    for attempt in range(1, retries + 1):
        reports = runtestprotocol(item, nextitem=nextitem, log=False)

        failed = any(r.failed for r in reports if r.when in ("call", "setup"))
        if not failed:
            # Test passed — report it (with retry note if not first attempt)
            for report in reports:
                if attempt > 1 and report.when == "call":
                    report.sections.append(
                        ("llm-retry", f"Passed on attempt {attempt}/{retries}"),
                    )
                item.ihook.pytest_runtest_logreport(report=report)
            return True

        if attempt == retries:
            # All attempts exhausted — report final failure
            for report in reports:
                if report.failed and report.when == "call":
                    original = str(report.longrepr) if report.longrepr else ""
                    report.longrepr = (
                        f"FAILED after {retries} attempts (LLM non-determinism)\n\n"
                        f"{original}"
                    )
                item.ihook.pytest_runtest_logreport(report=report)
            return True

    return True  # pragma: no cover


# ---------------------------------------------------------------------------
# Benchmark results tracking
# ---------------------------------------------------------------------------
# Collects per-test timing and pass/fail status, writes a JSON summary
# to LLM_TESTS_RUNS_DIR/benchmark.json at session end.
# Run with --durations=0 for pytest's built-in timing report too.

_benchmark_results: list[dict] = []
_test_start_times: dict[str, float] = {}

# Clear NDJSON logs at session start so only latest run remains
_ndjson_log_dir = _RUNS_DIR / "ndjson_logs"
if _ndjson_log_dir.exists():
    shutil.rmtree(_ndjson_log_dir)


def pytest_runtest_setup(item):
    """Record test start time."""
    _test_start_times[item.nodeid] = time.monotonic()


def pytest_runtest_logreport(report):
    """Record test result after the call phase."""
    if report.when != "call":
        return
    start = _test_start_times.pop(report.nodeid, None)
    duration = time.monotonic() - start if start else report.duration

    # Extract tier from file path
    tier = "setup"
    if "test_02" in report.nodeid:
        tier = "tier1"
    elif "test_04" in report.nodeid:
        tier = "tier2"
    elif "test_03" in report.nodeid:
        tier = "tier3"
    elif "test_05" in report.nodeid:
        tier = "tier4"
    elif "test_06" in report.nodeid:
        tier = "progressive"
    elif "test_07" in report.nodeid:
        tier = "tier2"
    elif "test_11" in report.nodeid:
        tier = "codegen"

    # Check for retry info
    attempt = 1
    for section_name, section_content in getattr(report, "sections", []):
        if section_name == "llm-retry":
            try:
                attempt = int(section_content.split("attempt ")[1].split("/")[0])
            except (IndexError, ValueError):
                pass

    # Call-phase skips (e.g. needs_model with no baseline seeded) never invoke
    # the runner — recording them via _last_result heuristics copied the
    # PREVIOUS test's stats/tool_calls into their rows (found in pilot-4 when
    # a failed setup cascaded 8 skips). Record as skipped, no stats, and let
    # the aggregator exclude them from pass rates.
    if report.skipped:
        _benchmark_results.append({
            "test_id": report.nodeid, "passed": False, "skipped": True,
            "duration_s": round(duration, 1), "tier": tier, "attempt": 1,
        })
        return

    # Pull token/cost stats from the last run_claude result
    from .runner import _last_result
    stats = _last_result.stats if _last_result else {}

    # Classify failure mode: explicit fail_with_mode tag wins, then heuristics.
    # "outcome" (facts + rubric verdict, tests/llm/grading/) is recorded for
    # passed AND failed rows — passing-row facts enable post-hoc re-scoring.
    failure_mode = None
    recovered = False
    outcome = None
    for prop_name, prop_value in getattr(report, "user_properties", []):
        if prop_name == "outcome":
            outcome = prop_value
        elif not report.passed and prop_name == "failure_mode":
            failure_mode = prop_value
        elif not report.passed and prop_name == "recovered":
            recovered = bool(prop_value)
    if failure_mode is None and not report.passed and _last_result:
        if _last_result.is_error and "Timed out" in _last_result.final_text:
            failure_mode = "timeout"
        elif not _last_result.tool_names:
            failure_mode = "no_mcp_tool"
        else:
            failure_mode = "wrong_tool"

    entry = {
        "test_id": report.nodeid,
        "passed": report.passed,
        "duration_s": round(duration, 1),
        "tier": tier,
        "attempt": attempt,
        **stats,
    }
    if failure_mode:
        entry["failure_mode"] = failure_mode
    if recovered:
        entry["recovered"] = True
    if outcome is not None:
        entry["outcome"] = outcome
    _benchmark_results.append(entry)

    # Persist NDJSON log for debugging
    if _last_result and _last_result.raw_ndjson:
        log_dir = _RUNS_DIR / "ndjson_logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_name = re.sub(r'[<>:"/\\|?*]', '_', _short_test_id(report.nodeid))
        suffix = f"_attempt{attempt}" if attempt > 1 else ""
        (log_dir / f"{log_name}{suffix}.ndjson").write_text(
            _last_result.raw_ndjson, encoding="utf-8",
        )


def _fmt_tokens(n: int) -> str:
    """Format token count as compact string (e.g. 8.5k, 1.2M)."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def _short_test_id(test_id: str) -> str:
    """Extract short test name from nodeid (e.g. 'test_foo[bar]' → 'bar')."""
    # "tests/llm/test_02_tool_selection.py::test_tool_selection[list_spaces]" → "list_spaces"
    # "tests/llm/test_04_workflows.py::test_workflow[bar_then_typical]" → "bar_then_typical"
    if "[" in test_id:
        return test_id.split("[")[-1].rstrip("]")
    # "tests/llm/test_01_setup.py::test_create_baseline" → "test_create_baseline"
    return test_id.split("::")[-1]


def pytest_sessionfinish(session, exitstatus):
    """Write benchmark JSON + detailed markdown report."""
    if not _benchmark_results:
        return

    runs_dir = _RUNS_DIR
    runs_dir.mkdir(parents=True, exist_ok=True)

    total = len(_benchmark_results)
    passed = sum(1 for r in _benchmark_results if r["passed"])
    total_time = sum(r["duration_s"] for r in _benchmark_results)

    # Per-tier stats
    tiers: dict[str, dict] = {}
    for r in _benchmark_results:
        t = r["tier"]
        if t not in tiers:
            tiers[t] = {"total": 0, "passed": 0, "duration_s": 0.0}
        tiers[t]["total"] += 1
        tiers[t]["passed"] += int(r["passed"])
        tiers[t]["duration_s"] = round(tiers[t]["duration_s"] + r["duration_s"], 1)

    for t in tiers.values():
        t["pass_rate"] = round(t["passed"] / t["total"] * 100, 1) if t["total"] else 0

    total_input = sum(r.get("input_tokens", 0) for r in _benchmark_results)
    total_output = sum(r.get("output_tokens", 0) for r in _benchmark_results)
    total_cache = sum(r.get("cache_read_tokens", 0) for r in _benchmark_results)
    total_cost = sum(r.get("cost_usd", 0) for r in _benchmark_results)
    model = os.environ.get("LLM_TESTS_MODEL", "sonnet")
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")

    code_mode = os.environ.get("LLM_TESTS_CODE_MODE", "0")
    code_mode_tests = sum(1 for r in _benchmark_results if r.get("code_mode_active"))

    # Sweep-provided provenance (git SHA, image digest, repeat index — set by
    # scripts/benchmark_sweep.py via LLM_TESTS_RUN_META) + the env knobs that
    # define this run's arm. The aggregator refuses to merge mismatched digests.
    try:
        run_meta = json.loads(os.environ.get("LLM_TESTS_RUN_META", "{}"))
        if not isinstance(run_meta, dict):
            run_meta = {"_bad_run_meta": str(run_meta)}
    except json.JSONDecodeError:
        run_meta = {"_bad_run_meta": os.environ.get("LLM_TESTS_RUN_META", "")}
    run_config = run_meta | {
        "provider": os.environ.get("LLM_TESTS_PROVIDER", "claude"),
        "arm": os.environ.get("LLM_TESTS_ARM", "full"),
        "image": os.environ.get("LLM_TESTS_IMAGE", "openstudio-mcp:dev"),
        "transport": transport_name(),
        "sandbox": os.environ.get("OSMCP_SANDBOX", "auto"),
        "retries": MAX_RETRIES,
        "timeout_base": int(os.environ.get("LLM_TESTS_TIMEOUT_BASE", "120")),
        "timeout_floor": int(os.environ.get("LLM_TESTS_TIMEOUT_FLOOR", "0")),
    }

    summary = {
        "timestamp": ts,
        "model": model,
        "run_config": run_config,
        "retries": MAX_RETRIES,
        "code_mode": code_mode == "1",
        "code_mode_tests": code_mode_tests,
        "total_tests": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total * 100, 1) if total else 0,
        "total_duration_s": round(total_time, 1),
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_cache_read_tokens": total_cache,
        "total_cost_usd": round(total_cost, 4),
        "tiers": tiers,
        "tests": _benchmark_results,
    }

    # --- Write JSON ---
    json_out = runs_dir / "benchmark.json"
    json_out.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # --- Write detailed markdown report ---
    pass_rate = summary["pass_rate"]
    md = []
    md.append(f"# LLM Benchmark Report")
    md.append(f"")
    md.append(f"**Date:** {ts}  ")
    cm_label = "ON" if code_mode == "1" else "OFF"
    md.append(f"**Model:** {model} | **Retries:** {MAX_RETRIES} "
              f"| **CodeMode:** {cm_label}  ")
    md.append(f"**Result:** {passed}/{total} passed ({pass_rate}%) "
              f"in {total_time:.0f}s  ")
    md.append(f"**Tokens:** {_fmt_tokens(total_input)} in "
              f"+ {_fmt_tokens(total_output)} out "
              f"+ {_fmt_tokens(total_cache)} cache "
              f"| **Cost:** ${total_cost:.4f} (notional API pricing)")
    md.append("")

    # Tier summary table
    md.append("## Summary by Tier")
    md.append("")
    hdr = (f"| {'Tier':<6} | {'Passed':>7} | {'Rate':>6} "
           f"| {'Time':>6} | {'Avg':>6} |")
    sep = (f"|{'-'*8}|{'-'*9}|{'-'*8}"
           f"|{'-'*8}|{'-'*8}|")
    md.append(hdr)
    md.append(sep)
    for tier_name in ("setup", "tier1", "tier2", "tier3", "tier4", "progressive"):
        if tier_name not in tiers:
            continue
        ts_ = tiers[tier_name]
        avg = ts_["duration_s"] / ts_["total"] if ts_["total"] else 0
        ratio = f"{ts_['passed']}/{ts_['total']}"
        rate = f"{ts_['pass_rate']}%"
        md.append(f"| {tier_name:<6} | {ratio:>7} | {rate:>6} "
                  f"| {ts_['duration_s']:>5.0f}s | {avg:>5.0f}s |")
    md.append("")

    # Detailed per-test tables, grouped by tier
    md.append("## Detailed Results")
    md.append("")

    for tier_name in ("setup", "tier1", "tier2", "tier3", "tier4", "progressive"):
        tier_tests = [r for r in _benchmark_results if r["tier"] == tier_name]
        if not tier_tests:
            continue

        # Compute column widths from data
        rows = []
        for r in tier_tests:
            name = _short_test_id(r["test_id"])
            status = "PASS" if r["passed"] else "FAIL"
            dur = f"{r['duration_s']:.0f}s"
            turns = str(r.get("num_turns", "?"))
            tools = ", ".join(r.get("tool_calls", [])) or "—"
            in_tok = _fmt_tokens(r.get("input_tokens", 0))
            out_tok = _fmt_tokens(r.get("output_tokens", 0))
            cache = _fmt_tokens(r.get("cache_read_tokens", 0))
            cost = f"${r.get('cost_usd', 0):.4f}"
            attempt = str(r.get("attempt", 1))
            rows.append((name, status, dur, turns, tools,
                         in_tok, out_tok, cache, cost, attempt))

        headers = ("Test", "Result", "Time", "Turns", "Tools",
                   "In Tok", "Out Tok", "Cache", "Cost", "Att")
        # Right-align numeric columns (index 2-9), left-align name+tools
        right_align = {1, 2, 3, 5, 6, 7, 8, 9}
        widths = [max(len(h), max(len(r[i]) for r in rows))
                  for i, h in enumerate(headers)]

        def _fmt_row(vals):
            cells = []
            for i, (v, w) in enumerate(zip(vals, widths)):
                cells.append(f" {v:>{w}} " if i in right_align else f" {v:<{w}} ")
            return "|" + "|".join(cells) + "|"

        md.append(f"### {tier_name}")
        md.append("")
        md.append(_fmt_row(headers))
        md.append("|" + "|".join("-" * (w + 2) for w in widths) + "|")
        for row in rows:
            md.append(_fmt_row(row))
        md.append("")

    # Progressive prompt analysis (L1/L2/L3 pass rates per case)
    progressive_tests = [r for r in _benchmark_results if r["tier"] == "progressive"]
    if progressive_tests:
        md.append("## Progressive Prompt Analysis")
        md.append("")
        md.append("Pass rates by specificity level per case:")
        md.append("")
        # Group by case_id (strip _L1/_L2/_L3 suffix)
        cases: dict[str, dict[str, bool]] = {}
        for r in progressive_tests:
            name = _short_test_id(r["test_id"])
            # "import_floorplan_L1" -> case="import_floorplan", level="L1"
            parts = name.rsplit("_", 1)
            if len(parts) == 2 and parts[1] in ("L1", "L2", "L3"):
                case_id, level = parts
            else:
                continue
            if case_id not in cases:
                cases[case_id] = {}
            cases[case_id][level] = r["passed"]

        md.append(f"| {'Case':<20} | {'L1 (vague)':>10} | {'L2 (moderate)':>13} "
                  f"| {'L3 (explicit)':>13} |")
        md.append(f"|{'-'*22}|{'-'*12}|{'-'*15}|{'-'*15}|")
        for case_id, levels in cases.items():
            l1 = "PASS" if levels.get("L1") else "FAIL" if "L1" in levels else "-"
            l2 = "PASS" if levels.get("L2") else "FAIL" if "L2" in levels else "-"
            l3 = "PASS" if levels.get("L3") else "FAIL" if "L3" in levels else "-"
            md.append(f"| {case_id:<20} | {l1:>10} | {l2:>13} | {l3:>13} |")
        l1_pass = sum(1 for c in cases.values() if c.get("L1"))
        l2_pass = sum(1 for c in cases.values() if c.get("L2"))
        l3_pass = sum(1 for c in cases.values() if c.get("L3"))
        l_total = len(cases)
        md.append("")
        md.append(f"**Summary:** L1={l1_pass}/{l_total} | "
                  f"L2={l2_pass}/{l_total} | L3={l3_pass}/{l_total}")
        md.append("")

    # ToolSearch overhead analysis
    ts_counts = [r.get("toolsearch_count", 0) for r in _benchmark_results]
    if any(ts_counts):
        avg_ts = sum(ts_counts) / len(ts_counts) if ts_counts else 0
        max_ts = max(ts_counts) if ts_counts else 0
        zero_ts = sum(1 for c in ts_counts if c == 0)
        md.append("## Tool Discovery Overhead")
        md.append("")
        md.append(f"| Metric | Value |")
        md.append(f"|--------|-------|")
        md.append(f"| Avg ToolSearch calls/test | {avg_ts:.1f} |")
        md.append(f"| Max ToolSearch calls | {max_ts} |")
        md.append(f"| Tests with 0 ToolSearch | {zero_ts}/{len(ts_counts)} |")
        md.append("")

    # Failure mode analysis
    failed_tests = [r for r in _benchmark_results if not r["passed"]]
    if failed_tests:
        modes = {}
        for r in failed_tests:
            m = r.get("failure_mode", "unknown")
            modes[m] = modes.get(m, 0) + 1
        md.append("## Failure Mode Analysis")
        md.append("")
        md.append("| Mode | Count | Description |")
        md.append("|------|-------|-------------|")
        mode_desc = {
            "wrong_tool": "MCP tool called but not the expected one",
            "no_mcp_tool": "No MCP tool called (stuck in builtins)",
            "timeout": "Timed out before completing",
            "tool_error": "Expected tool called but returned ok:false",
            "wrong_args": "Expected tool called with wrong argument values",
            "outcome_mismatch": "Tools ran but outcome checks failed (EUI/verifier)",
            "unknown": "Failure mode not classified",
        }
        for m, count in sorted(modes.items(), key=lambda x: -x[1]):
            md.append(f"| {m} | {count} | {mode_desc.get(m, '')} |")
        md.append("")

        md.append("## Failed Tests")
        md.append("")
        for r in failed_tests:
            name = _short_test_id(r["test_id"])
            tools = " -> ".join(r.get("tool_calls", [])) or "no tools called"
            mode = r.get("failure_mode", "?")
            md.append(f"- **{name}** ({r['tier']}, {mode}): {r['duration_s']:.0f}s, "
                      f"{r.get('num_turns', '?')} turns, tools: {tools}")
        md.append("")

    md_out = runs_dir / "benchmark.md"
    md_out.write_text("\n".join(md), encoding="utf-8")

    # --- Append to history ---
    history_file = runs_dir / "benchmark_history.json"
    history: list = []
    if history_file.exists():
        try:
            history = json.loads(history_file.read_text())
        except (json.JSONDecodeError, OSError):
            history = []
    # Keep last 50 runs
    history.append({k: v for k, v in summary.items() if k != "tests"})
    history = history[-50:]
    history_file.write_text(json.dumps(history, indent=2), encoding="utf-8")

    # --- Console summary ---
    print(f"\n{'='*70}")
    print(f"LLM Benchmark: {passed}/{total} passed ({pass_rate}%) | "
          f"Model: {model} | {total_time:.0f}s")
    print(f"Tokens: {_fmt_tokens(total_input)} in + "
          f"{_fmt_tokens(total_output)} out + "
          f"{_fmt_tokens(total_cache)} cache | Cost: ${total_cost:.4f}")
    for tier_name in ("setup", "tier1", "tier2", "tier3", "tier4", "progressive"):
        if tier_name not in tiers:
            continue
        ts_ = tiers[tier_name]
        print(f"  {tier_name}: {ts_['passed']}/{ts_['total']} "
              f"({ts_['pass_rate']}%) in {ts_['duration_s']:.0f}s")
    if failed_tests:
        print(f"Failed: {', '.join(_short_test_id(r['test_id']) for r in failed_tests)}")
    print(f"Report: {md_out}")
    print(f"History: {history_file} ({len(history)} runs)")
    print(f"{'='*70}")
