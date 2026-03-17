"""
Realistic SDTM-style discrepancy rules. No cartoon values (INVALID, 99/99/9999).
Partial dates, format drift, visit window violations, plausible outliers, etc.
"""

from __future__ import annotations

import random
import re
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from .log import DiscrepancyLog
from .timeline_builder import build_timelines, get_consent_date
from .taxonomy import get_message


# Default SDTM-ish mandatory fields (can be overridden by config)
DEFAULT_MANDATORY: Dict[str, List[str]] = {
    "DM": ["USUBJID", "SEX", "RFSTDTC"],
    "AE": ["USUBJID", "AETERM", "AESTDTC"],
    "VS": ["USUBJID", "VSTESTCD", "VSORRES", "VSDTC"],
    "LB": ["USUBJID", "LBTESTCD", "LBRESULT", "LBDTC"],
    "CM": ["USUBJID", "CMTRT", "CMSTDTC"],
    "MH": ["USUBJID", "MHTERM"],
    "DS": ["USUBJID", "DSTERM", "DSSTDTC"],
}


def _parse_iso(s: Any) -> Optional[datetime]:
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return None
    s = str(s).strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass
    try:
        return pd.to_datetime(s, errors="coerce")
    except Exception:
        return None


def _format_partial_date(dt: datetime, style: str) -> str:
    if style == "YYYY":
        return dt.strftime("%Y")
    if style == "YYYY-MM":
        return dt.strftime("%Y-%m")
    return dt.strftime("%Y-%m-%d")


def _realistic_date_format_drift(dt: datetime, mode: str = "SDTM_clean") -> str:
    """Produce realistic date format issues: partial, delimiter, or plausible wrong day."""
    r = random.random()
    if mode == "RAW_EDC" and r < 0.2:
        return dt.strftime("%Y/%m/%d")
    if r < 0.4:
        return _format_partial_date(dt, random.choice(["YYYY", "YYYY-MM"]))
    if r < 0.6:
        return dt.strftime("%Y/%m/%d")  # slash instead of dash
    if r < 0.85:
        day = min(28, max(1, dt.day + random.choice([-1, 1])))
        return datetime(dt.year, dt.month, day).strftime("%Y-%m-%d")
    return datetime(dt.year, dt.month, min(28, dt.day)).strftime("%Y-%m-%d")


def _realistic_missing() -> Any:
    return np.nan  # or "" for string columns; we use NaN for consistency


def apply_missing(
    df: pd.DataFrame,
    domain: str,
    column: str,
    pct: float,
    log: DiscrepancyLog,
    stacking: bool,
    mandatory_map: Dict[str, List[str]],
    subj_col: str,
) -> pd.DataFrame:
    """Blank/NaN for pct of eligible rows. Log each change."""
    if column not in df.columns:
        return df
    eligible = df.index.tolist()
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, column):
            continue
        old = df.loc[idx, column]
        if pd.isna(old) or (isinstance(old, str) and not old.strip()):
            continue
        df.loc[idx, column] = _realistic_missing()
        log.append(
            domain=domain,
            column=column,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="completeness",
            subcategory="",
            check="COMP-01",
            message=get_message("COMP-01", field=column),
            old_value=old,
            new_value="",
            severity="Error",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, column)
    return df


def apply_date_format_drift(
    df: pd.DataFrame,
    domain: str,
    column: str,
    pct: float,
    log: DiscrepancyLog,
    stacking: bool,
    mode: str,
    subj_col: str,
) -> pd.DataFrame:
    """Realistic date issues: partial (YYYY, YYYY-MM), delimiter drift, or off-by-1 day."""
    if column not in df.columns:
        return df
    eligible = [i for i in df[df[column].notna()].index if _parse_iso(df.loc[i, column]) is not None]
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, column):
            continue
        old = df.loc[idx, column]
        new = _realistic_date_format_drift(_parse_iso(old), mode)
        df.loc[idx, column] = new
        log.append(
            domain=domain,
            column=column,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="format_type",
            subcategory="",
            check="FMT-01",
            message=get_message("FMT-01", field=column, value=new),
            old_value=old,
            new_value=new,
            severity="Error",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, column)
    return df


def apply_before_consent(
    df: pd.DataFrame,
    domain: str,
    column: str,
    pct: float,
    log: DiscrepancyLog,
    stacking: bool,
    timelines: Dict[str, Dict[str, Any]],
    subj_col: str,
) -> pd.DataFrame:
    """Set event date before subject consent (only if consent date exists)."""
    if column not in df.columns or not timelines:
        return df
    eligible = []
    for idx in df.index:
        if df.loc[idx, column] is None or pd.isna(df.loc[idx, column]):
            continue
        subj = str(df.loc[idx, subj_col])
        consent = get_consent_date(timelines, subj)
        if consent is None:
            continue
        dt = _parse_iso(df.loc[idx, column])
        if dt is None or dt >= consent:
            eligible.append(idx)
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, column):
            continue
        subj = str(df.loc[idx, subj_col])
        consent = get_consent_date(timelines, subj)
        if consent is None:
            continue
        old = df.loc[idx, column]
        days_before = random.randint(1, 60)
        new_dt = consent - timedelta(days=days_before)
        new = new_dt.strftime("%Y-%m-%d")
        df.loc[idx, column] = new
        log.append(
            domain=domain,
            column=column,
            subject_id=subj,
            row_id=idx,
            category="date_chronology",
            subcategory="",
            check="CHR-01",
            message=get_message("CHR-01", date=new),
            old_value=old,
            new_value=new,
            severity="Error",
        )
        log.mark_modified(domain, subj, idx, column)
    return df


def apply_end_before_start(
    df: pd.DataFrame,
    domain: str,
    end_col: str,
    start_col: str,
    pct: float,
    log: DiscrepancyLog,
    stacking: bool,
    subj_col: str,
) -> pd.DataFrame:
    """Set end date before start date where both exist."""
    if end_col not in df.columns or start_col not in df.columns:
        return df
    eligible = []
    for idx in df.index:
        s, e = df.loc[idx, start_col], df.loc[idx, end_col]
        if pd.isna(s) or pd.isna(e):
            continue
        ds, de = _parse_iso(s), _parse_iso(e)
        if ds is None or de is None or de < ds:
            continue
        eligible.append(idx)
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, end_col):
            continue
        start_val = df.loc[idx, start_col]
        start_dt = _parse_iso(start_val)
        if start_dt is None:
            continue
        old = df.loc[idx, end_col]
        new_dt = start_dt - timedelta(days=random.randint(1, 14))
        new = new_dt.strftime("%Y-%m-%d")
        df.loc[idx, end_col] = new
        log.append(
            domain=domain,
            column=end_col,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="date_chronology",
            subcategory="",
            check="CHR-04",
            message=get_message("CHR-04", domain=domain),
            old_value=old,
            new_value=new,
            severity="Error",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, end_col)
    return df


def apply_numeric_outlier(
    df: pd.DataFrame,
    domain: str,
    column: str,
    pct: float,
    low: Optional[float],
    high: Optional[float],
    log: DiscrepancyLog,
    stacking: bool,
    mode: str,
    subj_col: str,
) -> pd.DataFrame:
    """Plausible outliers: slightly outside range, not -999 unless RAW."""
    if column not in df.columns:
        return df
    ser = pd.to_numeric(df[column], errors="coerce")
    eligible = ser.dropna().index.tolist()
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, column):
            continue
        old = df.loc[idx, column]
        try:
            v = float(old)
        except (TypeError, ValueError):
            continue
        if low is not None and high is not None:
            if random.random() < 0.5:
                new = high + random.uniform(0.5, 5.0)
            else:
                new = low - random.uniform(0.5, 5.0)
        else:
            mean, std = ser.mean(), ser.std()
            if pd.isna(std) or std == 0:
                std = 1
            new = v + random.uniform(2, 4) * std
        if mode != "RAW_EDC":
            if low is not None and new < low - 100:
                new = low - random.uniform(1, 10)
            if high is not None and new > high + 100:
                new = high + random.uniform(1, 10)
        df.loc[idx, column] = round(new, 4) if isinstance(old, (int, float)) else new
        check_id = "RNG-02" if (low is not None and high is not None and (new < low - 10 or new > high + 10)) else ("RNG-03" if domain == "VS" else "RNG-01")
        msg = get_message(check_id, test=column, value=df.loc[idx, column])
        log.append(
            domain=domain,
            column=column,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="range_outlier",
            subcategory="",
            check=check_id,
            message=msg,
            old_value=old,
            new_value=df.loc[idx, column],
            severity="Error",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, column)
    return df


def apply_visit_window_violation(
    df: pd.DataFrame,
    domain: str,
    date_col: str,
    pct: float,
    log: DiscrepancyLog,
    stacking: bool,
    visit_days_offset: int,
    subj_col: str,
) -> pd.DataFrame:
    """Shift date outside visit window (use VISITDY if present else fixed offset)."""
    if date_col not in df.columns:
        return df
    eligible = df[df[date_col].notna()].index.tolist()
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, date_col):
            continue
        old = df.loc[idx, date_col]
        dt = _parse_iso(old)
        if dt is None:
            continue
        offset = random.randint(-visit_days_offset, visit_days_offset)
        if offset == 0:
            offset = random.choice([-1, 1]) * visit_days_offset
        new_dt = dt + timedelta(days=offset)
        new = new_dt.strftime("%Y-%m-%d")
        df.loc[idx, date_col] = new
        visit_name = str(df.loc[idx, "VISIT"]) if "VISIT" in df.columns else str(df.loc[idx, date_col])
        log.append(
            domain=domain,
            column=date_col,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="visit_window",
            subcategory="",
            check="VIS-01",
            message=get_message("VIS-01", visit=visit_name),
            old_value=old,
            new_value=new,
            severity="Error",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, date_col)
    return df


def apply_duplicate_row(
    df: pd.DataFrame,
    domain: str,
    pct: float,
    log: DiscrepancyLog,
    subj_col: str,
) -> pd.DataFrame:
    """Exact duplicate rows (append copy of selected rows)."""
    if df.empty:
        return df
    n = max(0, int(len(df) * pct / 100))
    if n == 0:
        return df
    idx_choice = random.sample(df.index.tolist(), min(n, len(df)))
    extra = df.loc[idx_choice].copy()
    for i, idx in enumerate(idx_choice):
        log.append(
            domain=domain,
            column="*",
            subject_id=str(df.loc[idx, subj_col]),
            row_id=f"dup_{len(df) + i}",
            category="duplicates",
            subcategory="",
            check="DUP-01",
            message=get_message("DUP-01", domain=domain),
            old_value="",
            new_value="(duplicate row)",
            severity="Error",
        )
    return pd.concat([df, extra], ignore_index=True)


def apply_prohibited_med(
    df: pd.DataFrame,
    domain: str,
    column: str,
    pct: float,
    prohibited_list: List[str],
    log: DiscrepancyLog,
    stacking: bool,
    subj_col: str,
) -> pd.DataFrame:
    """Replace with realistic prohibited med name (from list), not 'Prohibited Drug X'."""
    if column not in df.columns or not prohibited_list:
        return df
    eligible = df[df[column].notna()].index.tolist()
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, column):
            continue
        old = df.loc[idx, column]
        new = random.choice(prohibited_list)
        df.loc[idx, column] = new
        log.append(
            domain=domain,
            column=column,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="consistency",
            subcategory="",
            check="CON-05",
            message=get_message("CON-05", drug=new),
            old_value=old,
            new_value=new,
            severity="Error",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, column)
    return df


def apply_coding_missing_code(
    df: pd.DataFrame,
    domain: str,
    code_col: str,
    pct: float,
    log: DiscrepancyLog,
    stacking: bool,
    subj_col: str,
) -> pd.DataFrame:
    """Uncoded term: set code to missing (blank)."""
    if code_col not in df.columns:
        return df
    eligible = df[df[code_col].notna()].index.tolist()
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)
    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, code_col):
            continue
        old = df.loc[idx, code_col]
        df.loc[idx, code_col] = np.nan
        term_val = str(old)[:50] if old is not None and not (isinstance(old, float) and pd.isna(old)) else ""
        log.append(
            domain=domain,
            column=code_col,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="coding",
            subcategory="",
            check="COD-01",
            message=get_message("COD-01", domain=domain, term=term_val),
            old_value=old,
            new_value="",
            severity="Error",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, code_col)
    return df


def apply_typo_subtle(
    df: pd.DataFrame,
    domain: str,
    column: str,
    pct: float,
    log: DiscrepancyLog,
    stacking: bool,
    subj_col: str,
) -> pd.DataFrame:
    """Subtle typos: transposition or one missing letter (no '(typo)' suffix)."""
    if column not in df.columns:
        return df
    eligible = df[df[column].notna()].index.tolist()
    eligible = [i for i in eligible if isinstance(df.loc[i, column], str) and len(str(df.loc[i, column]).strip()) >= 4]
    if not eligible:
        return df
    n = max(0, int(len(eligible) * pct / 100))
    if n == 0:
        return df
    random.shuffle(eligible)

    def transpose(s: str) -> str:
        if len(s) < 3:
            return s
        i = random.randint(0, len(s) - 2)
        return s[:i] + s[i + 1] + s[i] + s[i + 2:]

    def drop_char(s: str) -> str:
        if len(s) < 4:
            return s
        i = random.randint(1, len(s) - 2)
        return s[:i] + s[i + 1:]

    for idx in eligible[:n]:
        if not stacking and log.is_modified(domain, df.loc[idx, subj_col], idx, column):
            continue
        old = str(df.loc[idx, column]).strip()
        if random.random() < 0.5:
            new = transpose(old)
        else:
            new = drop_char(old)
        if new == old:
            continue
        df.loc[idx, column] = new
        log.append(
            domain=domain,
            column=column,
            subject_id=str(df.loc[idx, subj_col]),
            row_id=idx,
            category="coding",
            subcategory="",
            check="COD-03",
            message=get_message("COD-03", term=old[:60]),
            old_value=old,
            new_value=new,
            severity="Warning",
        )
        log.mark_modified(domain, df.loc[idx, subj_col], idx, column)
    return df
