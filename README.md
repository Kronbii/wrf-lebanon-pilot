# WRF pilot runs for Lebanon

Research runs of the WRF weather model over the Eastern Mediterranean and Lebanon, one job per day listed in
`days.json`. Each job fetches that day's GFS forecast from NOAA's public archive, runs WRF in the public `ncar/iwrf`
container (pinned by digest) for 30 hours from 18 UTC of the day before, and keeps the hourly surface fields of both
domains (2 m temperature and humidity, pressure, 10 m wind, rain, boundary-layer height) as a workflow artifact.

The set-up follows publicly documented settings of an operational WRF configuration (Mercator grid, 22.5 km parent and
7.5 km nest, WSM6, YSU, RUC, RRTMG, 36-pass terrain smoothing). `docs/fire/research/E-122-wrf-pilot/run_pilot.py`
holds the namelists. EXPERIMENTAL research output, not a forecast product.

To run: edit `days.json` and push, or start the workflow by hand.
