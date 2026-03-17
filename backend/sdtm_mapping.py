"""
Map protocol assessments to SDTM domain, then to catalogue dataset.
Flow: Protocol → infer type (e.g. lab test) → SDTM domain (e.g. LB with LBTEST) → catalogue dataset (same code).
If a protocol item contains a comma, treat each part as a separate assessment.
"""

import os
import re
import json
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _get_openai_api_key() -> str:
    """Use same key as startup: from config (backend/.env), fallback to os.getenv."""
    try:
        from core.config import OPENAI_API_KEY
        if OPENAI_API_KEY and OPENAI_API_KEY.strip():
            return OPENAI_API_KEY.strip()
    except Exception:
        pass
    return (os.getenv("OPENAI_API_KEY", "") or "").strip()


# SDTM domain library: code → description (used for mapping prompts and validation)
SDTM_DOMAIN_LIBRARY: Dict[str, str] = {
    "AE": "Adverse Events",
    "AG": "Procedure Agents",
    "CE": "Clinical Events",
    "CM": "Concomitant/Prior Medications",
    "CO": "Comments",
    "CP": "Cell Phenotype Findings",
    "CV": "Cardiovascular System Findings",
    "DA": "Drug Accountability",
    "DD": "Death Details",
    "DM": "Demographics",
    "DS": "Disposition",
    "DV": "Protocol Deviations",
    "EC": "Exposure as Collected",
    "EG": "ECG",
    "EX": "Exposure",
    "FA": "Findings About",
    "GF": "Genomics Findings",
    "HO": "Healthcare Encounters",
    "IE": "Inclusion/Exclusion Criteria",
    "LB": "Laboratory Test Results",
    "MB": "Microbiology Specimen",
    "MH": "Medical History",
    "MI": "Microscopic Findings",
    "MK": "Musculoskeletal System Findings",
    "ML": "Meal Data",
    "MS": "Microbiology Susceptibility",
    "NV": "Nervous System Findings",
    "OE": "Ophthalmic Examinations",
    "PC": "Pharmacokinetics Concentrations",
    "PE": "Physical Examination",
    "PR": "Procedures",
    "QS": "Questionnaires",
    "RE": "Respiratory System Findings",
    "RP": "Reproductive System Findings",
    "RS": "Disease Response",
    "SA": "Clinical and Adverse Events",
    "SC": "Subject Characteristics",
    "SR": "Skin Response",
    "SU": "Substance Use",
    "TR": "Tumor Results",
    "TU": "Tumor Identification",
    "UR": "Urinary System Findings",
    "VS": "Vital Signs",
}

# Fallback when catalog is not available (e.g. no therapeutic area): all library codes
DEFAULT_CATALOG_CODES = frozenset(SDTM_DOMAIN_LIBRARY.keys())


def _resolve_one_name_to_code(
    name_s: str,
    raw_to_code: Dict[str, str],
    raw_lower_to_code: Dict[str, str],
    allowed: Optional[frozenset] = None,
) -> Optional[str]:
    """Resolve a single protocol assessment name to SDTM domain code using mapping and keyword fallback."""
    code = raw_to_code.get(name_s)
    if code:
        return code
    code = raw_lower_to_code.get(name_s.lower())
    if code:
        return code
    name_lower = name_s.lower()
    for raw, c in raw_to_code.items():
        rl = raw.lower()
        if name_lower in rl or rl in name_lower:
            return c
    # Word-overlap: e.g. "HIV test" vs LLM "HIV Antibody Test" -> LB
    def _words(t: str, min_len: int = 2):
        return [w for w in re.split(r"[\s,;\-/]+", (t or "").lower()) if len(w) >= min_len]

    name_words = set(_words(name_s))
    if not name_words:
        return _domain_from_keywords(name_s) if allowed is None or (_domain_from_keywords(name_s) in allowed) else None
    keyword_domain = _domain_from_keywords(name_s)
    best_code = None
    best_score = 0
    for raw, c in raw_to_code.items():
        raw_words = set(_words(raw))
        if not (name_words & raw_words):
            continue
        score = len(name_words & raw_words)
        if keyword_domain and c == keyword_domain:
            score += 10
        if score > best_score:
            best_score = score
            best_code = c
    if best_code:
        return best_code
    # So that e.g. "HIV test" always maps to LB even when LLM didn't return it
    if keyword_domain and (allowed is None or keyword_domain in allowed):
        return keyword_domain
    return None


def dataset_to_catalog_from_sdtm_mapping(
    sdtm_mapping: list,
    protocol_dataset_names: list,
    allowed_codes: Optional[set] = None,
) -> Dict[str, Optional[str]]:
    """
    Derive dataset_to_catalog_mapping from mapping result.
    Maps each protocol dataset name to the catalog dataset code (EDC or non-EDC) it was mapped to.
    When a name contains commas (e.g. "HIV test, Hepatitis B"), splits and uses the same code for all parts if consistent.
    Uses keyword fallback so e.g. "HIV test" maps to LB even when the LLM response doesn't list it.
    """
    if not sdtm_mapping or not protocol_dataset_names:
        return {}
    raw_to_code: Dict[str, str] = {}
    raw_lower_to_code: Dict[str, str] = {}
    for row in sdtm_mapping:
        if not isinstance(row, dict):
            continue
        raw = (row.get("raw_item") or "").strip()
        code = (row.get("domain") or "").strip().upper()
        if not raw or not code:
            continue
        if raw not in raw_to_code:
            raw_to_code[raw] = code
        rl = raw.lower()
        if rl not in raw_lower_to_code:
            raw_lower_to_code[rl] = code
    allowed = frozenset(allowed_codes) if allowed_codes else None
    out: Dict[str, Optional[str]] = {}
    for name in protocol_dataset_names:
        name_s = (name or "").strip()
        if not name_s:
            continue
        # Exact / lower match
        code = raw_to_code.get(name_s) or raw_lower_to_code.get(name_s.lower())
        if code:
            out[name_s] = code
            continue
        # Comma-separated: resolve each part and use same code if all match (e.g. "HIV test, Hepatitis B" -> LB)
        if "," in name_s:
            parts = [p.strip() for p in name_s.split(",") if p.strip()]
            if len(parts) > 1:
                codes = []
                for part in parts:
                    c = _resolve_one_name_to_code(part, raw_to_code, raw_lower_to_code, allowed)
                    if c:
                        codes.append(c)
                if codes:
                    # Use same code if all parts agree, else first
                    out[name_s] = codes[0] if all(c == codes[0] for c in codes) else codes[0]
                    continue
        code = _resolve_one_name_to_code(name_s, raw_to_code, raw_lower_to_code, allowed)
        out[name_s] = code
    return out


def _build_protocol_to_catalog_prompt(
    protocol_dataset_names: List[str],
    catalog_dataset_codes: Optional[List[str]] = None,
) -> tuple:
    """Build prompt text and allowed codes set for protocol→catalog mapping."""
    allowed = frozenset((c or "").strip().upper() for c in (catalog_dataset_codes or [])) or DEFAULT_CATALOG_CODES
    # Restrict to codes that are in the SDTM library (so descriptions exist)
    allowed = allowed & frozenset(SDTM_DOMAIN_LIBRARY.keys())
    if not allowed:
        allowed = DEFAULT_CATALOG_CODES
    input_str = "\n".join(
        f"  - {(n or '').strip()}" for n in protocol_dataset_names if (n or "").strip()
    )
    codes_list = sorted(allowed)
    # SDTM domain library for the prompt (only codes that are allowed)
    library_lines = [f"  {code}\t{SDTM_DOMAIN_LIBRARY.get(code, '')}" for code in codes_list if code in SDTM_DOMAIN_LIBRARY]
    library_block = "\n".join(library_lines) if library_lines else ", ".join(codes_list)
    prompt = (
        "You are a CDISC SDTM mapping specialist. Map each protocol assessment to exactly one SDTM domain using this library:\n\n"
        "SDTM domain library (code → description):\n"
        f"{library_block}\n\n"
        "Rules:\n"
        "1. If an assessment contains a comma, treat each comma-separated part as a SEPARATE assessment (one row per part).\n"
        "2. For each assessment: infer what it is (e.g. lab test → LB, vital signs → VS, ECG → EG, adverse events → AE, demographics → DM, procedures → PR). Use ONLY domain codes from the library above.\n"
        "3. Weight, Height, BMI, and Temperature must map to VS (Vital Signs), not PE (Physical Examination).\n"
        f"4. Allowed domain codes for this mapping: {', '.join(codes_list)}\n\n"
        "5. For domain LB only, fill SDTM format: LBTEST (long name), LBTESTCD (≤8 chars uppercase), LBCAT (HEMATOLOGY, CHEMISTRY, URINALYSIS, SEROLOGY, TOXICOLOGY, BIOMARKER, OTHER), LBSPEC (BLOOD, SERUM, PLASMA, URINE, STOOL, UNKNOWN). For other domains leave TESTCD, TEST, CAT, SCAT, SPEC blank.\n\n"
        "Return valid JSON only, no markdown. Schema:\n"
        '[{"raw_item":"...","split_item":"...","domain":"LB","sdtm_mapping":{"TESTCD":"...","TEST":"...","CAT":"...","SCAT":"...","SPEC":"..."},"comments":"..."}]\n\n'
        "Protocol assessments (comma-separated parts are already split; map each row):\n"
        f"{input_str}\n\n"
        "JSON array only:\n"
    )
    return prompt, allowed


def _is_vital_signs_item(label: str) -> bool:
    """True if the assessment is Weight, Height, BMI, or Temperature (SDTM: must map to VS, not PE)."""
    if not label:
        return False
    s = label.lower()
    return any(kw in s for kw in ("weight", "height", "bmi", "temperature", "vital signs", "vitals", "bp", "pulse", "blood pressure"))


def _domain_from_keywords(label: str) -> Optional[str]:
    """Smart SDTM domain from CDISC-style keywords. Use to avoid over-mapping to LB.
    Returns one of VS, QS, LB, AE or None if no strong match."""
    if not label:
        return None
    s = label.lower()
    # VS: Vital Signs
    if any(kw in s for kw in ("height", "weight", "bmi", "temperature", "vital signs", "vitals", "bp ", " blood pressure", "pulse", "heart rate", "respiratory rate", "oxygen saturation")):
        return "VS"
    # QS: Questionnaires / patient-reported scales
    if any(kw in s for kw in ("uas7", "uas 7", "dlqi", "aas", "itch score", "sleep score", "iss7", "iss 7", "pasi", "pasi90", "pasi 90", "questionnaire", "pro", "epatient", "epro", "diary", "score", "scale")):
        return "QS"
    # AE: Adverse Events
    if any(kw in s for kw in ("adverse event", "serious adverse", "sae", "safety")):
        return "AE"
    # LB: Laboratory (include named tests so e.g. "HIV test" -> LB and data can fill HIV-related values)
    if any(kw in s for kw in (
        "hematology", "chemistry", "urinalysis", "hbA1c", "hba1c", "lab ", "laboratory", "serology", "biomarker",
        "hiv", "hepatitis", "tb test", "tb screening", "antibody", "viral load", "lab test", "laboratory test",
        "blood test", "urine test", "stool test", "culture", "sensitivity", "antigen", "pcr ", " viral ",
    )):
        return "LB"
    return None


def _parse_mapping_response(full: str, allowed: frozenset) -> Dict[str, Any]:
    """Parse LLM raw response into mapping list. Returns dict with mapping, raw_response, error."""
    body = full
    if "```" in body:
        body = re.sub(r"^```(?:json)?\s*\n?", "", body)
        body = re.sub(r"\n?```\s*$", "", body)
        body = body.strip()
    m = re.search(r"\[[\s\S]*\]", body)
    if not m:
        return {"mapping": None, "raw_response": full, "error": "No JSON array found in response"}
    try:
        parsed = json.loads(m.group(0))
    except json.JSONDecodeError as je:
        return {"mapping": None, "raw_response": full, "error": f"JSON parse error: {je}"}
    if not isinstance(parsed, list):
        return {"mapping": None, "raw_response": full, "error": "Response is not a JSON array"}
    out: List[Dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        raw_item = (item.get("raw_item") or "").strip()
        split_item = (item.get("split_item") or raw_item).strip()
        domain = (item.get("domain") or "").strip().upper()
        # SDTM rule: Weight, Height, BMI, Temperature belong in VS (Vital Signs), not PE
        if domain == "PE" and _is_vital_signs_item(raw_item or split_item):
            domain = "VS"
        # Smart keyword-to-domain: avoid over-mapping to LB; use CDISC-style keywords for VS, QS, LB, AE
        keyword_domain = _domain_from_keywords(raw_item or split_item)
        if keyword_domain and keyword_domain in allowed and (domain in ("", "LB") or domain != keyword_domain):
            domain = keyword_domain
        if domain not in allowed:
            domain = ""
        sdtm_mapping = item.get("sdtm_mapping")
        if not isinstance(sdtm_mapping, dict):
            sdtm_mapping = {}
        fill_lb = domain == "LB"
        comments = (item.get("comments") or "").strip()

        def _lb(k: str) -> Optional[str]:
            v = (sdtm_mapping.get(k) or "").strip()
            if k == "TESTCD":
                v = v[:8]
            return v or None

        out.append({
            "raw_item": raw_item or split_item,
            "split_item": split_item,
            "domain": domain,
            "sdtm_mapping": {
                "TESTCD": _lb("TESTCD") if fill_lb else None,
                "TEST": _lb("TEST") if fill_lb else None,
                "CAT": _lb("CAT") if fill_lb else None,
                "SCAT": _lb("SCAT") if fill_lb else None,
                "SPEC": _lb("SPEC") if fill_lb else None,
            },
            "comments": comments,
        })
    if not out:
        return {"mapping": None, "raw_response": full, "error": "No valid mapping rows parsed from array"}
    return {"mapping": out, "raw_response": full, "error": None}


def map_protocol_to_catalog_ollama(
    protocol_dataset_names: List[str],
    catalog_dataset_codes: Optional[List[str]] = None,
    timeout: int = 90,
    model: str = "llama3",
) -> Dict[str, Any]:
    """
    Map protocol dataset names to catalog codes using Ollama (local, no API key).
    Same prompt/schema as ChatGPT. Use when OPENAI_API_KEY is not set or ChatGPT fails.
    Returns dict with keys: mapping (list or None), raw_response (str), error (str or None).
    """
    empty = {"mapping": None, "raw_response": "", "error": None}
    if not protocol_dataset_names:
        return {**empty, "error": "No protocol dataset names provided"}
    prompt, allowed = _build_protocol_to_catalog_prompt(protocol_dataset_names, catalog_dataset_codes)
    try:
        import requests
        resp = requests.post(
            "http://localhost:11434/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"num_predict": 2000, "temperature": 0.1},
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return {**empty, "error": f"Ollama returned {resp.status_code}"}
        full = (resp.json().get("response") or "").strip()
        logger.info("Ollama protocol->catalog raw response (first 500 chars): %s", full[:500] if full else "(empty)")
        return _parse_mapping_response(full, allowed)
    except Exception as e:
        err_msg = str(e)
        logger.warning("Ollama protocol->catalog mapping failed: %s", err_msg)
        return {"mapping": None, "raw_response": "", "error": err_msg}


def map_protocol_to_catalog_chatgpt(
    protocol_dataset_names: List[str],
    catalog_dataset_codes: Optional[List[str]] = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    """
    Map protocol dataset names (from protocol) to catalog dataset codes (configured EDC and non-EDC).
    ChatGPT decides intent and maps each protocol assessment to exactly one catalog code.
    catalog_dataset_codes: allowed target codes from get_datasets_for_therapeutic_area (edc + non_edc).
    Returns dict with keys: mapping (list or None), raw_response (str), error (str or None).
    """
    empty = {"mapping": None, "raw_response": "", "error": None}
    if not protocol_dataset_names:
        return {**empty, "error": "No protocol dataset names provided"}
    api_key = _get_openai_api_key()
    if not api_key:
        return {**empty, "error": "OPENAI_API_KEY not set"}
    prompt, allowed = _build_protocol_to_catalog_prompt(protocol_dataset_names, catalog_dataset_codes)
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=2000,
            timeout=timeout,
        )
        full = (resp.choices[0].message.content or "").strip()
        logger.info("ChatGPT protocol->catalog raw response (first 2000 chars): %s", full[:2000] if full else "(empty)")
        return _parse_mapping_response(full, allowed)
    except Exception as e:
        err_msg = str(e)
        logger.warning("ChatGPT protocol->catalog mapping failed: %s", err_msg)
        return {"mapping": None, "raw_response": "", "error": err_msg}
