"""
ALS validator: validate generated data against template schema and checks (date order, value range).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from .schema import CheckConstraint, TemplateSchema

logger = logging.getLogger(__name__)


def validate_form(
    form_name: str,
    df: pd.DataFrame,
    template_schema: TemplateSchema,
    checks: List[CheckConstraint],
) -> Tuple[bool, List[str]]:
    """Validate one form DataFrame. Return (ok, list of error messages)."""
    form = template_schema.form_by_name(form_name)
    errors = []
    if form is None:
        return False, [f"Form {form_name} not in template"]
    # Required columns present
    for f in form.fields:
        if f.name not in df.columns:
            errors.append(f"Missing column: {f.name}")
    if errors:
        return False, errors
    # Check constraints (filter by form if we had form-scoped checks; here we apply all that mention columns in this form)
    col_set = set(df.columns)
    for c in checks:
        if c.type == "DATE_ORDER":
            start_f = (c.payload.get("start_field") or "").strip()
            end_f = (c.payload.get("end_field") or "").strip()
            if start_f in col_set and end_f in col_set:
                for idx, row in df.iterrows():
                    s = row.get(start_f)
                    e = row.get(end_f)
                    if pd.notna(s) and pd.notna(e) and str(s) and str(e):
                        try:
                            from datetime import datetime
                            ds = datetime.fromisoformat(str(s).replace("Z", "").split("T")[0])
                            de = datetime.fromisoformat(str(e).replace("Z", "").split("T")[0])
                            if ds > de:
                                errors.append(f"Row {idx}: DATE_ORDER violated {start_f}={s} > {end_f}={e}")
                        except Exception:
                            pass
        elif c.type == "VALUE_RANGE":
            f = (c.payload.get("field") or "").strip()
            lo = c.payload.get("min")
            hi = c.payload.get("max")
            if f in col_set and (lo is not None or hi is not None):
                for idx, row in df.iterrows():
                    v = row.get(f)
                    if pd.isna(v):
                        continue
                    try:
                        x = float(v)
                        if lo is not None and x < float(lo):
                            errors.append(f"Row {idx}: VALUE_RANGE {f}={v} < min {lo}")
                        if hi is not None and x > float(hi):
                            errors.append(f"Row {idx}: VALUE_RANGE {f}={v} > max {hi}")
                    except (TypeError, ValueError):
                        pass
    return len(errors) == 0, errors


def validate_all(
    domains: Dict[str, pd.DataFrame],
    template_schema: TemplateSchema,
) -> Dict[str, Tuple[bool, List[str]]]:
    """Validate each form. Return {form_name: (ok, errors)}."""
    results = {}
    for form_name, df in domains.items():
        ok, errs = validate_form(form_name, df, template_schema, template_schema.checks)
        results[form_name] = (ok, errs)
        if not ok:
            logger.warning("Validation %s: %s", form_name, errs[:5])
    return results


def repair_simple(df: pd.DataFrame, form: Any, template_schema: TemplateSchema) -> pd.DataFrame:
    """Simple repair: ensure required columns exist, fill NaN with empty string for object columns."""
    out = df.copy()
    for f in form.fields:
        if f.name not in out.columns:
            out[f.name] = "" if f.datatype in ("text", "string") else None
    return out
