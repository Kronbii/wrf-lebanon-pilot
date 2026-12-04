"""GRIB helpers used by wrf_archive.py (three functions, unchanged from the project)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

_DLL_DIRECTORY_HANDLE = None


def _prepare_eccodes_runtime() -> None:
    """Make the optional ecCodes DLL discoverable on Windows when installed."""

    global _DLL_DIRECTORY_HANDLE
    try:
        import ecmwflibs  # type: ignore
    except ImportError:
        return
    directory = Path(ecmwflibs.__file__).resolve().parent
    # Once per process: this runs for every parsed file, and prepending to PATH
    # each time exceeds the Windows 32,767-character limit after ~1,000 files.
    if os.name == "nt" and _DLL_DIRECTORY_HANDLE is None:
        if hasattr(os, "add_dll_directory"):
            _DLL_DIRECTORY_HANDLE = os.add_dll_directory(str(directory))
        else:
            _DLL_DIRECTORY_HANDLE = True
        if str(directory) not in os.environ.get("PATH", "").split(os.pathsep):
            os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")


def _require_grib_parser() -> tuple[Any, Any]:
    _prepare_eccodes_runtime()
    try:
        import cfgrib  # type: ignore
        import eccodes  # type: ignore
    except Exception as exc:  # pragma: no cover - depends on optional native install
        raise RuntimeError(
            "GFS GRIB2 parsing requires the 'weather' extra (cfgrib, eccodes and ecmwflibs)"
        ) from exc
    return cfgrib, eccodes


def _checksum_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()
