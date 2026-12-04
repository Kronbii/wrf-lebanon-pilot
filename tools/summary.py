"""Print a short summary of one run's surface fields over Lebanon, hour by hour: 2 m temperature, 10 m wind speed,
rain since the start. Works on the workflow artifact (out/<day>/e122_d02_surface.nc) or on a full output file.
Usage: python tools/summary.py path/to/e122_d02_surface.nc"""
import sys
import numpy as np
import xarray as xr

ds = xr.open_dataset(sys.argv[1], engine="h5netcdf")
lat, lon = ds["XLAT"].values[0], ds["XLONG"].values[0]
box = (lat >= 33.05) & (lat <= 34.7) & (lon >= 35.1) & (lon <= 36.65)          # Lebanon's bounding box
times = [t.decode() if isinstance(t, bytes) else str(t) for t in ds["Times"].values]
print("time (UTC)            T2 mean C   wind mean m/s   wind max m/s   rain mean mm")
for i, t in enumerate(times):
    speed = np.hypot(ds["U10"].values[i], ds["V10"].values[i])[box]
    rain = (ds["RAINC"].values[i] + ds["RAINNC"].values[i])[box]
    print(f"{t}   {ds['T2'].values[i][box].mean() - 273.15:8.1f} {speed.mean():14.1f} {speed.max():14.1f} {rain.mean():14.2f}")
