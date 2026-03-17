"""
Export discrepancy log to Excel in Error Summary format.
Matches standard structure: Summary sheet (counts by category/domain) + Details sheet (one row per discrepancy).
If a template workbook is provided, uses its sheet names and column order where possible.
Supports both new engine DiscrepancyLog and generic injector report (discrepancy_table).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
import pandas as pd

from .log import DiscrepancyLog


def build_log_from_generic_report(disc_report: Dict[str, Any]) -> DiscrepancyLog:
    """
    Build a DiscrepancyLog from the generic injector's report.
    Prefers injection_log (one entry per change, accurate) over discrepancy_table (aggregated).
    """
    log = DiscrepancyLog()
    # Prefer per-row injection log (created when each discrepancy is added)
    injection_log = disc_report.get("injection_log") or []
    if injection_log:
        for e in injection_log:
            log.append(
                domain=str(e.get("domain", "")),
                column=str(e.get("column", "")),
                subject_id=str(e.get("subject_id", "")),
                row_id=e.get("row_id", ""),
                category=str(e.get("category", "")),
                subcategory=str(e.get("subcategory", "")),
                check=str(e.get("check", "")),
                message=str(e.get("message", "")),
                old_value=e.get("old_value"),
                new_value=e.get("new_value"),
                severity=str(e.get("severity", "Error")),
            )
        return log
    # Fallback: aggregated discrepancy_table
    table = disc_report.get("discrepancy_table") or []
    for row in table:
        domain = str(row.get("Dataset", ""))
        column = str(row.get("Variable", ""))
        disc_type = str(row.get("DiscrepancyType", "discrepancy"))
        affected_records = row.get("AffectedRecords", row.get("AffectedSubjects", 0))
        message = f"{disc_type} ({affected_records} record(s) affected)"
        log.append(
            domain=domain,
            column=column,
            subject_id="(multiple)",
            row_id=affected_records,
            category=disc_type,
            subcategory="",
            check=disc_type,
            message=message,
            old_value="",
            new_value="",
            severity="Error",
        )
    return log


def export_error_summary_from_generic_report(
    disc_report: Dict[str, Any],
    output_path: str | Path,
    template_path: Optional[str | Path] = None,
) -> None:
    """
    Generate Error Summary Excel from generic injector report (discrepancy_table).
    Use this when discrepancies were injected with DiscrepancyInjector (standard or ALS mode).
    """
    log = build_log_from_generic_report(disc_report)
    export_error_summary_excel(log, output_path, template_path)


# Standard column order for Details sheet (SDTM edit check / Error Summary style)
DETAILS_COLUMNS = [
    "Domain",
    "Column",
    "Subject",
    "RowID",
    "Category",
    "Subcategory",
    "Check",
    "Message",
    "OldValue",
    "NewValue",
    "Severity",
]

# Summary sheet: Category, Subcategory, Check, Domain, Count
SUMMARY_COLUMNS = ["Category", "Subcategory", "Check", "Domain", "Count"]


def _build_summary_df(log: DiscrepancyLog) -> pd.DataFrame:
    rows = []
    seen = set()
    for e in log.entries:
        key = (e.category, e.subcategory, e.check, e.domain)
        if key not in seen:
            seen.add(key)
            count = sum(1 for x in log.entries if (x.category, x.subcategory, x.check, x.domain) == key)
            rows.append({
                "Category": e.category,
                "Subcategory": e.subcategory,
                "Check": e.check,
                "Domain": e.domain,
                "Count": count,
            })
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=SUMMARY_COLUMNS)
    df = df.sort_values(["Category", "Subcategory", "Domain"])
    return df[SUMMARY_COLUMNS]


def _build_details_df(log: DiscrepancyLog) -> pd.DataFrame:
    df = log.to_dataframe()
    if df.empty:
        return pd.DataFrame(columns=DETAILS_COLUMNS)
    for c in DETAILS_COLUMNS:
        if c not in df.columns:
            df[c] = ""
    return df[DETAILS_COLUMNS]


def export_error_summary_excel(
    log: DiscrepancyLog,
    output_path: str | Path,
    template_path: Optional[str | Path] = None,
) -> None:
    """
    Write Error Summary Excel file. Creates Summary and Details sheets.
    If template_path is provided and exists, reads sheet names from template and writes in same order.
    """
    output_path = Path(output_path)
    summary_df = _build_summary_df(log)
    details_df = _build_details_df(log)

    extra_sheets = []
    if template_path:
        tp = Path(template_path)
        if tp.exists():
            try:
                xl = pd.ExcelFile(tp)
                extra_sheets = [n for n in xl.sheet_names if n not in ("Summary", "Details")]
            except Exception:
                pass

    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name="Summary", index=False)
        details_df.to_excel(writer, sheet_name="Details", index=False)
        for name in extra_sheets:
            pd.DataFrame().to_excel(writer, sheet_name=name[:31], index=False)
