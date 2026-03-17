"""
Build subject-level reference dates from DM and optional EX/SV for cross-domain checks.
Used for: before_consent (event date < consent), visit windows, end before start.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from datetime import datetime
import pandas as pd
import re


def _parse_iso_partial(s: Any) -> Optional[datetime]:
    """Parse ISO date (full, YYYY-MM, or YYYY) to datetime; use first day of period if partial."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return None
    s = str(s).strip()
    if not s:
        return None
    # YYYY-MM-DD
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    # YYYY-MM
    m = re.match(r"^(\d{4})-(\d{2})", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), 1)
        except ValueError:
            pass
    # YYYY
    m = re.match(r"^(\d{4})", s)
    if m:
        try:
            return datetime(int(m.group(1)), 1, 1)
        except ValueError:
            pass
    try:
        return pd.to_datetime(s, errors="coerce")
    except Exception:
        return None


def build_timelines(
    domains: Dict[str, pd.DataFrame],
    consent_cols: Optional[List[str]] = None,
    start_col: str = "RFSTDTC",
    rand_col: str = "RANDDTC",
) -> Dict[str, Dict[str, Any]]:
    """
    Build per-subject reference dates from DM (and optionally EX for first dose).

    Returns:
        { usubjid: { "consent_dt", "first_dose_dt", "rand_dt", "rfstdtc", "rfendtc", ... } }
    """
    out: Dict[str, Dict[str, Any]] = {}
    dm = domains.get("DM")
    if dm is None or dm.empty:
        return out

    subj_col = "USUBJID" if "USUBJID" in dm.columns else "SUBJID"
    if subj_col not in dm.columns:
        return out

    consent_candidates = consent_cols or ["RFICDTC", "RFSTDTC", "RANDDTC"]
    for _, row in dm.iterrows():
        usubjid = str(row[subj_col])
        rec: Dict[str, Any] = {}
        for col in consent_candidates:
            if col in dm.columns:
                dt = _parse_iso_partial(row.get(col))
                if dt is not None:
                    rec["consent_dt"] = dt
                    break
        if start_col in dm.columns:
            rec["rfstdtc"] = row.get(start_col)
            rec["rfstdtc_dt"] = _parse_iso_partial(row.get(start_col))
        if rand_col in dm.columns:
            rec["rand_dt"] = _parse_iso_partial(row.get(rand_col))
        if "RFENDTC" in dm.columns:
            rec["rfendtc"] = row.get("RFENDTC")
            rec["rfendtc_dt"] = _parse_iso_partial(row.get("RFENDTC"))
        out[usubjid] = rec

    # Optional: first dose from EX
    ex = domains.get("EX")
    if ex is not None and not ex.empty:
        ex_subj = "USUBJID" if "USUBJID" in ex.columns else "SUBJID"
        ex_date = None
        for c in ["EXSTDTC", "EXDOSFRM", "EXDOSFRQ"]:
            if c in ex.columns and "STDTC" in c:
                ex_date = c
                break
        if ex_date:
            first = ex.groupby(ex_subj)[ex_date].min()
            for usubjid, dt_str in first.items():
                usubjid = str(usubjid)
                if usubjid in out:
                    out[usubjid]["first_dose_dt"] = _parse_iso_partial(dt_str)

    return out


def get_consent_date(timelines: Dict[str, Dict[str, Any]], usubjid: str) -> Optional[datetime]:
    """Return consent/reference date for subject if available."""
    t = timelines.get(str(usubjid))
    if not t:
        return None
    return t.get("consent_dt") or t.get("rfstdtc_dt") or t.get("rand_dt")
