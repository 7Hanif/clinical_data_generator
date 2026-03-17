"""
ALS new pipeline: parse -> schema -> LLM semantics -> dependency order -> SubjectState -> generate clean -> messiness -> validate.
Discrepancy injection (LLM-based, percentages only) is applied in start_server after this returns.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from .data_generator import ALSTemplateParser
from .dependency import get_generation_order
from .engine import generate_clean_data
from .llm_provider import get_llm_provider, infer_template_intents_and_relationships
from .messiness import apply_messiness, validate_and_repair
from .schema import build_template_schema
from .semantics import infer_all_semantics
from .state import create_subject_states

logger = logging.getLogger(__name__)


def _save_dataframe(df: pd.DataFrame, output_file: Path, output_format: str):
    """Save dataframe in specified format"""
    # Normalize format name (frontend sends 'excel', backend uses 'xlsx')
    if output_format == 'excel':
        output_format = 'xlsx'
    
    if output_format == 'csv':
        df.to_csv(output_file, index=False)
    elif output_format == 'xlsx':
        df.to_excel(output_file, index=False)
    elif output_format == 'parquet':
        df.to_parquet(output_file, index=False)
    elif output_format == 'json':
        df.to_json(output_file, orient='records', indent=2)
    else:
        # Default to CSV if format not recognized
        df.to_csv(output_file, index=False)


def _get_file_extension(format_name: str) -> str:
    """Get file extension for format"""
    # Normalize format name (frontend sends 'excel', backend uses 'xlsx')
    if format_name == 'excel':
        format_name = 'xlsx'
    
    format_map = {
        'csv': '.csv',
        'xlsx': '.xlsx',
        'parquet': '.parquet',
        'json': '.json'
    }
    return format_map.get(format_name, '.csv')


def run_als_pipeline(
    als_file_path: str,
    num_subjects: int = 100,
    output_dir: Optional[str] = None,
    use_llm: bool = True,
    llm_provider: str = "ollama",
    use_openai: bool = False,
    use_ollama: bool = True,
    openai_model: str = "gpt-4o-mini",
    ollama_model: str = "llama3.2",
    messiness_pct: float = 0.0,
    seed: int = 42,
    output_format: str = "csv",
) -> Dict[str, Any]:
    """
    Run full ALS pipeline: parse, schema, infer semantics, dependency order, generate clean, messiness, validate.
    Returns dict with: clean_domains (Dict[form_name, DataFrame]), template_schema, semantics, validation_results, filepaths (if output_dir set).
    """
    # Parse
    parser = ALSTemplateParser(als_file_path)
    structure = parser.parse()
    template_schema = build_template_schema(structure)
    form_names = [f.form_name for f in template_schema.forms]
    if not form_names:
        return {"clean_domains": {}, "template_schema": template_schema, "semantics": [], "validation_results": {}, "filepaths": {}}

    # LLM provider
    provider = get_llm_provider(
        use_llm=use_llm,
        llm_provider=llm_provider,
        use_openai=use_openai,
        use_ollama=use_ollama,
        openai_model=openai_model,
        ollama_model=ollama_model,
    )
    # Semantics (per-form: intents + relationships from LLM)
    all_semantics = infer_all_semantics(provider, template_schema) if provider else [
        {"form_name": f.form_name, "role": "OTHER", "key_fields": {}, "field_semantics": {}, "field_relationships": [], "depends_on_roles": []}
        for f in template_schema.forms
    ]
    semantics_by_form = {s["form_name"]: s for s in all_semantics}
    # Optional: template-level understanding so LLM sees full template and variable intents/relations
    template_understanding = infer_template_intents_and_relationships(provider, template_schema) if provider else None
    if template_understanding:
        field_intents = template_understanding.get("field_intents") or {}
        relationships = template_understanding.get("relationships") or []
        for form_name, sem in semantics_by_form.items():
            # Enrich field_semantics from template-level intents (FORM.FIELD -> type)
            fs = dict(sem.get("field_semantics") or {})
            for key, intent in field_intents.items():
                if key.startswith(form_name + "."):
                    field_name = key[len(form_name) + 1:].strip()
                    if field_name and not fs.get(field_name):
                        fs[field_name] = intent
            sem["field_semantics"] = fs
            # Add template-level relationships that mention this form
            rels = list(sem.get("field_relationships") or [])
            for r in relationships:
                if isinstance(r, dict) and r.get("form") == form_name and r not in rels:
                    rels.append(r)
            sem["field_relationships"] = rels
        logger.info("Enriched semantics with template-level intents and relationships")
    # Order
    form_order = get_generation_order(form_names, all_semantics, provider)
    # Visit schedule from template (folders -> list of {name, day})
    visit_schedule = []
    for v in template_schema.visit_form_matrix.keys():
        visit_schedule.append({"name": v, "day": len(visit_schedule) * 28, "window": 3})
    if not visit_schedule and template_schema.visits:
        for i, v in enumerate(template_schema.visits):
            visit_schedule.append({"name": v, "day": i * 28, "window": 3})
    if not visit_schedule:
        visit_schedule = [{"name": "Baseline", "day": 0, "window": 3}]
    # Subject states
    subject_states = create_subject_states(num_subjects, visit_schedule, seed=seed)
    # Generate clean
    clean_domains = generate_clean_data(
        template_schema, form_order, semantics_by_form, subject_states,
        llm_provider=provider, seed=seed,
    )
    # Messiness
    if messiness_pct > 0:
        clean_domains = apply_messiness(clean_domains, template_schema, messiness_pct=messiness_pct, seed=seed)
    # Validate and repair
    from .validator import validate_all
    validation_results = validate_all(clean_domains, template_schema)
    clean_domains = validate_and_repair(clean_domains, template_schema)

    # Optional: write files in specified format
    filepaths = {}
    if output_dir:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        ext = _get_file_extension(output_format)
        for form_name, df in clean_domains.items():
            fname = form_name.lower().replace(" ", "_") + "_raw" + ext
            path = out / fname
            _save_dataframe(df, path, output_format)
            filepaths[form_name] = str(path)
            logger.info("Wrote %s: %d rows", path, len(df))

    return {
        "clean_domains": clean_domains,
        "template_schema": template_schema,
        "semantics": all_semantics,
        "validation_results": validation_results,
        "filepaths": filepaths,
    }


def generate_from_als_template_v2(
    als_file_path: str,
    num_subjects: int = 100,
    output_dir: str = "output",
    use_llm: bool = True,
    use_ollama: bool = True,
    use_openai: bool = False,
    messiness_pct: float = 0.0,
    seed: int = 42,
    output_format: str = "csv",
) -> Dict[str, str]:
    """
    New pipeline entry: returns {form_name: filepath} like legacy generate_from_als_template.
    Uses schema, semantics, dependency order, SubjectState, validator, and optional messiness.
    """
    result = run_als_pipeline(
        als_file_path,
        num_subjects=num_subjects,
        output_dir=output_dir,
        use_llm=use_llm,
        use_ollama=use_ollama,
        use_openai=use_openai,
        messiness_pct=messiness_pct,
        seed=seed,
        output_format=output_format,
    )
    return result.get("filepaths") or {}
