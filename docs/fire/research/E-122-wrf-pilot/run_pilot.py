"""E-122 (README): a CIMA-like WRF pilot (I-014 step 5). EXPERIMENTAL research run, never production.

  .venv/bin/python -I docs/fire/research/E-122-wrf-pilot/run_pilot.py download DAY [DAY ...]   (network only)
  .venv/bin/python -I docs/fire/research/E-122-wrf-pilot/run_pilot.py wrf DAY                  (under run.sh)

Per day D (a CIMA 00Z run): GFS 0.25 deg cycle D-1 18Z (NOAA AWS archive, WPS fields), 30 h, on CIMA's own Mercator
lattice (R-047): d01 22.5 km window of CIMA's d01, d02 7.5 km window at the south-east corner of CIMA's d02, two-way.
Resumable: a day with done.json is skipped; GFS inputs are deleted after success. Audit 01 A-10 (30 Nov): the d02 output
also keeps PBLH, UST, the hourly WSPD10MAX (nwp_diagnostics, the field CIMA publishes as "WIND SPD MAX 10 M") and the
3-D U, V with geopotential (lowest-level wind and 925 hPa). Pausable: while
~/.cache/claude-heavy/paused exists, the container is docker-paused.
"""
from __future__ import annotations
import json, os, shutil, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
from fire.wrf_model import IMAGE, GEOG_VOLUME, LIBRARY_PATH  # noqa: E402
from fire.wrf_archive import download_inputs  # noqa: E402

WORK = ROOT / "tmp/wrf-e122"
STATIC = ROOT / "artifacts/static/wrf-e122"
OUT = ROOT / "artifacts/wrf-e122"
PAUSED = Path.home() / ".cache/claude-heavy/paused"
HOURS = 30
# 1 Dec 2026, 12:13: the desktop apps were killed by systemd-oomd while WRF used 3.4 GiB on 8 ranks beside other sessions;
# from 24 Oct on, 4 ranks under a 3 GiB cap (WRF output differs by round-off only; done.json records the cores per day)
CORES = int(os.environ.get("E122_CORES", "4"))
MEM = os.environ.get("E122_MEM", "3g")
# CIMA's lattice (R-047): Mercator true at 47 N; our d01 = CIMA d01 mass i 139..215, j 1..76; ref = CIMA mass (170, 50)
D1 = {"e_we": 78, "e_sn": 77, "dx": 22500, "ref_lat": 36.99961595, "ref_lon": 33.39814670, "ref_x": 32, "ref_y": 50}
D2 = {"e_we": 109, "e_sn": 109, "i": 21, "j": 21, "ratio": 3}


def wps_namelist(start, end):
    s, e = f"'{start:%Y-%m-%d_%H:%M:%S}'", f"'{end:%Y-%m-%d_%H:%M:%S}'"
    return f"""&share
 wrf_core = 'ARW', max_dom = 2,
 start_date = {s}, {s}, end_date = {e}, {e},
 interval_seconds = 10800,
/
&geogrid
 parent_id = 1, 1, parent_grid_ratio = 1, {D2['ratio']}, i_parent_start = 1, {D2['i']}, j_parent_start = 1, {D2['j']},
 e_we = {D1['e_we']}, {D2['e_we']}, e_sn = {D1['e_sn']}, {D2['e_sn']}, geog_data_res = 'default', 'default',
 dx = {D1['dx']}, dy = {D1['dx']}, map_proj = 'mercator',
 ref_lat = {D1['ref_lat']}, ref_lon = {D1['ref_lon']}, ref_x = {D1['ref_x']}, ref_y = {D1['ref_y']},
 truelat1 = 47.0, stand_lon = 15.0,
 geog_data_path = '/geog/WPS_GEOG/', opt_geogrid_tbl_path = '/scratch/geogrid/',
/
&ungrib
 out_format = 'WPS', prefix = 'FILE',
/
&metgrid
 fg_name = 'FILE', opt_metgrid_tbl_path = '/home/wrfuser/WPS/metgrid/',
/
"""


def wrf_namelist(start, hours):
    end = start + timedelta(hours=hours)
    two = lambda a, b: f"{a}, {b}"  # noqa: E731
    t = lambda d, fmt: two(format(d, fmt), format(d, fmt))  # noqa: E731
    dx2 = D1["dx"] / D2["ratio"]
    return f"""&time_control
 run_days = 0, run_hours = {hours}, run_minutes = 0, run_seconds = 0,
 start_year = {t(start, '%Y')}, start_month = {t(start, '%m')}, start_day = {t(start, '%d')}, start_hour = {t(start, '%H')},
 end_year = {t(end, '%Y')}, end_month = {t(end, '%m')}, end_day = {t(end, '%d')}, end_hour = {t(end, '%H')},
 interval_seconds = 10800, input_from_file = .true., .true., history_interval = 180, 60, frames_per_outfile = 1000, 1000,
 restart = .false., io_form_history = 2, io_form_restart = 2, io_form_input = 2, io_form_boundary = 2, debug_level = 0,
 nwp_diagnostics = 1,
/
&domains
 time_step = 90, use_adaptive_time_step = .true., step_to_output_time = .true., target_cfl = 1.0, 1.0,
 starting_time_step = 81, 27, max_time_step = 99, 33,
 max_dom = 2, e_we = {two(D1['e_we'], D2['e_we'])}, e_sn = {two(D1['e_sn'], D2['e_sn'])}, e_vert = 50, 50, p_top_requested = 5000,
 num_metgrid_levels = NUM_METGRID_LEVELS, num_metgrid_soil_levels = NUM_METGRID_SOIL_LEVELS,
 dx = {two(D1['dx'], dx2)}, dy = {two(D1['dx'], dx2)}, grid_id = 1, 2, parent_id = 0, 1,
 i_parent_start = 1, {D2['i']}, j_parent_start = 1, {D2['j']}, parent_grid_ratio = 1, {D2['ratio']},
 parent_time_step_ratio = 1, 3, feedback = 1, smooth_option = 0,
/
&physics
 mp_physics = 6, 6, ra_lw_physics = 4, 4, ra_sw_physics = 4, 4, radt = 5, 5,
 sf_sfclay_physics = 1, 1, sf_surface_physics = 3, 3, bl_pbl_physics = 1, 1, bldt = 0, 0,
 cu_physics = 14, 14, cudt = 0, 0, topo_wind = 1, 1, isfflx = 1, ifsnow = 0, icloud = 1, surface_input_source = 1,
 num_soil_layers = 6, num_land_cat = 21, sf_urban_physics = 0, 0, sst_update = 0,
/
&dynamics
 w_damping = 0, diff_opt = 2, 2, km_opt = 2, 2, diff_6th_opt = 2, 2, diff_6th_factor = 0.12, 0.12,
 base_temp = 290., damp_opt = 0, zdamp = 5000., 5000., dampcoef = 0.2, 0.2, khdif = 0, 0, kvdif = 0, 0,
 non_hydrostatic = .true., .true., moist_adv_opt = 1, 1, scalar_adv_opt = 1, 1,
/
&bdy_control
 spec_bdy_width = 5, spec_zone = 1, relax_zone = 4, specified = .true., .false., nested = .false., .true.,
/
&namelist_quilt
 nio_tasks_per_group = 0, nio_groups = 1,
/
"""


SCRIPT = r"""set -e
source /opt/intel/oneapi/setvars.sh >/dev/null 2>&1 || true
export LD_LIBRARY_PATH={lib}:$LD_LIBRARY_PATH
export PATH=/opt/netcdf/bin:$PATH
ulimit -s unlimited
mkdir -p /scratch/geogrid /work/run && cd /scratch
trap 'cp -f /scratch/*.log /scratch/run/*.log /scratch/run/rsl.error.0000 /work/run/ 2>/dev/null || true; chown -R {uid}:{gid} /work /static 2>/dev/null || true' EXIT
cp /work/namelist.wps /work/namelist.input.template .
# CIMA's WPS fork smooths terrain with 36 passes of smth-desmth_special (R-047)
sed '/name *= *HGT_M/,/^=/ s/smooth_passes *= *[0-9]*/smooth_passes=36/' /home/wrfuser/WPS/geogrid/GEOGRID.TBL.ARW > /scratch/geogrid/GEOGRID.TBL
grep -q "smooth_passes=36" /scratch/geogrid/GEOGRID.TBL || {{ echo "terrain smoothing not set"; exit 4; }}
if [ -f /static/geo_em.d02.nc ]; then cp /static/geo_em.d0?.nc .; else
  /home/wrfuser/WPS/geogrid.exe > geogrid.log 2>&1; cp geo_em.d0?.nc /static/; fi
/home/wrfuser/WPS/link_grib.csh /work/gfs/gfs_*.grb2
ln -sf /home/wrfuser/WPS/ungrib/Variable_Tables/Vtable.GFS Vtable
/home/wrfuser/WPS/ungrib.exe > ungrib.log 2>&1
/home/wrfuser/WPS/metgrid.exe > metgrid.log 2>&1
first=$(ls met_em.d01.* | head -1)
levels=$(ncdump -h "$first" | grep -m1 -E "^[[:space:]]*num_metgrid_levels = " | tr -dc '0-9')
soil=$(ncdump -h "$first" | grep -m1 ":NUM_METGRID_SOIL_LEVELS" | tr -dc '0-9')
[ -n "$levels" ] && [ -n "$soil" ] || {{ echo "cannot read metgrid level counts"; exit 3; }}
mkdir -p run && cd run
for f in /home/wrfuser/WRF/run/*; do ln -sf "$f" .; done
rm -f namelist.input
sed -e "s/NUM_METGRID_LEVELS/$levels/" -e "s/NUM_METGRID_SOIL_LEVELS/$soil/" ../namelist.input.template > namelist.input
ln -sf ../met_em.d0* .
mpirun -np 4 ./real.exe > real.log 2>&1
mpirun -np {cores} ./wrf.exe > wrf.log 2>&1
grep -q "SUCCESS COMPLETE WRF" rsl.error.0000
for d in d01 d02; do
  nccopy -V Times,XLAT,XLONG,HGT,LU_INDEX,T2,Q2,PSFC,U10,V10,RAINC,RAINNC,PBLH,UST,WSPD10MAX,U,V,PH,PHB -k nc4 -d 4 wrfout_${{d}}_* /work/run/e122_${{d}}.nc
done
tail -n 1 rsl.error.0000
"""


def log(msg):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def cycle_of(day):
    return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc) - timedelta(hours=6)


NET_OK = ROOT / "tmp/e122-net-ok"   # override: no daily limit on the work network
# On the work network, downloads stay within a daily allowance; larger ones are split over several days.
# The allowance is counted in tmp/e122-worknet-<date>.gb. Other networks: no limit.
DAILY_GB = float(os.environ.get("E122_WORKNET_GB_PER_DAY", "4.0")); DAY_GB = 1.9


def ledger_path():
    return ROOT / f"tmp/e122-worknet-{datetime.now():%Y-%m-%d}.gb"


def ledger_gb() -> float:
    try:
        return float(ledger_path().read_text().strip() or 0)
    except (OSError, ValueError):
        return 0.0


def on_work_network() -> bool:
    try:
        out = subprocess.run(["nmcli", "-t", "-f", "active,ssid", "dev", "wifi"], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return False
    return "yes:WorkNet" in out.splitlines()


def inputs_complete(day) -> bool:
    g = WORK / day / "gfs"
    return g.is_dir() and len(list(g.glob("gfs_*.grb2"))) == HOURS // 3 + 1 and not list(g.glob("*.partial"))


def download(day) -> bool:
    """True when the day's inputs are on disk (or the day is done); False when held by the work-network budget."""
    if (OUT / day / "done.json").is_file():
        log(f"{day}: already done"); return True
    work_net = not inputs_complete(day) and on_work_network() and not NET_OK.exists()
    if work_net and ledger_gb() + DAY_GB > DAILY_GB:
        log(f"{day}: GFS download held: on 'WorkNet', today's parity share is used ({ledger_gb():.1f} of {DAILY_GB:.0f} GB); next day")
        return False
    log(f"{day}: GFS {cycle_of(day):%Y%m%d%H} inputs (AWS archive)")
    before = sum(f.stat().st_size for f in (WORK / day / "gfs").glob("gfs_*.grb2")) if (WORK / day / "gfs").is_dir() else 0
    files = download_inputs(cycle_of(day), HOURS, WORK / day / "gfs")
    got = (sum(f.stat().st_size for f in files) - before) / 1e9
    if work_net:
        tmp = ledger_path().with_suffix(".part"); tmp.write_text(f"{ledger_gb() + got:.3f}\n"); os.replace(tmp, ledger_path())
    log(f"{day}: {len(files)} GFS files, {sum(f.stat().st_size for f in files) / 1e9:.2f} GB ({got:.2f} GB new)")
    return True


def wrf(day):
    out = OUT / day
    if (out / "done.json").is_file():
        log(f"{day}: already done"); return
    work = WORK / day; cycle = cycle_of(day)
    if not download(day):   # completes or validates the inputs; held on the work network
        log(f"{day}: skipped for now (inputs held); the next pass picks it up"); return
    (work / "namelist.wps").write_text(wps_namelist(cycle, cycle + timedelta(hours=HOURS)))
    (work / "namelist.input.template").write_text(wrf_namelist(cycle, HOURS))
    STATIC.mkdir(parents=True, exist_ok=True)
    script = SCRIPT.format(lib=LIBRARY_PATH, cores=CORES, uid=os.getuid(), gid=os.getgid())
    name = f"e122-{day}"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)   # leftover from a shutdown
    log(f"{day}: WRF start ({CORES} ranks, {MEM})"); t0 = time.time()
    p = subprocess.Popen(["docker", "run", "--rm", "--name", name, f"--memory={MEM}", f"--memory-swap={MEM}", "--shm-size=2g",
                          "-v", f"{work.resolve()}:/work", "-v", f"{GEOG_VOLUME}:/geog:ro", "-v", f"{STATIC.resolve()}:/static",
                          IMAGE, "bash", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    paused = False
    while p.poll() is None:
        time.sleep(20)
        if PAUSED.exists() and not paused:
            subprocess.run(["docker", "pause", name], capture_output=True); paused = True; log(f"{day}: paused")
        elif not PAUSED.exists() and paused:
            subprocess.run(["docker", "unpause", name], capture_output=True); paused = False; log(f"{day}: resumed")
    tail = (p.stdout.read() or "")[-800:]; secs = time.time() - t0
    files = [work / "run" / f"e122_{d}.nc" for d in ("d01", "d02")]
    if p.returncode or not all(f.is_file() for f in files):
        log(f"{day}: FAILED rc={p.returncode} {tail}"); raise SystemExit(2)
    out.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, out / (f.name + ".part")); os.replace(out / (f.name + ".part"), out / f.name)
    for lg in ("geogrid.log", "real.log", "rsl.error.0000"):
        if (work / "run" / lg).is_file():
            shutil.copy2(work / "run" / lg, out / lg)
    (out / "done.json").write_text(json.dumps({"day": day, "gfs_cycle": cycle.isoformat(), "hours": HOURS, "cores": CORES,
        "seconds": round(secs), "image": IMAGE, "d01": D1, "d02": D2,
        "quality": "EXPERIMENTAL research run (E-122); CIMA-like setup from R-047, GFS-driven, no data assimilation"}, indent=1))
    shutil.rmtree(work / "gfs", ignore_errors=True)
    log(f"{day}: done in {secs / 60:.0f} min")


if __name__ == "__main__":
    cmd, days = sys.argv[1], sys.argv[2:]
    for d in days:
        (download if cmd == "download" else wrf)(d)
    log(f"{cmd}: all requested days done")
