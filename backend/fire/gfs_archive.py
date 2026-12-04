"""Where NOAA keeps archived GFS runs (anonymous public bucket)."""
from __future__ import annotations

from datetime import datetime

AWS_GFS_BUCKET = "https://noaa-gfs-bdp-pds.s3.amazonaws.com"


def aws_gfs_url(cycle: datetime, lead_hour: int) -> str:
    return (
        f"{AWS_GFS_BUCKET}/gfs.{cycle:%Y%m%d}/{cycle:%H}/atmos/"
        f"gfs.t{cycle:%H}z.pgrb2.0p25.f{lead_hour:03d}"
    )
