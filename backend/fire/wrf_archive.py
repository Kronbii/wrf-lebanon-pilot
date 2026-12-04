"""EXPERIMENTAL archived native 0.25-degree GFS boundaries for WPS 4.6.

All pressure-level T/RH/U/V/HGT and required surface/soil/tropopause/maximum
wind records are retained byte-identically; WPS performs regional interpolation.
No resampling, repacking, coarser substitution, or six-field RISICO shortcut.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from .gfs import _checksum_file, _require_grib_parser
from .gfs_archive import aws_gfs_url

PROVIDER = "NOAA GFS AWS archive, native 0.25 degree full-atmosphere WPS inputs"
VTABLE_SOURCE = "https://github.com/wrf-model/WPS/blob/v4.6.0/ungrib/Variable_Tables/Vtable.GFS"
VTABLE_SHA256 = "1d196a00bf15bc01c87c4897fd2817b1a046a87ec156701f0d15430a7af1ac4a"
PRESSURE_VARIABLES = {"TMP", "RH", "UGRD", "VGRD", "HGT"}
# Native GFS v16 pressure levels verified in March 2026 archive indexes (R-028).
PRESSURE_LEVELS_HPA = (.01, .02, .04, .07, .1, .2, .4, .7, 1, 2, 3, 5, 7, 10, 15, 20, 30, 40, 50,
                       70, 100, 150, 200, 250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 800, 850, 900, 925, 950, 975, 1000)
SURFACE_KEYS = {(v, "surface") for v in ("PRES", "HGT", "TMP", "WEASD", "SNOD", "LAND", "ICEC")}
SURFACE_KEYS |= {("MSLET", "mean sea level"), ("TMP", "2 m above ground"), ("RH", "2 m above ground"),
                 ("UGRD", "10 m above ground"), ("VGRD", "10 m above ground")}
SOIL_KEYS = {(v, layer + " m below ground") for v in ("TSOIL", "SOILW") for layer in ("0-0.1", "0.1-0.4", "0.4-1", "1-2")}
SPECIAL_KEYS = {(v, level) for v in ("PRES", "HGT", "TMP", "UGRD", "VGRD") for level in ("tropopause", "max wind")}
REQUIRED_KEYS = SURFACE_KEYS | SOIL_KEYS | SPECIAL_KEYS
MAX_MESSAGE_BYTES = 32 * 1024 * 1024
_DECODE_LOCK = threading.Lock()

@dataclass(frozen=True)
class IndexRecord:
    variable: str
    level: str
    first: int
    last: int
    index_line: str

def validate_request(cycle: datetime, lead: int) -> None:
    if (cycle.tzinfo is None or cycle.utcoffset() != timedelta(0) or cycle.hour not in (0, 6, 12, 18)
            or cycle.minute or cycle.second or cycle.microsecond):
        raise ValueError("archived WRF forcing needs an exact 00/06/12/18 UTC GFS cycle")
    if isinstance(lead, bool) or not isinstance(lead, int) or lead < 0 or lead > 120 or lead % 3:
        raise ValueError("archived WRF boundary leads must be 0..120 every 3 hours")

def select_records(index_text: str, cycle: datetime, lead: int) -> list[IndexRecord]:
    validate_request(cycle, lead)
    lines = [line for line in index_text.splitlines() if line.strip()]
    entries = [line.split(":") for line in lines]
    if not entries or any(len(e) < 6 or e[2] != f"d={cycle:%Y%m%d%H}" for e in entries):
        raise ValueError("GFS boundary index has missing fields or a different cycle")
    offsets = [int(e[1]) for e in entries]
    if offsets[0] != 0 or any(a >= b for a, b in zip(offsets, offsets[1:])):
        raise ValueError("GFS boundary index offsets must be strictly increasing from zero")
    expected_step = "anl" if lead == 0 else f"{lead} hour fcst"
    records, found, pressure = [], set(), {v: set() for v in PRESSURE_VARIABLES}
    for i, e in enumerate(entries):
        variable, level = e[3:5]
        is_pressure = variable in PRESSURE_VARIABLES and re.fullmatch(r"\d+(?:\.\d+)? mb", level)
        if not (is_pressure or (variable, level) in REQUIRED_KEYS or (variable, level) == ("LANDN", "surface")):
            continue
        if e[5] != expected_step or i + 1 >= len(offsets):
            raise ValueError("selected GFS WPS record has a different lead or unbounded byte range")
        key = variable, level
        if key in found:
            raise ValueError(f"duplicate GFS WPS boundary field {key}")
        found.add(key)
        if is_pressure:
            pressure[variable].add(level)
        records.append(IndexRecord(variable, level, offsets[i], offsets[i + 1] - 1, lines[i]))
    if REQUIRED_KEYS - found:
        raise ValueError(f"GFS WPS boundary index lacks required fields: {sorted(REQUIRED_KEYS - found)}")
    if any({float(level.split()[0]) for level in levels} != set(PRESSURE_LEVELS_HPA) for levels in pressure.values()):
        raise ValueError("GFS WPS pressure fields do not share complete surface-to-model-top levels")
    return records

def _read(url: str, *, byte_range: tuple[int, int] | None = None) -> bytes:
    for attempt in range(3):
        try:
            headers = {} if byte_range is None else {"Range": f"bytes={byte_range[0]}-{byte_range[1]}"}
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=90) as response:
                size = 256 * 1024 if byte_range is None else byte_range[1] - byte_range[0] + 1
                if byte_range is not None:
                    if size > MAX_MESSAGE_BYTES:
                        raise ValueError("GFS WPS message exceeds bounded size")
                    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
                    if response.status != 206 or not match or tuple(map(int, match.groups()[:2])) != byte_range:
                        raise ValueError("GFS archive did not honor the exact bounded byte range")
                data = response.read(size + 1)
                if len(data) > size or (byte_range is not None and len(data) != size):
                    raise OSError("GFS archive returned a short or oversized boundary message")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or attempt == 2:
                raise
        except OSError:
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)
    raise RuntimeError("unreachable")

def validate_message(message: bytes, record: IndexRecord, cycle: datetime, lead: int) -> dict[str, Any]:
    # The installed Windows ecCodes runtime needs serialized definition lookup.
    with _DECODE_LOCK:
        return _validate_message(message, record, cycle, lead)

def _validate_message(message: bytes, record: IndexRecord, cycle: datetime, lead: int) -> dict[str, Any]:
    if (len(message) < 20 or message[:4] != b"GRIB" or message[7] != 2 or message[-4:] != b"7777"
            or int.from_bytes(message[8:16], "big") != len(message)):
        raise ValueError("archived WPS boundary range is not one complete GRIB2 message")
    _, ec = _require_grib_parser()
    handle = ec.codes_new_from_message(message)
    try:
        expected = {"gridType": "regular_ll", "Ni": 1440, "Nj": 721, "dataDate": int(cycle.strftime("%Y%m%d")),
                    "dataTime": cycle.hour * 100, "endStep": lead, "stepType": "instant",
                    "iScansNegatively": 0, "jScansPositively": 0, "jPointsAreConsecutive": 0, "alternativeRowScanning": 0,
                    "latitudeOfFirstGridPointInDegrees": 90., "latitudeOfLastGridPointInDegrees": -90.,
                    "longitudeOfFirstGridPointInDegrees": 0., "longitudeOfLastGridPointInDegrees": 359.75}
        if any(ec.codes_get(handle, k) != v for k, v in expected.items()):
            raise ValueError("archived WPS boundary grid/cycle/lead is not the native 0.25-degree forecast")
        if any(abs(float(ec.codes_get(handle, key)) - .25) > 1e-9
               for key in ("iDirectionIncrementInDegrees", "jDirectionIncrementInDegrees")):
            raise ValueError("archived WPS boundary grid spacing changed")
        parameters = {"TMP": {(0, 0, 0)}, "TSOIL": {(2, 0, 2), (0, 0, 0)}, "RH": {(0, 1, 1)},
                      "UGRD": {(0, 2, 2)}, "VGRD": {(0, 2, 3)}, "HGT": {(0, 3, 5)}, "PRES": {(0, 3, 0)},
                      "MSLET": {(0, 3, 192)}, "SOILW": {(2, 0, 192)}, "LAND": {(2, 0, 0)},
                      "LANDN": {(2, 0, 218)}, "ICEC": {(10, 2, 0)}, "WEASD": {(0, 1, 13)}, "SNOD": {(0, 1, 11)}}
        if tuple(ec.codes_get(handle, k) for k in ("discipline", "parameterCategory", "parameterNumber")) not in parameters[record.variable]:
            raise ValueError("archived WPS GRIB parameter differs from its selected index record")
        if record.variable in ("UGRD", "VGRD") and ec.codes_get(handle, "uvRelativeToGrid") != 0:
            raise ValueError("archived GFS U/V must be earth-relative")
        pressure = re.fullmatch(r"(\d+(?:\.\d+)?) mb", record.level)
        height = re.fullmatch(r"(2|10) m above ground", record.level)
        soil = re.fullmatch(r"([\d.]+)-([\d.]+) m below ground", record.level)
        expected_type = (100 if pressure else 103 if height else 106 if soil else
                         {"surface": 1, "mean sea level": 101, "tropopause": 7, "max wind": 6}[record.level])
        if ec.codes_get_long(handle, "typeOfFirstFixedSurface") != expected_type:
            raise ValueError("archived WPS GRIB level type differs from selected index")
        def fixed_surface(which: str) -> float:
            return float(ec.codes_get(handle, f"scaledValueOf{which}FixedSurface")) * 10 ** -int(ec.codes_get(handle, f"scaleFactorOf{which}FixedSurface"))
        if pressure and abs(fixed_surface("First") - float(pressure[1]) * 100) > 1e-6:
            raise ValueError("archived WPS pressure level differs from selected index")
        if height and abs(fixed_surface("First") - float(height[1])) > 1e-6:
            raise ValueError("archived WPS above-ground height differs from selected index")
        if soil and (abs(fixed_surface("First") - float(soil[1])) > 1e-6
                     or abs(fixed_surface("Second") - float(soil[2])) > 1e-6):
            raise ValueError("archived WPS soil layer differs from selected index")
        units = ec.codes_get(handle, "units")
        allowed = {"TMP": {"K"}, "TSOIL": {"K"}, "RH": {"%"}, "HGT": {"gpm", "m"},
                   "PRES": {"Pa"}, "MSLET": {"Pa"}, "UGRD": {"m s**-1", "m s-1"}, "VGRD": {"m s**-1", "m s-1"},
                   "SOILW": {"Proportion", "(0 - 1)", "m**3 m**-3"}, "LAND": {"(0 - 1)", "Proportion"},
                   "LANDN": {"(0 - 1)", "Proportion"}, "ICEC": {"(0 - 1)", "Proportion"}, "WEASD": {"kg m**-2"}, "SNOD": {"m"}}
        if units not in allowed[record.variable]:
            raise ValueError(f"archived WPS {record.variable} has unsupported units {units!r}")
        return {key: ec.codes_get(handle, key) for key in ("shortName", "paramId", "units", "typeOfLevel", "level",
                                                        "discipline", "parameterCategory", "parameterNumber", "packingType")}
    finally:
        ec.codes_release(handle)

def download_lead(cycle: datetime, lead: int, destination: Path, *, workers: int = 4,
                  reader: Callable[..., bytes] = _read) -> Path:
    """Download only WPS-selected messages, with source and output checksums."""
    validate_request(cycle, lead)
    if not 1 <= workers <= 4:
        raise ValueError("archived WPS downloads support 1..4 concurrent requests")
    path, url = Path(destination), aws_gfs_url(cycle, lead)
    sidecar = path.with_suffix(path.suffix + ".source.json")
    if path.is_file() and sidecar.is_file():
        meta = json.loads(sidecar.read_text(encoding="utf8"))
        if (meta.get("url") == url and meta.get("cycle") == cycle.isoformat() and meta.get("lead") == lead
                and meta.get("sha256") == _checksum_file(path) and meta.get("vtable_sha256") == VTABLE_SHA256):
            validate_lead_file(path, meta, cycle, lead)
            return path
        raise ValueError(f"archived WPS cache identity/checksum mismatch: {path}")
    index_data = reader(url + ".idx")
    records = select_records(index_data.decode("ascii"), cycle, lead)
    _require_grib_parser()  # initialize native DLL/definitions on the main thread before concurrent fetches
    groups: list[list[IndexRecord]] = []
    for record in records:
        if (groups and groups[-1][-1].last + 1 == record.first
                and record.last - groups[-1][0].first + 1 <= MAX_MESSAGE_BYTES):
            groups[-1].append(record)
        else:
            groups.append([record])
    def fetch(group: list[IndexRecord]) -> list[tuple[bytes, dict[str, Any]]]:
        first, last = group[0].first, group[-1].last
        blob = reader(url, byte_range=(first, last))
        if len(blob) != last - first + 1:
            raise ValueError("archived WPS byte range length mismatch")
        result = []
        for record in group:
            message = blob[record.first - first:record.last - first + 1]
            result.append((message, {**asdict(record), "sha256": hashlib.sha256(message).hexdigest()}))
        return result
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.partial")
    metadata, digest = [], hashlib.sha256()
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool, temporary.open("wb") as output:
            for messages in pool.map(fetch, groups):
                for message, record in messages:
                    # Native ecCodes stays on the calling thread; only HTTP runs in workers.
                    source = IndexRecord(**{key: record[key] for key in IndexRecord.__dataclass_fields__})
                    record["grib"] = validate_message(message, source, cycle, lead)
                    output.write(message)
                    digest.update(message)
                    metadata.append(record)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    report = {"quality": "DEVELOPMENT DATA / EXPERIMENTAL hindcast inputs", "provider": PROVIDER,
              "url": url, "cycle": cycle.isoformat(), "lead": lead, "sha256": digest.hexdigest(),
              "source_object_sha256": None, "source_object_checksum_note": "Only selected original messages downloaded; each has its own SHA-256",
              "index_url": url + ".idx", "index_sha256": hashlib.sha256(index_data).hexdigest(),
              "vtable_source": VTABLE_SOURCE, "vtable_sha256": VTABLE_SHA256,
              "grid": "native global 0.25 degree, unchanged message bytes", "download_bytes": path.stat().st_size,
              "range_requests": len(groups), "range_policy": "coalesce exactly adjacent selected messages only; no extra fields",
              "records": metadata}
    sidecar.write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    return path

def validate_lead_file(path: Path, metadata: dict[str, Any], cycle: datetime, lead: int) -> None:
    """Validate cached field inventory and each original message against its recorded SHA."""
    expected = REQUIRED_KEYS | {(v, f"{p:g} mb") for v in PRESSURE_VARIABLES for p in PRESSURE_LEVELS_HPA}
    records = metadata.get("records", [])
    keys = {(r.get("variable"), r.get("level")) for r in records}
    if len(keys) != len(records) or not expected <= keys or keys - expected - {("LANDN", "surface")}:
        raise ValueError("archived WPS cache lacks the complete pressure/surface/soil field inventory")
    with Path(path).open("rb") as stream:
        for item in records:
            record = IndexRecord(**{key: item[key] for key in IndexRecord.__dataclass_fields__})
            count = record.last - record.first + 1
            if count < 20 or count > MAX_MESSAGE_BYTES:
                raise ValueError("archived WPS cache has invalid source byte bounds")
            message = stream.read(count)
            if hashlib.sha256(message).hexdigest() != item.get("sha256"):
                raise ValueError("archived WPS cached message checksum mismatch")
            validate_message(message, record, cycle, lead)
        if stream.read(1):
            raise ValueError("archived WPS cache has unrecorded trailing bytes")

def download_inputs(cycle: datetime, hours: int, destination: Path, *, workers: int = 4) -> list[Path]:
    """Three-hourly same-cycle WPS boundaries, including analysis lead zero."""
    validate_request(cycle, hours)
    return [download_lead(cycle, lead, Path(destination) / f"gfs_{cycle:%Y%m%d%H}_f{lead:03d}.grb2", workers=workers)
            for lead in range(0, hours + 1, 3)]
