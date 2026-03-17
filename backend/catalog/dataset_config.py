"""
Dataset Configuration for Therapeutic Areas
Maps therapeutic areas to available EDC and non-EDC datasets.
Non-EDC metadata files live in project folder Nonedc_forms_meta_data.
SDTM domain generation: categories and question-based config with defaults.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional

# Project root: backend/catalog -> backend -> project root
_CATALOG_DIR = Path(__file__).resolve().parent
_BACKEND_DIR = _CATALOG_DIR.parent
_PROJECT_ROOT = _BACKEND_DIR.parent
NONEDC_METADATA_DIR = _PROJECT_ROOT / "Nonedc_forms_meta_data"


def get_non_edc_source_catalog() -> dict:
    """
    Return canonical NON-EDC source catalog.
    Each source maps to label, datasets, and metadata_file (Excel in Nonedc_forms_meta_data).
    Data is stored by source (e.g. non_edc/EPRO_ECOA/QS.csv) like ePRO.
    """
    return {
        "CENTRAL_LAB": {
            "label": "Central Lab (external)",
            "datasets": ["LB"],
            "metadata_file": "CDASH_LB_Metadata.xlsx",
        },
        "ECG_CORE": {
            "label": "ECG Core Lab",
            "datasets": ["EG"],
            "metadata_file": "CDASH_EG_Metadata.xlsx",
        },
        "IMAGING_CORE": {
            "label": "Imaging / Radiology Core",
            "datasets": ["TU"],
            "metadata_file": "CDASH_Imaging_Dataset.xlsx",
        },
        "EPRO_ECOA": {
            "label": "ePRO / eCOA (patient-reported)",
            "datasets": ["QS"],
            "metadata_file": "CDASH_ePRO_Metadata.xlsx",
        },
        "MICRO_LAB": {
            "label": "Microbiology Lab",
            "datasets": ["MB"],
            "metadata_file": "MICROBIOLOGY_METADATA.xlsx",
        },
        "WEARABLES": {
            "label": "Wearables / Sensors",
            "datasets": [],
            "metadata_file": "WEARABLE_METADATA.xlsx",
        },
        "IVRS": {
            "label": "IVRS (Interactive Voice Response System)",
            "datasets": [],
            "metadata_file": "IVRS_METADATA.xlsx",
        },
    }


def get_non_edc_metadata_path(source_key: str) -> Optional[Path]:
    """
    Return full path to the metadata Excel for a non-EDC source, or None if not found.
    Uses Nonedc_forms_meta_data folder at project root.
    """
    catalog = get_non_edc_source_catalog()
    info = catalog.get(source_key)
    if not info:
        return None
    filename = info.get("metadata_file")
    if not filename:
        return None
    path = NONEDC_METADATA_DIR / filename
    return path if path.exists() else None


def get_non_edc_source_for_dataset(dataset_code: str) -> Optional[str]:
    """Return the non-EDC source key (e.g. EPRO_ECOA) for a dataset code (e.g. QS), or None if EDC."""
    catalog = get_non_edc_source_catalog()
    for source_key, source_info in catalog.items():
        if dataset_code in (source_info.get("datasets") or []):
            return source_key
    return None

def get_default_edc_datasets() -> list:
    """
    Return default EDC datasets (CRF/site-entered).
    These are collected at the site via EDC system.
    """
    return [
        "DM",  # Demographics
        "SV",  # Subject Visits
        "DS",  # Disposition
        "IE",  # Inclusion/Exclusion
        "EX",  # Exposure
        "AE",  # Adverse Events
        "CM",  # Concomitant Medications
        "MH",  # Medical History
        "VS",  # Vital Signs
        "PE",  # Physical Examination
        "PR",  # Procedures
        "DV",  # Protocol Deviations
        "SC",  # Subject Characteristics
        "FA",  # Findings About
        "DA",  # Drug Accountability
    ]

def get_domain_to_datasets() -> dict:
    """
    Domain to datasets mapping (future-proof).
    Each domain maps to itself as a list.
    """
    domains = [
        'DM', 'TA', 'TE', 'TV', 'TI', 'TS', 'SV', 'AE', 'MH', 'DV', 'CE', 'IE', 'CO', 'DS', 'SU', 'SC',
        'CM', 'EX', 'DA', 'LB', 'VS', 'PE', 'EG', 'QS', 'MB', 'MS', 'PC', 'PP', 'FA', 'PR', 'TU',
        'RELREC', 'SUPPQUAL'
    ]
    return {domain: [domain] for domain in domains}

# Therapeutic area specific EDC datasets (can be TA-adjusted)
THERAPEUTIC_AREA_EDC_DATASETS = {
    'Oncology': {
        'edc': ['DM', 'SV', 'DS', 'IE', 'EX', 'AE', 'CM', 'MH', 'VS', 'PE', 'PR', 'DV', 'SC', 'FA', 'DA', 'TU'],
    },
    'Neurology': {
        'edc': ['DM', 'SV', 'DS', 'IE', 'EX', 'AE', 'CM', 'MH', 'VS', 'PE', 'PR', 'DV', 'SC', 'FA', 'DA', 'QS'],
    },
    'Cardiology': {
        'edc': ['DM', 'SV', 'DS', 'IE', 'EX', 'AE', 'CM', 'MH', 'VS', 'PE', 'PR', 'DV', 'SC', 'FA', 'DA', 'EG'],
    },
    'Infectious Diseases': {
        'edc': ['DM', 'SV', 'DS', 'IE', 'EX', 'AE', 'CM', 'MH', 'VS', 'PE', 'PR', 'DV', 'SC', 'FA', 'DA', 'MB'],
    },
}

def get_datasets_for_therapeutic_area(ta: str) -> dict:
    """
    Get available EDC datasets and non-EDC catalog for a therapeutic area.
    
    Args:
        ta: Therapeutic area name
        
    Returns:
        Dictionary with:
        - 'edc': List of default EDC datasets (possibly TA-adjusted)
        - 'non_edc_catalog': The non-EDC source catalog dict
        - 'domain_to_datasets': Domain to datasets mapping
    """
    # Get default EDC datasets
    defaults_edc = get_default_edc_datasets()
    
    # TA-specific adjustments (add TA-specific domains to EDC if applicable)
    if ta in THERAPEUTIC_AREA_EDC_DATASETS:
        ta_edc = THERAPEUTIC_AREA_EDC_DATASETS[ta]['edc']
        # Merge with defaults, keeping order
        edc_list = sorted(set(defaults_edc + ta_edc), key=lambda x: (defaults_edc.index(x) if x in defaults_edc else len(defaults_edc) + ta_edc.index(x)))
    else:
        edc_list = defaults_edc
    
    return {
        "edc": edc_list,
        "non_edc_catalog": get_non_edc_source_catalog(),
        "domain_to_datasets": get_domain_to_datasets()
    }

def get_dataset_description(dataset_code: str) -> str:
    """Get description for a dataset code."""
    descriptions = {
        'DM': 'Demographics - Subject demographic information',
        'TA': 'Trial Arms - Trial design arms',
        'TE': 'Trial Elements - Trial design elements',
        'TV': 'Trial Visits - Trial visit schedule',
        'TI': 'Trial Inclusion - Trial inclusion criteria',
        'TS': 'Trial Summary - Trial summary',
        'SV': 'Subject Visits - Visit schedule and instances',
        'AE': 'Adverse Events - Adverse event data',
        'MH': 'Medical History - Prior medical conditions',
        'DV': 'Protocol Deviations - Protocol deviations',
        'CE': 'Clinical Events - Clinical events',
        'IE': 'Inclusion/Exclusion - Eligibility criteria',
        'CO': 'Comments - Comments',
        'DS': 'Disposition - Subject disposition and status',
        'SU': 'Substance Use - Substance use',
        'SC': 'Subject Characteristics - Subject characteristics',
        'CM': 'Concomitant Medications - Medications taken during study',
        'EX': 'Exposure - Treatment exposure information',
        'DA': 'Drug Accountability - Drug accountability',
        'LB': 'Laboratory Test Results - Lab values and test results',
        'VS': 'Vital Signs - Blood pressure, heart rate, temperature, etc.',
        'PE': 'Physical Examination - Physical exam findings',
        'EG': 'ECG Test Results - Electrocardiogram results',
        'QS': 'Questionnaire - Patient-reported outcomes and questionnaires',
        'MB': 'Microbiology - Microbiology test results',
        'MS': 'Microbiology Specimen - Microbiology specimen',
        'PC': 'Pharmacokinetic Concentrations - PK concentrations',
        'PP': 'Pharmacokinetic Parameters - PK parameters',
        'FA': 'Findings About - Additional findings',
        'PR': 'Procedures - Procedures performed',
        'TU': 'Tumor Identification - Tumor location and characteristics',
        'RELREC': 'Related Records - Related record linkage',
        'SUPPQUAL': 'Supplemental Qualifiers - Supplemental qualifiers',
    }
    return descriptions.get(dataset_code, f'{dataset_code} dataset')


# SDTM Domain Generation: category and question-based config with defaults.
# Knob format: event_rate = "event_rate:P@MAX" (P = % subjects with records, MAX = max records per subject).
# Visit-based SV: "per_visit:N" (N from protocol/TA) and optional sv_attendance_pct in generation config.
ONE_RECORD_PER_SUBJECT = ["DM", "TA", "TE", "TV", "TI", "TS"]
VISIT_BASED_DOMAINS = ["SV"]
EVENT_BASED_DOMAINS = ["AE", "MH", "DV", "CE", "IE", "CO", "DS", "SU", "SC"]
INTERVENTION_DOMAINS = ["CM", "EX", "DA"]
FINDINGS_DOMAINS = ["LB", "VS", "PE", "EG", "QS", "MB", "MS", "PC", "PP", "FA"]
DERIVED_NO_QUESTIONS = ["RELREC", "SUPPQUAL"]

# Default knob string per domain (event_rate = P@MAX, per_visit = N). AE 30% default; others 50% or 30%.
DEFAULT_DOMAIN_KNOB_STRINGS: Dict[str, str] = {
    "AE": "event_rate:0.3@2",
    "CM": "event_rate:0.4@3",
    "MH": "event_rate:0.5@2",
    "DV": "event_rate:0.5@2",
    "CE": "event_rate:0.5@2",
    "IE": "event_rate:0.5@2",
    "CO": "event_rate:0.3@2",
    "DS": "event_rate:0.5@2",
    "SU": "event_rate:0.3@2",
    "SC": "event_rate:0.5@2",
    "EX": "event_rate:0.5@2",
    "DA": "event_rate:0.5@2",
    "LB": "per_visit:5",
    "VS": "per_visit:1",
    "PE": "per_visit:1",
    "EG": "per_visit:1",
    "QS": "per_visit:1",
    "MB": "per_visit:1",
    "MS": "per_visit:1",
    "PC": "per_visit:1",
    "PP": "per_visit:1",
    "FA": "event_rate:0.5@2",
    "SV": "per_visit:1",
    "PR": "event_rate:0.5@2",
    "TU": "event_rate:0.5@2",
}

# SDTM Domain Record Configuration Table: Domain (code + label), Input 1–3 (label, type, default).
# input_type: "enter" = user edits (updates domain_knobs/sv_attendance_pct), "auto" = from protocol/global (read-only), "est" = estimated (read-only).
# knob_map: "event_rate" (input1=pct, input2=max), "sv" (input2=sv_attendance_pct), "per_visit" (input2=N), "one_record" (no knobs).
SDTM_DOMAIN_RECORD_CONFIG: List[Dict[str, Any]] = [
    {"domain": "DM", "domain_label": "Demographics", "input1_label": "No. of patients", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "", "input2_type": None, "input2_default": "", "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "one_record"},
    {"domain": "CO", "domain_label": "Comments", "input1_label": "No. of subjects with comments", "input1_type": "enter", "input1_default": 0.3, "input2_label": "Avg comments per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "SV", "domain_label": "Subject Visits", "input1_label": "Avg visits per subject", "input1_type": "auto", "input1_default": "(from protocol/TA)", "input2_label": "% of subjects attending visits", "input2_type": "enter", "input2_default": 1.0, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "sv"},
    {"domain": "CM", "domain_label": "Concomitant Medications", "input1_label": "No. of subjects on concomitant meds", "input1_type": "enter", "input1_default": 0.4, "input2_label": "Avg medications per subject", "input2_type": "enter", "input2_default": 3, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "EX", "domain_label": "Exposure", "input1_label": "No. of subjects with exposure", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg exposure records per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "DA", "domain_label": "Drug Accountability", "input1_label": "No. of subjects", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg records per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "AE", "domain_label": "Adverse Events", "input1_label": "No. of subjects with adverse events", "input1_type": "enter", "input1_default": 0.3, "input2_label": "Avg AE per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "DS", "domain_label": "Disposition", "input1_label": "No. of subjects", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg records per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "MH", "domain_label": "Medical History", "input1_label": "No. of subjects with medical history", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg conditions per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "DV", "domain_label": "Protocol Deviations", "input1_label": "No. of subjects with deviations", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg deviations per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "CE", "domain_label": "Clinical Events", "input1_label": "No. of subjects with events", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg events per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "IE", "domain_label": "Inclusion/Exclusion", "input1_label": "No. of subjects", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg criteria per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "SU", "domain_label": "Substance Use", "input1_label": "No. of subjects", "input1_type": "enter", "input1_default": 0.3, "input2_label": "Avg records per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "SC", "domain_label": "Subject Characteristics", "input1_label": "No. of subjects", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "LB", "domain_label": "Labs", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "No. of lab tests per visit", "input2_type": "enter", "input2_default": 5, "input3_label": "No. of lab timepoints per visit", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "VS", "domain_label": "Vital Signs", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "No. of assessments per visit", "input2_type": "enter", "input2_default": 1, "input3_label": "No. of VS timepoints per visit", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "PE", "domain_label": "Physical Exam", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "Assessments per visit", "input2_type": "enter", "input2_default": 1, "input3_label": "Avg body systems examined per visit", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "EG", "domain_label": "ECG", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "No. of ECG timepoints per visit", "input2_type": "enter", "input2_default": 1, "input3_label": "(all visits)", "input3_type": "auto", "input3_default": "(all visits)", "knob_map": "per_visit"},
    {"domain": "QS", "domain_label": "Questionnaire", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "Questionnaires per visit", "input2_type": "enter", "input2_default": 1, "input3_label": "Avg questions per questionnaire", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "MB", "domain_label": "Microbiology", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "Avg organisms per subject", "input2_type": "enter", "input2_default": 1, "input3_label": "Avg tests per organism", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "MS", "domain_label": "Microbiology Specimen", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "Specimens per visit", "input2_type": "enter", "input2_default": 1, "input3_label": "Avg tests per organism", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "PC", "domain_label": "PK Concentrations", "input1_label": "No. of subjects in PK", "input1_type": "enter", "input1_default": 0.5, "input2_label": "No. of analytes", "input2_type": "enter", "input2_default": 1, "input3_label": "No. of PK timepoints per subject", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "PP", "domain_label": "PK Parameters", "input1_label": "No. of subjects", "input1_type": "auto", "input1_default": "(all subjects)", "input2_label": "Parameters per visit", "input2_type": "enter", "input2_default": 1, "input3_label": "No. of profiles per subject", "input3_type": "enter", "input3_default": 1, "knob_map": "per_visit"},
    {"domain": "FA", "domain_label": "Findings About Events/Interventions", "input1_label": "No. of subjects with findings", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg findings per subject per visit", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "PR", "domain_label": "Procedures", "input1_label": "No. of subjects", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg procedures per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "TU", "domain_label": "Tumor Identification", "input1_label": "No. of subjects", "input1_type": "enter", "input1_default": 0.5, "input2_label": "Avg records per subject", "input2_type": "enter", "input2_default": 2, "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "event_rate"},
    {"domain": "TA", "domain_label": "Trial Arms", "input1_label": "No. of study arms", "input1_type": "auto", "input1_default": "(from protocol)", "input2_label": "Avg elements per arm", "input2_type": "auto", "input2_default": "", "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "one_record"},
    {"domain": "TE", "domain_label": "Trial Elements", "input1_label": "No. of elements", "input1_type": "auto", "input1_default": "(from protocol)", "input2_label": "", "input2_type": None, "input2_default": "", "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "one_record"},
    {"domain": "TV", "domain_label": "Trial Visits", "input1_label": "No. of visits", "input1_type": "auto", "input1_default": "(from protocol)", "input2_label": "", "input2_type": None, "input2_default": "", "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "one_record"},
    {"domain": "TI", "domain_label": "Trial Inclusion", "input1_label": "No. of criteria", "input1_type": "auto", "input1_default": "(from protocol)", "input2_label": "", "input2_type": None, "input2_default": "", "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "one_record"},
    {"domain": "TS", "domain_label": "Trial Summary", "input1_label": "", "input1_type": None, "input1_default": "", "input2_label": "", "input2_type": None, "input2_default": "", "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "one_record"},
    {"domain": "RELREC", "domain_label": "Related Records", "input1_label": "No. of related record pairs/groups", "input1_type": "est", "input1_default": "", "input2_label": "", "input2_type": None, "input2_default": "", "input3_label": "", "input3_type": None, "input3_default": "", "knob_map": "one_record"},
]


def get_sdtm_domain_record_config(domains_filter: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """Return SDTM Domain Record Configuration Table rows. If domains_filter provided, only return those domains."""
    rows = list(SDTM_DOMAIN_RECORD_CONFIG)
    if domains_filter:
        allowed = set(d.upper() for d in domains_filter)
        rows = [r for r in rows if r.get("domain", "").upper() in allowed]
    return rows


def get_sdtm_domain_generation_config() -> Dict[str, Any]:
    """
    Return SDTM domain generation config for the UI: categories and question labels with defaults.
    Used to render "SDTM Domain Generation Questions" (one record, visit-based, event-based, etc.).
    """
    def _event_default(domain: str) -> Dict[str, Any]:
        knob = DEFAULT_DOMAIN_KNOB_STRINGS.get(domain, "event_rate:0.5@2")
        if knob.startswith("event_rate:") and "@" in knob:
            rest = knob.split(":", 1)[1]
            p_str, max_str = rest.split("@", 1)
            return {"pct_subjects": float(p_str), "avg_max_per_subject": int(max_str)}
        return {"pct_subjects": 0.5, "avg_max_per_subject": 2}

    config: Dict[str, Any] = {
        "one_record_per_subject": {
            "label": "One Record Per Subject (No Questions)",
            "domains": ONE_RECORD_PER_SUBJECT,
            "config_required": False,
        },
        "visit_based": {
            "label": "Visit-Based Domains",
            "domains": VISIT_BASED_DOMAINS,
            "config_required": True,
            "questions": [
                {"key": "avg_visits_per_subject", "label": "Average number of visits per subject", "from_protocol_or_ta": True},
                {"key": "pct_subjects_attending", "label": "% of subjects attending visits", "default": 1.0},
            ],
        },
        "event_based": {
            "label": "Event-Based Domains",
            "domains": EVENT_BASED_DOMAINS,
            "config_required": True,
            "questions": [
                {"key": "pct_subjects_with_records", "label": "% of subjects with records", "default_domain": "AE"},
                {"key": "avg_records_per_subject_max", "label": "Average number of records per subject (predefined max applied)", "default_domain": "AE"},
            ],
            "defaults_by_domain": {d: _event_default(d) for d in EVENT_BASED_DOMAINS},
        },
        "intervention": {
            "label": "Intervention Domains",
            "domains": INTERVENTION_DOMAINS,
            "config_required": True,
            "questions": [
                {"key": "pct_subjects_with_records", "label": "% of subjects with records"},
                {"key": "avg_records_per_subject_max", "label": "Average number of records per subject (predefined max applied)"},
            ],
            "defaults_by_domain": {d: _event_default(d) for d in INTERVENTION_DOMAINS},
        },
        "findings": {
            "label": "Findings Domains",
            "domains": FINDINGS_DOMAINS,
            "config_required": True,
            "questions": [
                {"key": "pct_subjects_with_records", "label": "% of subjects with records"},
                {"key": "avg_records_per_subject_max", "label": "Average number of records per subject (predefined max applied)"},
            ],
            "defaults_by_domain": {d: _event_default(d) for d in FINDINGS_DOMAINS},
        },
        "derived": {
            "label": "Derived / No Questions",
            "domains": DERIVED_NO_QUESTIONS,
            "config_required": False,
        },
    }
    return config


def get_default_domain_knobs_for_generator() -> Dict[str, str]:
    """Return default domain knob strings for all known SDTM domains (for generator)."""
    return dict(DEFAULT_DOMAIN_KNOB_STRINGS)
