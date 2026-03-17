"""
ALS field semantics: FALLBACK when LLM is not available.
Primary understanding of variable name vs data name (label) is done by the LLM:
- infer_form_semantics returns field_semantics (per-field semantic_type from variable + label).
- generate_text_value is called with variable name + label so the LLM generates appropriate values.
This module provides get_field_semantics() only when LLM-derived semantics are missing (no LLM or LLM did not return field_semantics).
"""
from __future__ import annotations

from typing import Any, Dict, Optional


def get_field_semantics(var_name: Optional[str], label: Optional[str]) -> Dict[str, Any]:
    """
    Fallback: infer semantic hints from variable name and label when LLM is unavailable.
    Used only when semantics["field_semantics"] is not present (e.g. no LLM or legacy path).
    Returns dict with: is_subject_id, is_sequence, is_visit, is_date, is_datetime, is_lab_result,
    is_vital, is_ae_term, is_medication, is_condition, is_unit, is_coded, context_hint (str).
    """
    var = (var_name or "").strip().lower()
    lab = (label or "").strip().lower()
    combined = f" {var} {lab} "

    out: Dict[str, Any] = {
        "is_subject_id": False,
        "is_sequence": False,
        "is_visit": False,
        "is_date": False,
        "is_datetime": False,
        "is_age": False,
        "is_birth_date": False,
        "is_lab_result": False,
        "is_vital": False,
        "is_ae_term": False,
        "is_medication": False,
        "is_condition": False,
        "is_unit": False,
        "is_coded": False,
        "context_hint": "",
    }

    # Subject identifier: variable name (USUBJID, SUBJID) or label (Subject Identifier, etc.)
    if "subjid" in var or "usubjid" in var:
        out["is_subject_id"] = True
        out["context_hint"] = "subject_id"
    if "subject" in lab and ("id" in lab or "identifier" in lab):
        out["is_subject_id"] = True
        out["context_hint"] = "subject_id"

    # Sequence / line number
    if "seq" in var or "spid" in var or var.endswith("num"):
        out["is_sequence"] = True
        if not out["context_hint"]:
            out["context_hint"] = "sequence"
    if "sequence" in lab or "line number" in lab or "record number" in lab:
        out["is_sequence"] = True
        if not out["context_hint"]:
            out["context_hint"] = "sequence"

    # Visit
    if "visit" in var and "date" not in var and "num" not in var:
        out["is_visit"] = True
        if not out["context_hint"]:
            out["context_hint"] = "visit"
    if ("visit" in lab or "folder" in lab) and "date" not in lab:
        out["is_visit"] = True
        if not out["context_hint"]:
            out["context_hint"] = "visit"

    # Age: variable (AGE) or label (Age, Subject Age)
    if var == "age" or "age" in var and "birth" not in var and "date" not in var:
        out["is_age"] = True
        if not out["context_hint"]:
            out["context_hint"] = "age"
    if ("age" in lab and "birth" not in lab and "date" not in lab) or "subject age" in lab:
        out["is_age"] = True
        if not out["context_hint"]:
            out["context_hint"] = "age"

    # Birth date: variable (BRTHDTC, DOB, birth_date) or label (Birth Date, Date of Birth)
    if "brth" in var or "birth" in var or "dob" in var or var == "birthdtc":
        out["is_birth_date"] = True
        if not out["context_hint"]:
            out["context_hint"] = "birth_date"
    if "birth" in lab and "date" in lab or "date of birth" in lab or "dob" in lab:
        out["is_birth_date"] = True
        if not out["context_hint"]:
            out["context_hint"] = "birth_date"

    # Date / datetime: variable (DTC, DATE) or label (Date, Collection Date, etc.) – not birth
    if not out["is_birth_date"]:
        if "dtc" in var or "date" in var or "dt" in var and "datetime" in var:
            out["is_date"] = True
            if "time" in var or "tm" in var:
                out["is_datetime"] = True
            if not out["context_hint"]:
                out["context_hint"] = "date"
        if " date" in combined or "date " in combined or "datetime" in combined or "collection date" in lab:
            out["is_date"] = True
            if "time" in lab or "datetime" in lab:
                out["is_datetime"] = True
            if not out["context_hint"]:
                out["context_hint"] = "date"

    # Lab: variable (LB*, ORRES, etc.) or label (Lab, Result, Test)
    if var.startswith("lb") or "orres" in var or "orstres" in var:
        out["is_lab_result"] = True
        if not out["context_hint"]:
            out["context_hint"] = "lab"
    if " lab" in combined or " result" in combined or "test result" in lab or "finding" in lab and "lab" in lab:
        out["is_lab_result"] = True
        if not out["context_hint"]:
            out["context_hint"] = "lab"

    # Vital signs: variable or label
    if "systolic" in var or "diastolic" in var or "heart" in var and "rate" in var or "resp" in var or "temp" in var or "bmi" in var:
        out["is_vital"] = True
        if not out["context_hint"]:
            out["context_hint"] = "vital"
    if "systolic" in lab or "diastolic" in lab or "blood pressure" in lab or "heart rate" in lab or "vital" in lab:
        out["is_vital"] = True
        if not out["context_hint"]:
            out["context_hint"] = "vital"

    # AE term
    if "ae" in var and "term" in var:
        out["is_ae_term"] = True
        if not out["context_hint"]:
            out["context_hint"] = "ae_term"
    if "adverse event" in lab and "term" in lab:
        out["is_ae_term"] = True
        if not out["context_hint"]:
            out["context_hint"] = "ae_term"

    # Medication
    if ("cm" in var or "med" in var) and "trt" in var:
        out["is_medication"] = True
        if not out["context_hint"]:
            out["context_hint"] = "medication"
    if "medication" in lab or "treatment" in lab and "drug" in lab:
        out["is_medication"] = True
        if not out["context_hint"]:
            out["context_hint"] = "medication"

    # Medical condition / MH
    if "mh" in var and "term" in var:
        out["is_condition"] = True
        if not out["context_hint"]:
            out["context_hint"] = "condition"
    if "medical history" in lab or "condition" in lab or "diagnosis" in lab:
        out["is_condition"] = True
        if not out["context_hint"]:
            out["context_hint"] = "condition"

    # Unit
    if "unit" in var or "unit" in lab:
        out["is_unit"] = True
        if not out["context_hint"]:
            out["context_hint"] = "unit"

    # Coded (dropdown) – usually handled by valid_values; hint for LLM
    if "decod" in var or "code" in var or " coded" in combined:
        out["is_coded"] = True

    return out
