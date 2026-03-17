"""
Request/response models (Pydantic).
Single responsibility: data shapes for API.
"""
from typing import Dict, List, Optional
from pydantic import BaseModel, field_validator


class GenerationConfig(BaseModel):
    domain_knobs: Optional[Dict[str, str]] = None
    job_id: str
    num_subjects: int = 100

    @field_validator("num_subjects", mode="before")
    @classmethod
    def coerce_num_subjects(cls, v):
        """Ensure num_subjects is never None (frontend may send null)."""
        if v is None:
            return 100
        try:
            n = int(v)
            return max(1, n) if n >= 1 else 100
        except (TypeError, ValueError):
            return 100
    use_ai: bool = True
    openai_api_key: Optional[str] = None
    inject_discrepancies: bool = True
    rows_per_domain: Dict[str, int] = {}
    discrepancy_config: Dict = {}
    output_format: str = "csv"
    selected_files: Optional[List[str]] = None
    use_ai_patterns: bool = False
    llm_model: str = "llama3"
    protocol_data: Optional[Dict] = None
    selected_datasets: Optional[List[str]] = None
    selected_non_edc_sources: Optional[List[str]] = None
    records_per_dataset: Optional[Dict[str, int]] = None
    unplanned_visit_pct: float = 0.1
    use_protocol_generation: bool = False
    # Explicit generation mode for metadata: "standard" | "protocol" | "therapeutic_area" (saved so Datasets list shows correct mode)
    generation_mode: Optional[str] = None
    # Optional variable metadata (questionnaire): { domain: [ { name, label, datatype, length, format } ] }
    variable_metadata: Optional[Dict[str, List[Dict]]] = None
    # Optional: custom user-defined datasets { code, name, variables: [ { name, label, datatype, length, format, is_date?, is_time? } ] }
    custom_datasets: Optional[List[Dict]] = None
    # SV visit-based: fraction of subjects attending visits (0–1). Omitted = 1.0
    sv_attendance_pct: Optional[float] = None


class JobStatus(BaseModel):
    job_id: str
    status: str
    progress: float
    message: str
    files: Optional[Dict] = None
    error: Optional[str] = None
    discrepancy_summary: Optional[Dict] = None


class ALSGenerationConfig(BaseModel):
    job_id: str
    num_subjects: int = 100

    @field_validator("num_subjects", mode="before")
    @classmethod
    def coerce_num_subjects(cls, v):
        """Ensure num_subjects is never None."""
        if v is None:
            return 100
        try:
            n = int(v)
            return max(1, n) if n >= 1 else 100
        except (TypeError, ValueError):
            return 100
    use_ollama: bool = True
    inject_discrepancies: bool = True
    # Discrepancy: percentages only (LLM-based). e.g. {"pct": 10} or {"missing_pct": 5, "date_pct": 3}
    discrepancy_config: Optional[Dict] = None
    # Non-EDC: generate these sources (e.g. EPRO_ECOA, CENTRAL_LAB) alongside ALS template forms
    selected_non_edc_sources: Optional[List[str]] = None
    # Optional: explicit non-EDC dataset codes (e.g. QS, LB); if omitted, derived from selected_non_edc_sources
    selected_datasets: Optional[List[str]] = None
    # New ALS pipeline: schema, LLM semantics, dependency order, SubjectState, validator, messiness
    use_new_pipeline: bool = True
    use_llm: bool = True
    use_openai: bool = False
    messiness_pct: float = 0.0
    # LLM model names
    openai_model: Optional[str] = None
    ollama_model: Optional[str] = None
    # Output format: csv, xlsx, parquet, json
    output_format: str = "csv"
    # Custom datasets: list of { code, name, variables: [ { name, label, datatype, length, format, is_date?, is_time? } ] }
    custom_datasets: Optional[List[Dict]] = None
    # Optional domain knobs for custom/standard generation (e.g. event_rate:0.3@2)
    domain_knobs: Optional[Dict[str, str]] = None
    # Unplanned visit % (0–1 or 0–100); used when generating custom datasets
    unplanned_visit_pct: Optional[float] = None


class SuggestCustomDatasetVariablesRequest(BaseModel):
    """Request body for suggesting variables for a custom dataset via ChatGPT."""
    name: str  # Full dataset name
    code: str  # Short code (e.g. XY)
    therapeutic_area: Optional[str] = None