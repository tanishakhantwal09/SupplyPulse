"""Paths and reference data (50 ports, 10 routes, 8 commodities).

Everything is loaded with absolute paths, so the agents work from any
working directory (the old code called os.chdir() at import time).
"""
import json
import os
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REFERENCE_DIR = ROOT / "dataset" / "reference"
DATA_DIR = ROOT / "dataset" / "final"
# The development file every loader reads (Phase 1b, B18, Tanisha 8 Dec 2026): the versioned file written by
# make_dataset_v2.py --label original, in which `severity` is the ORIGINAL assign_severity label and every derived
# field follows it (docs/DATA_PIPELINE.md section 9). SUPPLYPULSE_DEV_FILE may name another DEVELOPMENT file.
# There is no fallback to the old training_set.parquet: a missing file is an error (dev_file()).
DEV_FILE = Path(os.environ.get("SUPPLYPULSE_DEV_FILE") or (DATA_DIR / "training_set_v2_original.parquet"))


def dev_file(path=None):
    """The development file to read (DEV_FILE unless path is given). Refuses a held-out-like name and says how to
    build the file if it is missing."""
    path = Path(path or DEV_FILE)
    if "validation" in path.name.lower():
        raise PermissionError(f"{path.name} looks like the held-out file; it cannot be used as the development set")
    if not path.exists():
        raise FileNotFoundError(f"development file {path.name} not found in {path.parent}: build it with "
                                "`python3 make_dataset_v2.py --label original` (docs/DATA_PIPELINE.md section 9)")
    return path


@lru_cache(maxsize=None)
def _load(name):
    with open(REFERENCE_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def ports():
    return _load("ports.json")


def routes():
    return _load("routes.json")


def commodities():
    return _load("commodities.json")


def port_by_id(port_id):
    return next((p for p in ports() if p["port_id"] == port_id), None)


def routes_calling_at(port_id):
    """Route ids whose key_ports include the port: the same rule as
    enrich_gdelt.find_affected_routes(), which builds the dataset's affected_routes column."""
    return [r["route_id"] for r in routes() if port_id in r.get("key_ports", [])]


def port_by_name(name):
    return next((p for p in ports() if p["name"] == name), None)
