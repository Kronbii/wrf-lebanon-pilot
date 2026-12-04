"""Keep what the fire models read from a pilot run: the surface fields of both domains, every hour, compressed.
The model run itself is untouched; this only leaves out the 3-D wind and geopotential (audit check A-24 found no use for
them). Writes out/<day>/. Usage: python tools/slim.py YYYY-MM-DD"""
import json, os, platform, shutil, subprocess, sys
from pathlib import Path
import xarray as xr
day = sys.argv[1]; src = Path("artifacts/wrf-e122") / day; out = Path("out") / day; out.mkdir(parents=True, exist_ok=True)
KEEP = ["Times", "XLAT", "XLONG", "HGT", "LU_INDEX", "T2", "Q2", "PSFC", "U10", "V10", "RAINC", "RAINNC", "PBLH", "UST", "WSPD10MAX"]
for d in ("d01", "d02"):
    ds = xr.open_dataset(src / f"e122_{d}.nc", engine="h5netcdf")
    keep = [v for v in KEEP if v in ds.variables]
    ds[keep].to_netcdf(out / f"e122_{d}_surface.nc", engine="h5netcdf", encoding={v: {"zlib": True, "complevel": 5} for v in keep if v != "Times"})
    ds.close()
for f in ("done.json", "real.log", "geogrid.log"):
    if (src / f).is_file(): shutil.copy2(src / f, out / f)
rsl = src / "rsl.error.0000"
if rsl.is_file():
    (out / "rsl_tail.txt").write_text("".join(rsl.read_text(errors="replace").splitlines(True)[-40:]))
cpu = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), platform.processor())
(out / "runner.json").write_text(json.dumps({"cpu": cpu, "cores": os.cpu_count(), "runner": os.environ.get("RUNNER_NAME"), "os": os.environ.get("ImageOS"),
    "image_digest": subprocess.run(["docker", "inspect", "--format", "{{index .RepoDigests 0}}", "ncar/iwrf:latest"], capture_output=True, text=True).stdout.strip()}, indent=1))
print(sorted(p.name + f" {p.stat().st_size / 1e6:.1f} MB" for p in out.iterdir()))
