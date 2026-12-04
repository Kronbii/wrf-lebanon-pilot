"""Checks that the model set-up this repository runs is the one its README documents.
They need no weather data and no container: they read the namelists the driver writes and the two static grid files.
Run: python -m pytest -q"""
import importlib.util
import re
from datetime import datetime, timezone
from pathlib import Path

import xarray as xr

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_pilot", ROOT / "docs/fire/research/E-122-wrf-pilot/run_pilot.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)
START = datetime(2026, 8, 8, 18, tzinfo=timezone.utc)


def values(text, key):
    """The comma-separated values of one namelist entry, as strings."""
    m = re.search(rf"(?<![A-Za-z_]){key}\s*=\s*([^=/]+?)(?:,\s*[A-Za-z_]+\s*=|,?\s*\n)", text)
    assert m, f"{key} is not in the namelist"
    return [v.strip() for v in m.group(1).split(",") if v.strip()]


def test_two_nested_mercator_domains():
    wps = rp.wps_namelist(START, START)
    assert values(wps, "map_proj") == ["'mercator'"]
    assert values(wps, "max_dom") == ["2"]
    assert values(wps, "dx") == ["22500"] and values(wps, "parent_grid_ratio") == ["1", "3"]
    assert float(values(wps, "truelat1")[0]) == 47.0


def test_nest_is_one_third_of_the_parent_grid():
    wrf = rp.wrf_namelist(START, rp.HOURS)
    dx = [float(v) for v in values(wrf, "dx")]
    assert dx == [22500.0, 7500.0]
    assert values(wrf, "e_we") == [str(rp.D1["e_we"]), str(rp.D2["e_we"])]


def test_documented_physics():
    wrf = rp.wrf_namelist(START, rp.HOURS)
    assert values(wrf, "mp_physics") == ["6", "6"]            # WSM6 microphysics
    assert values(wrf, "bl_pbl_physics") == ["1", "1"]        # YSU boundary layer
    assert values(wrf, "sf_surface_physics") == ["3", "3"]    # RUC land surface
    assert values(wrf, "ra_lw_physics") == ["4", "4"] and values(wrf, "ra_sw_physics") == ["4", "4"]   # RRTMG radiation


def test_thirty_hours_from_18_utc_of_the_day_before():
    assert rp.HOURS == 30
    assert rp.cycle_of("2026-08-09") == START
    wrf = rp.wrf_namelist(START, rp.HOURS)
    assert values(wrf, "run_hours") == ["30"]
    assert values(wrf, "start_hour") == ["18", "18"] and values(wrf, "end_day") == ["10", "10"]


def test_hourly_output_on_the_nest():
    assert values(rp.wrf_namelist(START, rp.HOURS), "history_interval") == ["180", "60"]


def test_static_grids_match_the_namelists():
    for name, d in (("geo_em.d01.nc", rp.D1), ("geo_em.d02.nc", rp.D2)):
        with xr.open_dataset(ROOT / "artifacts/static/wrf-e122" / name, engine="scipy") as ds:
            assert ds.sizes["west_east"] == d["e_we"] - 1 and ds.sizes["south_north"] == d["e_sn"] - 1
            assert int(ds.attrs["MAP_PROJ"]) == 3            # Mercator


def test_nest_covers_lebanon():
    with xr.open_dataset(ROOT / "artifacts/static/wrf-e122/geo_em.d02.nc", engine="scipy") as ds:
        lat, lon = ds["XLAT_M"].values[0], ds["XLONG_M"].values[0]
    assert lat.min() < 33.0 and lat.max() > 34.7 and lon.min() < 35.0 and lon.max() > 36.7
