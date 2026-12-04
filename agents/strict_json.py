"""Strict JSON for API responses: NaN / Infinity / pandas NA / NaT become None (shared by both servers).

Moved from dev_dashboard/server.py on 4 Dec 2026 so the Stage 4 API (api/main.py) uses the same rule.
"""
import json
import math

import pandas as pd


def to_strict_json(obj):
    """Make obj valid strict JSON: NaN / Infinity / pandas NA / NaT become None (null).

    Browsers reject NaN and Infinity (they are not JSON), e.g. the dataset's empty
    decision_alternate_route values. numpy scalars become plain Python numbers.
    """
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, dict):
        return {str(k): to_strict_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_strict_json(v) for v in obj]
    if hasattr(obj, "item") and not isinstance(obj, (int, float)):  # numpy scalar
        try:
            obj = obj.item()
        except (ValueError, TypeError):
            pass
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, int):
        return obj
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return str(obj)  # timestamps, paths, ...


def strict_dumps(obj):
    """json.dumps that can never emit NaN/Infinity (allow_nan=False raises instead)."""
    return json.dumps(to_strict_json(obj), allow_nan=False)
