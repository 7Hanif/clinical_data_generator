"""
CDASH Helper Methods
Pure utility functions for CDASH data generation.
"""
import random
from datetime import datetime
from typing import Dict, Any, Optional, List
import pandas as pd


def rand_time_hhmm() -> str:
    """Random HH:MM time for CDASH *TIM variables."""
    h = random.randint(7, 17)
    m = random.choice([0, 5, 10, 15, 20, 30, 40, 45, 50, 55])
    return f"{h:02d}:{m:02d}"


def split_ymd(ymd: str):
    """Split YYYY-MM-DD into (YYYY, MM, DD)."""
    if not ymd:
        return (None, None, None)
    try:
        dt = datetime.strptime(ymd, "%Y-%m-%d")
        return (dt.strftime("%Y"), dt.strftime("%m"), dt.strftime("%d"))
    except:
        return (None, None, None)


def ctcae_grade_from_sev(sev: str) -> str:
    """Simple mapping to populate AETOXGR."""
    sev = (sev or "").upper()
    if sev == "MILD":
        return "1"
    if sev == "MODERATE":
        return "2"
    if sev == "SEVERE":
        return random.choice(["3", "4"])
    return "1"


def lb_cat(testcd: str) -> str:
    """Populate LBCAT/LBSCAT."""
    testcd = (testcd or "").upper()
    heme = {"HGB", "WBC", "PLT"}
    chem = {"CREAT", "ALT", "AST", "BILI", "CRP", "ESR", "VLOAD", "CHOL", "LDL", "HDL", "TRIG", "BNP", "TROPI"}
    if testcd in heme:
        return "HEMATOLOGY"
    if testcd in chem:
        return "CHEMISTRY"
    return "LABORATORY"


def nr_ind(result: float, lo: float, hi: float) -> str:
    """Populate LBNRIND."""
    try:
        if result < lo:
            return "LOW"
        if result > hi:
            return "HIGH"
        return "NORMAL"
    except:
        return None


def ymd(dt: datetime) -> str:
    """Format datetime as YYYY-MM-DD."""
    return dt.strftime("%Y-%m-%d")


def ensure_columns(df: pd.DataFrame, cols: List[str]) -> pd.DataFrame:
    """Ensure DataFrame has specified columns."""
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df
