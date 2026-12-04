"""Constants of the WRF container used by the pilot runs."""
IMAGE = "ncar/iwrf:latest"
GEOG_VOLUME = "dewetradup_wps_geog"
LIBRARY_PATH = ":".join(f"/opt/{name}/lib" for name in ("netcdf", "hdf5", "szip", "zlib", "jasper", "libpng", "udunits"))
