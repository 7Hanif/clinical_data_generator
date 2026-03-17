"""
ALS messiness: apply optional missing values, date jitter, numeric noise after clean generation.
Then re-validate and simple repair.
"""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import pandas as pd

from .schema import TemplateSchema
from .validator import repair_simple, validate_all

logger = logging.getLogger(__name__)


def apply_messiness(
    domains: Dict[str, pd.DataFrame],
    template_schema: TemplateSchema,
    messiness_pct: float = 0.0,
    seed: Optional[int] = None,
) -> Dict[str, pd.DataFrame]:
    """Apply messiness_pct: missing optional fields, small date jitter, small numeric noise. Clamp to template."""
    if messiness_pct <= 0:
        return domains
    if seed is not None:
        random.seed(seed)
    out = {}
    for form_name, df in domains.items():
        form = template_schema.form_by_name(form_name)
        if not form:
            out[form_name] = df
            continue
        out_df = df.copy()
        # Optional fields: set to NA with probability messiness_pct (skip subject id / key columns)
        key_cols = {"subjid", "usubjid", "subjectid", "siteid"}
        for col in out_df.columns:
            if col.lower() in key_cols:
                continue
            if random.random() < messiness_pct * 0.3:
                idx = random.randint(0, len(out_df) - 1) if len(out_df) else 0
                if len(out_df) > 0:
                    out_df.iloc[idx, out_df.columns.get_loc(col)] = pd.NA
        # Date jitter: add ±1 day to some date columns
        for col in out_df.columns:
            if "date" in col.lower() or "dtc" in col.lower() or "dat" in col.lower():
                if random.random() < messiness_pct * 0.2 and len(out_df) > 0:
                    idx = random.randint(0, len(out_df) - 1)
                    val = out_df.iloc[idx][col]
                    if pd.notna(val) and str(val):
                        try:
                            d = datetime.fromisoformat(str(val).replace("Z", "").split("T")[0])
                            d = d + timedelta(days=random.choice([-1, 1]))
                            out_df.iloc[idx, out_df.columns.get_loc(col)] = d.strftime("%Y-%m-%d")
                        except Exception:
                            pass
        # Numeric noise: small change, clamp to template min/max if available
        for field in form.fields:
            if field.name not in out_df.columns:
                continue
            if field.datatype in ("integer", "int", "float", "number", "decimal", "numeric"):
                if random.random() < messiness_pct * 0.2 and len(out_df) > 0:
                    idx = random.randint(0, len(out_df) - 1)
                    val = out_df.iloc[idx][field.name]
                    if pd.notna(val):
                        try:
                            x = float(val)
                            delta = (x * 0.05) * random.choice([-1, 1])
                            x = x + delta
                            if field.min_value is not None:
                                x = max(x, field.min_value)
                            if field.max_value is not None:
                                x = min(x, field.max_value)
                            out_df.iloc[idx, out_df.columns.get_loc(field.name)] = round(x, 2) if field.datatype in ("float", "decimal", "numeric") else int(x)
                        except Exception:
                            pass
        out[form_name] = out_df
    return out


def validate_and_repair(
    domains: Dict[str, pd.DataFrame],
    template_schema: TemplateSchema,
) -> Dict[str, pd.DataFrame]:
    """Run validation; for forms that fail, apply simple repair (add missing cols, fill NaN)."""
    results = validate_all(domains, template_schema)
    out = {}
    for form_name, df in domains.items():
        ok, _ = results.get(form_name, (True, []))
        form = template_schema.form_by_name(form_name)
        if not ok and form:
            df = repair_simple(df, form, template_schema)
        out[form_name] = df
    return out
