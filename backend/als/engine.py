"""
ALS generation engine: role-based deterministic generation using SubjectState and TemplateSchema.
Clean-first; no rule-based discrepancies here (handled by discrepancy_llm).
"""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import pandas as pd

from .schema import FieldSchema, FormSchema, TemplateSchema
from .state import SubjectState
from .field_semantics import get_field_semantics

logger = logging.getLogger(__name__)


def _sem_type_to_flags(sem_type: Optional[str]) -> Dict[str, Any]:
    """Map LLM-derived semantic_type string to flags (fallback when no LLM semantics)."""
    if not sem_type:
        return {}
    t = (sem_type or "").strip().lower()
    return {
        "is_subject_id": t == "subject_id",
        "is_sequence": t == "sequence",
        "is_visit": t == "visit",
        "is_date": t in ("date", "datetime", "birth_date"),
        "is_datetime": t == "datetime",
        "is_age": t == "age",
        "is_birth_date": t == "birth_date",
        "is_lab_result": t == "lab_result",
        "is_vital": t == "vital",
        "is_ae_term": t == "ae_term",
        "is_medication": t == "medication",
        "is_condition": t == "condition",
        "is_unit": t == "unit",
    }


def _effective_field_semantics(
    field_name: str, semantics: Dict[str, Any], field_label: Optional[str] = None
) -> Optional[str]:
    """Resolve semantic type for a field: from field_semantics, or from field_relationships (LLM-understood intents and relations)."""
    fs = semantics.get("field_semantics") or {}
    if field_name in fs:
        return fs[field_name]
    # Derive from field_relationships so variable intents and relations are understood by LLM
    for rel in semantics.get("field_relationships") or []:
        t = (rel.get("type") or "").strip().lower()
        if t == "age_birth_consistency":
            if rel.get("age_field") == field_name:
                return "age"
            if rel.get("birth_date_field") == field_name:
                return "birth_date"
    return None


def _value_for_field(
    field: FieldSchema,
    form_name: str,
    semantics: Dict[str, Any],
    state: SubjectState,
    visit_name: Optional[str],
    record_num: int,
    llm_provider: Any,
    dictionaries: Dict[str, List[str]],
) -> Any:
    """Generate one value. Use LLM-understood intents (field_semantics) and relationships (field_relationships); else fallback to get_field_semantics."""
    name = field.name
    dt = (field.datatype or "text").lower()
    # Resolve intent from LLM field_semantics or from field_relationships (e.g. age_birth_consistency)
    llm_sem_type = (semantics.get("field_semantics") or {}).get(name) or _effective_field_semantics(name, semantics, field.label)
    if llm_sem_type:
        sem = _sem_type_to_flags(llm_sem_type)
        sem["context_hint"] = llm_sem_type
    else:
        sem = get_field_semantics(name, field.label)

    # Subject ID
    if sem.get("is_subject_id"):
        return state.subject_id if "USUBJID" in (name or "").upper() else state.subject_id.split("-")[-1]
    # Sequence
    if sem.get("is_sequence"):
        return record_num
    # Age: use state.age so it stays consistent with birth_date
    if sem.get("is_age"):
        return state.age
    # Birth date: use state.birth_date (derived from age) so age and birth_date are consistent
    if sem.get("is_birth_date"):
        return state.birth_date.strftime("%Y-%m-%d")
    # Coded: always from dictionary
    if field.valid_values:
        return random.choice(field.valid_values)
    if field.valid_units:
        return random.choice(field.valid_units)
    # Date/datetime (but not birth_date - already handled above)
    if (dt in ("date", "datetime", "time") or sem.get("is_date")) and not sem.get("is_birth_date"):
        if visit_name and state.visit_dates.get(visit_name):
            d = state.visit_dates[visit_name]
            if sem.get("is_datetime") or "time" in dt:
                return d.strftime("%Y-%m-%dT%H:%M:%S")
            return d.strftime("%Y-%m-%d")
        d = state.baseline_date + timedelta(days=random.randint(0, 180))
        return d.strftime("%Y-%m-%d") if not (sem.get("is_datetime") or "time" in dt) else d.strftime("%Y-%m-%dT%H:%M:%S")
    # Numeric
    if dt in ("integer", "int", "number"):
        lo = field.min_value if field.min_value is not None else 0
        hi = field.max_value if field.max_value is not None else 100
        if sem.get("is_vital"):
            if "systolic" in (name or "").lower() or "systolic" in (field.label or "").lower():
                lo, hi = 90, 180
            elif "diastolic" in (name or "").lower() or "diastolic" in (field.label or "").lower():
                lo, hi = 50, 110
            elif "heart" in (name or "").lower() or "heart rate" in (field.label or "").lower():
                lo, hi = 55, 105
            elif "resp" in (name or "").lower():
                lo, hi = 12, 22
        return random.randint(int(lo), int(hi))
    if dt in ("float", "decimal", "numeric"):
        lo = field.min_value if field.min_value is not None else 0.0
        hi = field.max_value if field.max_value is not None else 100.0
        if sem.get("is_lab_result") or sem.get("is_vital"):
            if "bmi" in (name or "").lower() or "bmi" in (field.label or "").lower():
                lo, hi = 18.5, 35.0
            elif "temp" in (name or "").lower() or "temperature" in (field.label or "").lower():
                lo, hi = 97.0, 99.5
        return round(random.uniform(lo, hi), 2)
    # Text: when LLM available, always ask it to generate from variable name + label (LLM understands relationship)
    if llm_provider:
        ctx = {
            "form": form_name,
            "field": name,
            "label": field.label,
            "variable_name": name,
            "data_name": field.label,
            "subject_id": state.subject_id,
        }
        t = llm_provider.generate_text_value(ctx)
        if t:
            if field.length and len(t) > field.length:
                t = t[: field.length]
            return t
    # Fallback text when no LLM
    if field.length:
        return f"VAL{random.randint(1, min(999, field.length))}"
    return f"{name}_{random.randint(1, 999)}"


def _generate_form_rows(
    form: FormSchema,
    semantics: Dict[str, Any],
    states: List[SubjectState],
    visit_names: List[str],
    llm_provider: Any,
    template_schema: TemplateSchema,
) -> List[Dict[str, Any]]:
    """Generate rows for one form based on role."""
    role = (semantics.get("role") or "OTHER").strip().upper()
    rows = []
    for state in states:
        if form.is_log:
            n_records = random.choices([1, 2, 3, 4, 5], weights=[40, 30, 15, 10, 5], k=1)[0]
            visits_used = random.sample(visit_names, min(n_records, len(visit_names))) if visit_names else [None] * n_records
            if len(visits_used) < n_records:
                visits_used.extend([None] * (n_records - len(visits_used)))
            for record_num, visit_name in enumerate(visits_used, 1):
                row = {}
                for field in form.fields:
                    row[field.name] = _value_for_field(
                        field, form.form_name, semantics, state, visit_name, record_num,
                        llm_provider, template_schema.dictionaries,
                    )
                rows.append(row)
        else:
            visit_name = random.choice(visit_names) if visit_names else None
            row = {}
            for field in form.fields:
                row[field.name] = _value_for_field(
                    field, form.form_name, semantics, state, visit_name, 1,
                    llm_provider, template_schema.dictionaries,
                )
            rows.append(row)
    return rows


def _ensure_age_birth_consistency(df: pd.DataFrame, reference_date: Optional[datetime] = None) -> pd.DataFrame:
    """If DataFrame has both AGE and a birth-date column (BRTHDTC, DOB, etc.), set AGE from birth date so they match."""
    reference_date = reference_date or datetime(2024, 1, 1)
    age_cols = [c for c in df.columns if c.upper() == "AGE"]
    birth_cols = [c for c in df.columns if any(k in c.upper() for k in ("BRTHDTC", "BRTHDAT", "DOB", "BIRTH_DATE", "BIRTHDATE"))]
    if not age_cols or not birth_cols:
        return df
    age_col = age_cols[0]
    birth_col = birth_cols[0]
    out = df.copy()
    for idx in out.index:
        try:
            b = pd.to_datetime(out.loc[idx, birth_col], errors="coerce")
            if pd.notna(b):
                age_days = (reference_date - b.to_pydatetime()).days
                age_years = max(0, min(120, age_days // 365))
                out.loc[idx, age_col] = age_years
        except Exception:
            pass
    return out


def generate_clean_data(
    template_schema: TemplateSchema,
    form_order: List[str],
    semantics_by_form: Dict[str, Dict[str, Any]],
    subject_states: List[SubjectState],
    llm_provider: Optional[Any] = None,
    seed: Optional[int] = None,
) -> Dict[str, pd.DataFrame]:
    """Generate clean data for each form in dependency order. Returns {form_name: DataFrame}."""
    if seed is not None:
        random.seed(seed)
    visit_names = template_schema.visits or list(template_schema.visit_form_matrix.keys())
    out = {}
    for form_name in form_order:
        form = template_schema.form_by_name(form_name)
        if not form:
            continue
        semantics = semantics_by_form.get(form_name, {"role": "OTHER", "key_fields": {}})
        rows = _generate_form_rows(
            form, semantics, subject_states, visit_names, llm_provider, template_schema,
        )
        df = pd.DataFrame(rows)
        df = _ensure_age_birth_consistency(df)
        out[form_name] = df
        logger.info("Generated %s: %d rows", form_name, len(rows))
    return out
