"""
Structured discrepancy event log for audit and Excel/JSON export.
Each entry: domain, column, subject, row_id, category, subcategory, check, message, old_value, new_value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import json
import pandas as pd


@dataclass
class DiscrepancyEntry:
    """Single injected discrepancy record."""
    domain: str
    column: str
    subject_id: str
    row_id: Any  # index or row identifier
    category: str
    subcategory: str
    check: str
    message: str
    old_value: Any
    new_value: Any
    severity: str = "Error"  # Error, Warning, Info

    def to_dict(self) -> Dict[str, Any]:
        return {
            "domain": self.domain,
            "column": self.column,
            "subject_id": self.subject_id,
            "row_id": self.row_id,
            "category": self.category,
            "subcategory": self.subcategory,
            "check": self.check,
            "message": self.message,
            "old_value": self._serialize(self.old_value),
            "new_value": self._serialize(self.new_value),
            "severity": self.severity,
        }

    @staticmethod
    def _serialize(v: Any) -> Any:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            return ""  # blank in Excel
        if isinstance(v, (int, float, str, bool)):
            return v
        return str(v)


class DiscrepancyLog:
    """Append-only log of all injected discrepancies; supports export to DataFrame and JSON."""

    def __init__(self) -> None:
        self.entries: List[DiscrepancyEntry] = []
        self._modified_cells: set = set()  # (domain, subject_id, row_id, column) to avoid double-hit when stacking=False

    def append(
        self,
        domain: str,
        column: str,
        subject_id: str,
        row_id: Any,
        category: str,
        subcategory: str,
        check: str,
        message: str,
        old_value: Any,
        new_value: Any,
        severity: str = "Error",
    ) -> None:
        self.entries.append(
            DiscrepancyEntry(
                domain=domain,
                column=column,
                subject_id=str(subject_id),
                row_id=row_id,
                category=category,
                subcategory=subcategory,
                check=check,
                message=message,
                old_value=old_value,
                new_value=new_value,
                severity=severity,
            )
        )

    def is_modified(self, domain: str, subject_id: str, row_id: Any, column: str) -> bool:
        return (domain, str(subject_id), row_id, column) in self._modified_cells

    def mark_modified(self, domain: str, subject_id: str, row_id: Any, column: str) -> None:
        self._modified_cells.add((domain, str(subject_id), row_id, column))

    def to_dataframe(self) -> pd.DataFrame:
        if not self.entries:
            return pd.DataFrame(columns=[
                "Domain", "Column", "Subject", "RowID", "Category", "Subcategory",
                "Check", "Message", "OldValue", "NewValue", "Severity"
            ])
        rows = []
        for e in self.entries:
            d = e.to_dict()
            rows.append({
                "Domain": d["domain"],
                "Column": d["column"],
                "Subject": d["subject_id"],
                "RowID": d["row_id"],
                "Category": d["category"],
                "Subcategory": d["subcategory"],
                "Check": d["check"],
                "Message": d["message"],
                "OldValue": d["old_value"],
                "NewValue": d["new_value"],
                "Severity": d["severity"],
            })
        return pd.DataFrame(rows)

    def to_dict_list(self) -> List[Dict[str, Any]]:
        return [e.to_dict() for e in self.entries]

    def to_json(self, path: Optional[str] = None) -> str:
        out = {
            "total_count": len(self.entries),
            "entries": self.to_dict_list(),
        }
        s = json.dumps(out, indent=2, default=str)
        if path:
            with open(path, "w", encoding="utf-8") as f:
                f.write(s)
        return s

    def summary_by_category(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for e in self.entries:
            key = e.category
            counts[key] = counts.get(key, 0) + 1
        return counts

    def summary_by_domain(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for e in self.entries:
            key = e.domain
            counts[key] = counts.get(key, 0) + 1
        return counts

    def __len__(self) -> int:
        return len(self.entries)
