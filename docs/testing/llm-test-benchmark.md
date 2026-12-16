# LLM Test Benchmark Report

> **Comparability epoch break (2026-08-05).** Realism-rework phases 0-3
> landed on `feat/llm-benchmark-realism`: prompts no longer lowercased,
> pass criteria deepened (tool `ok` flag, pinned argument values, pinned
> EUI outcomes), L3 trimmed to `L3_KEEP` (29 of 60 cases), +16 coverage
> cases, full-chain prompts gained an explicit weather step (their sims
> silently failed before). Runs from the next baseline (Run 17) onward are
> NOT comparable with Runs <= 16 below. `export_measure` rows refer to a
> tool since removed from the roster.

## HTTP vs stdio transport (v1.3.0, 2026-11)

Same suite (344 tests) over the shared HTTP server and over stdio, on Opus,
Sonnet and Haiku 5.5: no pass-rate difference held up under reruns. Details,
behaviour differences and server issues found:
[llm-benchmarking-http-vs-stdio.md](llm-benchmarking-http-vs-stdio.md).

## Code Mode re-test, client tool search off (2026-12)

April's Code Mode collapse (95.3% to 24.0%) does not reproduce. With Claude
Code's own tool search off, Sonnet passes 93.0% with Code Mode against 94.7%
without, over 3 repeats of 157 tests, with about 55% fewer cache-read tokens.
With tool search on, 3 runs each give 94.5% with Code Mode and 93.2%
without; without Code Mode, the agent often calls deferred tools with empty
arguments first. The two arms fail different cases, and the grader does not score calls
made inside `execute` the same way, so the gap is not a clean measure. Details:
[llm-benchmarking-codemode-2026-12.md](llm-benchmarking-codemode-2026-12.md).

## Current baseline — outcome-graded matrix at a 600 s completion budget (2026-08)

The citable numbers come from the frozen v1.2.1 rerun collection merged
with 600 s re-runs of its timed-out rows (protocol below), two-gate
grading: gate 1 routing (accept-set tool called, first call ok) and gate 2
outcome (deterministic artifact grading against a versioned rubric,
currently `1.3`). 18 hard tasks per cell, n=3 repeats, retries disabled,
one pinned image + harness per sweep (`v1.2.1 = 8e2673d`, image rebuilt
from the tag). Every leg passes the contamination detector
(`scripts/benchmark_check_leg.py`); the aggregator refuses to pool legs
from different harness commits or images (`--ignore-harness` /
`--ignore-digest` to override), so a drifted rerun fails loudly. Rubric
1.2 hardened two graders after external review (per-surface roof
criterion; EMS setback on all 10 zones), validated as **0 of 391**
verdict flips on prior recorded facts. Raw leg JSONs live outside git
(local `results/`, deposited with the release DOI); aggregates regenerate
via `python scripts/benchmark_aggregate.py results/paper-v1.2.1-merged`.

### The 600 s completion budget (merge protocol)

The original collection ran with a 120 s per-task ceiling. A row that hit
that ceiling is a censored observation — the run did not finish, which
says the task was slow, not that the work was wrong. At 600 s every
previously timed-out row completes, and the strong tiers' median
substituted duration (121-139 s) sits just past the old cap. The merged
dataset (`results/paper-v1.2.1-merged`, built by
`scripts/benchmark_build_t600_dataset.py`):

- keeps every row that completed under 120 s (pass or graded fail)
  unchanged;
- substitutes every timed-out failing row with its 600 s re-run at the
  same (model, arm, task, repeat) — **outcome-blind**: the re-run verdict
  stands even when it fails grading, so substitution cannot selectively
  inflate pass rates;
- reports needing >120 s as latency, not a correctness failure; a row
  that still fails at 600 s (graded miss or second timeout) remains a
  correctness failure.

Disclosure: kept rows are conditioned on having finished under 120 s;
substituted rows are fresh draws, not extensions of the censored runs.
Merged numbers are a different quantity from the 120 s originals and are
never mixed with them; the originals are archived unmodified alongside
the re-runs and `MERGE_MANIFEST.md` (all 73 substitutions, old and new
verdict per row).

### Sweeps

`paper-v1.2.1` (57 legs, 120 s), `paper-v1.2.1-t600fix` (48 legs, 600 s
re-runs covering the 56 timed-out rows), `opus48-v1.2.1` +
`opus48-v1.2.1-t600` (15 + 15 legs, the Opus 4.8 collection),
`paper-v1.2.1-t240` (12 legs, 240 s control), `paper-v1.2.1-codegen`
(6 legs, Arm C — untouched by the merge: its failures are graded misses
at 17-57 s, not timeouts).

Full arm (all assistance layers on), outcome versus routing pass over the
progressive tasks (16 tasks x 3 repeats = 48 trials per cell), merged
600 s budget:

| Model | Outcome | Routing | Gap |
|---|---|---|---|
| Opus 4.6 | 100.0% | 100.0% | 0.0 |
| Opus 4.8 | 97.9% | 100.0% | 2.1 |
| Sonnet 4.6 | 91.7% | 100.0% | 8.3 |
| Haiku 4.5 | 72.9% | 89.6% | 16.7 |
| GPT-5.4 | 100.0% | 100.0% | 0.0 |
| GPT-5.4-mini | 93.8% | 93.8% | 0.0 |

Latency (reported instead of timeout failures; all rows, setup included):

| Model | >120 s rows | Share | Median substituted duration |
|---|---|---|---|
| Opus 4.6 | 13/270 | 4.8% | 133 s |
| Opus 4.8 | 22/270 | 8.1% | 121 s |
| Sonnet 4.6 | 27/270 | 10.0% | 139 s |
| Haiku 4.5 | 18/270 | 6.7% | 57 s |
| GPT-5.4 | 5/108 | 4.6% | 101 s |
| GPT-5.4-mini | 9/108 | 8.3% | 106 s |

At an adequate budget the top of the field converges (Opus 4.6, Opus 4.8
and GPT-5.4 at or near ceiling) while Haiku's deficit persists. Haiku's
median substituted duration is under the old cap (57 s): its timed-out
runs wander rather than work, re-run quickly, and mostly still fail
grading. Time rescues the strong tiers; it does not rescue Haiku.

Key ablation results (merged): removing deferred tool search (full to
nodiscovery, all schemas up front) still lifts Haiku +12.5 points (72.9
to 85.4; +16.7 with skills also removed) — the discovery lever is not a
timeout artifact. The 240 s control points the same way (doubling the
budget rescued Sonnet, not Haiku, at 1.35-1.63x cost). Opus 4.8 is
never-wrong-but-slow: 17 of its 18 failures at 120 s were timeouts, its
one graded miss is a single roof task, and it authors custom measures
(create_measure, test_measure, apply_measure) instead of discovering the
bundled one. Arm C (no MCP server, agent scripts the SDK directly):
Sonnet 15/18, GPT-5.4 15/18 on six simpler outcome-graded tasks.
Methodology details:
[`llm-testing-methodology.md`](llm-testing-methodology.md).

---

**Everything below this line is the routing-era historical record**
(epoch break above). Those pass rates counted tool selection only and are
NOT comparable with the outcome-graded numbers.

## Latest Run Summary (historical, routing-era)

| Run | Date | Model | Tests | Passed | Rate | Runtime | Notes |
|-----|------|-------|-------|--------|------|---------|-------|
| **15** | **2026-04-05** | **sonnet** | **129** | **123** | **95.3%** | **69 min** | **Progressive-only re-run, CodeMode A/B baseline. 6 fail — edit_measure L1/L2/L3 regression, thermal_zones_L1, test_measure_L1, zone_equipment_priority_L3.** |
| 14 | 2026-03-28 | sonnet | 180 | 170 | 94.4% | 157 min | Full suite cross-model sweep baseline. 10 fail (eval + workflow). Also ran haiku (160/180 = 88.9%) and opus (170/180 = 94.4%) same day. |
| 13 | 2026-03-26 | sonnet | 230 | 160 | 95.8% | 151 min | Post #40 fix + test audit. 7 fail (3 qaqc, 3 measure quality, 1 sim_L1). |

*Cost is notional API pricing from Claude Code CLI — free on Claude Max.*

## Cross-Run Experiments

Comparative runs:

| Experiment | Date | Variants | Finding |
|---|---|---|---|
| Cross-model sweep | 2026-03-28 | haiku / sonnet / opus, same 180-test suite | haiku 88.9% / sonnet 94.4% / opus 94.4%. Opus matches sonnet but costs ~1.7×. Haiku is 40% cheaper at the cost of 5.5pp. |
| FastMCP CodeMode A/B | 2026-04-05 | CodeMode OFF / ON, same 129 progressive tests | OFF 95.3% / ON **24.0%** — 71pp regression. See [`../archived/codemode-benchmark-2026-04-05.md`](../archived/codemode-benchmark-2026-04-05.md). |
| CodeMode re-test | 2026-12-15/16 | CodeMode OFF / ON × client tool search off / on (3 repeats each), 157 setup + progressive tests | Tool search off: OFF 94.7% / ON 93.0%, ON uses ~55% fewer cache-read tokens. Tool search on: OFF 93.2% / ON 94.5%. Grading is asymmetric for calls inside `execute`. See [`llm-benchmarking-codemode-2026-12.md`](llm-benchmarking-codemode-2026-12.md). |

## Per-Tool Discovery Matrix

One row per progressive case. L1=vague, L2=moderate, L3=explicit.

| Case | Tool(s) | L1 | L2 | L3 | Flaky? | Added | Notes |
|------|---------|----|----|-----|--------|-------|-------|
| import_floorplan | import_floorspacejs | PASS | PASS | PASS | L1 | Run 2 | Was FAIL L1 until Run 13 |
| add_hvac | add_baseline_system | PASS | PASS | PASS | L1 | Run 2 | Was flaky L1 before docstring fix (Run 3) |
| view_model | view_model | PASS | PASS | PASS | — | Run 2 | |
| set_weather | change_building_location | PASS | PASS | PASS | — | Run 2 | |
| run_qaqc | run_qaqc_checks | PASS | PASS | PASS | — | Run 2 | Accepts pre-sim QA tools too |
| create_building | create_new_building | PASS | PASS | PASS | — | Run 2 | |
| add_pv | add_rooftop_pv | PASS | PASS | PASS | — | Run 2 | |
| thermostat | adjust_thermostat_setpoints | PASS | PASS | PASS | L1 | Run 2 | Was flaky L1 until prompt used offsets (Run 3) |
| list_spaces | list_spaces | PASS | PASS | PASS | — | Run 2 | |
| schedules | get_schedule_details | PASS | PASS | PASS | — | Run 2 | |
| inspect_component | get_component_properties | PASS | PASS | PASS | — | Run 5 | Generic access test |
| modify_component | set_component_properties | PASS | PASS | PASS | — | Run 5 | Generic access test |
| list_dynamic_type | list_model_objects | PASS | PASS | PASS | L1 | Run 5 | Was FAIL L1 until Run 13 |
| floor_area | get_building_info | PASS | PASS | PASS | — | Run 5 | |
| materials | list_materials | PASS | PASS | PASS | — | Run 5 | |
| thermal_zones | list_thermal_zones | PASS | PASS | PASS | — | Run 5 | |
| subsurfaces | list_subsurfaces | PASS | PASS | PASS | — | Run 5 | |
| surface_details | get_surface_details | PASS | PASS | PASS | — | Run 5 | |
| run_simulation | run_simulation | FAIL | PASS | PASS | L1 | Run 6 | Was PASS until Run 13 — L1 flaky |
| get_eui | extract_summary_metrics | PASS | PASS | PASS | — | Run 6 | |
| end_use_breakdown | extract_end_use_breakdown | PASS | PASS | PASS | — | Run 6 | |
| hvac_sizing | extract_hvac_sizing | PASS | PASS | PASS | — | Run 6 | |
| set_wwr | set_window_to_wall_ratio | PASS | PASS | PASS | L1 | Run 6 | |
| replace_windows | replace_window_constructions | PASS | PASS | PASS | — | Run 6 | |
| construction_details | get_construction_details | PASS | PASS | PASS | — | Run 6 | |
| check_loads | get_load_details | PASS | PASS | PASS | L1 | Run 6 | Was FAIL L1 until Run 13 |
| create_loads | create_people_definition + create_lights_definition | PASS | PASS | PASS | L1 | Run 6 | |
| create_plant_loop | create_plant_loop | PASS | PASS | PASS | — | Run 6 | |
| schedule_details | get_schedule_details | PASS | PASS | PASS | L1 | Run 6 | |
| space_type_info | get_space_type_details | PASS | PASS | PASS | — | Run 6 | |
| set_run_period | set_run_period | PASS | PASS | PASS | — | Run 6 | |
| ideal_air | enable_ideal_air_loads | PASS | PASS | PASS | L1 | Run 6 | |
| save_model | save_osm_model | PASS | PASS | PASS | L1 | Run 6 | |
| add_ev | add_ev_load | PASS | PASS | PASS | — | Run 6 | |
| list_measures | list_custom_measures | PASS | PASS | PASS | — | Run 8 | Measure authoring |
| create_measure | create_measure | PASS | PASS | PASS | — | Run 8 | |
| test_measure | test_measure | PASS | PASS | PASS | — | Run 8 | |
| export_measure | export_measure (REMOVED from roster) | FAIL | FAIL | PASS | L1+L2 | Run 8 | Historical; tool no longer registered |
| edit_measure | edit_measure | PASS | PASS | PASS | — | Run 8 | |
| replace_terminals_cooled_beam | replace_air_terminals | PASS | PASS | PASS | — | Run 8 | CooledBeam 2-pipe docstring works well |
| measure_replace_terminals | create_measure | PASS | PASS | PASS | — | Run 8 | Agent chose measure authoring path at L1 |
| zone_equipment_priority | set_zone_equipment_priority | PASS | PASS | PASS | — | Run 8 | Prompt must add equipment first |
| **Totals** | | **39/42** | **40/42** | **42/42** | | | |

**Summary:** L1=93%, L2=95%, L3=100% (Run 13: 3 previously-failed L1s now passing)

*Run 8 cases (measure authoring, cooled beam) tested separately — not yet in main suite run.*

## Per-Tier Summary (Run 13)

| Tier | Passed | Total | Rate | Notes |
|------|--------|-------|------|-------|
| setup | 5 | 5 | 100% | |
| tier1 | 4 | 4 | 100% | |
| tier2 | 16 | 19 | 84% | 3 qaqc failures |
| tier3 | 24 | 26 | 92% | +63 skipped |
| tier4 | 3 | 3 | 100% | |
| progressive | 108 | 110 | 98% | 1 run_simulation_L1 fail, rest passing |
| **Total** | **160** | **167** | **95.8%** | +63 skipped |

## Workflow Tests

| Workflow | Required Tools | Result | Notes |
|----------|---------------|--------|-------|
| Add VAV reheat | load + list_thermal_zones + add_baseline_system | PASS | |
| Add DOAS | load + list_thermal_zones + add_doas_system | PASS | |
| Add VRF | load + list_thermal_zones + add_vrf_system | PASS | |
| Set weather | load + change_building_location | PASS | |
| Add PV | load + add_rooftop_pv | PASS | |
| Delete space | load + list_spaces + delete_object | PASS | |
| Bar building | create_bar_building + list_spaces | PASS | |
| New building | create_new_building | PASS | |
| Bar then typical | create_bar + change_building_location + create_typical | PASS | |
| Import floorspacejs | import_floorspacejs + list_files | PASS | |
| Surface matching | create_space_from_floor_print x2 + match_surfaces | PASS | |
| FloorspaceJS to typical | import + weather + create_typical + sim | PASS | Was FLAKY, passed Run 13 |
| Envelope retrofit | load + set_wwr + replace_windows | PASS | Run 6+ |
| Create+assign loads | load + create_people + create_lights | PASS | Run 6+ |
| Plant loop w/ boiler | load + create_plant_loop + add_supply_equipment | PASS | Run 6+ |
| Extract results chain | extract_summary_metrics + extract_end_use_breakdown | PASS | Run 6+ |
| HVAC chilled beam comparison | load + replace_air_terminals + sim + extract | PASS | 22 turns (sim recovery) |

## Token & Cost Profile

| Tier | Avg In | Avg Out | Avg Cache | Avg Cost | Avg Turns |
|------|--------|---------|-----------|----------|-----------|
| setup | — | — | — | — | — |
| tier1 | ~10 | ~400 | ~45k | $0.06 | 3 |
| tier2 | ~15 | ~800 | ~80k | $0.10 | 5 |
| tier3 | ~10 | ~500 | ~50k | $0.07 | 3 |
| progressive | ~10 | ~400 | ~45k | $0.06 | 3 |
| measure authoring | ~9 | ~600 | ~64k | $0.06 | 4 |
| cooled beam workflow | 30 | 2.8k | 495k | $0.28 | 22 |

## Run History

| Run | Date | Tests | Passed | Rate | Cost | Changes |
|-----|------|-------|--------|------|------|---------|
| 1 | 2026-03-05 | 50 | 22 | 44.0% | $9.31 | Baseline (no system prompt, wrong model path) |
| 2 | 2026-03-06 | 90 | 75 | 83.3% | $11.55 | + system prompt, model path fix, pre-check |
| 3 | 2026-03-07 | 90 | 82 | 91.1% | $11.39 | + test def fixes, tool description improvements |
| 4 | 2026-03-07 | 90 | 84 | 93.3% | $11.62 | No code changes (stability run) |
| 5 | 2026-03-10 | 107 | 103 | 96.3% | $8.87 | + generic access tests, test cleanup |
| 6 | 2026-03-11 | 159 | 153 | 96.2% | — | + 16 progressive cases, 4 workflows, sim setup |
| 7 | 2026-03-12 | 159 | 155 | 97.5% | — | Test consolidation (no tool/prompt changes) |
| 8* | 2026-03-13 | 25 | 23 | 92.0% | $3.01 | Measure authoring + cooled beam (separate runs) |
| 9a | 2026-03-19 | 9 | 9 | 100% | $0.79 | Tool routing A/B baseline (pre-docstring-hardening) |
| 9b | 2026-03-19 | 9 | 9 | 100% | $0.79 | Tool routing A/B post-hardening (neutral delta) |
| 10 | 2026-03-19 | 172 | 166 | 96.5% | — | Full regression after tool routing (tags, recommend_tools, search_api, docstrings). No regressions — 6 failures all known flaky. |
| 11 | 2026-03-20 | 171 | 164 | 95.9% | — | Full suite with ToolSearch + wiring recipes + enriched descriptions. 12/12 test_09 pass. 7 failures all known flaky (replace_windows_L1 new — agent called search_api instead). |
| 12 | 2026-03-20 | 170 | 163 | 95.9% | — | Post description enrichment (all 142 tools ≥40 char). Same 7 flaky failures. No regression. |
| 13 | 2026-03-26 | 230 | 160 | 95.8% | — | Post #40 fix + test audit. 63 skipped (test structure). 7 fail: 3 qaqc tier2, 3 measure quality, 1 run_simulation_L1. Previously flaky L1s (import_floorplan, list_dynamic_type, check_loads, thermostat, set_wwr, schedule_details, create_loads) ALL passed. |
| 14 | 2026-03-28 | 180 | 170 | 94.4% | $18.96 | Cross-model sweep baseline (sonnet). 157 min. 10 fail: 9 wrong_tool (2× qaqc, 2× troubleshoot, 1× energy-report, 1× systemd_e2e, 2× measure quality, 1× misc) + 1 timeout. Haiku same day: 160/180 = 88.9%, $11.21, 80 min. Opus same day: 170/180 = 94.4%, $32.23, 185 min. |
| 15 | 2026-04-05 | 129 | 123 | 95.3% | $9.29 | CodeMode A/B baseline (OFF). Progressive-only suite (43 cases × 3). 69 min. 6 fail: edit_measure L1/L2/L3 (all 3 → tool regression), thermal_zones_L1, test_measure_L1, zone_equipment_priority_L3. L1=93.0%, L2=97.7%, L3=95.3%. |
| 16 | 2026-04-05 | 129 | 31 | **24.0%** | $22.35 | **CodeMode A/B experiment (ON) — 71pp regression.** 168 min. 67 wrong_tool + 30 timeout + 1 no_mcp_tool. Feature kept as opt-in toggle, NOT default. See `docs/archived/codemode-benchmark-2026-04-05.md`. |

*Run 8 = combined results from two separate targeted runs (measure authoring 13/15 + cooled beam 10/10).*
*Run 16 is an experimental outlier (CodeMode ON) and is excluded from the main pass-rate timeline in plots.*

## Tool Verification Failures

Only cases where expected tool wasn't called.

| Test | Expected Tool | Actually Called | Root Cause |
|------|--------------|----------------|------------|
| import_floorplan_L1 | import_floorspacejs | (asks for file path) | No path in prompt — structurally vague |
| list_dynamic_type_L1 | list_model_objects | get_sizing_zone_properties | L1 "What sizing parameters?" → explicit tool |
| check_loads_L1 | get_load_details | get_space_details | "What loads?" too vague without direction |
| export_measure_L1 | export_measure | list_custom_measures | Can't discover export without explicit name |
| export_measure_L2 | export_measure | list_custom_measures + list_files | Moderate prompt still insufficient |

## Known Flaky Tests

| Test | Root Cause | Run 13 |
|------|-----------|--------|
| import_floorplan_L1 | No file path in prompt — agent correctly asks for one | PASS |
| list_dynamic_type_L1 | L1 "sizing parameters" too vague, agent uses explicit sizing tools | PASS |
| check_loads_L1 | "What loads?" too vague, agent inspects space instead | PASS |
| thermostat_L1 | Intermittent — "change thermostat settings" needs direction | PASS |
| save_model_L1 | Intermittent | skipped |
| schedule_details_L1 | Intermittent | PASS |
| create_loads_L1 | Intermittent | PASS |
| set_wwr_L1 | Intermittent | PASS |
| ideal_air_L1 | Intermittent | PASS |
| add_hvac_L1 | Intermittent — stable since docstring fix | PASS |
| export_measure_L1/L2 | Tool not discoverable without explicit name | skipped |
| floorspacejs_to_typical | Multi-step workflow chain stalls after step 1 | PASS |
| run_simulation_L1 | Intermittent — "Run a simulation" too vague at L1 | FAIL |
| qaqc tier2 (3 cases) | Agent doesn't call run_qaqc_checks for validation prompts | FAIL |
| measure quality (3 cases) | New tests — measure code quality checks | FAIL |

## Key Lessons & Patterns

1. **System prompt is the biggest lever** — adding anti-loop guidance took pass rate from 44% → 83% in one run
2. **Tool descriptions drive L1 discovery** — adding "HVAC / heating and cooling" keywords to `add_baseline_system` fixed L1 discovery immediately
3. **L1 failures are mostly structural** — vague prompts missing required info (file paths, direction). Correct agent behavior is to ask.
4. **L2 → L3 gap is rare** — once moderate context is given, agents find tools. L3 is 100% across all 42 cases.
5. **Progressive tests are the best diagnostic** — L1/L2/L3 clearly separates tool description gaps from tool design gaps
6. **Multi-step workflows are fragile** — floorspacejs_to_typical consistently stalls. Single-tool discovery is robust.
7. **Retries help** — default retries=2 catches transient failures. retries=1 is useful for first-attempt signal.
8. **Generic access pattern works** — inspect_component/modify_component pass at all levels, validating Phase C's dynamic property access
9. **Claude Code tool search lets agents call a tool before loading its schema** (2026-12). With tool search on (Claude Code's default) and Code Mode off, Sonnet called a deferred tool with empty arguments `{}` before loading its schema; in 34 to 42 of 157 tests per run (3 runs), at least one such call was rejected as "Missing required argument", and the agent then usually retried correctly. Tools with only optional arguments accept the empty call and run with defaults: `adjust_thermostat_setpoints` applied a zero offset. First-call-strict grading counts these as failures. This is client behavior, not a server bug. See [llm-benchmarking-codemode-2026-12.md](llm-benchmarking-codemode-2026-12.md#tool-search-on).

## Running

```bash
# Full suite (~100 min)
LLM_TESTS_ENABLED=1 pytest tests/llm/ -v

# Quick smoke (~12 min, 12 tests)
LLM_TESTS_ENABLED=1 pytest tests/llm/ -m smoke -v

# Progressive only (~60 min, 102 tests)
LLM_TESTS_ENABLED=1 pytest tests/llm/ -m progressive -v

# Single case
LLM_TESTS_ENABLED=1 pytest tests/llm/test_06_progressive.py -k "thermostat_L1" -v
```

Reports written to `LLM_TESTS_RUNS_DIR/benchmark.md` and `benchmark.json`.
After running, copy to `docs/testing/llm-test-benchmark.md`.
