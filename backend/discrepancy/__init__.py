"""
Discrepancy package: taxonomy, injection engine, generic injector, error summary.
Single canonical import path for all discrepancy-related symbols.
"""
from .taxonomy import COMPLETE_TAXONOMY
from .log import DiscrepancyLog
from .timeline_builder import build_timelines, get_consent_date
from .tracker import DiscrepancyTracker
from .column_specific import ColumnSpecificDiscrepancies

try:
    from .engine import inject_discrepancies, build_legacy_report
    engine_inject_discrepancies = inject_discrepancies
    engine_build_legacy_report = build_legacy_report
except ImportError:
    inject_discrepancies = None
    build_legacy_report = None
    engine_inject_discrepancies = None
    engine_build_legacy_report = None

try:
    from .error_summary import export_error_summary_excel, export_error_summary_from_generic_report
except ImportError:
    export_error_summary_excel = None
    export_error_summary_from_generic_report = None

from .injector import DiscrepancyInjector

__all__ = [
    "COMPLETE_TAXONOMY",
    "DiscrepancyLog",
    "build_timelines",
    "get_consent_date",
    "DiscrepancyTracker",
    "ColumnSpecificDiscrepancies",
    "inject_discrepancies",
    "build_legacy_report",
    "engine_inject_discrepancies",
    "engine_build_legacy_report",
    "export_error_summary_excel",
    "export_error_summary_from_generic_report",
    "DiscrepancyInjector",
]
