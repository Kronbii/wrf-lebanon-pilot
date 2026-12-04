# WRF pilot runs for Lebanon

A small, reproducible set-up of the WRF weather model over the Eastern Mediterranean and Lebanon, built for wildfire
weather research: how much does a regional model at 7.5 km add over the global GFS forecast for the surface weather
that drives fire danger (wind, humidity, temperature, rain)?

EXPERIMENTAL research output, not a forecast product.

## What is in this repository

| Path | What it is |
|---|---|
| `docs/fire/research/E-122-wrf-pilot/run_pilot.py` | The driver: writes the WPS and WRF namelists, fetches the inputs, runs the model in a container |
| `backend/fire/` | The pieces the driver uses: GFS archive access and the WRF container steps |
| `artifacts/static/wrf-e122/` | The two static grid files (terrain, land use) made once by `geogrid` |
| `tools/slim.py` | Keeps the hourly surface fields of a finished run |
| `tools/summary.py` | Prints an hour-by-hour summary of a run over Lebanon |
| `tests/` | Checks that the set-up is the documented one |
| `days.json` | The days to run |

## The set-up

- **Grid:** Mercator; parent domain at 22.5 km (78 × 77 points), nest at 7.5 km (109 × 109 points) covering Lebanon and
  its surroundings; 50 levels.
- **Physics:** WSM6 microphysics, YSU boundary layer, RUC land surface, RRTMG radiation, 36-pass terrain smoothing.
- **Run:** 30 hours from 18 UTC of the day before, driven by that GFS run from NOAA's public archive; output every hour
  on the nest.
- **Model:** WRF as shipped in the public `ncar/iwrf` container, pinned by digest so that every run uses the same build.

The settings follow publicly documented settings of an operational WRF configuration.

## Running it

**On GitHub:** edit `days.json` and push, or start the "CIMA-like WRF pilot days" workflow by hand. There is one job per day.
Each job downloads that day's GFS files (about 1.9 GB), runs the model, and uploads the surface fields of both
domains as the artifact `wrf-<day>`: 2 m temperature and humidity, surface pressure, 10 m wind, rain,
boundary-layer height.

**On your own machine** (Docker, about 4 cores and 4 GB of memory):

```bash
pip install -r requirements.txt
python docs/fire/research/E-122-wrf-pilot/run_pilot.py download 2026-08-09
python docs/fire/research/E-122-wrf-pilot/run_pilot.py wrf 2026-08-09
python tools/slim.py 2026-08-09
python tools/summary.py out/2026-08-09/e122_d02_surface.nc
```

## Checks

```bash
pip install pytest scipy
python -m pytest -q
```

The checks need no weather data and no container. They read the namelists the driver writes and the static grid
files, and fail if the grid, the physics or the run length drift from what this page says. They run on every push.

## Reproducibility

Runs of the same day on different processors agree closely but not bit for bit, as with any weather model. Each
artifact carries `runner.json` (processor, cores, container digest) so that a result can be traced to the machine
that made it.

## Data and software

- GFS forecasts: NOAA, public domain.
- WRF and WPS: NCAR, public domain; container image `ncar/iwrf`.
