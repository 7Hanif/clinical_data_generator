"""
Tests for discrepancy engine: injection rates, no impossible values in SDTM_clean, Excel output.
"""

import json
import tempfile
from pathlib import Path
import pandas as pd
import pytest

# Allow running from backend or project root
import sys
if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from discrepancy import inject_discrepancies, build_legacy_report, DiscrepancyLog, export_error_summary_excel


@pytest.fixture
def sample_domains():
    dm = pd.DataFrame({
        "USUBJID": ["STUDY-001.001", "STUDY-001.002"],
        "SEX": ["M", "F"],
        "AGE": [45, 52],
        "RFSTDTC": ["2024-01-15", "2024-01-16"],
        "RFICDTC": ["2024-01-10", "2024-01-11"],
    })
    ae = pd.DataFrame({
        "USUBJID": ["STUDY-001.001", "STUDY-001.001", "STUDY-001.002"],
        "AETERM": ["Headache", "Nausea", "Fatigue"],
        "AESTDTC": ["2024-02-01", "2024-02-15", "2024-02-10"],
        "AEENDTC": ["2024-02-05", "", "2024-02-12"],
    })
    return {"DM": dm, "AE": ae}


@pytest.fixture
def config():
    return {
        "seed": 42,
        "mode": "SDTM_clean",
        "stacking": False,
        "targets": {
            "completeness": {"enabled": True, "pct": 10},
            "consistency": {"enabled": True, "pct": 10},
            "coding": {"enabled": True, "pct": 10},
        },
        "overrides": {},
    }


def test_inject_returns_modified_domains_and_log(sample_domains, config):
    modified, log, report = inject_discrepancies(sample_domains, config)
    assert isinstance(modified, dict)
    assert "DM" in modified and "AE" in modified
    assert isinstance(log, DiscrepancyLog)
    assert "total_discrepancies" in report
    assert report["total_discrepancies"] == len(log)


def test_sdtm_clean_no_cartoon_values(sample_domains, config):
    config["mode"] = "SDTM_clean"
    modified, log, _ = inject_discrepancies(sample_domains, config)
    for domain, df in modified.items():
        for col in df.columns:
            vals = df[col].dropna().astype(str)
            bad = ["INVALID", "99/99/9999", "99-99-9999", "UNKNOWN", "Prohibited Drug X"]
            for b in bad:
                assert not (vals == b).any(), f"Found cartoon value {b} in {domain}.{col}"


def test_excel_export(sample_domains, config):
    modified, log, report = inject_discrepancies(sample_domains, config)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "ErrorSummary.xlsx"
        export_error_summary_excel(log, path)
        assert path.exists()
        xl = pd.ExcelFile(path)
        assert "Summary" in xl.sheet_names
        assert "Details" in xl.sheet_names
        details = pd.read_excel(path, sheet_name="Details")
        assert "Domain" in details.columns and "Message" in details.columns


def test_legacy_report_shape(sample_domains, config):
    modified, log, engine_report = inject_discrepancies(sample_domains, config)
    legacy = build_legacy_report(log, engine_report)
    assert "total_discrepancies" in legacy
    assert "detailed_tracking" in legacy
    assert "discrepancy_table" in legacy
    assert "by_dataset" in legacy["detailed_tracking"] or "by_discrepancy_type" in legacy["detailed_tracking"]
