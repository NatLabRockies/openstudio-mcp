# LLM benchmarking: Code Mode re-test with client tool search off (2026-12)

In April, Code Mode (`OSMCP_CODE_MODE=1`, FastMCP's server-side `search` /
`get_schema` / `execute` tools) took the progressive suite from 95.3% to 24.0%
([archived report](../archived/codemode-benchmark-2026-04-05.md)). That run had
Claude Code's own tool search on as well, so the agent had two discovery layers
stacked. This re-test turns client tool search off and compares Code Mode off
and on in the same client.

**Answer: the collapse does not reproduce, with tool search off or on.** With
tool search off, Code Mode passes 93.0% against 94.7% without it, and cuts
cache-read tokens by about 55%. It fails a different set of cases, and the same
ones each time. How much of the remaining gap is real is unclear: the grader is
not symmetric between the arms (see [Grading asymmetry](#grading-asymmetry),
#303). With tool search on (Claude Code's default), one run each gives 94.9% with
Code Mode and 92.4% without. Without Code Mode, the agent often calls deferred
tools with empty arguments before loading their schemas
([Tool search on](#tool-search-on)). The April cause is not isolated. Model,
Claude Code, FastMCP and the `fastmcp[code-mode]` extra have all changed since then.

## Setup

| | |
|---|---|
| Client | Claude Code CLI 2.1.348, `claude-sonnet-5-5`, `ENABLE_TOOL_SEARCH=false` (sweep arm `nodiscovery`): with Code Mode off, all tool schemas are sent up front |
| Isolation | `--strict-mcp-config --setting-sources project`: no user MCP servers, hooks or plugins |
| Server image | local build `openstudio-mcp:codemode-retest` (`sha256:af0178429746…`), including the `fastmcp[code-mode]` extra (#296) |
| Harness | branch `test/opencode-llm-backend`: `59e8c8e` for the first pair of runs, `279faa5` for the repeats. The harness fixes are in #297. |
| Suite | `test_01_setup.py` + `test_06_progressive.py`, 157 tests |
| Budget | harness default `LLM_TESTS_TIMEOUT_BASE=120` (300 s for simulation cases), 0 retries. **Not** the 600 s budget of the current baseline, so not comparable with it. |
| Sandbox | `OSMCP_SANDBOX=posix`: with the default `auto`, Landlock blocks reads on Docker Desktop for Mac bind mounts and every measure fails (#299) |
| Repeats | 3 per arm, 2026-12-15 and 2026-12-16 (macOS, Docker Desktop) |

Every row in both arms made 0 ToolSearch calls. With Code Mode on, 156 of 157
rows used `execute`, about 400 times per run.

Before the re-test could run, four problems had to be fixed:

1. The image lacked `pydantic-monty`, so `execute` failed with Code Mode on
   (#296). This may also have affected the April run.
2. Landlock on Docker Desktop for Mac (#299; the harness passes `OSMCP_SANDBOX` through, #297).
3. The Claude backend loaded the user's global MCP servers and hooks into the
   agent under test. With tool search off, that was about 373k tokens per turn (#297).
4. Code Mode setup simulations were graded "unknown" because `get_run_status`
   ran inside `execute`. They are now graded from the server's run record (#297).

## Results

| | Code Mode off | Code Mode on |
|---|---|---|
| Passed, per run | 147, 149, 150 | 147\*, 145, 146 |
| Passed, pooled | 446/471 (94.7%) | 438/471 (93.0%) |
| Cache-read tokens per run | 63.0M | 28.3M (−55%) |
| Output tokens per run | 119k | 136k (+15%) |
| Turns per run | 779 | 732 (−6%) |
| Cost per run (list price) | $12.96 | $11.74 (−9%) |
| Wall time per run | 29.6 min | 32.2 min (+9%) |

Token, turn, cost and time figures are means. For Code Mode off they cover all
three runs. For Code Mode on they cover the two clean repeats only.

\* The first Code Mode run lost 18 cases to the setup grading bug (fix 4
above). The number shown is that run plus a rerun of setup and those 18 cases.

## Which cases fail

The two arms fail different cases. Most failures repeat in every run, so this is
not run-to-run noise.

| Case | Off (of 3) | On (of 3) | Failure |
|---|---|---|---|
| air_loop_details L1, L2 | 3, 3 | 0, 0 | off: called `list_air_loops`, not `get_air_loop_details` |
| run_simulation L1, L2 | 3, 3 | 0, 0 | off: first `run_simulation` call returned `ok:false` (no weather file), then recovered |
| run_qaqc L2 | 3 | 0 | off: first `validate_model` call returned `ok:false` |
| bcl_search L1 | 3 | 0 | off: first `find_measure` call returned `ok:false` |
| test_measure L1, create_building L1, plant_loop_details L2 | 1 each | 0 | |
| materials L1, L2 | 0, 0 | 3, 3 | on: used generic `list_model_objects` instead of `list_materials` |
| thermal_zones L1, L2 | 0, 0 | 3, 3 | on: used `list_model_objects` instead of `list_thermal_zones` |
| import_floorplan L1 | 0 | 3 | on: wrong tool |
| measure_replace_terminals L1, L2, L3 | 0, 1, 0 | 2, 3, 3 | on: grading artifact, see below |
| compare_runs L1, L2 | 0, 0 | 2, 2 | on: called the `extract_*` tools in a loop instead of `compare_runs` |
| sim_errors L1, space_type_info L1, subsurfaces L1 | 0 | 1 each | on: wrong tool |
| infiltration L1 | 3 | 3 | both: never called `create_infiltration` |

## Tool search on

Two extra runs with Claude Code's default tool search on (sweep arm `full`,
2026-12-16), with the same image, harness and suite. One run each, so read
differences of a few tests as noise.

| | Tool search on, Code Mode off | Tool search on, Code Mode on |
|---|---|---|
| Passed | 145/157 (92.4%) | 149/157 (94.9%) |
| ToolSearch calls | 63 | 157, exactly 1 per test (April: 5.8 per test) |
| Rows with a rejected empty-argument call | 36 | 0 |
| Cache-read tokens | 15.1M | 16.8M |
| Output tokens | 139k | 145k |
| Turns | 952 | 853 |
| Cost (list price) | $11.38 | $11.55 |
| Wall time | 32.1 min | 34.7 min |

**All four configurations:**

| | Tool search off | Tool search on |
|---|---|---|
| Code Mode off | 94.7% (3 runs) | 92.4% (1 run) |
| Code Mode on | 93.0% (3 runs) | 94.9% (1 run) |

**With tool search on and Code Mode off, the agent often calls a deferred tool
before loading its schema.** It sends empty arguments (`{}`). In 36 of 157
tests, at least one such call was rejected with "Missing required argument";
the agent then usually retried with arguments and finished the task. That
pattern never appears in the other three configurations. It explains 10 of the
12 failures, because the grader is strict about the first call: the first call
returned `ok:false` (add_hvac L2, run_qaqc L2, thermostat L2, ems_edit L2), its
pinned arguments were missing (set_wwr L2, create_loads L2, both
replace_terminals L1 cases), or the measure run failed (measure_replace_terminals
L2). thermostat L3 is worse. `adjust_thermostat_setpoints` has only optional
arguments, so the empty call was accepted and applied a zero offset before the
agent called it again with `cooling_offset_f: 2`. The other two failures,
run_simulation L1 and L2, are the same missing-weather first call as with tool
search off.

With Code Mode on, each test made one ToolSearch call, which loaded the three
Code Mode tools. After that the agent worked through them, with none of April's
repeated searching. Its failures are measure_replace_terminals L1 to L3 (the
grading artifact below), import_floorplan L1, air_loop_details L2,
plant_loop_details L1, infiltration L1 and shift_schedule L3. All except
measure_replace_terminals are wrong-tool failures.

## Which cases fail

The two arms fail different cases. Most failures repeat in every run, so this is
not run-to-run noise.

| Case | Off (of 3) | On (of 3) | Failure |
|---|---|---|---|
| air_loop_details L1, L2 | 3, 3 | 0, 0 | off: called `list_air_loops`, not `get_air_loop_details` |
| run_simulation L1, L2 | 3, 3 | 0, 0 | off: first `run_simulation` call returned `ok:false` (no weather file), then recovered |
| run_qaqc L2 | 3 | 0 | off: first `validate_model` call returned `ok:false` |
| bcl_search L1 | 3 | 0 | off: first `find_measure` call returned `ok:false` |
| test_measure L1, create_building L1, plant_loop_details L2 | 1 each | 0 | |
| materials L1, L2 | 0, 0 | 3, 3 | on: used generic `list_model_objects` instead of `list_materials` |
| thermal_zones L1, L2 | 0, 0 | 3, 3 | on: used `list_model_objects` instead of `list_thermal_zones` |
| import_floorplan L1 | 0 | 3 | on: wrong tool |
| measure_replace_terminals L1, L2, L3 | 0, 1, 0 | 2, 3, 3 | on: grading artifact, see below |
| compare_runs L1, L2 | 0, 0 | 2, 2 | on: called the `extract_*` tools in a loop instead of `compare_runs` |
| sim_errors L1, space_type_info L1, subsurfaces L1 | 0 | 1 each | on: wrong tool |
| infiltration L1 | 3 | 3 | both: never called `create_infiltration` |

## Tool search on

One extra run with Claude Code's default tool search on and Code Mode on, with
the same image, harness and suite (sweep arm `full`, 2026-12-16):

| | Tool search on, Code Mode on (1 run) |
|---|---|
| Passed | 149/157 (94.9%) |
| ToolSearch calls | 157, exactly 1 per test (April: 5.8 per test) |
| `execute` calls | 332 |
| Cache-read tokens | 16.8M |
| Output tokens | 145k |
| Turns | 853 |
| Cost (list price) | $11.55 |
| Wall time | 34.7 min |

Each test made one ToolSearch call, which loaded the three Code Mode tools. After
that the agent worked through them, with none of the repeated searching seen in
April. The failures are measure_replace_terminals L1 to L3 (the grading artifact
below), import_floorplan L1, air_loop_details L2, plant_loop_details L1,
infiltration L1 and shift_schedule L3. All except measure_replace_terminals are
wrong-tool failures.

The matching run without Code Mode (tool search on, Code Mode off) was not part
of this re-test.

### Grading asymmetry

`test_06_progressive.py` reads tool calls and results from the client's
top-level `tool_use` blocks. Calls made inside `execute` are named from the
code (`code_mode_tool_calls`), but their arguments and results are not visible.
Three checks therefore behave differently with Code Mode on (#303):

- **First call returned `ok:false`** (`tool_ok`) can never fail, because no
  result is visible. With Code Mode off, this check caused 14 of the 25
  failures (run_simulation, run_qaqc, bcl_search, test_measure, create_building).
  The Code Mode arm may have hit the same first-call errors without being scored for them.
- **Pinned argument values** (`_assert_expected_args`) are skipped.
- **The measure_replace_terminals outcome grade** needs the `create_measure`
  name argument. When `create_measure` ran inside `execute`, the grade fails with
  "no accepted create_measure call with a name": that is 8 of the Code Mode arm's failures.

Counting only tool choice ("expected one of … got"), the one check both arms
see the same way, Code Mode off fails 10 of 471 rows and Code Mode on fails 25.
On that measure, Code Mode costs about 3 points, concentrated in four case
families where the agent picked a generic or lower-level tool.

Tool names built at run time inside `execute` (`call_tool(name, …)`) are also
invisible to the grader, so a correct call made that way would be scored as a wrong tool.

### Retrofit fixture

In both arms the baseline and retrofit simulations used by `compare_runs` give
the same EUI: the retrofit changes thermostat setpoints on a model with no HVAC (#301).
