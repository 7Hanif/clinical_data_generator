"""
Catalog package: dataset configuration by therapeutic area (EDC + non-EDC).
Single canonical import path for dataset configuration.
"""
from .dataset_config import (
    get_datasets_for_therapeutic_area,
    get_dataset_description,
    get_non_edc_source_catalog,
    get_default_edc_datasets,
    get_non_edc_metadata_path,
    get_non_edc_source_for_dataset,
    get_sdtm_domain_generation_config,
    get_sdtm_domain_record_config,
    get_default_domain_knobs_for_generator,
    DEFAULT_DOMAIN_KNOB_STRINGS,
    NONEDC_METADATA_DIR,
)

__all__ = [
    "get_datasets_for_therapeutic_area",
    "get_dataset_description",
    "get_non_edc_source_catalog",
    "get_default_edc_datasets",
    "get_non_edc_metadata_path",
    "get_non_edc_source_for_dataset",
    "get_sdtm_domain_generation_config",
    "get_sdtm_domain_record_config",
    "get_default_domain_knobs_for_generator",
    "DEFAULT_DOMAIN_KNOB_STRINGS",
    "NONEDC_METADATA_DIR",
]
