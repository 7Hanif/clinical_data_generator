"""
ALS LLM Provider: provider-agnostic interface for inference and free-text generation.
Implementations: OpenAI, Ollama. Selection by config + env.
"""
from __future__ import annotations

import json
import logging
import os
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class LLMProvider(ABC):
    """Abstract LLM provider for ALS semantics inference and free-text generation."""

    @abstractmethod
    def infer_form_semantics(
        self,
        form_schema: Any,
        dictionaries: Dict[str, List[str]],
        visits: List[str],
        checks: List[Any],
    ) -> Optional[Dict[str, Any]]:
        """Return FormSemantics as dict (strict JSON). Only use field names that exist in form_schema."""
        pass

    @abstractmethod
    def infer_dependencies(self, all_form_semantics: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        """Return list of edges {from_role, to_form} or {from_form, to_form} for dependency graph."""
        pass

    @abstractmethod
    def generate_text_value(self, field_context: Dict[str, Any]) -> Optional[str]:
        """Generate one free-text value given context. Enforce max length and safe charset."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if provider can be used."""
        pass

    def complete(self, system: str, user: str, temperature: float = 0.2) -> Optional[str]:
        """Unified completion: system + user message. Override if needed."""
        return None


def _extract_field_names(form_schema: Any) -> List[str]:
    """Get list of field names from FormSchema."""
    if hasattr(form_schema, "fields"):
        return [f.name for f in form_schema.fields]
    if isinstance(form_schema, dict) and "fields" in form_schema:
        return [f.get("name") or f.get("name") for f in form_schema["fields"] if f.get("name")]
    return []


def _semantics_system_prompt(field_names: List[str]) -> str:
    return f"""You are a clinical data model expert. Infer form semantics from the template.
Output ONLY valid JSON matching the schema. Use ONLY these field names (no others): {json.dumps(field_names)}.
If you use any field name not in this list, the response will be rejected."""


def _semantics_user_prompt(form_name: str, form_schema: Any, visits: List[str]) -> str:
    fields_desc = []
    if hasattr(form_schema, "fields"):
        for f in form_schema.fields:
            fields_desc.append({"name": f.name, "datatype": f.datatype, "label": f.label})
    else:
        fields_desc = form_schema.get("fields", []) if isinstance(form_schema, dict) else []
    return f"""Form: {form_name}
Fields (each has name = variable name, label = data name / human-readable description): {json.dumps(fields_desc)}
Visits (for context): {json.dumps(visits[:20])}

Understand the relationship between variable names and data names (labels): variable names are technical (e.g. LBDTC, AETERM, USUBJID); labels are human-readable (e.g. Lab Date, Adverse Event Term, Subject Identifier). Use BOTH to infer semantics.

Return a single JSON object with:
- form_name: string
- role: one of ["SUBJECT_CORE","VISIT_SCHEDULE","CONDITION_HISTORY","MEDICATIONS","EXPOSURE","MEASUREMENTS","ADVERSE_EVENTS","DISPOSITION","QUESTIONNAIRE","OTHER"]
- key_fields: object with optional arrays (use ONLY field names from the list above): subject_id_fields, visit_fields, date_fields, code_fields, numeric_fields, text_fields, unit_fields
- field_semantics: object mapping EACH field name to a semantic_type string. Infer from variable name AND label together. Types: subject_id, sequence, visit, date, datetime, age, birth_date, lab_result, vital, ae_term, medication, condition, unit, coded, text. Use age for Age (years); birth_date for Birth Date/BRTHDTC/DOB so age and birth_date stay consistent. Example: {{ "USUBJID": "subject_id", "AGE": "age", "BRTHDTC": "birth_date", "LBDTC": "date", "AETERM": "ae_term" }}. Use "text" when unsure.
- field_relationships: array of relationships BETWEEN variables so data generation can keep them consistent. Use ONLY field names from the list. Types:
  - age_birth_consistency: {{ "type": "age_birth_consistency", "age_field": "<field name>", "birth_date_field": "<field name>" }} — AGE must equal age in years at reference from birth date; generate one then derive the other.
  - same_subject: {{ "type": "same_subject", "fields": ["<field name>"] }} — identifies subject across forms.
  - date_order: {{ "type": "date_order", "start_field": "<name>", "end_field": "<name>" }} — start date must be before end date.
  - derived: {{ "type": "derived", "target_field": "<name>", "from_field": "<name>", "description": "short description" }} — target is derived from from_field.
  Example: [{{ "type": "age_birth_consistency", "age_field": "AGE", "birth_date_field": "BRTHDTC" }}]. Return [] if none.
- measurement_groups: array of {{ group_name, test_name_field, result_field, unit_field, normal_low_field, normal_high_field }} (field names from list or null)
- constraints: array of {{ type: "DATE_ORDER"|"VALUE_RANGE", start_field, end_field, field, min, max }}
- depends_on_roles: array of role strings this form depends on

Output only the JSON object, no markdown or explanation."""


class OpenAIProvider(LLMProvider):
    """Use OpenAI API (OPENAI_API_KEY). Default model gpt-4.1-mini or gpt-4o-mini."""

    def __init__(self, api_key: Optional[str] = None, model: str = "gpt-4o-mini"):
        self.api_key = (api_key or os.environ.get("OPENAI_API_KEY") or "").strip()
        self.model = model or "gpt-4o-mini"

    def is_available(self) -> bool:
        return bool(self.api_key)

    def _call(self, system: str, user: str, temperature: float = 0.2) -> Optional[str]:
        if not self.api_key:
            return None
        try:
            from openai import OpenAI
            client = OpenAI(api_key=self.api_key)
            resp = client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=temperature,
            )
            text = (resp.choices[0].message.content or "").strip()
            if text.startswith("```"):
                for sep in ("```json", "```"):
                    if text.startswith(sep):
                        text = text[len(sep):].strip()
                if text.endswith("```"):
                    text = text[:-3].strip()
            return text or None
        except Exception as e:
            logger.warning("OpenAI call failed: %s", e)
            return None

    def complete(self, system: str, user: str, temperature: float = 0.2) -> Optional[str]:
        return self._call(system, user, temperature)

    def infer_form_semantics(
        self,
        form_schema: Any,
        dictionaries: Dict[str, List[str]],
        visits: List[str],
        checks: List[Any],
    ) -> Optional[Dict[str, Any]]:
        field_names = _extract_field_names(form_schema)
        form_name = getattr(form_schema, "form_name", None) or (form_schema.get("form_name") if isinstance(form_schema, dict) else "")
        system = _semantics_system_prompt(field_names)
        user = _semantics_user_prompt(form_name, form_schema, visits)
        raw = self._call(system, user)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            # Validate: only allowed field names
            allowed = set(field_names)
            for key in ("key_fields",):
                if key in data and isinstance(data[key], dict):
                    for k, v in data[key].items():
                        if isinstance(v, list):
                            data[key][k] = [x for x in v if x in allowed]
            if "measurement_groups" in data:
                for mg in data.get("measurement_groups") or []:
                    for f in ("test_name_field", "result_field", "unit_field", "normal_low_field", "normal_high_field"):
                        if mg.get(f) and mg[f] not in allowed:
                            mg[f] = None
            # field_semantics: keep only allowed field names; valid types
            valid_types = {"subject_id", "sequence", "visit", "date", "datetime", "age", "birth_date", "lab_result", "vital", "ae_term", "medication", "condition", "unit", "coded", "text"}
            if "field_semantics" in data and isinstance(data["field_semantics"], dict):
                data["field_semantics"] = {
                    k: (v if v in valid_types else "text")
                    for k, v in data["field_semantics"].items()
                    if k in allowed
                }
            else:
                data["field_semantics"] = {}
            # field_relationships: validate field names; keep only supported types
            rel_types = {"age_birth_consistency", "same_subject", "date_order", "derived"}
            if "field_relationships" in data and isinstance(data["field_relationships"], list):
                clean_rel = []
                for r in data["field_relationships"]:
                    if not isinstance(r, dict) or (r.get("type") or "").strip().lower() not in rel_types:
                        continue
                    t = (r.get("type") or "").strip().lower()
                    if t == "age_birth_consistency":
                        af, bf = r.get("age_field"), r.get("birth_date_field")
                        if af in allowed and bf in allowed:
                            clean_rel.append({"type": t, "age_field": af, "birth_date_field": bf})
                    elif t == "same_subject":
                        flds = [f for f in (r.get("fields") or []) if f in allowed]
                        if flds:
                            clean_rel.append({"type": t, "fields": flds})
                    elif t == "date_order":
                        sf, ef = r.get("start_field"), r.get("end_field")
                        if sf in allowed and ef in allowed:
                            clean_rel.append({"type": t, "start_field": sf, "end_field": ef})
                    elif t == "derived":
                        tf, ff = r.get("target_field"), r.get("from_field")
                        if tf in allowed and ff in allowed:
                            clean_rel.append({"type": t, "target_field": tf, "from_field": ff, "description": r.get("description") or ""})
                data["field_relationships"] = clean_rel
            else:
                data["field_relationships"] = []
            data["form_name"] = form_name
            return data
        except json.JSONDecodeError as e:
            logger.warning("OpenAI semantics JSON decode error: %s", e)
            return None

    def infer_dependencies(self, all_form_semantics: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        if not all_form_semantics:
            return []
        summary = [{"form_name": s.get("form_name"), "role": s.get("role")} for s in all_form_semantics]
        user = f"""Given these forms and roles: {json.dumps(summary)}
Return a JSON array of dependency edges: [{{"from_role": "SUBJECT_CORE", "to_form": "DM"}}, ...]
Only include edges where to_form's depends_on_roles contains from_role. Output only the JSON array."""
        raw = self._call("You output only valid JSON arrays.", user)
        if not raw:
            return []
        try:
            return json.loads(raw) if isinstance(json.loads(raw), list) else []
        except json.JSONDecodeError:
            return []

    def generate_text_value(self, field_context: Dict[str, Any]) -> Optional[str]:
        var_name = field_context.get("field") or field_context.get("variable_name") or ""
        label = field_context.get("label") or field_context.get("data_name") or ""
        user = f"""Understand the relationship between variable name and data name (label).
Variable name (technical): {var_name}
Data name / label (human-readable): {label}
Form: {field_context.get("form", "")}
Generate one short realistic clinical value that fits this field. Use the label and variable name to decide what kind of value (e.g. adverse event term, medication, lab test name, subject ID, etc.).
Return only the value string, max 200 chars, no quotes or explanation."""
        raw = self._call("You are a clinical data assistant. Output only the requested value.", user, temperature=0.5)
        if not raw or len(raw) > 500:
            return raw[:500] if raw else None
        return raw.strip()


class OllamaProvider(LLMProvider):
    """Use local Ollama. OLLAMA_HOST optional."""

    def __init__(self, model: str = "llama3.2"):
        self.model = model or "llama3.2"
        self._available = None

    def is_available(self) -> bool:
        if self._available is not None:
            return self._available
        try:
            import ollama
            ollama.list()
            self._available = True
        except Exception:
            self._available = False
        return self._available

    def _call(self, prompt: str, system: Optional[str] = None, temperature: float = 0.2) -> Optional[str]:
        try:
            import ollama
            opts = {"temperature": temperature}
            if system:
                resp = ollama.chat(model=self.model, messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ], options=opts)
            else:
                resp = ollama.generate(model=self.model, prompt=prompt, options=opts)
            text = (resp.get("message", {}).get("content") or resp.get("response") or "").strip()
            return text or None
        except Exception as e:
            logger.warning("Ollama call failed: %s", e)
            return None

    def complete(self, system: str, user: str, temperature: float = 0.2) -> Optional[str]:
        return self._call(user, system=system, temperature=temperature)

    def infer_form_semantics(
        self,
        form_schema: Any,
        dictionaries: Dict[str, List[str]],
        visits: List[str],
        checks: List[Any],
    ) -> Optional[Dict[str, Any]]:
        field_names = _extract_field_names(form_schema)
        form_name = getattr(form_schema, "form_name", None) or (form_schema.get("form_name") if isinstance(form_schema, dict) else "")
        system = _semantics_system_prompt(field_names)
        user = _semantics_user_prompt(form_name, form_schema, visits)
        raw = self._call(user, system=system)
        if not raw:
            return None
        # Strip markdown
        if raw.startswith("```"):
            for sep in ("```json", "```"):
                if raw.startswith(sep):
                    raw = raw[len(sep):].strip()
            if raw.endswith("```"):
                raw = raw[:-3].strip()
        try:
            data = json.loads(raw)
            allowed = set(field_names)
            for key in ("key_fields",):
                if key in data and isinstance(data[key], dict):
                    for k, v in data[key].items():
                        if isinstance(v, list):
                            data[key][k] = [x for x in v if x in allowed]
            if "measurement_groups" in data:
                for mg in data.get("measurement_groups") or []:
                    for f in ("test_name_field", "result_field", "unit_field", "normal_low_field", "normal_high_field"):
                        if mg.get(f) and mg[f] not in allowed:
                            mg[f] = None
            valid_types = {"subject_id", "sequence", "visit", "date", "datetime", "age", "birth_date", "lab_result", "vital", "ae_term", "medication", "condition", "unit", "coded", "text"}
            if "field_semantics" in data and isinstance(data["field_semantics"], dict):
                data["field_semantics"] = {
                    k: (v if v in valid_types else "text")
                    for k, v in data["field_semantics"].items()
                    if k in allowed
                }
            else:
                data["field_semantics"] = {}
            rel_types = {"age_birth_consistency", "same_subject", "date_order", "derived"}
            if "field_relationships" in data and isinstance(data["field_relationships"], list):
                clean_rel = []
                for r in data["field_relationships"]:
                    if not isinstance(r, dict) or (r.get("type") or "").strip().lower() not in rel_types:
                        continue
                    t = (r.get("type") or "").strip().lower()
                    if t == "age_birth_consistency":
                        af, bf = r.get("age_field"), r.get("birth_date_field")
                        if af in allowed and bf in allowed:
                            clean_rel.append({"type": t, "age_field": af, "birth_date_field": bf})
                    elif t == "same_subject":
                        flds = [f for f in (r.get("fields") or []) if f in allowed]
                        if flds:
                            clean_rel.append({"type": t, "fields": flds})
                    elif t == "date_order":
                        sf, ef = r.get("start_field"), r.get("end_field")
                        if sf in allowed and ef in allowed:
                            clean_rel.append({"type": t, "start_field": sf, "end_field": ef})
                    elif t == "derived":
                        tf, ff = r.get("target_field"), r.get("from_field")
                        if tf in allowed and ff in allowed:
                            clean_rel.append({"type": t, "target_field": tf, "from_field": ff, "description": r.get("description") or ""})
                data["field_relationships"] = clean_rel
            else:
                data["field_relationships"] = []
            data["form_name"] = form_name
            return data
        except json.JSONDecodeError as e:
            logger.warning("Ollama semantics JSON decode error: %s", e)
            return None

    def infer_dependencies(self, all_form_semantics: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        if not all_form_semantics:
            return []
        summary = [{"form_name": s.get("form_name"), "role": s.get("role"), "depends_on_roles": s.get("depends_on_roles")} for s in all_form_semantics]
        user = f"""Given: {json.dumps(summary)}
Return JSON array of edges: [{{"from_role": "SUBJECT_CORE", "to_form": "DM"}}].
Output only the JSON array."""
        raw = self._call(user, system="Output only valid JSON array.")
        if not raw:
            return []
        if raw.startswith("```"):
            raw = raw.replace("```json", "").replace("```", "").strip()
        try:
            return json.loads(raw) if isinstance(json.loads(raw), list) else []
        except json.JSONDecodeError:
            return []

    def generate_text_value(self, field_context: Dict[str, Any]) -> Optional[str]:
        var_name = field_context.get("field") or field_context.get("variable_name") or ""
        label = field_context.get("label") or field_context.get("data_name") or ""
        user = f"""Understand the relationship between variable name and data name (label).
Variable name (technical): {var_name}
Data name / label (human-readable): {label}
Form: {field_context.get("form", "")}
Generate one short realistic clinical value that fits this field. Use the label and variable name to decide what kind of value.
Output only the value, max 200 chars."""
        raw = self._call(user, temperature=0.5)
        if not raw or len(raw) > 500:
            return raw[:500] if raw else None
        return raw.strip()


def infer_template_intents_and_relationships(
    provider: LLMProvider,
    template_schema: Any,
) -> Optional[Dict[str, Any]]:
    """
    Optional: one LLM call to understand variable intents and relationships across the whole template.
    Returns { "field_intents": { "FORM.FIELD": "age"|"birth_date"|... }, "relationships": [ { type, form?, age_field?, ... } ] }
    so generation can use LLM-understood intents and relations. Merge into semantics_by_form when present.
    """
    if not provider or not hasattr(provider, "complete"):
        return None
    forms_desc = []
    for form in getattr(template_schema, "forms", []) or []:
        form_name = getattr(form, "form_name", None) or (form.get("form_name") if isinstance(form, dict) else "")
        fields = getattr(form, "fields", []) or form.get("fields", [])
        fields_list = []
        for f in fields:
            name = getattr(f, "name", None) or (f.get("name") if isinstance(f, dict) else "")
            label = getattr(f, "label", None) or (f.get("label") if isinstance(f, dict) else "")
            datatype = getattr(f, "datatype", None) or (f.get("datatype") if isinstance(f, dict) else "text")
            if name:
                fields_list.append({"form": form_name, "name": name, "label": label, "datatype": datatype})
        forms_desc.extend(fields_list)
    if not forms_desc:
        return None
    user = f"""You are a clinical data model expert. Understand variable intents and relationships across this template.

All forms and fields (variable name, data name/label, datatype): {json.dumps(forms_desc[:200])}

Return a single JSON object with:
- field_intents: object mapping "FORM.FIELD" to semantic_type. Keys must be exactly "FormName.FieldName". Types: subject_id, sequence, visit, date, datetime, age, birth_date, lab_result, vital, ae_term, medication, condition, unit, coded, text. Infer from variable name AND label. Example: {{ "DM.USUBJID": "subject_id", "DM.AGE": "age", "DM.BRTHDTC": "birth_date" }}.
- relationships: array of relationships between variables. Types:
  - age_birth_consistency: {{ "type": "age_birth_consistency", "form": "<form name>", "age_field": "<field>", "birth_date_field": "<field>" }} — AGE must equal age in years from birth date.
  - same_subject: {{ "type": "same_subject", "fields": [{{ "form": "<form>", "field": "<field>" }}, ...] }} — links records across forms.
  - date_order: {{ "type": "date_order", "form": "<form>", "start_field": "<field>", "end_field": "<field>" }}.
Use ONLY form and field names from the list above. Return [] for relationships if none. Output only the JSON object."""

    raw = provider.complete(
        "You output only valid JSON. Use only form and field names from the user message.",
        user,
        temperature=0.2,
    )
    if not raw:
        return None
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.replace("```json", "").replace("```", "").strip()
    try:
        data = json.loads(raw)
        field_intents = data.get("field_intents") or {}
        relationships = data.get("relationships") or []
        return {"field_intents": field_intents, "relationships": relationships}
    except json.JSONDecodeError:
        return None


def get_llm_provider(
    use_llm: bool = True,
    llm_provider: str = "ollama",
    use_openai: bool = False,
    use_ollama: bool = True,
    openai_model: str = "gpt-4o-mini",
    ollama_model: str = "llama3.2",
) -> Optional[LLMProvider]:
    """Select provider: if use_openai and OPENAI_API_KEY -> OpenAI; else if use_ollama and ollama available -> Ollama; else None."""
    if not use_llm:
        return None
    provider_name = (llm_provider or "").strip().lower() or ("openai" if use_openai else "ollama")
    if provider_name == "openai" or use_openai:
        p = OpenAIProvider(model=openai_model)
        if p.is_available():
            logger.info("ALS LLM: using OpenAIProvider (model=%s)", openai_model)
            return p
    if provider_name == "ollama" or use_ollama:
        p = OllamaProvider(model=ollama_model)
        if p.is_available():
            logger.info("ALS LLM: using OllamaProvider (model=%s)", ollama_model)
            return p
    logger.warning("ALS LLM: no provider available (use_openai=%s, use_ollama=%s)", use_openai, use_ollama)
    return None
