"""
ALS Template Schema: structured representation of parsed template.
Forms, Fields, Visits, Dictionaries, Units, Checks.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# Form roles for semantics (must match LLM output)
FORM_ROLES = [
    "SUBJECT_CORE",
    "VISIT_SCHEDULE",
    "CONDITION_HISTORY",
    "MEDICATIONS",
    "EXPOSURE",
    "MEASUREMENTS",
    "ADVERSE_EVENTS",
    "DISPOSITION",
    "QUESTIONNAIRE",
    "OTHER",
]


@dataclass
class FieldSchema:
    """Single field in a form."""
    name: str
    datatype: str = "text"
    label: Optional[str] = None
    length: Optional[int] = None
    valid_values: List[str] = field(default_factory=list)
    valid_units: List[str] = field(default_factory=list)
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FieldSchema":
        name = (d.get("variablename") or d.get("variable_name") or d.get("fieldname") or d.get("field_name")) or ""
        dt = (d.get("datatype") or d.get("data_type") or "text") or "text"
        # Label / data name: relationship between variable name and human-readable name for semantics
        label = (
            d.get("label") or d.get("field_label")
            or d.get("dataname") or d.get("data_name")
        )
        return cls(
            name=str(name).strip(),
            datatype=str(dt).lower() if dt else "text",
            label=label,
            length=_safe_int(d.get("length") or d.get("field_length")),
            valid_values=list(d.get("valid_values") or []),
            valid_units=list(d.get("valid_units") or []),
            min_value=_safe_float(d.get("minvalue") or d.get("min_value")),
            max_value=_safe_float(d.get("maxvalue") or d.get("max_value")),
            raw=d,
        )


def _safe_int(x: Any) -> Optional[int]:
    if x is None:
        return None
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def _safe_float(x: Any) -> Optional[float]:
    if x is None:
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


@dataclass
class FormSchema:
    """One form with its fields."""
    form_name: str
    fields: List[FieldSchema]
    is_log: bool = False
    raw: Dict[str, Any] = field(default_factory=dict)

    def field_names(self) -> List[str]:
        return [f.name for f in self.fields]


@dataclass
class CheckConstraint:
    """Constraint from Checks sheet (e.g. date order, value range)."""
    type: str  # DATE_ORDER, VALUE_RANGE, etc.
    payload: Dict[str, Any]  # start_field, end_field / field, min, max


@dataclass
class TemplateSchema:
    """Full template schema: forms, visits, dictionaries, units, checks."""
    forms: List[FormSchema]
    visits: List[str]
    dictionaries: Dict[str, List[str]]  # oid -> list of allowed codes
    units: Dict[str, List[str]]  # oid -> list of allowed units
    checks: List[CheckConstraint]
    visit_form_matrix: Dict[str, List[str]]  # folder/visit -> form names
    study_info: Dict[str, Any]

    def form_by_name(self, name: str) -> Optional[FormSchema]:
        for f in self.forms:
            if f.form_name == name:
                return f
        return None

    def all_field_names(self) -> List[str]:
        out = []
        for form in self.forms:
            out.extend(form.field_names())
        return list(dict.fromkeys(out))


def build_template_schema(structure: Dict[str, Any]) -> TemplateSchema:
    """Build TemplateSchema from parser structure (ALSTemplateParser.parse())."""
    forms_raw = structure.get("forms") or []
    fields_by_form = structure.get("fields_by_form") or {}
    visits_raw = structure.get("visits") or []
    data_dictionaries = structure.get("data_dictionaries") or {}
    unit_dictionaries = structure.get("unit_dictionaries") or {}
    visit_form_matrix = structure.get("visit_form_matrix") or {}
    checks = _parse_checks_from_structure(structure)

    # Visit names (from Folders)
    visit_names = []
    for v in visits_raw:
        if isinstance(v, dict):
            name = v.get("name") or v.get("foldername") or v.get("folder_name") or v.get("visit")
            if name:
                visit_names.append(str(name).strip())
        elif v:
            visit_names.append(str(v).strip())

    # Unique form names from matrix or forms list
    all_form_names = set()
    for form_list in visit_form_matrix.values():
        all_form_names.update(form_list)
    if not all_form_names:
        for f in forms_raw:
            name = (f.get("formname") or f.get("form_name")) if isinstance(f, dict) else None
            if name:
                all_form_names.add(str(name).strip())

    # Build FormSchema list
    forms = []
    for form_name in sorted(all_form_names):
        field_dicts = fields_by_form.get(form_name, [])
        field_schemas = [FieldSchema.from_dict(f) for f in field_dicts if (f.get("variablename") or f.get("variable_name") or f.get("fieldname") or f.get("field_name"))]
        form_info = next((f for f in forms_raw if (f.get("formname") or f.get("form_name")) == form_name), {})
        is_log = str(form_info.get("islog") or form_info.get("is_log") or "").upper() in ("YES", "Y", "TRUE", "1")
        forms.append(FormSchema(form_name=form_name, fields=field_schemas, is_log=is_log, raw=form_info))

    # Dictionaries: oid -> list of coded values (active only)
    dict_map = {}
    for oid, entries in data_dictionaries.items():
        codes = []
        for e in entries:
            coded = e.get("codedvalue") or e.get("coded_value")
            is_active = e.get("isactive") or e.get("is_active")
            if coded and (is_active is None or str(is_active).upper() in ("YES", "Y", "TRUE", "1")):
                codes.append(str(coded).strip())
        dict_map[oid] = codes

    unit_map = {}
    for oid, entries in unit_dictionaries.items():
        u = []
        for e in entries:
            unit = e.get("unit")
            is_active = e.get("isactive") or e.get("is_active")
            if unit and (is_active is None or str(is_active).upper() in ("YES", "Y", "TRUE", "1")):
                u.append(str(unit).strip())
        unit_map[oid] = u

    return TemplateSchema(
        forms=forms,
        visits=visit_names,
        dictionaries=dict_map,
        units=unit_map,
        checks=checks,
        visit_form_matrix=visit_form_matrix,
        study_info=structure.get("study_info") or {},
    )


def _parse_checks_from_structure(structure: Dict[str, Any]) -> List[CheckConstraint]:
    """Parse Checks sheet if present. Returns list of CheckConstraint."""
    checks = []
    # If parser attached checks to structure
    raw_checks = structure.get("checks") or []
    for c in raw_checks:
        if isinstance(c, dict):
            t = (c.get("type") or c.get("check_type") or "").strip().upper()
            if t == "DATE_ORDER":
                checks.append(CheckConstraint(type="DATE_ORDER", payload={
                    "start_field": c.get("start_field") or c.get("startfield"),
                    "end_field": c.get("end_field") or c.get("endfield"),
                }))
            elif t == "VALUE_RANGE":
                checks.append(CheckConstraint(type="VALUE_RANGE", payload={
                    "field": c.get("field"),
                    "min": _safe_float(c.get("min") or c.get("minvalue")),
                    "max": _safe_float(c.get("max") or c.get("maxvalue")),
                }))
    return checks
