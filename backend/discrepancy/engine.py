"""
Discrepancy injection orchestrator. Config-driven, seeded, uses realistic rules
and produces modified domains + discrepancy log + optional Excel/JSON report.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from .log import DiscrepancyLog
from .timeline_builder import build_timelines
from . import rules


DEFAULT_MANDATORY = rules.DEFAULT_MANDATORY


def _subj_col(df: pd.DataFrame) -> str:
    for c in ["USUBJID", "SUBJID", "subject_id", "SubjectID"]:
        if c in df.columns:
            return c
    return df.columns[0]


def config_from_taxonomy(taxonomy_config: Dict[str, Any]) -> Dict[str, Any]:
    """Convert legacy taxonomy config (category -> subcategories -> checks -> percentage) to engine config (targets + overrides)."""
    if not taxonomy_config:
        return _default_engine_config()
    targets = {}
    for cat_id, cat_data in taxonomy_config.items():
        if not isinstance(cat_data, dict):
            continue
        enabled = cat_data.get("enabled", True)
        pct = 5
        for subcat_id, subcat_data in (cat_data.get("subcategories") or {}).items():
            if not isinstance(subcat_data, dict):
                continue
            for check_id, check_data in (subcat_data.get("checks") or {}).items():
                if isinstance(check_data, dict) and "percentage" in check_data:
                    pct = float(check_data.get("percentage", 5))
                    break
        targets[cat_id] = {"enabled": enabled, "pct": pct}
    return {
        "seed": 42,
        "mode": "SDTM_clean",
        "stacking": False,
        "targets": targets,
        "overrides": {},
        "mandatory_fields": None,
    }


def _default_engine_config() -> Dict[str, Any]:
    return {
        "seed": 42,
        "mode": "SDTM_clean",
        "stacking": False,
        "targets": {
            "completeness": {"enabled": True, "pct": 5},
            "format_type": {"enabled": True, "pct": 5},
            "range_checks": {"enabled": True, "pct": 5},
            "range_outlier": {"enabled": True, "pct": 5},
            "date_chronology": {"enabled": True, "pct": 4},
            "consistency": {"enabled": True, "pct": 4},
            "duplicates": {"enabled": True, "pct": 3},
            "visit_windows": {"enabled": True, "pct": 5},
            "visit_window": {"enabled": True, "pct": 5},
            "protocol_deviations": {"enabled": True, "pct": 4},
            "reconciliation": {"enabled": True, "pct": 4},
            "coding": {"enabled": True, "pct": 5},
        },
        "overrides": {},
        "mandatory_fields": None,
    }


def _get_pct(
    config: Dict[str, Any],
    category: str,
    domain: Optional[str] = None,
    column: Optional[str] = None,
    default: float = 0,
) -> float:
    """Resolve pct from config: targets[category].pct or overrides[domain][column][check]."""
    targets = config.get("targets") or {}
    cat = targets.get(category) or {}
    if not cat.get("enabled", True):
        return 0
    base = float(cat.get("pct", default))
    overrides = config.get("overrides") or {}
    if domain and column and domain in overrides and column in overrides[domain]:
        col_opts = overrides[domain][column]
        for key in ["missing", "format_drift", "before_consent", "end_before_start",
                    "outlier", "outside_window", "prohibited", "uncoded"]:
            if key in col_opts:
                return float(col_opts[key])
    return base


def inject_discrepancies(
    domains: Dict[str, pd.DataFrame],
    config: Dict[str, Any],
) -> Tuple[Dict[str, pd.DataFrame], DiscrepancyLog, Dict[str, Any]]:
    """
    Inject discrepancies into domain DataFrames per config.

    Args:
        domains: { domain_name: DataFrame }
        config: seed, mode (SDTM_clean|RAW_EDC), stacking, targets, overrides, mandatory_fields

    Returns:
        (modified_domains, discrepancy_log, report_dict)
    """
    if "targets" not in config and config:
        config = config_from_taxonomy(config)
    if not config:
        config = _default_engine_config()
    seed = config.get("seed", 42)
    random.seed(seed)
    np.random.seed(seed)
    mode = config.get("mode", "SDTM_clean")
    stacking = config.get("stacking", False)
    mandatory = (config.get("mandatory_fields") or {}).copy()
    for dom, cols in DEFAULT_MANDATORY.items():
        if dom not in mandatory:
            mandatory[dom] = cols

    log = DiscrepancyLog()
    timelines = build_timelines(domains)
    result = {d: df.copy() for d, df in domains.items()}

    for domain_name, df in list(result.items()):
        if df is None or df.empty:
            continue
        subj_col = _subj_col(df)

        # Completeness: missing mandatory
        if _get_pct(config, "completeness", domain_name, None, 3) > 0:
            for col in mandatory.get(domain_name, []):
                if col not in df.columns:
                    continue
                pct = _get_pct(config, "completeness", domain_name, col, 3)
                if pct <= 0:
                    continue
                result[domain_name] = rules.apply_missing(
                    result[domain_name], domain_name, col, pct, log, stacking, mandatory, subj_col
                )

        # Date format drift (realistic)
        date_cols = [c for c in df.columns if "DTC" in c.upper() or "DT" in c.upper() or "DATE" in c.upper()]
        for col in date_cols:
            pct = _get_pct(config, "range_checks", domain_name, col, 1)
            if pct <= 0:
                pct = _get_pct(config, "consistency", domain_name, col, 0)
            if pct <= 0:
                continue
            result[domain_name] = rules.apply_date_format_drift(
                result[domain_name], domain_name, col, pct, log, stacking, mode, subj_col
            )

        # Before consent (AE.AESTDTC, etc.)
        if domain_name == "AE" and "AESTDTC" in result[domain_name].columns and timelines:
            pct = _get_pct(config, "consistency", "AE", "AESTDTC", 2)
            overrides = config.get("overrides") or {}
            pct = overrides.get("AE", {}).get("AESTDTC", {}).get("before_consent", pct)
            if pct > 0:
                result[domain_name] = rules.apply_before_consent(
                    result[domain_name], domain_name, "AESTDTC", pct, log, stacking, timelines, subj_col
                )

        # End before start
        if domain_name == "AE" and "AEENDTC" in result[domain_name].columns and "AESTDTC" in result[domain_name].columns:
            pct = _get_pct(config, "consistency", "AE", "AEENDTC", 1)
            overrides = config.get("overrides") or {}
            pct = overrides.get("AE", {}).get("AEENDTC", {}).get("end_before_start", pct)
            if pct > 0:
                result[domain_name] = rules.apply_end_before_start(
                    result[domain_name], domain_name, "AEENDTC", "AESTDTC", pct, log, stacking, subj_col
                )
        if domain_name == "CM" and "CMENDTC" in result[domain_name].columns and "CMSTDTC" in result[domain_name].columns:
            pct = _get_pct(config, "consistency", "CM", "CMENDTC", 1)
            if pct > 0:
                result[domain_name] = rules.apply_end_before_start(
                    result[domain_name], domain_name, "CMENDTC", "CMSTDTC", pct, log, stacking, subj_col
                )

        # Visit window
        if _get_pct(config, "visit_windows", domain_name, None, 5) > 0:
            for col in date_cols:
                if col in result[domain_name].columns:
                    pct = _get_pct(config, "visit_windows", domain_name, col, 5)
                    if pct > 0:
                        result[domain_name] = rules.apply_visit_window_violation(
                            result[domain_name], domain_name, col, pct, log, stacking, 14, subj_col
                        )
                    break

        # Numeric outliers (VS, LB)
        if domain_name == "VS":
            for col, (lo, hi) in [("TEMP", (34, 42)), ("PULSE", (30, 200)), ("SYSBP", (60, 250)), ("DIABP", (40, 150))]:
                if col in result[domain_name].columns:
                    pct = _get_pct(config, "range_checks", domain_name, col, 4)
                    if pct > 0:
                        result[domain_name] = rules.apply_numeric_outlier(
                            result[domain_name], domain_name, col, pct, lo, hi, log, stacking, mode, subj_col
                        )
        if domain_name == "LB" and "LBRESULT" in result[domain_name].columns:
            pct = _get_pct(config, "range_checks", domain_name, "LBRESULT", 5)
            if pct > 0:
                result[domain_name] = rules.apply_numeric_outlier(
                    result[domain_name], domain_name, "LBRESULT", pct, None, None, log, stacking, mode, subj_col
                )

        # Duplicates
        if _get_pct(config, "duplicates", domain_name, None, 3) > 0:
            pct = _get_pct(config, "duplicates", domain_name, None, 3)
            result[domain_name] = rules.apply_duplicate_row(
                result[domain_name], domain_name, pct, log, subj_col
            )

        # Protocol deviations (prohibited meds)
        if domain_name == "CM" and "CMTRT" in result[domain_name].columns:
            pct = _get_pct(config, "protocol_deviations", domain_name, "CMTRT", 3)
            prohibited = config.get("prohibited_meds") or ["Warfarin", "Aspirin", "St. John's Wort", "Ginkgo Biloba"]
            if pct > 0:
                result[domain_name] = rules.apply_prohibited_med(
                    result[domain_name], domain_name, "CMTRT", pct, prohibited, log, stacking, subj_col
                )

        # Coding: uncoded term
        if _get_pct(config, "coding", domain_name, None, 4) > 0:
            for code_col in ["AEDECOD", "MHDECOD", "LLT", "AELLTCD"]:
                if code_col in result[domain_name].columns:
                    pct = _get_pct(config, "coding", domain_name, code_col, 4)
                    if pct > 0:
                        result[domain_name] = rules.apply_coding_missing_code(
                            result[domain_name], domain_name, code_col, pct, log, stacking, subj_col
                        )
                    break

        # Typo (subtle)
        if domain_name == "AE" and "AETERM" in result[domain_name].columns:
            pct = _get_pct(config, "coding", domain_name, "AETERM", 2)
            if pct > 0:
                result[domain_name] = rules.apply_typo_subtle(
                    result[domain_name], domain_name, "AETERM", pct, log, stacking, subj_col
                )

    report = {
        "seed": seed,
        "mode": mode,
        "stacking": stacking,
        "total_discrepancies": len(log),
        "by_category": log.summary_by_category(),
        "by_domain": log.summary_by_domain(),
        "entries_count": len(log.entries),
    }
    return result, log, report


def build_legacy_report(log: DiscrepancyLog, report: Dict[str, Any]) -> Dict[str, Any]:
    """Build report shape expected by start_server/frontend: total_discrepancies, detailed_tracking, discrepancy_table."""
    by_dataset = {}
    by_variable = {}
    by_discrepancy_type = {}
    for e in log.entries:
        by_dataset.setdefault(e.domain, {"total_subjects": 0, "subjects_with_discrepancies": 0, "variables": {}})
        by_dataset[e.domain]["variables"][e.column] = by_dataset[e.domain]["variables"].get(e.column, {})
        by_dataset[e.domain]["variables"][e.column][e.check] = by_dataset[e.domain]["variables"][e.column].get(e.check, 0) + 1
        by_variable.setdefault(e.column, {"datasets": set(), "discrepancy_types": {}})
        by_variable[e.column]["datasets"].add(e.domain)
        by_variable[e.column]["discrepancy_types"][e.check] = by_variable[e.column]["discrepancy_types"].get(e.check, 0) + 1
        by_discrepancy_type.setdefault(e.check, {"datasets": set(), "variables": set(), "affected_subjects": set()})
        by_discrepancy_type[e.check]["datasets"].add(e.domain)
        by_discrepancy_type[e.check]["variables"].add(e.column)
        by_discrepancy_type[e.check]["affected_subjects"].add(e.subject_id)
    for k, v in by_variable.items():
        v["datasets"] = list(v["datasets"])
        v["discrepancy_types"] = dict(v["discrepancy_types"])
    for k, v in by_discrepancy_type.items():
        v["datasets"] = list(v["datasets"])
        v["variables"] = list(v["variables"])
        v["affected_subjects"] = len(v["affected_subjects"])
    from datetime import datetime
    out = {
        "timestamp": report.get("timestamp", datetime.now().isoformat()),
        "total_discrepancies": len(log),
        "by_category": log.summary_by_category(),
        "detailed_log": [],
        "summary": {},
        "method": "Realistic SDTM discrepancy engine",
        "note": "Injected with config-driven rates; Error Summary Excel available.",
        "detailed_tracking": {
            "by_dataset": by_dataset,
            "by_variable": by_variable,
            "by_discrepancy_type": by_discrepancy_type,
        },
        "discrepancy_table": log.to_dataframe().to_dict("records") if len(log) else [],
    }
    return out


def main_cli() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Inject discrepancies and export Error Summary Excel")
    parser.add_argument("--input", required=True, help="Input folder (CSV domains) or pickle path")
    parser.add_argument("--config", required=True, help="Config JSON path")
    parser.add_argument("--outdir", default=".", help="Output directory")
    parser.add_argument("--excel-template", default=None, help="Optional Excel template path to match structure")
    args = parser.parse_args()

    config_path = Path(args.config)
    config = json.loads(config_path.read_text(encoding="utf-8"))

    input_path = Path(args.input)
    domains: Dict[str, pd.DataFrame] = {}
    if input_path.is_dir():
        for f in input_path.glob("*.csv"):
            dom = f.stem.upper()
            domains[dom] = pd.read_csv(f)
    else:
        import pickle
        with open(input_path, "rb") as f:
            domains = pickle.load(f)

    modified, log, report = inject_discrepancies(domains, config)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    for name, df in modified.items():
        df.to_csv(outdir / f"{name}.csv", index=False)
    with open(outdir / "discrepancy_report.json", "w", encoding="utf-8") as f:
        json.dump({**report, "entries": log.to_dict_list()}, f, indent=2, default=str)

    from .error_summary import export_error_summary_excel
    excel_path = outdir / "ErrorSummary.xlsx"
    export_error_summary_excel(log, excel_path, template_path=args.excel_template)
    print(f"Wrote {excel_path}")
    print(f"Total discrepancies: {len(log)}")


if __name__ == "__main__":
    main_cli()
