"""
RAG + ChatGPT pipeline for protocol extraction.

Uses PDF text + Schedule of Activities table content as context and calls OpenAI
Chat Completions to return:
- num_visits (correct count)
- datasets (list of data collection / SDTM-style names)
- dataset_visit_mapping: for each dataset, which visit(s) it applies to (for setting dates).
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Max context chars to send (leave room for prompt + response)
MAX_PDF_CONTEXT_CHARS = 12000
# Table: 10k was cutting off long SoA; ChatGPT only saw first part and returned partial dataset list. Raised so full table is sent.
MAX_TABLE_CONTEXT_CHARS = int(os.getenv("CHATGPT_TABLE_CONTEXT_CHARS", "45000"))


def _build_context_from_pages(pages: List[Dict[str, Any]], max_chars: int = MAX_PDF_CONTEXT_CHARS) -> str:
    """Build a single text block from extracted pages (page N: text)."""
    if not pages:
        return ""
    out: List[str] = []
    total = 0
    for p in pages:
        if total >= max_chars:
            break
        page_num = p.get("page", 0)
        text = (p.get("text") or "").strip()
        if not text:
            continue
        block = f"Page {page_num}:\n{text[:max_chars - total - 50]}"
        out.append(block)
        total += len(block)
    return "\n\n".join(out)


def run_chatgpt_table_only(
    table_content: str,
    api_key: Optional[str] = None,
    model: str = "gpt-4o-mini",
    temperature: float = 0.1,
    timeout: int = None,
) -> Dict[str, Any]:
    """
    Send ONLY the extracted Schedule of Activities table to ChatGPT. No PDF text.
    Returns num_visits, visit_names, days_between_visits, datasets, dataset_visit_mapping.
    Fast: one small prompt, one API call.
    """
    if timeout is None:
        timeout = int(os.getenv("CHATGPT_TABLE_TIMEOUT", "60"))  # 60s default for large SoA tables; set lower if parse is fast
    api_key = api_key or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        logger.debug("OPENAI_API_KEY not set, skipping ChatGPT")
        return _empty_rag_result()
    table_snippet = (table_content or "").strip()[:MAX_TABLE_CONTEXT_CHARS]
    if not table_snippet:
        return _empty_rag_result()
    prompt = _build_table_only_prompt(table_snippet)
    try:
        import openai
        client = openai.OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=4096,  # allow long dataset list (2000 was tight for 100+ names)
            timeout=timeout,
        )
        content = (resp.choices[0].message.content or "").strip()
        result = _parse_rag_response(content)
        # Ensure we always return a dict
        if not isinstance(result, dict):
            logger.warning("ChatGPT table-only returned non-dict: %s", type(result))
            return _empty_rag_result()
        return result
    except Exception as e:
        logger.warning("ChatGPT table-only failed: %s", e)
        return _empty_rag_result()


def run_chatgpt_rag(
    pages: List[Dict[str, Any]],
    table_content: str,
    api_key: Optional[str] = None,
    model: str = "gpt-4o-mini",
    temperature: float = 0.1,
    timeout: int = 60,
) -> Dict[str, Any]:
    """
    Run RAG + ChatGPT: send PDF excerpt + table content, get structured output.
    Prefer run_chatgpt_table_only() for speed (table only, no PDF text).
    """
    api_key = api_key or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return _empty_rag_result()
    table_snippet = (table_content or "").strip()[:MAX_TABLE_CONTEXT_CHARS]
    if not table_snippet:
        return _empty_rag_result()
    # Prefer table-only prompt for speed; only add PDF context if we have it
    if pages:
        pdf_context = _build_context_from_pages(pages)[:4000]
        prompt = _build_rag_prompt(pdf_context, table_snippet)
    else:
        prompt = _build_table_only_prompt(table_snippet)
    try:
        import openai
        client = openai.OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=4096,
            timeout=timeout,
        )
        content = (resp.choices[0].message.content or "").strip()
        result = _parse_rag_response(content)
        # Ensure we always return a dict
        if not isinstance(result, dict):
            logger.warning("ChatGPT RAG returned non-dict: %s", type(result))
            return _empty_rag_result()
        return result
    except Exception as e:
        logger.warning("ChatGPT RAG failed: %s", e)
        return _empty_rag_result()


def _empty_rag_result() -> Dict[str, Any]:
    return {
        "num_visits": 0,
        "visit_names": [],
        "days_between_visits": [],
        "datasets": [],
        "dataset_visit_mapping": {},
        "soa_column_headers": [],
        "soa_rows": [],
    }


def _empty_study_design_result() -> Dict[str, Any]:
    """Empty result for study design LLM call (protocol ID, title, phase, sample size, visits, etc.)."""
    return {
        "study_id": None,
        "protocol_title": None,
        "indication": None,
        "phase": None,
        "therapeutic_area": None,
        "sample_size": None,
        "num_visits": 0,
        "visit_names": [],
        "days_between_visits": [],
        "datasets": [],
        "dataset_visit_mapping": {},
    }


def _build_study_design_prompt(study_design_text: str, table_content: Optional[str] = None) -> str:
    """Prompt for LLM to extract protocol metadata from the first pages of the protocol (and optional table)."""
    intro = """Below is the beginning of a clinical trial protocol (first pages). It usually contains Protocol Title, Protocol Number/ID, Indication, Therapeutic Area, Phase, and sometimes study design details. Extract all metadata you can find."""
    if table_content and table_content.strip():
        body = f"""{intro}

Protocol text (first pages):
{study_design_text[:10000]}

Schedule of Activities table (raw rows) if present:
{table_content[:35000]}

From the protocol text and table above, extract and return a single JSON object with these exact keys (use null when not found):"""
    else:
        body = f"""{intro}

Protocol text (first pages):
{study_design_text[:10000]}

From the text above, extract and return a single JSON object with these exact keys (use null when not found):"""

    return body + """

1. "study_id": Protocol number or Study ID (e.g. "PROTO-001", "NCT12345"). String or null.
2. "protocol_title": Full protocol title. String or null.
3. "indication": Disease/condition under study. String or null.
4. "phase": Clinical phase (e.g. "Phase 2", "Phase III"). String or null.
5. "therapeutic_area": Therapeutic area (e.g. "Gastroenterology", "Oncology"). String or null.
6. "sample_size": Planned number of subjects (integer) or null.
7. "num_visits": Total number of visits. Integer or 0.
8. "visit_names": Ordered list of visit names (e.g. ["Screening", "Baseline", "Visit 1", ...]). Array.
9. "days_between_visits": Days between consecutive visits (e.g. [28, 28, 56]). Array of integers; empty [] if unknown.
10. "datasets": List of data collection/assessment names from the protocol. Array.
11. "dataset_visit_mapping": Object mapping each dataset name to list of visit names where collected. Object or {}.

Return only the JSON object, no markdown or explanation."""


def _parse_study_design_response(content: str) -> Dict[str, Any]:
    """Parse LLM response into study design result (study_id, title, phase, sample_size, visits, etc.)."""
    out = _empty_study_design_result()
    if not content or not isinstance(content, str):
        return out
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```\s*$", "", content)
    content = content.strip()
    m = re.search(r"\{[\s\S]*\}", content)
    if not m:
        return out
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return out
    if not isinstance(data, dict):
        return out
    if data.get("study_id") is not None and str(data["study_id"]).strip():
        out["study_id"] = str(data["study_id"]).strip()
    if data.get("protocol_title") is not None and str(data["protocol_title"]).strip():
        out["protocol_title"] = str(data["protocol_title"]).strip()
    if data.get("indication") is not None and str(data["indication"]).strip():
        out["indication"] = str(data["indication"]).strip()
    if data.get("phase") is not None and str(data["phase"]).strip():
        out["phase"] = str(data["phase"]).strip()
    if data.get("therapeutic_area") is not None and str(data["therapeutic_area"]).strip():
        out["therapeutic_area"] = str(data["therapeutic_area"]).strip()
    if data.get("sample_size") is not None and isinstance(data["sample_size"], (int, float)):
        n = int(data["sample_size"])
        if 0 <= n <= 1000000:
            out["sample_size"] = n
    if isinstance(data.get("num_visits"), (int, float)) and int(data["num_visits"]) >= 0:
        out["num_visits"] = int(data["num_visits"])
    if isinstance(data.get("visit_names"), list):
        out["visit_names"] = [str(x).strip() for x in data["visit_names"] if x]
    if isinstance(data.get("days_between_visits"), list):
        out["days_between_visits"] = [int(x) if isinstance(x, (int, float)) else 0 for x in data["days_between_visits"]]
    if isinstance(data.get("datasets"), list):
        out["datasets"] = [str(x).strip() for x in data["datasets"] if x]
    if isinstance(data.get("dataset_visit_mapping"), dict):
        mapping: Dict[str, List[str]] = {}
        for k, v in data["dataset_visit_mapping"].items():
            if isinstance(v, list):
                mapping[str(k).strip()] = [str(x).strip() for x in v if x]
            elif v is not None:
                mapping[str(k).strip()] = [str(v).strip()]
        out["dataset_visit_mapping"] = mapping
    return out


def run_chatgpt_study_design(
    study_design_text: str,
    table_content: Optional[str] = None,
    api_key: Optional[str] = None,
    model: str = "gpt-4o-mini",
    temperature: float = 0.1,
    timeout: int = 60,
) -> Dict[str, Any]:
    """
    Send Study Design section (and optional SoA table) to ChatGPT.
    Returns study_id, protocol_title, indication, phase, therapeutic_area, sample_size,
    num_visits, visit_names, days_between_visits, datasets, dataset_visit_mapping.
    """
    api_key = api_key or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        logger.debug("OPENAI_API_KEY not set, skipping ChatGPT study design")
        return _empty_study_design_result()
    text_snippet = (study_design_text or "").strip()
    if not text_snippet:
        return _empty_study_design_result()
    prompt = _build_study_design_prompt(text_snippet, (table_content or "").strip() or None)
    try:
        import openai
        client = openai.OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=4096,
            timeout=timeout,
        )
        content = (resp.choices[0].message.content or "").strip()
        result = _parse_study_design_response(content)
        # Ensure we always return a dict
        if not isinstance(result, dict):
            logger.warning("ChatGPT study design returned non-dict: %s", type(result))
            return _empty_study_design_result()
        return result
    except Exception as e:
        logger.warning("ChatGPT study design failed: %s", e)
        return _empty_study_design_result()


def _build_table_only_prompt(table_content: str) -> str:
    """Prompt that uses ONLY the table content. Asks for complete table extraction with CDASH-only filtering."""
    return f"""Extract the complete Schedule of Events (Schedule of Activities) table from the following raw table.

IMPORTANT: Only extract clinical data collection modules (CDASH-style). Exclude site-management, administrative, and logistical tasks. Do NOT include: IRT, Informed Consent, Withdrawal, Site Staff, Drug Accountability, Randomization, Site Initiation, Monitoring, Training, Regulatory, TMF, Archiving, Close-out, Protocol Deviation, or similar non-data-collection rows. Include only rows that represent actual clinical assessments, scales, scores, tests, labs, questionnaires, or other data collection.

You MUST also look for and include:
- Efficacy assessments and scores: e.g. UAS7 (Urticaria Activity Score), ISS7 (Itch Severity Score), AAS (Angioedema Activity Score), and any disease-specific or symptom scores.
- Patient diaries and eDiary / ePRO: daily or weekly diary data, symptom diaries, PRO measures.
- Safety: Vital Signs, Laboratory, ECG, Adverse Events.
If the table spans multiple pages or has separate "Efficacy" and "Safety" sections, extract from ALL sections. Include every column header (visit/timepoint) so each X or mark maps to a specific visit—do not merge or omit columns.

Raw table (each line is "Row i: cell1 | cell2 | ..."):
{table_content}

Return a single JSON object with these keys:

1. "soa_column_headers": array of ALL column headers (visit timepoints) in order, one per column. When a header spans multiple columns (e.g. "Double-blind treatment" over 12 visits), repeat that header for each column so there is one entry per column. Include every column (this protocol may have ~20 columns). Do not omit or merge columns—each X in the grid must map to a specific column index.

2. "soa_rows": array of row objects. For EACH data row that is a clinical data collection activity (procedure/assessment row), include one object with:
   - "label": the row label (assessment or procedure name from the first column).
   - "cells": array of cell contents, one per column, in the same order as soa_column_headers. Each cell is the exact content: "X", "(X)e", "(X)†", checkmark, other text, or "" (empty string). Include only clinical data collection rows; exclude site-management and administrative rows.

3. "num_visits": total number of visit columns (length of soa_column_headers). Integer.

4. "visit_names": same as soa_column_headers (ordered list of visit names). Kept for compatibility.

5. "days_between_visits": list of days between consecutive visits if inferable (e.g. [28, 28, 56]); otherwise [].

6. "datasets": list of row labels from soa_rows that are clinical data collection modules only. Exclude section headers, "Document", "SYNOPSIS", version strings, IRT, Informed Consent, Withdrawal, Site Staff, and all site-management/administrative/logistical items. Include only CDASH-style data collection (assessments, scales, tests, labs, questionnaires, etc.).

7. "dataset_visit_mapping": for each dataset, list of visit names where that row has a mark (X, checkmark, etc.) in the cell. Key = label from soa_rows, value = list of visit names from soa_column_headers for which the cell is marked.

Return only the JSON object, no markdown or explanation."""


def _build_rag_prompt(pdf_context: str, table_content: str) -> str:
    return f"""You are analyzing a clinical trial protocol (PDF text and Schedule of Activities table). Extract the Schedule of Events table.

IMPORTANT: Only extract clinical data collection modules (CDASH-style). Exclude site-management, administrative, and logistical tasks. Do NOT include: IRT, Informed Consent, Withdrawal, Site Staff, Drug Accountability, Randomization, Site Initiation, Monitoring, Training, Regulatory, TMF, Archiving, Close-out, Protocol Deviation, or similar non-data-collection rows. Include only rows that represent actual clinical assessments, scales, scores, tests, labs, questionnaires, or other data collection.

You MUST look for and include: Efficacy assessments (e.g. UAS7, ISS7, AAS, disease/symptom scores), Patient diaries / eDiary / ePRO, and Safety (Vital Signs, Lab, ECG, AE). If the table has separate "Efficacy" and "Safety" sections or spans multiple pages, extract from ALL sections. Include every column header so each X/mark maps to a specific visit—do not merge columns.

PDF excerpt:
{pdf_context}

Schedule of Activities table (raw rows and cells):
{table_content}

Return a single JSON object with these keys:

1. "soa_column_headers": ALL column headers (visit timepoints) in order, as they appear in the table.
2. "soa_rows": for each data row that is a clinical data collection activity, an object with "label" (row/assessment name) and "cells" (array of cell contents: X, checkmark, text, or "" for each column). Include only clinical data collection rows; exclude site-management and administrative rows.
3. "num_visits": number of visit columns (length of soa_column_headers).
4. "visit_names": same as soa_column_headers (ordered visit names).
5. "days_between_visits": days between consecutive visits if inferable, else [].
6. "datasets": list of assessment/procedure names (row labels) that are clinical data collection only. Exclude section headers, version strings, and all site-management/administrative/logistical items. Include only CDASH-style data collection.
7. "dataset_visit_mapping": for each dataset, list of visit names where the cell is marked (X, checkmark, etc.).

Return only the JSON object, no markdown or explanation."""


def _parse_rag_response(content: str) -> Dict[str, Any]:
    """Parse ChatGPT response into structured result. Includes complete table (soa_column_headers, soa_rows) when returned."""
    out = _empty_rag_result()
    if not content or not isinstance(content, str):
        return out
    # Strip markdown code block if present
    content = re.sub(r"^```(?:json)?\s*", "", content)
    content = re.sub(r"\s*```\s*$", "", content)
    content = content.strip()
    m = re.search(r"\{[\s\S]*\}", content)
    if not m:
        return out
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return out
    if not isinstance(data, dict):
        return out
    if isinstance(data.get("num_visits"), (int, float)):
        out["num_visits"] = int(data["num_visits"])
    if isinstance(data.get("visit_names"), list):
        out["visit_names"] = [str(x).strip() for x in data["visit_names"] if x]
    if isinstance(data.get("days_between_visits"), list):
        out["days_between_visits"] = [int(x) if isinstance(x, (int, float)) else 0 for x in data["days_between_visits"]]
    if isinstance(data.get("datasets"), list):
        out["datasets"] = [str(x).strip() for x in data["datasets"] if x]
    if isinstance(data.get("dataset_visit_mapping"), dict):
        mapping: Dict[str, List[str]] = {}
        for k, v in data["dataset_visit_mapping"].items():
            if isinstance(v, list):
                mapping[str(k).strip()] = [str(x).strip() for x in v if x]
            elif v is not None:
                mapping[str(k).strip()] = [str(v).strip()]
        out["dataset_visit_mapping"] = mapping
    # Complete table structure (no filtering)
    if isinstance(data.get("soa_column_headers"), list):
        out["soa_column_headers"] = [str(x).strip() for x in data["soa_column_headers"] if x is not None]
    if isinstance(data.get("soa_rows"), list):
        rows: List[Dict[str, Any]] = []
        for r in data["soa_rows"]:
            if not isinstance(r, dict):
                continue
            label = (r.get("label") or "").strip()
            cells = r.get("cells")
            if isinstance(cells, list):
                cells = [str(c).strip() if c is not None else "" for c in cells]
            else:
                cells = []
            rows.append({"label": label, "cells": cells})
        out["soa_rows"] = rows
    return out


def _build_cdash_reference_text(cdash_ig: Dict[str, List[Dict[str, Any]]], max_chars: int = 6000) -> str:
    """Build condensed CDASH IG reference for the prompt: domain -> variable names."""
    if not cdash_ig:
        return ""
    lines: List[str] = []
    total = 0
    for domain in sorted(cdash_ig.keys()):
        vars_list = cdash_ig.get(domain) or []
        names = [str(v.get("name", "")).strip() for v in vars_list if v and v.get("name")]
        if not names:
            continue
        line = f"{domain}: " + ", ".join(names[:40])  # cap per domain
        if len(names) > 40:
            line += f" ... (+{len(names) - 40} more)"
        if total + len(line) + 2 > max_chars:
            break
        lines.append(line)
        total += len(line) + 2
    if not lines:
        return ""
    return "CDASH IG reference (use these variable names where applicable for raw data):\n" + "\n".join(lines)


def get_dataset_names_and_variables_from_chatgpt(
    protocol_title: str,
    indication: str,
    therapeutic_area: str,
    dataset_names: List[str],
    cdash_reference: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    api_key: Optional[str] = None,
    model: str = "gpt-4o-mini",
    timeout: int = 45,
) -> List[Dict[str, Any]]:
    """
    Ask ChatGPT to determine for each form: (1) suggested dataset name (CDASH/raw style),
    (2) list of variable names for that form (CDASH-style, as in raw data).
    Uses protocol title, indication, TA as context. If cdash_reference is provided (from CDASH IG),
    the prompt includes it so the model aligns variable names with CDASH.
    Returns list of { "protocol_dataset_name", "suggested_dataset_name", "variables" }.
    """
    api_key = api_key or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or not dataset_names:
        return []
    datasets_str = "\n".join(f"  - {n}" for n in dataset_names[:80])
    cdash_block = ""
    if cdash_reference:
        cdash_block = _build_cdash_reference_text(cdash_reference) + "\n\n"
    prompt = f"""You are a CDASH/clinical data expert. Given the protocol context below, for EACH dataset (form) listed, provide:
1. suggested_dataset_name: a short name for the dataset as it would appear in raw/EDC data (e.g. DM, VS, LB, AE, QS_UAS7). Use standard CDASH/SDTM-style dataset codes where applicable.
2. variables: a list of variable names for that form, as they would appear in raw data (CDASH-style names). Prefer variable names from the CDASH IG reference below when they fit the form; add domain-specific variables as needed. Return 5–25 variables per form depending on the domain.

{cdash_block}Protocol title: {protocol_title or "Not provided"}
Indication: {indication or "Not provided"}
Therapeutic area: {therapeutic_area or "Not provided"}

Datasets (forms) from the protocol:
{datasets_str}

Return a JSON array with one object per dataset in the same order. Each object must have:
- "protocol_dataset_name": exact name from the list above
- "suggested_dataset_name": short CDASH/raw dataset name
- "variables": array of variable name strings (e.g. ["SUBJID", "VISITNUM", "VSTESTCD", "VSORRES"])

Return only the JSON array, no markdown or explanation. Example:
[{{"protocol_dataset_name": "Vital Signs", "suggested_dataset_name": "VS", "variables": ["SUBJID", "VISITNUM", "VISIT", "VSTESTCD", "VSTEST", "VSORRES", "VSSTRESN", "VSSTRESU", "VSDTC"]}}]
"""
    try:
        import openai
        client = openai.OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=4096,
            timeout=timeout,
        )
        content = (resp.choices[0].message.content or "").strip()
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```\s*$", "", content).strip()
        m = re.search(r"\[[\s\S]*\]", content)
        if not m:
            logger.warning("ChatGPT dataset/variables: no JSON array in response")
            return []
        data = json.loads(m.group(0))
        if not isinstance(data, list):
            return []
        out: List[Dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            proto_name = (item.get("protocol_dataset_name") or "").strip()
            suggested = (item.get("suggested_dataset_name") or "").strip() or proto_name
            vars_raw = item.get("variables")
            variables = [str(v).strip() for v in vars_raw if v] if isinstance(vars_raw, list) else []
            out.append({
                "protocol_dataset_name": proto_name,
                "suggested_dataset_name": suggested,
                "variables": variables,
            })
        return out
    except json.JSONDecodeError as e:
        logger.warning("ChatGPT dataset/variables JSON decode error: %s", e)
        return []
    except Exception as e:
        logger.warning("ChatGPT dataset/variables failed: %s", e)
        return []


def get_variable_metadata_for_datasets_from_chatgpt(
    indication: str,
    therapeutic_area: str,
    dataset_list: List[Dict[str, Any]],
    cdash_reference: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    api_key: Optional[str] = None,
    model: str = "gpt-4o-mini",
    timeout: int = 60,
) -> List[Dict[str, Any]]:
    """
    Ask ChatGPT to provide full variable metadata (name, label, datatype, length, format) for each
    protocol dataset. Context: indication, TA, dataset name, and mapped CDASH domain.
    Use this metadata first, then generate data from it.
    dataset_list: list of { "protocol_name", "sdtm_code" } (or protocol_name + sdtm_code keys).
    Returns list of { "protocol_dataset_name", "sdtm_code", "variable_metadata": [ { name, label, datatype, length, format } ] }.
    """
    api_key = api_key or os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or not dataset_list:
        return []
    lines = []
    for i, row in enumerate(dataset_list[:50]):
        if isinstance(row, dict):
            pn = (row.get("protocol_name") or row.get("protocol_dataset_name") or "").strip()
            code = (row.get("sdtm_code") or row.get("suggested_dataset_name") or "").strip().upper()[:2]
        else:
            pn = str(row).strip()
            code = "XX"
        if not pn:
            continue
        lines.append(f"  - Dataset: \"{pn}\" (mapped to CDASH domain: {code or 'unknown'})")
    if not lines:
        return []
    datasets_block = "\n".join(lines)
    cdash_block = ""
    if cdash_reference:
        cdash_block = _build_cdash_reference_text(cdash_reference) + "\n\n"
    prompt = f"""You are a CDASH/clinical data expert. For each dataset below, provide variable-level metadata so we can generate raw data.

Context:
- Indication: {indication or "Not provided"}
- Therapeutic area: {therapeutic_area or "Not provided"}

{cdash_block}Datasets (each is mapped to a CDASH domain as shown). For EACH dataset, return variable metadata suitable for that domain and the dataset name (e.g. for "HIV test" mapped to LB, include LBTESTCD, LBTEST, LBORRES, LBORRESU, and HIV-relevant test variables).

{datasets_block}

Return a JSON array with one object per dataset, in the same order. Each object must have:
- "protocol_dataset_name": exact dataset name from the list above
- "sdtm_code": the 2-letter CDASH domain code (e.g. LB, VS, DM)
- "variable_metadata": array of variable definitions. Each definition: "name" (variable name, e.g. SUBJID), "label" (short description), "datatype" (text, integer, float, date, datetime), "length" (number or null), "format" (e.g. date9. or null)

Use standard CDASH variable names and labels. For LB include LBTESTCD, LBTEST, LBORRES, LBORNRLO, LBORNRHI, LBORRESU, LBDTC, etc. For "HIV test" or similar, ensure variables and labels reflect that assessment (e.g. HIV antibody, viral load). Return 8–25 variables per dataset.

Return only the JSON array, no markdown. Example:
[{{"protocol_dataset_name": "HIV test", "sdtm_code": "LB", "variable_metadata": [{{"name": "STUDYID", "label": "Study Identifier", "datatype": "text", "length": 20, "format": null}}, {{"name": "LBTESTCD", "label": "Lab Test Code", "datatype": "text", "length": 8, "format": null}}]}}]
"""
    try:
        import openai
        client = openai.OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=4096,
            timeout=timeout,
        )
        content = (resp.choices[0].message.content or "").strip()
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```\s*$", "", content).strip()
        m = re.search(r"\[[\s\S]*\]", content)
        if not m:
            logger.warning("ChatGPT variable metadata: no JSON array in response")
            return []
        data = json.loads(m.group(0))
        if not isinstance(data, list):
            return []
        out: List[Dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            proto_name = (item.get("protocol_dataset_name") or "").strip()
            code = (item.get("sdtm_code") or "").strip().upper()[:2]
            vars_list = item.get("variable_metadata")
            if not isinstance(vars_list, list):
                vars_list = []
            meta = []
            for v in vars_list:
                if not isinstance(v, dict) or not v.get("name"):
                    continue
                meta.append({
                    "name": str(v.get("name", "")).strip(),
                    "label": str(v.get("label") or v.get("name", "")).strip()[:256],
                    "datatype": str(v.get("datatype") or "text").strip().lower()[:32],
                    "length": v.get("length") if isinstance(v.get("length"), (int, float)) else None,
                    "format": str(v.get("format")).strip()[:64] if v.get("format") is not None else None,
                })
            if proto_name:
                out.append({"protocol_dataset_name": proto_name, "sdtm_code": code, "variable_metadata": meta})
        return out
    except json.JSONDecodeError as e:
        logger.warning("ChatGPT variable metadata JSON decode error: %s", e)
        return []
    except Exception as e:
        logger.warning("ChatGPT variable metadata failed: %s", e)
        return []
