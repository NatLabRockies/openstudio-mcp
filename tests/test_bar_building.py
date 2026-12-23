"""Integration tests for bar building geometry tools.

Tests create_bar_building, create_new_building, and the bar→typical chain.
"""
import asyncio
import json
import uuid
from pathlib import Path

import pytest
from conftest import integration_enabled, server_params, unwrap
from mcp import ClientSession
from mcp.client.stdio import stdio_client


def _unique(prefix: str = "pytest_bar") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


# EPW with companion .stat + .ddy (required by ChangeBuildingLocation measure)
COMSTOCK_EPW = (
    "/opt/comstock-measures/ChangeBuildingLocation"
    "/tests/USA_MA_Boston-Logan.Intl.AP.725090_TMY3.epw"
)


# --- Test 1: create_bar_building with defaults (SmallOffice) ---
@pytest.mark.integration
def test_create_bar_building_default():
    """create_bar_building with defaults creates geometry from empty model."""
    # Validates: create_bar_building defaults generate spaces, zones, surfaces, stories
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("create_bar_building", {}))
                assert res["ok"] is True, f"create_bar_building failed: {res}"
                # Should have created spaces, zones, surfaces
                assert res.get("spaces", 0) > 0, f"No spaces: {res}"
                assert res.get("thermal_zones", 0) > 0, f"No zones: {res}"
                assert res.get("surfaces", 0) > 0, f"No surfaces: {res}"
                assert res.get("building_stories", 0) > 0, f"No stories: {res}"

    asyncio.run(_run())


# --- Test 2: create_bar_building LargeOffice 3 stories ---
@pytest.mark.integration
def test_create_bar_building_large_office():
    """create_bar_building with LargeOffice, 3 stories."""
    # Validates: create_bar_building LargeOffice 3-story generates >= 3 building stories
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("create_bar_building", {
                    "building_type": "LargeOffice",
                    "total_bldg_floor_area": 50000,
                    "num_stories_above_grade": 3,
                    "template": "90.1-2019",
                    "climate_zone": "4A",
                }))
                assert res["ok"] is True, f"create_bar_building failed: {res}"
                assert res.get("spaces", 0) > 0
                assert res.get("building_stories", 0) >= 3

    asyncio.run(_run())


# --- Test 3: create_bar_building RetailStandalone ---
@pytest.mark.integration
def test_create_bar_building_retail():
    """create_bar_building with RetailStandalone."""
    # Validates: create_bar_building RetailStandalone creates spaces from bar geometry
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("create_bar_building", {
                    "building_type": "RetailStandalone",
                    "total_bldg_floor_area": 25000,
                    "num_stories_above_grade": 1,
                    "wwr": 0.15,
                }))
                assert res["ok"] is True, f"create_bar_building failed: {res}"
                assert res.get("spaces", 0) > 0

    asyncio.run(_run())


# --- Test 4: create_bar → create_typical chain ---
@pytest.mark.integration
def test_bar_then_typical_chain():
    """create_bar_building then create_typical_building produces complete model."""
    # Validates: bar -> weather -> create_typical chain produces model with HVAC
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                # Step 1: Create bar geometry
                bar = unwrap(await s.call_tool("create_bar_building", {
                    "building_type": "SmallOffice",
                    "climate_zone": "2A",
                }))
                assert bar["ok"] is True, f"create_bar failed: {bar}"

                # Step 2: Set weather + design days + climate zone AFTER bar
                wr = unwrap(await s.call_tool("change_building_location", {
                    "weather_file": COMSTOCK_EPW,
                }))
                assert wr["ok"] is True, f"change_building_location failed: {wr}"

                # Step 3: Apply typical
                typical = unwrap(await s.call_tool("create_typical_building", {
                    "climate_zone": "ASHRAE 169-2013-2A",
                }))
                assert typical["ok"] is True, f"create_typical failed: {typical}"

                # Verify complete model
                summary = unwrap(await s.call_tool("get_model_summary", {}))
                assert summary["ok"] is True
                counts = summary.get("counts", summary.get("summary", {}))
                total_hvac = counts.get("air_loops", 0) + counts.get("zone_hvac_equipment", 0)
                assert total_hvac > 0, f"No HVAC after bar+typical: {counts}"

    asyncio.run(_run())


# --- Test 5: create_new_building end-to-end ---
@pytest.mark.integration
def test_create_new_building_with_weather():
    """create_new_building creates complete model with weather in one call."""
    # Validates: create_new_building one-call chain produces spaces+zones+HVAC loops
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("create_new_building", {
                    "building_type": "SmallOffice",
                    "total_bldg_floor_area": 10000,
                    "num_stories_above_grade": 1,
                    "weather_file": COMSTOCK_EPW,
                    "template": "90.1-2019",
                }))
                assert res["ok"] is True, f"create_new_building failed: {res}"
                assert res.get("spaces", 0) > 0, f"No spaces: {res}"
                assert res.get("thermal_zones", 0) > 0, f"No zones: {res}"
                assert res.get("air_loops", 0) + res.get("plant_loops", 0) > 0, (
                    f"No HVAC loops: {res}"
                )

    asyncio.run(_run())


# --- Test 6: create_new_building MediumOffice ---
@pytest.mark.integration
def test_create_new_building_medium_office():
    """create_new_building with MediumOffice, 3 stories."""
    # Validates: create_new_building MediumOffice 3-story produces spaces and zones
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("create_new_building", {
                    "building_type": "MediumOffice",
                    "total_bldg_floor_area": 50000,
                    "num_stories_above_grade": 3,
                    "weather_file": COMSTOCK_EPW,
                    "template": "90.1-2019",
                }))
                assert res["ok"] is True, f"create_new_building failed: {res}"
                assert res.get("spaces", 0) > 0
                assert res.get("thermal_zones", 0) > 0

    asyncio.run(_run())


# --- Test: create_new_building without climate_zone or weather returns clear error ---
@pytest.mark.integration
def test_create_new_building_no_climate_zone_error():
    """create_new_building with no weather_file and no climate_zone returns ok:false."""
    # Validates: create_new_building without weather/climate_zone returns ok:false
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("create_new_building", {
                    "building_type": "SmallOffice",
                    "total_bldg_floor_area": 5000,
                    "num_stories_above_grade": 1,
                    "template": "90.1-2019",
                    # No weather_file, no climate_zone
                }))
                assert res["ok"] is False, f"Expected ok:false, got: {res}"
                assert "climate_zone" in res.get("error", "").lower(), (
                    f"Error should mention climate_zone: {res}"
                )

    asyncio.run(_run())


# --- Test 7: SDDC Office seed model loads with FloorspaceJS geometry ---
@pytest.mark.integration
def test_sddc_office_seed_loads():
    """Load SDDC Office seed.osm and verify FloorspaceJS geometry present.

    Phase B preview: confirms seed model with baked-in FloorspaceJS geometry
    loads correctly with expected spaces, surfaces, and space types.
    Full workflow (zones + create_typical) deferred to Phase B.
    """
    # Validates: SDDC Office seed.osm loads with ~44 spaces, ~328 surfaces, 0 zones
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                # Load the SDDC Office seed model (44 spaces, 328 surfaces, 0 zones)
                lr = unwrap(await s.call_tool("load_osm_model", {
                    "osm_path": "/repo/tests/assets/sddc_office/seed.osm",
                }))
                assert lr["ok"] is True, f"load failed: {lr}"
                assert lr.get("spaces", 0) >= 40, f"Expected ~44 spaces: {lr}"
                assert lr.get("thermal_zones", 0) == 0, "Expected 0 zones in seed"

                # Verify surfaces exist
                surfaces = unwrap(await s.call_tool("list_surfaces", {"max_results": 0}))
                assert surfaces["ok"] is True
                assert surfaces["count"] >= 300, f"Expected ~328 surfaces: {surfaces['count']}"

                # Verify space types exist
                sts = unwrap(await s.call_tool("list_model_objects", {"object_type": "SpaceType"}))
                assert sts["ok"] is True
                assert sts["count"] >= 10, f"Expected ~12 space types: {sts['count']}"

    asyncio.run(_run())


SDDC_FLOORPLAN = "/repo/tests/assets/sddc_office/floorplan.json"


# --- Test 8: import_floorspacejs with SDDC floorplan ---
@pytest.mark.integration
def test_import_floorspacejs():
    """Import SDDC Office FloorspaceJS JSON and verify geometry."""
    # Validates: import_floorspacejs creates ~44 spaces, ~328 surfaces, zones from JSON
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("import_floorspacejs", {
                    "floorplan_path": SDDC_FLOORPLAN,
                    "building_type": "SmallOffice",
                }))
                assert res["ok"] is True, f"import failed: {res}"
                assert res["spaces"] >= 40, f"Expected ~44 spaces: {res['spaces']}"
                assert res["surfaces"] >= 300, f"Expected ~328 surfaces: {res['surfaces']}"
                assert res["thermal_zones"] >= 40, f"Expected zones: {res['thermal_zones']}"
                assert res["building_stories"] >= 2, f"Expected 2 stories: {res['building_stories']}"
                # Verify space types exist (standardsSpaceType left unset
                # so create_typical defaults to "WholeBuilding")
                assert len(res["space_types"]) > 0, "No space types"

    asyncio.run(_run())


# --- Test 9: import_floorspacejs → create_typical full workflow ---
@pytest.mark.integration
def test_floorspacejs_to_typical():
    """Import FloorspaceJS → set weather → create_typical = complete model."""
    # Validates: FloorspaceJS -> weather -> create_typical produces complete HVAC model
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                # Import FloorspaceJS geometry
                imp = unwrap(await s.call_tool("import_floorspacejs", {
                    "floorplan_path": SDDC_FLOORPLAN,
                    "building_type": "SmallOffice",
                }))
                assert imp["ok"] is True, f"import failed: {imp}"

                # Set weather + design days + climate zone
                wr = unwrap(await s.call_tool("change_building_location", {
                    "weather_file": COMSTOCK_EPW,
                }))
                assert wr["ok"] is True, f"change_building_location failed: {wr}"

                # Apply typical building
                typ = unwrap(await s.call_tool("create_typical_building", {
                    "building_type": "SmallOffice",
                    "climate_zone": "ASHRAE 169-2013-2A",
                }))
                assert typ["ok"] is True, f"create_typical failed: {typ}"

                # Verify HVAC added
                summary = unwrap(await s.call_tool("get_model_summary", {}))
                assert summary["ok"] is True
                counts = summary.get("counts", summary.get("summary", {}))
                total_hvac = counts.get("air_loops", 0) + counts.get("zone_hvac_equipment", 0)
                assert total_hvac > 0, f"No HVAC: {counts}"

    asyncio.run(_run())


# --- Test 9b: every building type maps to a space type that exists ---
@pytest.mark.integration
def test_floorspacejs_space_types_exist_in_standards():
    """The space type assigned for each building type is one openstudio-standards knows."""
    # Regression: 11 of 14 building types got a "WholeBuilding..." space type that does not
    # exist, so create_typical_building failed with "no conditioned zones"
    if not integration_enabled():
        pytest.skip("integration disabled")

    building_types = [
        "SmallOffice", "MediumOffice", "LargeOffice", "SmallHotel", "LargeHotel",
        "Warehouse", "RetailStandalone", "RetailStripmall", "QuickServiceRestaurant",
        "FullServiceRestaurant", "Hospital", "Outpatient", "PrimarySchool", "SecondarySchool",
    ]

    # Read the gem's own table: the SDK's suggestedStandardsSpaceTypes() also lists names the
    # gem has no data for, so it cannot catch this.
    tables = list(Path("/var/oscli/gems").rglob("ashrae_90_1_2019.spc_typ.json"))
    assert len(tables) == 1, f"openstudio-standards space type table: {tables}"
    rows = json.loads(tables[0].read_text(encoding="utf-8"))["space_types"]
    known = {(row["building_type"], row["space_type"]) for row in rows}

    async def _run():
        invalid = {}
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                for building_type in building_types:
                    imp = unwrap(await s.call_tool("import_floorspacejs", {
                        "floorplan_path": SDDC_FLOORPLAN,
                        "building_type": building_type,
                        "match": False,
                    }))
                    assert imp["ok"] is True, f"import failed: {imp}"
                    assigned = {st["standards_space_type"] for st in imp["space_types"]}
                    assert len(assigned) == 1, f"{building_type}: {assigned}"
                    info = unwrap(await s.call_tool("get_building_info", {}))
                    pair = (info["building"]["standards_building_type"], assigned.pop())
                    if pair not in known:
                        invalid[building_type] = pair
        assert invalid == {}

    asyncio.run(_run())


# --- Test 9c: a non-office building type completes the typical workflow ---
@pytest.mark.integration
def test_floorspacejs_school_to_typical():
    """Import as PrimarySchool -> weather -> create_typical gives classroom loads and HVAC."""
    # Regression: create_typical_building failed after importing any non-office building type
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                imp = unwrap(await s.call_tool("import_floorspacejs", {
                    "floorplan_path": SDDC_FLOORPLAN,
                    "building_type": "PrimarySchool",
                }))
                assert imp["ok"] is True, f"import failed: {imp}"
                wr = unwrap(await s.call_tool("change_building_location", {
                    "weather_file": COMSTOCK_EPW,
                }))
                assert wr["ok"] is True, f"change_building_location failed: {wr}"
                typ = unwrap(await s.call_tool("create_typical_building", {
                    "building_type": "PrimarySchool",
                }))
                assert typ["ok"] is True, f"create_typical failed: {typ}"

                info = unwrap(await s.call_tool("get_building_info", {}))["building"]
                # Classroom lighting; an office import of the same plan gives 6.82
                assert info["lighting_power_per_floor_area_w_m2"] == pytest.approx(7.57, rel=0.01)
                summary = unwrap(await s.call_tool("get_model_summary", {}))
                counts = summary.get("counts", summary.get("summary", {}))
                assert counts["air_loops"] == 44, f"expected one air loop per zone: {counts}"

    asyncio.run(_run())


# --- Test 10: host-side path gets a self-describing error ---
@pytest.mark.integration
def test_import_floorspacejs_host_path_error_names_roots():
    """A host-side path fails with a hint naming server roots + list_files."""
    # Regression: benchmark pilot-4 — agents passed host paths (C:\...) and
    # the terse not-found error never said paths are server-side (#119)
    if not integration_enabled():
        pytest.skip("integration disabled")

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("import_floorspacejs", {
                    "floorplan_path": "C:\\projects\floorplan.json",
                }))
                assert res["ok"] is False
                assert "not found" in res["error"].lower()
                assert "SERVER-side" in res["error"], f"error must explain path namespace: {res['error']}"
                assert "list_files" in res["error"], f"error must point at discovery tool: {res['error']}"
                assert "/inputs" in res["error"], f"error must name readable roots: {res['error']}"

    asyncio.run(_run())


@pytest.mark.integration
def test_bar_building_from_nothing_has_no_file_until_saved():
    # Validates: create_bar_building with no model loaded starts an in-memory model (the
    # Application's New document): a bare save is refused naming save_name, no empty.osm
    # seed is written, and save_name establishes the file for later bare saves
    if not integration_enabled():
        pytest.skip("integration disabled")
    name = _unique("pytest_bar_new")
    seed = Path("/runs/examples/bar_building/empty.osm")
    seed_mtime = seed.stat().st_mtime if seed.exists() else None

    async def _run():
        async with stdio_client(server_params()) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                res = unwrap(await s.call_tool("create_bar_building", {}))
                assert res["ok"] is True, res

                bare = unwrap(await s.call_tool("save_osm_model", {}))
                assert bare["ok"] is False, bare
                assert "save_name" in bare["error"], bare
                assert (seed.stat().st_mtime if seed.exists() else None) == seed_mtime, (
                    "a model created from nothing must not write an empty.osm seed")

                saved = unwrap(await s.call_tool("save_osm_model", {"save_name": name}))
                assert saved["ok"] is True, saved
                assert saved["osm_path"].endswith(f"/models/{name}.osm"), saved
                again = unwrap(await s.call_tool("save_osm_model", {}))
                assert again["ok"] is True, again
                assert again["osm_path"] == saved["osm_path"], "first save must establish the session path"
    asyncio.run(_run())
