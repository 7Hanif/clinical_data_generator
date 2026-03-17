"""
Load variable metadata from CDASH IG (Implementation Guide) Excel file.
Used when domain-specific metadata is not available. Looks in reference/ and project root.
Variable metadata: name, label, datatype, length, format (for date/datetime/time).
"""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Project root: backend/cdash_ig_loader.py -> backend -> project root
_BACKEND_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _BACKEND_DIR.parent
_REFERENCE_DIR = _PROJECT_ROOT / "reference"


def _find_cdash_ig_path() -> Optional[Path]:
    """Find CDASH IG Excel (CDASHIG*.xlsx) in reference/ then project root. Prefer latest by mtime."""
    candidates: List[Path] = []
    for base in (_REFERENCE_DIR, _PROJECT_ROOT):
        if not base.exists():
            continue
        try:
            for p in base.glob("CDASHIG*.xlsx"):
                if p.is_file():
                    candidates.append(p)
            for p in base.glob("CDASH*.xlsx"):
                if p.is_file() and "CDASHIG" in p.name.upper():
                    if p not in candidates:
                        candidates.append(p)
        except Exception as e:
            logger.debug("CDASH IG search in %s: %s", base, e)
    if not candidates:
        return None
    # Prefer latest modified
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def _normalize_column_map(columns: List[Any]) -> Dict[str, Any]:
    """Map standard CDASH IG column names to actual column (first match)."""
    col_map = {}
    for i, c in enumerate(columns):
        if c is None or (isinstance(c, float) and (c != c)):
            continue
        cu = (str(c).strip() or "").upper()
        if not cu:
            continue
        # Variable name
        if cu in ("VARIABLE NAME", "NAME", "VARIABLE", "COLUMN", "SDTM VARIABLE") and "name" not in col_map:
            col_map["name"] = c
        if "VARIABLE" in cu and "NAME" in cu and "name" not in col_map:
            col_map["name"] = c
        # Label
        if cu in ("LABEL", "VARIABLE LABEL", "DESCRIPTION", "TITLE") and "label" not in col_map:
            col_map["label"] = c
        # Type
        if cu in ("DATA TYPE", "TYPE", "DATATYPE", "DATA TYPE (SAS)") and "datatype" not in col_map:
            col_map["datatype"] = c
        # Length
        if cu in ("LENGTH", "LEN", "LENGTH (SAS)") and "length" not in col_map:
            col_map["length"] = c
        # Format
        if cu in ("FORMAT", "DISPLAY FORMAT", "SAS FORMAT") and "format" not in col_map:
            col_map["format"] = c
        # Domain (for single-sheet with Domain column)
        if cu in ("DOMAIN", "DATASET", "DOMAIN NAME") and "domain" not in col_map:
            col_map["domain"] = c
    return col_map


def _row_to_variable(row: Any, col_map: Dict[str, Any], domain_hint: str) -> Optional[Dict[str, Any]]:
    """Convert one row to variable metadata dict."""
    name = None
    if "name" in col_map:
        val = row.get(col_map["name"])
        if val is not None and not (isinstance(val, float) and (val != val)):
            name = str(val).strip()
    if not name or len(name) > 64:
        return None
    label = ""
    if "label" in col_map:
        val = row.get(col_map["label"])
        if val is not None and not (isinstance(val, float) and (val != val)):
            label = str(val).strip()[:256]
    datatype = "text"
    if "datatype" in col_map:
        val = row.get(col_map["datatype"])
        if val is not None and not (isinstance(val, float) and (val != val)):
            datatype = str(val).strip().lower()[:32] or "text"
    length = None
    if "length" in col_map:
        val = row.get(col_map["length"])
        if val is not None:
            try:
                length = int(float(val))
            except (TypeError, ValueError):
                pass
    format_val = None
    if "format" in col_map:
        val = row.get(col_map["format"])
        if val is not None and not (isinstance(val, float) and (val != val)):
            format_val = str(val).strip()[:64]
    return {
        "name": name,
        "label": label or name,
        "datatype": datatype,
        "length": length,
        "format": format_val,
        "domain": domain_hint,
    }


def load_cdash_ig_variable_metadata() -> Dict[str, List[Dict[str, Any]]]:
    """
    Load variable metadata from CDASH IG Excel.
    Returns { domain: [ { name, label, datatype, length, format } ], ... }.
    Sheet names (e.g. DM, AE) become domain keys; if a sheet has a Domain column, rows are grouped by it.
    """
    path = _find_cdash_ig_path()
    if not path or not path.exists():
        logger.debug("CDASH IG file not found")
        return {}

    try:
        import pandas as pd
    except ImportError:
        logger.debug("pandas not available for CDASH IG")
        return {}

    out: Dict[str, List[Dict[str, Any]]] = {}
    try:
        xl = pd.ExcelFile(path)
        for sheet_name in xl.sheet_names:
            sheet_domain = (sheet_name or "").strip().upper()
            if len(sheet_domain) > 2:
                sheet_domain = sheet_domain[:2]  # DM, AE, LB
            if not sheet_domain:
                continue
            df = pd.read_excel(path, sheet_name=sheet_name)
            if df is None or df.empty or len(df.columns) == 0:
                continue
            col_map = _normalize_column_map(list(df.columns))
            if "name" not in col_map and "label" not in col_map:
                continue
            for _, row in df.iterrows():
                row_dict = row.to_dict() if hasattr(row, "to_dict") else {}
                domain = sheet_domain
                if col_map.get("domain"):
                    domain_val = row_dict.get(col_map["domain"])
                    if domain_val is not None and not (isinstance(domain_val, float) and (domain_val != domain_val)):
                        domain = (str(domain_val).strip().upper()[:2] or sheet_domain)
                if domain not in out:
                    out[domain] = []
                var = _row_to_variable(row_dict, col_map, domain)
                if var and var["name"]:
                    out[domain].append(var)
    except Exception as e:
        logger.warning("CDASH IG load failed: %s", e)
        return {}
    return out


def get_variable_metadata_for_domain(domain: str) -> List[Dict[str, Any]]:
    """Get variable metadata for one domain from CDASH IG. domain e.g. DM, AE, LB."""
    all_meta = load_cdash_ig_variable_metadata()
    domain = (domain or "").strip().upper()[:2]
    return all_meta.get(domain, [])


def get_variable_metadata_merged(
    domain: str,
    user_provided: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Get variable metadata for a domain: CDASH IG first, then user-provided (questionnaire).
    user_provided: list of { name, label, datatype, length, format } from frontend.
    Returns merged list; user-provided overrides CDASH IG for same variable name.
    """
    from_ig = get_variable_metadata_for_domain(domain)
    by_name = {v["name"]: v for v in from_ig}
    if user_provided:
        for v in user_provided:
            if isinstance(v, dict) and v.get("name"):
                by_name[v["name"]] = {
                    "name": v.get("name", ""),
                    "label": v.get("label", v.get("name", "")),
                    "datatype": (v.get("datatype") or "text").lower(),
                    "length": v.get("length"),
                    "format": v.get("format"),
                }
    return list(by_name.values())


def get_variable_metadata_by_names(
    suggested_domain: str,
    variable_names: List[str],
    cdash_ig: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> List[Dict[str, Any]]:
    """
    Return full variable metadata (name, label, datatype, length, format) for each variable name,
    using CDASH IG as reference. suggested_domain can be 2-letter (DM, VS) or longer (e.g. QS_UAS7);
    we use the first 2 letters or the part before underscore for lookup.
    Variables not found in CDASH get placeholder metadata (name, label=name, datatype=text).
    """
    if not variable_names:
        return []
    cdash_ig = cdash_ig or load_cdash_ig_variable_metadata()
    # Domain hint: "QS_UAS7" -> "QS", "VS" -> "VS", "DM" -> "DM"
    domain = (suggested_domain or "").strip().upper()
    if "_" in domain:
        domain = domain.split("_")[0][:2]
    else:
        domain = domain[:2]
    if not domain:
        domain = "DM"
    vars_by_name: Dict[str, Dict[str, Any]] = {}
    for v in (cdash_ig.get(domain) or []):
        if v and v.get("name"):
            n = str(v.get("name", "")).strip()
            vars_by_name[n] = {
                "name": n,
                "label": (v.get("label") or n)[:256],
                "datatype": (v.get("datatype") or "text").lower()[:32],
                "length": v.get("length"),
                "format": v.get("format"),
            }
    result: List[Dict[str, Any]] = []
    for name in variable_names:
        n = str(name).strip() if name else ""
        if not n:
            continue
        if n in vars_by_name:
            result.append(vars_by_name[n])
        else:
            result.append({
                "name": n,
                "label": n,
                "datatype": "text",
                "length": None,
                "format": None,
            })
    return result
