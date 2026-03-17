"""
Protocol PDF Extractor — Extract structured fields from clinical protocol PDFs.

Returns a single JSON object with: study_id, protocol_title, therapeutic_area,
indication, eligibility_criteria (inclusion/exclusion), visits, num_visits,
visits_structure_summary. Each field includes value, confidence (0-1), and evidence (page + excerpt).

DO NOT GUESS. Return null with confidence 0 when not found reliably.
"""

from __future__ import annotations

import os
import re
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# Silence pdfminer/pdfplumber DEBUG (getobj, Page, next token) so parsing is faster and logs are clean
for _pdf_log in ("pdfminer", "pdfminer.parser", "pdfminer.pdfparser", "pdfminer.pdfpage",
                 "pdfminer.pdfdocument", "pdfplumber", "pdfdocument"):
    logging.getLogger(_pdf_log).setLevel(logging.WARNING)

# Page limits removed so full protocol is read (title/metadata can appear anywhere).
# Optional env overrides: PROTOCOL_MAX_PAGES (e.g. 200) to cap extraction; leave unset for no limit.
METADATA_MAX_PAGES = 10   # legacy default when PROTOCOL_MAX_PAGES not used
VISIT_PHASE_MAX_PAGES = 70  # legacy default
def _get_table_scan_max_pages() -> int:
    """Max pages to scan for tables (SoA can span many pages; Efficacy/Diary may be on later pages)."""
    try:
        return max(50, min(200, int(os.getenv("TABLE_SCAN_MAX_PAGES", "120"))))
    except ValueError:
        return 120


# Continuation tables (no visit header): skip first row if it matches these (configurable via env)
def _soa_continuation_header_words() -> set:
    raw = os.getenv("SOA_CONTINUATION_HEADER_WORDS", "activity,assessment,procedure,schedule,task")
    return {w.strip().lower() for w in raw.split(",") if w.strip()}

# ---------------------------------------------------------------------------
# Step 1 — Extract text per page (pdfplumber preferred, PyPDF2 fallback)
# ---------------------------------------------------------------------------

def _extract_pages(pdf_path: str, max_pages: int = 100) -> List[Dict[str, Any]]:
    """Extract text per page. Returns [{"page": 1, "text": "..."}, ...]. All evidence must come from this."""
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    pages: List[Dict[str, Any]] = []
    try:
        import pdfplumber
        with pdfplumber.open(pdf_path) as pdf:
            n = min(len(pdf.pages), max_pages)
            for i in range(n):
                p = pdf.pages[i]
                text = p.extract_text()
                pages.append({"page": i + 1, "text": text or ""})
    except ImportError:
        try:
            import PyPDF2
            with open(pdf_path, "rb") as f:
                reader = PyPDF2.PdfReader(f)
                n = min(len(reader.pages), max_pages)
                for i in range(n):
                    text = reader.pages[i].extract_text()
                    pages.append({"page": i + 1, "text": text or ""})
        except Exception as e:
            msg = str(e).lower()
            if "eof" in msg or "marker" in msg:
                raise RuntimeError("PDF file may be corrupted, truncated, or not a valid PDF. Please upload a valid PDF file.") from e
            raise RuntimeError(f"PDF text extraction failed: {e}") from e
    except Exception as e:
        msg = str(e).lower()
        if "eof" in msg or "marker" in msg:
            raise RuntimeError("PDF file may be corrupted, truncated, or not a valid PDF. Please upload a valid PDF file.") from e
        raise RuntimeError(f"PDF text extraction failed: {e}") from e

    return pages


def _get_pdf_page_count(pdf_path: str) -> int:
    """Return number of pages in the PDF. Used to read full protocol (no artificial limit)."""
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return 0
    try:
        import pdfplumber
        with pdfplumber.open(pdf_path) as pdf:
            return len(pdf.pages)
    except ImportError:
        try:
            import PyPDF2
            with open(pdf_path, "rb") as f:
                reader = PyPDF2.PdfReader(f)
                return len(reader.pages)
        except Exception:
            return 0
    except Exception:
        return 0


def _extract_pages_and_tables_pdfplumber(
    pdf_path: str,
    max_pages: int = 100,
    max_pages_for_tables: Optional[int] = None,
) -> Tuple[Optional[List[Dict[str, Any]]], List[Tuple[int, Any]]]:
    """Fast path: one PDF open with pdfplumber, get text + tables. Returns (pages, tables) or (None, []) on failure.
    Table extraction runs only on the first max_pages_for_tables pages (default 30) to keep table content fast."""
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return None, []
    try:
        import pdfplumber
        import pandas as pd
    except ImportError:
        return None, []
    if max_pages_for_tables is None:
        max_pages_for_tables = min(_get_camelot_max_pages(), max_pages)
    pages: List[Dict[str, Any]] = []
    tables_out: List[Tuple[int, Any]] = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            n = min(len(pdf.pages), max_pages)
            for i in range(n):
                p = pdf.pages[i]
                page_num = i + 1
                text = p.extract_text()
                pages.append({"page": page_num, "text": text or ""})
                # Fast table extraction only on first N pages to keep it fast
                if page_num <= max_pages_for_tables:
                    raw_tables = p.extract_tables()
                    if raw_tables:
                        for raw in raw_tables:
                            if not raw or len(raw) < 2:
                                continue
                            try:
                                df = pd.DataFrame(raw)
                                if df is not None and not df.empty:
                                    tables_out.append((page_num, df))
                            except Exception:
                                continue
        return pages, tables_out
    except Exception as e:
        logger.debug("pdfplumber pages+tables failed: %s", e)
        return None, []


def _extract_metadata_pages_only(pdf_path: str, max_pages: int = METADATA_MAX_PAGES) -> List[Dict[str, Any]]:
    """Extract text only from first max_pages (default 10) for title, study ID, TA, indication. Fast."""
    return _extract_pages(pdf_path, max_pages=max_pages)


def _extract_tables_pdfplumber_only(
    pdf_path: str, max_pages: Optional[int] = None
) -> List[Tuple[int, Any]]:
    """Extract tables from first max_pages only using pdfplumber. No Camelot. Returns (page_num, df) list."""
    if max_pages is None:
        max_pages = _get_table_scan_max_pages()
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return []
    try:
        import pdfplumber
        import pandas as pd
    except ImportError:
        return []
    out: List[Tuple[int, Any]] = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            n = min(len(pdf.pages), max_pages)
            for i in range(n):
                p = pdf.pages[i]
                page_num = i + 1
                for raw in (p.extract_tables() or []):
                    if not raw or len(raw) < 2:
                        continue
                    try:
                        df = pd.DataFrame(raw)
                        if df is not None and not df.empty:
                            out.append((page_num, df))
                    except Exception:
                        continue
        return out
    except Exception as e:
        logger.debug("pdfplumber tables-only failed: %s", e)
        return []


def _raw_table_to_rows(raw: List[List[Optional[str]]], max_rows: int = 500, max_cols: int = 80) -> List[List[str]]:
    """Convert pdfplumber raw table (list of rows of cells) to list of rows of strings. Preserves structure."""
    if not raw:
        return []
    rows: List[List[str]] = []
    for r in raw[:max_rows]:
        if not isinstance(r, (list, tuple)):
            continue
        cells = []
        for c in range(min(len(r), max_cols)):
            val = r[c] if c < len(r) else ""
            if val is None or (isinstance(val, float) and val != val):
                cells.append("")
            else:
                cells.append(str(val).strip())
        rows.append(cells)
    return rows


def _extract_form_tables_structured(
    pdf_path: str, max_pages: int = 25, page_text_map: Optional[Dict[int, str]] = None
) -> List[Dict[str, Any]]:
    """Extract CRF/form-style tables with structure preserved (row labels + columns) for UI/display.
    Returns list of { 'page': int, 'rows': [[cell, ...], ...] }. Uses default and, on form-like pages, line-based strategy."""
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return []
    try:
        import pdfplumber
    except ImportError:
        return []
    page_text_map = page_text_map or {}
    out: List[Dict[str, Any]] = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            n = min(len(pdf.pages), max_pages)
            for i in range(n):
                page_num = i + 1
                p = pdf.pages[i]
                text = page_text_map.get(page_num, "") or (p.extract_text() or "")
                form_like = "FORM VERSION" in text or "PROTOCOL TITLE" in text.upper() or "Form Version" in text
                tables_this_page: List[List[List[str]]] = []
                seen: Set[Tuple[tuple, ...]] = set()
                for raw in (p.extract_tables() or []):
                    if not raw or len(raw) < 2:
                        continue
                    rows = _raw_table_to_rows(raw)
                    if not rows:
                        continue
                    key = tuple(tuple(r) for r in rows[: min(3, len(rows))])
                    if key in seen:
                        continue
                    seen.add(key)
                    tables_this_page.append(rows)
                if form_like:
                    try:
                        line_tables = p.extract_tables(table_settings={
                            "vertical_strategy": "lines",
                            "horizontal_strategy": "lines",
                        })
                        if line_tables:
                            for raw in line_tables:
                                if not raw or len(raw) < 2:
                                    continue
                                rows = _raw_table_to_rows(raw)
                                if not rows:
                                    continue
                                key = tuple(tuple(r) for r in rows[: min(3, len(rows))])
                                if key not in seen:
                                    seen.add(key)
                                    tables_this_page.append(rows)
                    except Exception:
                        pass
                for rows in tables_this_page:
                    out.append({"page": page_num, "rows": rows})
        return out
    except Exception as e:
        logger.debug("form tables extraction failed: %s", e)
        return []


def _full_text(pages: List[Dict[str, Any]]) -> str:
    return "\n\n".join(p.get("text", "") for p in pages)


# Max chars for Study Design section sent to LLM (protocol ID, title, phase, sample size, visits, etc.)
STUDY_DESIGN_CONTEXT_CHARS = int(os.getenv("STUDY_DESIGN_CONTEXT_CHARS", "12000"))


def _extract_study_design_section(pages: List[Dict[str, Any]], max_chars: int = STUDY_DESIGN_CONTEXT_CHARS) -> str:
    """
    Extract the "Study Design" (or "Design") section from protocol pages.
    Section runs from the heading until the next major section (Eligibility, Endpoints, etc.).
    Used as context for LLM to extract protocol_id, title, indication, phase, sample_size, num_visits, visit days.
    """
    if not pages:
        return ""
    full = _full_text(pages)
    # Start after "Study Design" or "Design" or "Study design"
    start_m = re.search(
        r"(?:\n|^)\s*(?:\d+\.\s*)?(?:Study\s+Design|Design\s+of\s+the\s+Study|Design)\s*:?\s*\n",
        full,
        re.IGNORECASE,
    )
    if not start_m:
        # Fallback: use first N chars (often contains protocol summary with ID, title, phase)
        return full[:max_chars].strip()
    start = start_m.end()
    # End at next major section
    end_pat = re.compile(
        r"\n\s*(?:\d+\.\s*)?(?:Eligibility|Inclusion|Exclusion|Endpoints?|Objectives?|References|Statistical\s+Methods|Investigational|Appendix)\s*:?\s*(?:\n|$)",
        re.IGNORECASE,
    )
    end_m = end_pat.search(full[start:])
    if end_m:
        section = full[start : start + end_m.start()]
    else:
        section = full[start:]
    section = re.sub(r"\n{3,}", "\n\n", section).strip()
    return section[:max_chars] if section else full[:max_chars].strip()


def _evidence(page_num: int, excerpt: str, max_excerpt_len: int = 300) -> Dict[str, Any]:
    excerpt = (excerpt or "").strip()
    if len(excerpt) > max_excerpt_len:
        excerpt = excerpt[:max_excerpt_len] + "..."
    return {"page": page_num, "excerpt": excerpt}


# ---------------------------------------------------------------------------
# Step 2 — Deterministic metadata extraction (regex/heuristics)
# ---------------------------------------------------------------------------

def _field(value: Any, confidence: float, evidence: Dict[str, Any]) -> Dict[str, Any]:
    return {"value": value, "confidence": round(confidence, 2), "evidence": evidence}


def _null_field(reason: str = "not_found") -> Dict[str, Any]:
    return {"value": None, "confidence": 0.0, "evidence": {"page": None, "excerpt": reason}}


def _extract_study_id(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    text = _full_text(pages)
    patterns = [
        (r"Protocol\s+(?:Number|No\.?|ID|#)\s*:?\s*([A-Z0-9\-_/]+)", 0.9),
        (r"Study\s+(?:ID|Number|#)\s*:?\s*([A-Z0-9\-_/]+)", 0.9),
        (r"Protocol\s+ID\s*:?\s*([A-Z0-9\-_/]+)", 0.9),
        (r"([A-Z]{2,5}[-_][0-9]{3,}[-_]?[0-9]{0,4})", 0.75),
    ]
    for pattern, conf in patterns:
        for p in pages:
            m = re.search(pattern, p["text"], re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                if 4 <= len(val) <= 30 and re.search(r"[A-Za-z]", val) and re.search(r"[0-9]", val):
                    return _field(val, conf, _evidence(p["page"], m.group(0)))
    return _null_field()


# Search first N pages for title (protocols usually have title in first 10 pages)
def _get_title_search_pages() -> int:
    try:
        return max(5, min(30, int(os.getenv("METADATA_MAX_PAGES", str(METADATA_MAX_PAGES)))))
    except ValueError:
        return METADATA_MAX_PAGES


# Max length for extracted protocol title (allow long titles; CRF forms often have full title on multiple lines)
_TITLE_MAX_LEN = 1200


# Section headers that mark end of title (line starting with one of these stops title collection).
# Do not include "Therapeutic Area" — it can be part of the title text (e.g. "Study in Therapeutic Area X").
_TITLE_SECTION_STOP = re.compile(
    r"^(?:Protocol\s+(?:Number|No\.?|ID|#)|Study\s+(?:ID|Number|#)|Indication\s*:?|FORM\s+VERSION|Form\s+Version|Amendment\s)",
    re.IGNORECASE,
)
_TITLE_MIN_LEN = 15


def _extract_protocol_title(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    # Search first N pages for Protocol/Study Title or "A Phase ... Study ..."
    search_pages = pages[:min(len(pages), _get_title_search_pages())]
    text = "\n".join(p.get("text", "") or "" for p in search_pages)

    # 1) Multi-line first: "PROTOCOL TITLE:" or "Protocol Title:" then title on same line and/or next lines (best for CRF/full titles)
    for p in search_pages:
        lines = p.get("text", "").splitlines()
        for i, line in enumerate(lines):
            line_stripped = line.strip()
            if not re.search(r"^(?:Protocol|Study|Trial|Full)\s+Title\s*:?\s*", line_stripped, re.I):
                continue
            same_line = re.sub(r"^(?:Protocol|Study|Trial|Full)\s+Title\s*:?\s*", "", line_stripped, flags=re.I).strip()
            parts = [same_line] if same_line else []
            for j in range(i + 1, min(i + 8, len(lines))):
                next_line = lines[j].strip()
                if not next_line:
                    continue
                if _TITLE_SECTION_STOP.match(next_line):
                    break
                if len(next_line) < 25 and re.match(r"^[\d.]+\s*$|^Version\s|^Date\s|^Page\s", next_line, re.I):
                    break
                parts.append(next_line)
            title = " ".join(x for x in parts if x)
            title = re.sub(r"\s+", " ", title).strip()
            if _TITLE_MIN_LEN <= len(title) <= _TITLE_MAX_LEN:
                return _field(title, 0.9, _evidence(p["page"], title[:400]))

    # 2) Single-line regex: stop only at clear section labels (not "Therapeutic Area" or "Background" mid-sentence)
    section_stop = r"\s+(?:Protocol\s+(?:Number|No\.?|ID|#)|Study\s+(?:ID|Number|#)|Indication\s*:|FORM\s+VERSION|Form\s+Version|Amendment\s)(?:\s|$)"
    text_norm = re.sub(r"\s+", " ", text)
    patterns = [
        (rf"(?:Protocol|Study|Trial|Full)\s+Title\s*:?\s*(.+?)(?={section_stop}|$)", 0.9),
        (rf"Title\s*:?\s*(.+?)(?={section_stop}|$)", 0.85),
        (r"(A\s+Phase\s+[IVXII0-9/\s]+,?\s+Randomized,?\s+Double[- ]?[Bb]lind,?\s+Placebo[- ]?[Cc]ontrolled\s+Study\s+to\s+.+?)(?:\s*\.|$)", 0.85),
        (r"(A\s+Phase\s+[IVXII0-9/\s]+\s+(?:Randomized\s+)?(?:Double[- ]?[Bb]lind\s+)?(?:Placebo[- ]?[Cc]ontrolled\s+)?Study\s+to\s+.+?)(?:\s*\.|$)", 0.8),
        (r"(A\s+Phase\s+[IVXII0-9/\s]+\s+.+?)(?:\s*\.|$)", 0.75),
        (r"((?:A\s+)?Phase\s+[IVXII0-9/\s]+\s+(?:study|trial)\s+.+?)(?:\s*\.|$)", 0.7),
    ]
    for pattern, conf in patterns:
        m = re.search(pattern, text_norm, re.IGNORECASE | re.DOTALL)
        if m:
            title = m.group(1).strip()
            title = re.sub(r"\s+", " ", title)
            if _TITLE_MIN_LEN <= len(title) <= _TITLE_MAX_LEN:
                page = search_pages[0]["page"] if search_pages else 1
                return _field(title, conf, _evidence(page, title[:400]))

    # 3) Label alone on one line; title on following line(s)
    for p in search_pages:
        lines = p.get("text", "").splitlines()
        for i, line in enumerate(lines):
            if not re.search(r"^(?:Protocol|Study|Trial|Full)\s+Title\s*:?\s*$", line.strip(), re.I):
                continue
            for j in range(i + 1, min(i + 6, len(lines))):
                next_line = re.sub(r"\s+", " ", lines[j]).strip()
                if _TITLE_MIN_LEN <= len(next_line) <= _TITLE_MAX_LEN and not _TITLE_SECTION_STOP.match(next_line):
                    if "Phase" in next_line or "Study" in next_line or "trial" in next_line.lower() or len(next_line) > 35:
                        return _field(next_line, 0.85, _evidence(p["page"], next_line[:400]))
    # 4) Any long line that looks like a phase study title
    for p in search_pages:
        for line in p.get("text", "").splitlines():
            line = re.sub(r"\s+", " ", line).strip()
            if 25 <= len(line) <= _TITLE_MAX_LEN and re.search(r"^\s*(A\s+)?Phase\s+[IVXII0-9]", line, re.I) and (re.search(r"\bStudy\b|\btrial\b", line, re.I) or "patients" in line.lower() or "evaluate" in line.lower()):
                return _field(line, 0.65, _evidence(p["page"], line[:400]))
    return _null_field()


def _extract_phase_from_text(text: Optional[str]) -> Optional[str]:
    """
    Extract clinical trial phase from title or any text (e.g. 'Phase II', 'Phase 2', 'Phase IIIa').
    Returns normalized string like 'Phase II' or 'Phase 2', or None if not found.
    """
    if not text or not text.strip():
        return None
    text = re.sub(r"\s+", " ", text.strip())
    # Roman numerals: Phase I, II, III, IV, V, VI; or Phase 1, 2, 3, 4; optional suffix like a, b, /II
    m = re.search(
        r"\bPhase\s+(I{1,3}|IV|V|VI|1|2|3|4)(?:\s*[a-d]|\s*/\s*[IVX0-9]+)?\b",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    phase_num = m.group(1).upper()
    # Normalize Roman to digit for consistency, or keep Roman
    roman_to_digit = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5", "VI": "6"}
    if phase_num in roman_to_digit:
        return "Phase " + roman_to_digit[phase_num]
    if phase_num in ("1", "2", "3", "4", "5", "6"):
        return "Phase " + phase_num
    return "Phase " + phase_num


def _extract_indication_from_title(title: Optional[str]) -> Optional[str]:
    """
    Derive indication from protocol title when Indication: label is not found.
    Titles often contain "in Patients with X", "in X", "to evaluate Y in X", "Patients with X".
    Returns a short indication string or None.
    """
    if not title or not title.strip():
        return None
    t = re.sub(r"\s+", " ", title.strip())
    # "in Patients with Moderate to Severe Ulcerative Colitis" or "in patients with Crohn's disease"
    m = re.search(r"\bin\s+patients?\s+with\s+([^.]+?)(?:\s+aged|\s+who|\s+\(|\s*\.|$)", t, re.IGNORECASE)
    if m:
        val = m.group(1).strip()
        if 3 <= len(val) <= 120:
            return re.sub(r"\s+", " ", val)
    # "in Moderate to Severe Ulcerative Colitis" or "in ulcerative colitis"
    m = re.search(r"\bin\s+([A-Za-z][^.]+?)(?:\s+aged|\s+who|\s+\([^)]*\)\s*\.|$)", t, re.IGNORECASE)
    if m:
        val = m.group(1).strip()
        if 3 <= len(val) <= 100 and not val.lower().startswith(("the ", "a ")):
            return re.sub(r"\s+", " ", val)
    # "to evaluate X in Moderate to Severe Crohn's Disease"
    m = re.search(r"\bin\s+([A-Za-z][^.(]+?)(?:\s*\.|$)", t)
    if m:
        val = m.group(1).strip()
        if 5 <= len(val) <= 100 and re.search(r"\b(disease|colitis|arthritis|syndrome|disorder|cancer)\b", val, re.I):
            return re.sub(r"\s+", " ", val)
    # "Patients with X" at end or before period
    m = re.search(r"patients?\s+with\s+([^.]+?)(?:\s*\.|$)", t, re.IGNORECASE)
    if m:
        val = m.group(1).strip()
        if 3 <= len(val) <= 100:
            return re.sub(r"\s+", " ", val)
    return None


def _extract_therapeutic_area(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    # Therapeutic Area (TA) or similar; allow longer value e.g. "Gastroenterology / Inflammatory Bowel Disease (IBD)"
    labels = [
        (r"Therapeutic\s+Area\s*(?:\(TA\))?\s*:?\s*([^\n]+?)(?=\n\n|\n[A-Z]|\nIndication|$)", 0.9),
        (r"Therapeutic\s+Area\s*:?\s*([^\n]+)", 0.9),
        (r"Indication\s*:?\s*([^\n]+)", 0.7),
        (r"Disease\s*:?\s*([^\n]+)", 0.7),
        (r"Condition\s*:?\s*([^\n]+)", 0.6),
    ]
    for pattern, conf in labels:
        for p in pages:
            m = re.search(pattern, p["text"], re.IGNORECASE)
            if m:
                val = re.sub(r"\s+", " ", m.group(1).strip())
                if 2 <= len(val) <= 120:
                    return _field(val, conf, _evidence(p["page"], m.group(0)[:300]))
    # Indentation fallback: value on next line(s) after "Therapeutic Area" or "Indication"
    for p in pages:
        lines = p.get("text", "").splitlines()
        for i, line in enumerate(lines):
            if re.search(r"^(?:Therapeutic\s+Area|Indication|Disease|Condition)\s*:?\s*$", line.strip(), re.I):
                for j in range(i + 1, min(i + 4, len(lines))):
                    next_line = lines[j]
                    # Indented: starts with 2+ spaces or tab
                    if re.match(r"^[\s\t]{2,}.+", next_line):
                        val = re.sub(r"\s+", " ", next_line.strip())
                        if 2 <= len(val) <= 120:
                            return _field(val, 0.75, _evidence(p["page"], next_line[:200]))
                    # Non-empty next line (no colon, looks like a value)
                    stripped = next_line.strip()
                    if stripped and ":" not in stripped[:20] and 2 <= len(stripped) <= 120:
                        return _field(re.sub(r"\s+", " ", stripped), 0.7, _evidence(p["page"], next_line[:200]))
    return _null_field()


def _extract_indication(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    for p in pages:
        for label in ["Indication", "Disease", "Condition", "Medical Condition"]:
            m = re.search(re.escape(label) + r"\s*:?\s*([^\n]+)", p["text"], re.IGNORECASE)
            if m:
                val = m.group(1).strip()
                val = re.sub(r"\s+", " ", val)  # normalize spaces (fix "C olitis" -> "Colitis")
                if 3 <= len(val) <= 150:
                    return _field(val, 0.85, _evidence(p["page"], m.group(0)))
    # Indentation fallback: value on next line after "Indication" / "Disease" etc.
    for p in pages:
        lines = p.get("text", "").splitlines()
        for i, line in enumerate(lines):
            if re.search(r"^(?:Indication|Disease|Condition|Medical\s+Condition)\s*:?\s*$", line.strip(), re.I):
                for j in range(i + 1, min(i + 4, len(lines))):
                    next_line = lines[j]
                    if re.match(r"^[\s\t]{2,}.+", next_line):
                        val = re.sub(r"\s+", " ", next_line.strip())
                        if 3 <= len(val) <= 150:
                            return _field(val, 0.75, _evidence(p["page"], next_line[:200]))
                    stripped = next_line.strip()
                    if stripped and ":" not in stripped[:25] and 3 <= len(stripped) <= 150:
                        return _field(re.sub(r"\s+", " ", stripped), 0.7, _evidence(p["page"], next_line[:200]))
    return _null_field()


def _is_criterion_line(line: str, allow_shorter: bool = False) -> bool:
    """Filter out intro sentences, instructions, and section headers; keep real criteria.
    If allow_shorter=True (for indented lines), accept lines >= 10 chars."""
    line = line.strip()
    min_len = 10 if allow_shorter else 15
    if len(line) < min_len or len(line) > 250:
        return False
    # Skip lines that are clearly not criteria
    skip_starts = (
        "a subject will be", "the subject will", "the patient will", "subjects will be",
        "only if all of the following", "all of the following criteria", "criteria apply",
        "update the", "update ", "edit ", "see ", "refer to ", "the following criteria",
        "key inclusion", "key exclusion", "inclusion criteria", "exclusion criteria",
    )
    line_lower = line.lower()
    if any(line_lower.startswith(s) for s in skip_starts):
        return False
    if re.match(r"^(update|edit|see|refer)\s", line_lower):
        return False
    # Prefer lines that look like criteria: start with bullet/number or contain typical criterion phrasing
    if re.match(r"^\s*[-*•]\s+", line) or re.match(r"^\s*\d+[.)]\s+", line):
        return True
    if re.search(r"\b(age|years|confirmed|score|therapy|contraception|consent|pregnant|history|disease)\b", line_lower):
        return True
    return True  # allow other medium-length lines as criteria


def _collect_criteria_from_block(block: str, cap: int = 25) -> List[str]:
    """Extract criteria from a block: bullets, numbered, indented lines, then any valid line."""
    collected: List[str] = []
    bullet = re.compile(r"^\s*[-*•]\s+(.+)$", re.MULTILINE)
    numbered = re.compile(r"^\s*\d+[.)]\s+(.+)$", re.MULTILINE)
    for m in bullet.finditer(block):
        line = m.group(1).strip()
        if _is_criterion_line(line) and line not in collected:
            collected.append(line)
    for m in numbered.finditer(block):
        line = m.group(1).strip()
        if _is_criterion_line(line) and line not in collected:
            collected.append(line)
    # Indentation-based: lines that start with 2+ spaces or tab (content under section)
    for ln in block.splitlines():
        stripped = ln.strip()
        if not stripped:
            continue
        if re.match(r"^[\s\t]{2,}.+", ln) and _is_criterion_line(stripped, allow_shorter=True) and stripped not in collected:
            collected.append(stripped)
    if not collected:
        for ln in block.splitlines():
            ln = ln.strip()
            if _is_criterion_line(ln) and ln not in collected:
                collected.append(ln)
    return collected[:cap]

def _extract_eligibility_criteria(pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    inclusion: List[str] = []
    exclusion: List[str] = []
    inc_page = exc_page = None
    inc_excerpt = exc_excerpt = ""

    for pg in pages:
        t = pg["text"]
        page_num = pg["page"]

        # Inclusion: section from "Inclusion Criteria" until "Exclusion Criteria"
        inc_m = re.search(r"Inclusion\s+Criteria\s*:?\s*(.+?)(?=Exclusion\s+Criteria|$)", t, re.IGNORECASE | re.DOTALL)
        if inc_m:
            block = inc_m.group(1)
            inc_page = page_num
            inc_excerpt = block[:500]
            for line in _collect_criteria_from_block(block, cap=25):
                if line not in inclusion:
                    inclusion.append(line)
            inclusion = inclusion[:25]

        # Exclusion: section from "Exclusion Criteria" until next major section
        exc_m = re.search(r"Exclusion\s+Criteria\s*:?\s*(.+?)(?=Inclusion\s+Criteria|\n\s*\d+\.\s+[A-Z]|Study\s+Design|References|$)", t, re.IGNORECASE | re.DOTALL)
        if exc_m:
            block = exc_m.group(1)
            exc_page = page_num
            exc_excerpt = block[:500]
            for line in _collect_criteria_from_block(block, cap=30):
                if line not in exclusion:
                    exclusion.append(line)
            exclusion = exclusion[:30]

    result: Dict[str, Any] = {
        "inclusion": _field(inclusion if inclusion else None, 0.9 if inclusion else 0.0, _evidence(inc_page or 0, inc_excerpt)),
        "exclusion": _field(exclusion if exclusion else None, 0.9 if exclusion else 0.0, _evidence(exc_page or 0, exc_excerpt)),
    }
    return result


def _parse_eligibility_age_and_gender(extracted: Dict[str, Any]) -> Dict[str, Any]:
    """
    Parse age range (age_min, age_max) and gender from protocol eligibility criteria text.
    Returns dict with age_min (int or None), age_max (int or None), gender ("Male"|"Female"|"Both" or None).
    Only fall back to defaults when nothing is found in the protocol text.
    """
    def v(f: Any) -> Any:
        return f.get("value") if isinstance(f, dict) else f

    elig = extracted.get("eligibility_criteria") or {}
    inc = elig.get("inclusion") or {}
    exc = elig.get("exclusion") or {}
    inclusion_list = v(inc) if isinstance(v(inc), list) else []
    exclusion_list = v(exc) if isinstance(v(exc), list) else []
    lines = []
    for item in (inclusion_list or []) + (exclusion_list or []):
        if isinstance(item, str):
            lines.append(item)
        elif isinstance(item, list):
            lines.extend(str(x) for x in item)
    text = " ".join(lines).lower()
    if not text.strip():
        return {"age_min": None, "age_max": None, "gender": None}

    age_min: Optional[int] = None
    age_max: Optional[int] = None
    gender: Optional[str] = None

    # Age: "18 to 75 years", "18-75 years", "between 18 and 75", "ages 21 to 65", "≥18", "≤75"
    age_range_pats = [
        (r"(\d+)\s*to\s*(\d+)\s*(?:years?|y\.?o\.?|yrs?\.?|of age)?", lambda m: (int(m.group(1)), int(m.group(2)))),
        (r"(\d+)\s*[-–—]\s*(\d+)\s*(?:years?|y\.?o\.?|yrs?\.?|of age)?", lambda m: (int(m.group(1)), int(m.group(2)))),
        (r"between\s*(\d+)\s*and\s*(\d+)\s*(?:years?|y\.?o\.?|yrs?\.?)?", lambda m: (int(m.group(1)), int(m.group(2)))),
        (r"ages?\s*(\d+)\s*to\s*(\d+)", lambda m: (int(m.group(1)), int(m.group(2)))),
        (r"(\d+)\s*and\s*(\d+)\s*years?", lambda m: (int(m.group(1)), int(m.group(2))) if int(m.group(1)) <= int(m.group(2)) else (int(m.group(2)), int(m.group(1)))),
    ]
    for pat, getter in age_range_pats:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                a, b = getter(m) if callable(getter) else (int(m.group(1)), int(m.group(2)))
                if 0 <= a <= 120 and 0 <= b <= 120:
                    age_min = min(a, b)
                    age_max = max(a, b)
                    break
            except (ValueError, IndexError):
                pass

    if age_min is None or age_max is None:
        # Single bound: "≥18 years", "18 or older", "≤75 years", "75 or younger"
        m_min = re.search(r"(?:≥|>=|at least)\s*(\d+)\s*(?:years?|y\.?o\.?|yrs?\.?)?|(\d+)\s*or\s*older", text, re.IGNORECASE)
        if m_min:
            g = m_min.group(1) or m_min.group(2)
            if g and 0 <= int(g) <= 120:
                age_min = int(g)
        m_max = re.search(r"(?:≤|<=|no more than)\s*(\d+)\s*(?:years?|y\.?o\.?|yrs?\.?)?|(\d+)\s*or\s*younger", text, re.IGNORECASE)
        if m_max:
            g = m_max.group(1) or m_max.group(2)
            if g and 0 <= int(g) <= 120:
                age_max = int(g)

    # Gender: "male only", "female only", "women only", "both sexes"
    if re.search(r"\bmale\s+only\b|\bmales\s+only\b|\bmen\s+only\b", text):
        gender = "Male"
    elif re.search(r"\bfemale\s+only\b|\bfemales\s+only\b|\bwomen\s+only\b", text):
        gender = "Female"
    elif re.search(r"\bboth\s+sexes\b|\bmales\s+and\s+females\b|\bmale\s+and\s+female\b|\bmen\s+and\s+women\b", text):
        gender = "Both"

    return {"age_min": age_min, "age_max": age_max, "gender": gender}


# ---------------------------------------------------------------------------
# Step 2b — Dataset names from Schedule of Activities (PIT-style table extraction)
# ---------------------------------------------------------------------------

# Table extraction flow (aligned with PIT-style):
# - Camelot: detects table structure (lines/cells). One call per flavor with page range; still slow for many pages.
# - Period: keyword "period" in rows. Visit: "visit"/"visits"/"v" in first column. Dataset names: first column below visit row.
# - Superscript: we strip <s>...</s> from cells. We do NOT use symbol detection (., x, ●) or RAG; that keeps parsing faster.
# Cap pages so parse finishes in ~1–3 min. Set CAMELOT_MAX_PAGES (e.g. 60) to process more pages (slower).
def _get_camelot_max_pages() -> int:
    try:
        n = int(os.getenv("CAMELOT_MAX_PAGES", "30"))
        return max(10, min(n, 200))
    except ValueError:
        return 30


_CAMELOT_MAX_PAGES = 100


def _extract_datasets_from_image_with_gpt(img_bytes: bytes, page_num: int) -> Optional[Dict[str, Any]]:
    """Use GPT-4 Vision API to extract datasets from an image if it's a Schedule of Activities table.
    Returns dict with 'datasets' (list) and 'dataset_visit_mapping' (dict) or None if not SoA or GPT unavailable."""
    try:
        from openai import OpenAI
        import base64
    except ImportError:
        return None
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        client = OpenAI(api_key=api_key)
        # Encode image to base64
        img_base64 = base64.b64encode(img_bytes).decode('utf-8')
        
        response = client.chat.completions.create(
            model="gpt-4o",  # GPT-4 Vision model
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": """Analyze this image. If it contains a Schedule of Activities (SoA) or Schedule of Events table from a clinical trial protocol, extract:

1. List of dataset/assessment names (e.g., "Qualitative PCR", "Vital Signs", "Physical Exam", "Laboratory", "Adverse Events")
2. For each dataset, which visits/timepoints it is performed at (from X marks or checkmarks in the table)

Return JSON only:
{
  "is_soa_table": true/false,
  "datasets": ["dataset1", "dataset2", ...],
  "dataset_visit_mapping": {
    "dataset1": ["Screening", "Baseline", "Week 1", ...],
    "dataset2": ["Baseline", "Week 4", ...]
  }
}

If this is NOT a Schedule of Activities table, return {"is_soa_table": false}."""
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{img_base64}"
                            }
                        }
                    ]
                }
            ],
            max_tokens=2000,
            temperature=0.1,
        )
        
        content = response.choices[0].message.content.strip()
        # Extract JSON from response (might have markdown code blocks)
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0].strip()
        elif "```" in content:
            content = content.split("```")[1].split("```")[0].strip()
        
        result = json.loads(content)
        if result.get("is_soa_table") and result.get("datasets"):
            logger.info("GPT extracted %d datasets from image SoA table on page %d", len(result.get("datasets", [])), page_num)
            return result
        return None
    except Exception as e:
        logger.debug("GPT vision extraction failed for page %d: %s", page_num, e)
        return None


def _count_timepoint_tokens_in_text(text: str) -> int:
    """Count timepoint-like tokens in text (D0, D1, W2, Screening, Baseline, Visit 1, etc.).
    Higher count suggests this is an SoA table with visit/timepoint headers.
    """
    if not text:
        return 0
    text_lower = text.lower()
    count = 0
    # Patterns: D0, D1, D-1, W1, W2, W12, V1, V2, TP1, TP2
    count += len(re.findall(r'\b[dwvtp]\s*\d+\b', text_lower))
    # Words: screening, baseline, visit, week, day, timepoint, period, cycle
    timepoint_words = ['screening', 'baseline', 'visit', 'week', 'day', 'timepoint', 'period', 'cycle', 'eos']
    for word in timepoint_words:
        count += len(re.findall(r'\b' + re.escape(word) + r'\b', text_lower))
    # Patterns: "Day 0", "Day 1", "Week 1", "Visit 1", etc.
    count += len(re.findall(r'\b(day|week|visit|timepoint|period|cycle)\s+\d+\b', text_lower))
    return count


def _extract_tables_with_ocr_fallback(pdf_path: str, max_pages: int = None) -> List[Tuple[int, Any]]:
    """Extract tables from image-based PDFs using OCR, with GPT Vision fallback for SoA tables.
    Requires pytesseract and Tesseract OCR installed. Uses GPT-4 Vision if OpenAI API key is available.
    
    Note: Tesseract OCR must be installed separately:
    - Windows: Download from https://github.com/UB-Mannheim/tesseract/wiki
    - Linux: sudo apt-get install tesseract-ocr
    - macOS: brew install tesseract
    """
    if max_pages is None:
        max_pages = _get_camelot_max_pages()
    pdf_path = Path(pdf_path)
    # Check if pages have images and try OCR
    try:
        import pymupdf  # PyMuPDF/fitz
        import pytesseract
        from PIL import Image
        import io
        import pandas as pd
    except ImportError:
        logger.debug("OCR libraries not available (pymupdf, pytesseract, PIL) - skipping image table extraction")
        return []
    logger.info("No text tables found, checking for image-based tables with OCR/GPT...")
    out: List[Tuple[int, Any]] = []
    gpt_extracted_datasets: Dict[int, Dict[str, Any]] = {}  # page_num -> {datasets, mapping}
    try:
        doc = pymupdf.open(pdf_path)
        limit = min(len(doc), max_pages)
        for page_num in range(limit):
            page = doc[page_num]
            # Check if page has images
            image_list = page.get_images()
            if not image_list:
                continue
            # Try to extract table from page image using OCR
            pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2))  # 2x zoom for better OCR
            img_bytes = pix.tobytes("png")
            img = Image.open(io.BytesIO(img_bytes))
            
            # Try GPT Vision API ONLY if explicitly enabled via env var (default: disabled, use OCR only)
            use_gpt_vision = os.getenv("USE_GPT_VISION_FOR_IMAGES", "false").lower() in ("true", "1", "yes")
            if use_gpt_vision:
                gpt_result = _extract_datasets_from_image_with_gpt(img_bytes, page_num + 1)
                if gpt_result and gpt_result.get("is_soa_table"):
                    # Store GPT results for later use in dataset extraction
                    gpt_extracted_datasets[page_num + 1] = gpt_result
                    # Also create a simple DataFrame representation for consistency
                    datasets = gpt_result.get("datasets", [])
                    if datasets:
                        # Create a minimal DataFrame with datasets in first column
                        df_data = [[d] for d in datasets]
                        df = pd.DataFrame(df_data)
                        out.append((page_num + 1, df))
                        logger.info("Using GPT-extracted datasets from image SoA table on page %d", page_num + 1)
                        continue  # Skip OCR for this page, use GPT results
            # Use pytesseract to extract text with table structure, handling rotation
            # Score rotations by timepoint tokens (D0, D1, W2, Screening, Baseline, etc.) to detect SoA tables
            try:
                best_df = None
                best_timepoint_score = -1
                best_text_count = 0
                # Optimize: try 0° first (most common), only try other rotations if 0° yields poor results
                # This saves ~50% OCR time for correctly oriented tables
                rotation_angles = [0]  # Always try 0° first
                
                def _try_ocr_rotation(angle: int) -> Tuple[Optional[Any], int, int]:
                    """Try OCR at a specific rotation angle. Returns (df, timepoint_score, text_count) or (None, -1, 0)."""
                    rotated_img = img.rotate(-angle, expand=True) if angle != 0 else img
                    try:
                        # Try to detect orientation first (Tesseract OSD - Orientation and Script Detection)
                        try:
                            osd = pytesseract.image_to_osd(rotated_img)
                            detected_rotation = 0
                            for line in osd.split('\n'):
                                if 'Rotate:' in line:
                                    detected_rotation = int(line.split('Rotate:')[1].strip().split()[0])
                                    if detected_rotation != 0:
                                        rotated_img = rotated_img.rotate(-detected_rotation, expand=True)
                                    break
                        except Exception:
                            pass  # OSD not available or failed, continue with manual rotation
                        
                        # Extract text with table structure using Tesseract
                        try:
                            ocr_config = r'--psm 6 -c tessedit_char_whitelist=0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.,;:()[]-/\*Xx✓✔✗ '
                            ocr_data = pytesseract.image_to_data(rotated_img, config=ocr_config, output_type=pytesseract.Output.DICT)
                        except Exception:
                            ocr_data = pytesseract.image_to_data(rotated_img, output_type=pytesseract.Output.DICT)
                        
                        text_count = sum(1 for t in ocr_data.get("text", []) if t and t.strip())
                        cell_map = {}
                        row_keys = set()
                        col_keys = set()
                        all_text = ""
                        
                        for i, text in enumerate(ocr_data.get("text", [])):
                            if not text or text.strip() == "":
                                continue
                            x = ocr_data.get("left", [])[i]
                            y = ocr_data.get("top", [])[i]
                            width = ocr_data.get("width", [])[i]
                            height = ocr_data.get("height", [])[i]
                            row_key = y // max(20, height // 2)
                            col_key = x // max(30, width // 2)
                            row_keys.add(row_key)
                            col_keys.add(col_key)
                            cell_key = (row_key, col_key)
                            if cell_key in cell_map:
                                cell_map[cell_key] += " " + text.strip()
                            else:
                                cell_map[cell_key] = text.strip()
                            all_text += " " + text.strip()
                        
                        timepoint_score = _count_timepoint_tokens_in_text(all_text)
                        
                        if len(row_keys) >= 2 and len(col_keys) >= 2:
                            sorted_rows = sorted(row_keys)
                            sorted_cols = sorted(col_keys)
                            table_data = []
                            for row_key in sorted_rows:
                                row = []
                                for col_key in sorted_cols:
                                    cell_text = cell_map.get((row_key, col_key), "").strip()
                                    row.append(cell_text)
                                table_data.append(row)
                            
                            if table_data:
                                df_candidate = pd.DataFrame(table_data)
                                return df_candidate, timepoint_score, text_count
                    except Exception as e:
                        logger.debug("OCR at rotation %d° failed: %s", angle, e)
                    return None, -1, 0
                
                # Try 0° first (most common orientation)
                df_0, score_0, count_0 = _try_ocr_rotation(0)
                if df_0 is not None:
                    best_df = df_0
                    best_timepoint_score = score_0
                    best_text_count = count_0
                    # If 0° yields good results (>= 3 timepoint tokens), skip other rotations (optimization)
                    if score_0 >= 3:
                        rotation_angles = [0]
                    else:
                        rotation_angles = [0, 90, 180, 270]  # Try all if 0° was poor
                else:
                    rotation_angles = [0, 90, 180, 270]  # Try all if 0° failed
                
                # Try remaining rotations if needed
                for rotation_angle in rotation_angles[1:]:  # Skip 0° (already tried)
                    df_candidate, timepoint_score, text_count = _try_ocr_rotation(rotation_angle)
                    if df_candidate is not None:
                        if timepoint_score > best_timepoint_score or (timepoint_score == best_timepoint_score and text_count > best_text_count):
                            best_df = df_candidate
                            best_timepoint_score = timepoint_score
                            best_text_count = text_count
                
                if best_df is not None:
                    out.append((page_num + 1, best_df))
                    logger.info("Extracted table from image (OCR) on page %d (best rotation: %d timepoint tokens)", 
                               page_num + 1, best_timepoint_score)
            except Exception as e:
                logger.debug("OCR table extraction failed for page %d: %s", page_num + 1, e)
                continue
        doc.close()
    except Exception as e:
        logger.debug("OCR fallback failed: %s", e)
    # Store GPT-extracted datasets in a module-level dict for access by _extract_datasets_from_tables
    global _gpt_image_datasets_cache
    if gpt_extracted_datasets:
        _gpt_image_datasets_cache = gpt_extracted_datasets
    return out


# Module-level cache for GPT-extracted datasets from images (set by OCR fallback, read by dataset extraction)
_gpt_image_datasets_cache: Dict[int, Dict[str, Any]] = {}


def _extract_tables_camelot_raw(pdf_path: str, max_pages: int = None) -> List[Tuple[int, Any]]:
    """Extract all tables as (page_num, df) using Camelot. One call per flavor with page range (much faster than per-page)."""
    if max_pages is None:
        max_pages = _get_camelot_max_pages()
    try:
        import camelot
    except ImportError:
        return []
    pdf_path = Path(pdf_path)
    out: List[Tuple[int, Any]] = []
    limit = max(1, max_pages)
    page_range = "1-" + str(limit) if limit > 1 else "1"
    logger.info("Extracting tables (Camelot) pages %s…", page_range)
    for flavor in ("lattice", "stream"):
        try:
            tables = camelot.read_pdf(str(pdf_path), pages=page_range, flavor=flavor)
            for t in tables:
                if t.df is None or t.df.empty:
                    continue
                pr = getattr(t, "parsing_report", None) or {}
                page_num = pr.get("page", 1)
                if not isinstance(page_num, int):
                    page_num = 1
                out.append((page_num, t.df))
            if tables.n > 0:
                break
        except Exception as e:
            logger.debug("Camelot %s failed: %s", flavor, e)
            continue
    return out


# Broader timepoint/visit header patterns (week, day, timepoint, cycle, etc.)
_SOA_TIMEPOINT_HEADER_PATTERN = re.compile(
    r"^(visit|visits|screening|baseline|week|weeks|day|days|timepoint|timepoints|tp|"
    r"period|periods|cycle|cycles|assessment|assessments|schedule|"
    r"follow[- ]?up|end\s+of\s+study|eos|v\s*\d+|w\s*\d+|d\s*\d+|tp\s*\d+)\s*\d*$",
    re.IGNORECASE,
)
_SOA_TIMEPOINT_ANYWHERE_PATTERN = re.compile(
    r"\b(visit\s*\d+|visits?|screening|baseline|week\s*\d+|day\s*\d+|"
    r"w\s*\d+|d\s*\d+|tp\s*\d+|timepoint\s*\d*|period\s*\d*|cycle\s*\d*)\b",
    re.IGNORECASE,
)


def _cell_looks_like_visit_header(cell: str) -> bool:
    """True if cell text looks like a visit/timepoint column header (visit, week, day, screening, etc.)."""
    if not cell:
        return False
    s = str(cell).lower().strip()
    if _SOA_TIMEPOINT_HEADER_PATTERN.match(s):
        return True
    if s in ("screening", "baseline", "eos", "follow-up", "follow up"):
        return True
    if re.search(r"^screening\b|^baseline\b|visit\s*\d|week\s*\d|day\s*\d|timepoint\s*\d", s):
        return True
    if re.match(r"^[vwd]\s*\d+$", s) or re.match(r"^tp\s*\d*$", s):
        return True
    return False


def _row_looks_like_timepoint_header(row_cells: List[str], min_matches: int = 1) -> bool:
    """True if row has enough timepoint-like cells (visit, week, day, screening, etc.)."""
    text = " ".join(str(c).lower() for c in row_cells)
    matches = _SOA_TIMEPOINT_ANYWHERE_PATTERN.findall(text)
    return len(matches) >= min_matches


def _row_header_likeness_score(row_cells: List[str]) -> int:
    """Structural score: many short cells and/or cells with digits often indicate a timepoint header row."""
    score = 0
    short_with_digit = 0
    for c in row_cells:
        s = str(c).strip()
        if not s or s.lower() in ("nan", "none", ""):
            continue
        if len(s) <= 25:
            score += 1
        if re.search(r"\d", s) and len(s) <= 30:
            short_with_digit += 1
    if short_with_digit >= 2 and score >= 2:
        score += 3
    return score


def _find_period_and_visit_rows(df: Any) -> Tuple[Optional[int], Optional[int]]:
    """Find period and visit row indices in a table (PIT logic). First column is used for visit/period labels.
    For rotated tables, row 0 may be the visit header row. Supports visit, week, day, timepoint, cycle, etc.
    Falls back to structural heuristic (row with many short, digit-containing cells) if no keyword match."""
    period_row_index: Optional[int] = None
    visit_row_index: Optional[int] = None
    try:
        nrows = len(df)
        ncols = len(df.columns)
    except Exception:
        return None, None
    if nrows == 0 or ncols == 0:
        return None, None
    for row_idx in range(nrows):
        row_text = " ".join(str(df.iloc[row_idx, c]).lower() for c in range(ncols))
        if "period" in row_text:
            period_row_index = row_idx
            break
    start_idx = period_row_index if period_row_index is not None else 0
    # First cell: visit, week, day, timepoint, screening, baseline, v/w/d/tp + digits
    for row_idx in range(start_idx, nrows):
        first_cell = str(df.iloc[row_idx, 0]).lower().strip()
        if _cell_looks_like_visit_header(first_cell):
            visit_row_index = row_idx
            break
        if _SOA_TIMEPOINT_HEADER_PATTERN.match(first_cell):
            visit_row_index = row_idx
            break
    # Any row: at least one timepoint-like token in other columns (visit, week, day, etc.)
    if visit_row_index is None:
        for row_idx in range(start_idx, nrows):
            row_cells = [str(df.iloc[row_idx, c]) for c in range(ncols)]
            if _row_looks_like_timepoint_header(row_cells, min_matches=1):
                visit_row_index = row_idx
                break
    # Rotated SoA: row 0 often has visit headers in any column
    if visit_row_index is None and nrows > 0 and ncols > 0:
        for c in range(ncols):
            cell = str(df.iloc[0, c]).strip()
            if _cell_looks_like_visit_header(cell):
                visit_row_index = 0
                break
    # Rotated SoA: any of the first few rows may be the visit header row (any cell visit-like)
    if visit_row_index is None:
        for row_idx in range(min(8, nrows)):
            for c in range(ncols):
                cell = str(df.iloc[row_idx, c]).strip()
                if _cell_looks_like_visit_header(cell):
                    visit_row_index = row_idx
                    break
            if visit_row_index is not None:
                break
    # Structural fallback: row with many short cells and digits (e.g. "Week 1", "Week 2", "Day 7")
    if visit_row_index is None and nrows >= 2 and ncols >= 2:
        best_score = 0
        for row_idx in range(min(10, nrows)):
            row_cells = [str(df.iloc[row_idx, c]).strip() for c in range(ncols)]
            score = _row_header_likeness_score(row_cells)
            if score > best_score and score >= 4:
                best_score = score
                visit_row_index = row_idx
    return period_row_index, visit_row_index


def _orientations_of_table(df: Any) -> List[Tuple[Any, str]]:
    """
    Return four orientations of the table: 0°, +90° CW, -90° CCW, 180°.
    Each element is (dataframe, description). Uses numpy/pandas for reliable rotate.
    """
    try:
        import numpy as np
        import pandas as pd
    except ImportError:
        return [(df, "0°")]
    try:
        arr = np.asarray(df.values, dtype=object)
        if arr.size == 0:
            return [(df, "0°")]
        out: List[Tuple[Any, str]] = []
        # 0°: as is
        out.append((pd.DataFrame(arr).reset_index(drop=True), "0°"))
        # +90° CW: first row becomes last column -> rotate matrix clockwise
        # new[i,j] = old[nrows-1-j, i]
        r90 = np.rot90(arr, k=-1)  # k=-1 is 90° clockwise
        out.append((pd.DataFrame(r90).reset_index(drop=True), "+90°"))
        # -90° CCW: first row becomes first column
        # new[i,j] = old[j, ncols-1-i] -> rot90(arr, k=1)
        r270 = np.rot90(arr, k=1)
        out.append((pd.DataFrame(r270).reset_index(drop=True), "-90°"))
        # 180°
        r180 = np.rot90(arr, k=2)
        out.append((pd.DataFrame(r180).reset_index(drop=True), "180°"))
        return out
    except Exception:
        return [(df, "0°")]


def _soa_table_with_rotation(df: Any) -> Tuple[Any, Optional[int], int]:
    """
    Find the orientation in which the table is understood as SoA, then return that (df, visit_row, procedure_col).

    Process:
    1. Try four orientations: 0°, +90°, -90°, 180°.
    2. For each orientation, first check if the table has a visit row (SoA layout: one row with
       "visit" in the first column). If no visit row in that orientation, skip (table not understood).
    3. If visit row is found, extract dataset names from the best column below it and score by
       how many valid names we get.
    4. Return the (oriented_df, visit_row, procedure_col) for the orientation that yielded the most valid names.
    So we only consider an orientation "understood" when it has a visit row; then we pick the best by name count.
    """
    best_df: Any = df
    best_visit_row: Optional[int] = None
    best_procedure_col = 0
    best_count = 0

    for oriented_df, _ in _orientations_of_table(df):
        # Step 1: In this orientation, does the table have a visit row? (table understood as SoA)
        period_row, visit_row = _find_period_and_visit_rows(oriented_df)
        if visit_row is None:
            continue
        # Step 2: Yes — extract dataset names (try best column for rotated tables) and score
        names, procedure_col = _extract_dataset_names_from_soa_table_best_column(oriented_df, visit_row)
        count = len([n for n in names if 3 <= len(n) <= _MAX_DATASET_LABEL_LEN])
        # Prefer orientation with most valid names; use first with visit_row as fallback
        if count > best_count or (best_visit_row is None and visit_row is not None):
            best_count = count
            best_df = oriented_df
            best_visit_row = visit_row
            best_procedure_col = procedure_col
        if best_count >= 2 and len(names) >= 2:
            break

    return best_df, best_visit_row, best_procedure_col


# Section headers and junk that are not SDTM dataset/assessment names (filter from SoA first column)
_SOA_EXCLUDE_PATTERNS = re.compile(
    r"^(document|v\d+\.?\d*|version\s*\d|synopsis|table\s+of\s+contents|list\s+of\s+(tables|figures|abbreviations)|"
    r"mr?\s*$|^\d+\s*$|^\.+$|^[a-z]\s*$|^period\s*/?\s*visit|^trial\s+procedures|^procedure|^activity|"
    r"^schedule\s+of|^confidential|^page\s+\d+|^footnote|^note\s+\d+|^\d+\.\s*$|^[a-z]\)\s*$|eligibility\s*cri)",
    re.IGNORECASE,
)
# Stricter exclusion: section headers, version strings, and site-management/administrative terms (not CDASH data collection)
_SOA_EXCLUDE_EXACT = frozenset(
    {"document", "v1.0", "v1.1", "v2.0", "synopsis", "table of contents", "list of tables",
     "list of figures", "list of abbreviations", "mrt", "mr", "", "period", "visit", "procedures",
     "procedure", "activity", "activities", "trial procedures", "schedule of events", "schedule of activities",
     # Site-management and administrative only (exclude from clinical data collection)
     "irt", "interactive response technology", "informed consent", "consent", "withdrawal", "subject withdrawal",
     "site staff", "site personnel", "investigator", "study staff", "drug accountability", "drug dispensing",
     "randomization", "randomisation", "unblinding", "blinding", "site initiation", "siv", "monitoring",
     "site monitoring", "training", "investigator meeting", "regulatory", "documentation",
     "ip accountability", "investigational product accountability", "shipment", "storage", "retention",
     "archiving", "close-out", "study close-out", "trial master file", "tmf", "source document verification",
     "sdv", "query", "data entry", "sign-off", "sign off", "amendment", "protocol amendment",
     "investigator brochure", "ib", "informed consent form", "icf", "patient information sheet", "pis",
     "screen failure", "screening failure", "early withdrawal", "protocol deviation", "violation", "waiver",
     "exception", "dispensation", "other", "miscellaneous", "notes", "comments", "remarks", "optional",
     "if applicable", "as needed", "prn", "per protocol", "eligibility criteria", "eligibility", "eligibility cri"}
)
_MAX_DATASET_LABEL_LEN = 200  # Long prose is not a dataset name; 200 allows descriptive assessment names

# Clinical data-bearing keywords: rows containing these are more likely to be true CDASH-style assessments
_SOA_CLINICAL_KEYWORD_PATTERNS = [
    re.compile(r"\bscore\b", re.IGNORECASE),
    re.compile(r"\bscale\b", re.IGNORECASE),
    re.compile(r"\btest\b", re.IGNORECASE),
    re.compile(r"\blevel\b", re.IGNORECASE),
    re.compile(r"\bassessment\b", re.IGNORECASE),
    re.compile(r"\bquestionnaire\b", re.IGNORECASE),
    re.compile(r"\bindex\b", re.IGNORECASE),
    re.compile(r"\bmeasure\b", re.IGNORECASE),
    re.compile(r"\boutcome\b", re.IGNORECASE),
    re.compile(r"\befficacy\b", re.IGNORECASE),
    re.compile(r"\bsafety\b", re.IGNORECASE),
    re.compile(r"\blaboratory\b", re.IGNORECASE),
    re.compile(r"\b lab\b", re.IGNORECASE),
    re.compile(r"\bcollection\b", re.IGNORECASE),
    re.compile(r"\bsample\b", re.IGNORECASE),
    re.compile(r"\bblood\b", re.IGNORECASE),
    re.compile(r"\burine\b", re.IGNORECASE),
    re.compile(r"\bimaging\b", re.IGNORECASE),
    re.compile(r"\bx-ray\b", re.IGNORECASE),
    re.compile(r"\bct\b", re.IGNORECASE),
    re.compile(r"\bmri\b", re.IGNORECASE),
    re.compile(r"\becg\b", re.IGNORECASE),
    re.compile(r"\bekg\b", re.IGNORECASE),
    re.compile(r"\bpk\b", re.IGNORECASE),
    re.compile(r"\bpd\b", re.IGNORECASE),
    re.compile(r"\bpharmacokinetic\b", re.IGNORECASE),
    re.compile(r"\bpharmacodynamic\b", re.IGNORECASE),
    re.compile(r"\bbiomarker\b", re.IGNORECASE),
    re.compile(r"\bdiagnostic\b", re.IGNORECASE),
    re.compile(r"\bcdash\b", re.IGNORECASE),
    re.compile(r"\bsdtm\b", re.IGNORECASE),
    re.compile(r"\bdomain\b", re.IGNORECASE),
    re.compile(r"\bform\b", re.IGNORECASE),
    re.compile(r"\bcrf\b", re.IGNORECASE),
]


def _clinical_data_bearing_score(label: str) -> int:
    """Score how much a row label looks like a true clinical data-bearing assessment (CDASH-style).
    Higher score = more likely to be a real data collection module. Returns 0 if no clinical keywords."""
    if not label or not str(label).strip():
        return 0
    s = str(label).strip()
    score = 0
    for pat in _SOA_CLINICAL_KEYWORD_PATTERNS:
        if pat.search(s):
            score += 1
    return score


def _soa_clinical_score_min() -> int:
    """Minimum clinical keyword score for a row to be included as a dataset (env SOA_CLINICAL_SCORE_MIN, default 0).
    Set to 1 to only include rows that contain at least one clinical keyword (Score, Scale, Test, Level, etc.)."""
    try:
        return max(0, int(os.getenv("SOA_CLINICAL_SCORE_MIN", "0")))
    except ValueError:
        return 0


def _is_timepoint_name(text: str) -> bool:
    """True if text looks like a visit/timepoint name (Week 1, Day 7, Screening, etc.) rather than an activity/dataset name."""
    if not text:
        return False
    s = str(text).lower().strip()
    # Short timepoint-like patterns
    if re.match(r"^(week\s*\d+|day\s*\d+|w\s*\d+|d\s*\d+|tp\s*\d+|visit\s*\d+|v\s*\d+)$", s):
        return True
    if s in ("screening", "baseline", "eos", "end of study", "follow-up", "follow up", "randomization", "randomisation"):
        return True
    # Very short (likely timepoint codes)
    if len(s) <= 4 and re.match(r"^[vwd]\d+$", s):
        return True
    # Patterns like "D0 Pre-dose", "D1 Post Dose", "W1", "W2", etc.
    if re.match(r"^[dw]\d+['\s]*(pre[- ]?dose|post[- ]?dose|pre|post)?$", s):
        return True
    return False


def _looks_like_valid_dataset_name(text: str) -> bool:
    """True if text looks like a valid medical assessment/procedure name (not junk, header, or timepoint)."""
    if not text or len(text) < 3:
        return False
    s = str(text).strip()
    # Too short or too long
    if len(s) < 3 or len(s) > _MAX_DATASET_LABEL_LEN:
        return False
    # Only punctuation or numbers
    if re.match(r"^[^\w\s]+$", s) or re.match(r"^\d+$", s):
        return False
    # Single character or very short codes
    if len(s) <= 2:
        return False
    # Looks like a footnote reference (a, b, c, etc.)
    if re.match(r"^[a-z]\s*$", s.lower()):
        return False
    # Looks like a table header or section title
    if re.search(r"^(period|visit|procedure|activity|schedule|trial)\s", s.lower()):
        return False
    # Must contain at least some letters (not just numbers/symbols)
    if not re.search(r"[a-zA-Z]{2,}", s):
        return False
    return True


def _row_has_any_mark_in_visit_columns(
    df: Any, row_idx: int, procedure_col_index: int
) -> bool:
    """True if the row has at least one X, S, XS, or dot in the visit columns (all columns except procedure column).
    Used to ignore section headers and administrative text that have no data marks."""
    try:
        ncols = len(df.columns)
    except Exception:
        return False
    for c in range(ncols):
        if c == procedure_col_index:
            continue
        cell = str(df.iloc[row_idx, c]).strip()
        if _cell_has_mark(cell):
            return True
    return False


def _extract_dataset_names_from_soa_table(
    df: Any, visit_row_index: int, col_index: int = 0
) -> List[str]:
    """Extract dataset/assessment names from SoA table from one column (rows below visit row).
    Only includes rows that have at least one X, S, XS, or dot in the visit columns (ignores headers like 'Efficacy Assessments').
    Filters out version strings, TOC/section headers, visit/timepoint names, and long prose."""
    names: List[str] = []
    try:
        nrows = len(df)
        ncols = len(df.columns)
    except Exception:
        return names
    if col_index < 0 or col_index >= ncols:
        return names
    procedure_col_index = col_index
    for row_idx in range(visit_row_index + 1, nrows):
        cell = str(df.iloc[row_idx, col_index]).strip()
        if not cell or cell.lower() in ("nan", "none", "", "null"):
            continue
        clean = re.sub(r"<s>.*?</s>", "", cell)
        clean = re.sub(r"[\[\]\(\)\*]+", "", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        if not clean or len(clean) <= 2:
            continue
        if len(clean) > _MAX_DATASET_LABEL_LEN:
            continue
        # Exclude visit/timepoint names (Week 1, Day 7, Screening, etc.)
        if _is_timepoint_name(clean):
            continue
        low = clean.lower()
        if low in _SOA_EXCLUDE_EXACT or _SOA_EXCLUDE_PATTERNS.search(low):
            continue
        # Only include rows that have at least one mark (X, S, XS, dot) in the visit columns
        if not _row_has_any_mark_in_visit_columns(df, row_idx, procedure_col_index):
            continue
        # Keyword scoring: optionally only include rows that look like clinical data-bearing assessments
        min_score = _soa_clinical_score_min()
        if min_score > 0 and _clinical_data_bearing_score(clean) < min_score:
            continue
        names.append(_clean_soa_label(clean))
    return names


def _column_looks_like_activities(df: Any, visit_row_index: int, col_index: int) -> float:
    """Score how much a column looks like activity/dataset names (vs visit names). Higher = more activity-like."""
    try:
        nrows = len(df)
        if col_index < 0 or col_index >= len(df.columns):
            return 0.0
    except Exception:
        return 0.0
    activity_score = 0.0
    timepoint_count = 0
    total_non_empty = 0
    for row_idx in range(visit_row_index + 1, min(visit_row_index + 50, nrows)):
        cell = str(df.iloc[row_idx, col_index]).strip()
        if not cell or cell.lower() in ("nan", "none", "", "null"):
            continue
        total_non_empty += 1
        clean = re.sub(r"<s>.*?</s>", "", cell)
        clean = re.sub(r"[\[\]\(\)\*]+", "", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        if not clean or len(clean) <= 2:
            continue
        if _is_timepoint_name(clean):
            timepoint_count += 1
        else:
            # Activity names are usually longer and more descriptive
            if len(clean) >= 8:
                activity_score += 2.0
            elif len(clean) >= 5:
                activity_score += 1.0
            # Prefer columns with varied, descriptive text (not just codes)
            if re.search(r"[a-z]{3,}", clean.lower()):
                activity_score += 0.5
    if total_non_empty == 0:
        return 0.0
    # Penalize columns that are mostly timepoints
    timepoint_ratio = timepoint_count / total_non_empty if total_non_empty > 0 else 0.0
    if timepoint_ratio > 0.5:
        activity_score *= 0.1  # Heavy penalty if >50% timepoints
    elif timepoint_ratio > 0.3:
        activity_score *= 0.5  # Moderate penalty if >30% timepoints
    return activity_score


def _extract_dataset_names_from_soa_table_best_column(
    df: Any, visit_row_index: int
) -> Tuple[List[str], int]:
    """For rotated tables, activity names may be in any column. Try each column and return names from the column that yields the most valid activity names (not visit names).
    Returns (dataset_names, procedure_column_index)."""
    try:
        ncols = len(df.columns)
    except Exception:
        return _extract_dataset_names_from_soa_table(df, visit_row_index, 0), 0
    best_names: List[str] = []
    best_score = -1.0
    best_col = 0
    for c in range(min(ncols, 12)):
        names = _extract_dataset_names_from_soa_table(df, visit_row_index, c)
        valid = [n for n in names if _looks_like_valid_dataset_name(n)]
        # Additional validation: exclude columns that are mostly marks (X) or very short entries
        mark_count = 0
        for name in names:
            if re.match(r"^[Xx✓✔✗\*\s]+$", name) or len(name.strip()) <= 2:
                mark_count += 1
        if len(names) > 0 and mark_count / len(names) > 0.5:
            continue  # Skip columns that are mostly marks
        # Score: prefer columns with more valid names AND higher activity-likeness
        activity_score = _column_looks_like_activities(df, visit_row_index, c)
        combined_score = len(valid) * 10.0 + activity_score
        if combined_score > best_score:
            best_score = combined_score
            best_names = names
            best_col = c
    return (best_names if best_names else _extract_dataset_names_from_soa_table(df, visit_row_index, 0), best_col)


# Universal SoA grammar: patterns to extract multiple visit/timepoint tokens from one header cell (OCR collapse)
# Handles formats like: "D1, D2, D3", "V1 V2 V3", "W2 W3 W4", "4M 6M 12M", etc.
_SOA_VISIT_TOKEN_PATTERNS = [
    re.compile(r"\b(D\d+)\b", re.IGNORECASE),  # D1, D2, D3, etc.
    re.compile(r"\b(Day\s+-?\d+)\b", re.IGNORECASE),  # Day 1, Day 2, etc.
    re.compile(r"\b(V\d+)\b", re.IGNORECASE),  # V1, V2, V3, etc.
    re.compile(r"\b(Visit\s+\d+)\b", re.IGNORECASE),  # Visit 1, Visit 2, etc.
    re.compile(r"\b(W\d+)\b", re.IGNORECASE),  # W1, W2, W3, etc.
    re.compile(r"\b(Week\s+\d+)\b", re.IGNORECASE),  # Week 1, Week 2, etc.
    re.compile(r"\b(\d+\s*Months?)\b", re.IGNORECASE),  # 4 Months, 6 Months, etc.
    re.compile(r"\b(\d+\s*M)\b", re.IGNORECASE),  # 4M, 6M, 12M, etc.
    re.compile(r"\b(Screening|Baseline|EOT|EOS|End\s+of\s+Study|Follow[- ]?up)\b", re.IGNORECASE),
]


def _split_visit_tokens_from_cell(cell: str) -> List[str]:
    """Split a header cell that may contain multiple visit labels (e.g. 'D1, D2, D3', 'V1 V2 V3', 'W2 W3 W4', '4M 6M 12M') into a list of tokens.
    Handles comma-separated, space-separated, and mixed formats."""
    if not cell or not str(cell).strip():
        return []
    s = re.sub(r"\s+", " ", str(cell).strip())
    # Normalize commas: "D1, D2" -> "D1 D2" for easier parsing
    s = re.sub(r",\s*", " ", s)
    seen: set = set()
    out: List[str] = []
    for pat in _SOA_VISIT_TOKEN_PATTERNS:
        for m in pat.finditer(s):
            token = m.group(1).strip()
            key = token.lower()
            if key not in seen:
                seen.add(key)
                out.append(token)
    return out


def _clean_soa_label(label: str) -> str:
    """Remove parenthetical instructions and asterisk footnotes from SoA row labels.
    Split only at '(' or '*'; do not truncate at digits so names like 'Dispense H1-AH rescue medication' stay intact.
    Deduplicate consecutive repeated words (e.g. 'Rescreening rescreening eCRF' -> 'Rescreening eCRF')."""
    if not label or not isinstance(label, str):
        return (label or "").strip()
    s = str(label).strip()
    # Split at first parenthesis or asterisk only (do not split on digit — preserves H1-AH, X1, etc.)
    parts = re.split(r"[\(\*]", s, maxsplit=1)
    s = (parts[0] or "").strip()
    # Remove any remaining (...) in case of nested or malformed text
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    # Deduplicate consecutive repeated words (e.g. "Rescreening rescreening" -> "Rescreening")
    words = s.split()
    deduped: List[str] = []
    for w in words:
        if deduped and w.lower() == deduped[-1].lower():
            continue
        deduped.append(w)
    return " ".join(deduped)


def _expand_merged_headers(visit_names_per_col: List[List[str]]) -> List[List[str]]:
    """Header expansion: when a header cell spans multiple columns (merged cell), PDFs often show
    the label in the first column and empty in the rest. Duplicate the last non-empty header across
    following empty columns so every column has a visit name and X marks map correctly (no None)."""
    if not visit_names_per_col:
        return visit_names_per_col
    result: List[List[str]] = []
    last_non_empty: List[str] = []
    for col_list in visit_names_per_col:
        if col_list:
            last_non_empty = list(col_list)
            result.append(list(col_list))
        else:
            # Empty cell: carry forward the previous header (merged column)
            result.append(list(last_non_empty) if last_non_empty else [])
    return result


# Period-level headers (Screening, Double-blind treatment, Post-treatment follow-up) — avoid using as visit names
_SOA_PERIOD_LIKE = re.compile(
    r"^(screening|double[- ]?blind\s+treatment|post[- ]?treatment\s+follow[- ]?up|follow[- ]?up|treatment\s+period)$",
    re.IGNORECASE,
)


_GRANULAR_VISIT_SIGNATURE = re.compile(
    r"240\s*[\/]\s*EoT|1999\s*[\/]\s*EoS|EoS\s*[\/]\s*PSD|UPV\s*\d+|\d+\s*VPU",
    re.IGNORECASE,
)


def _count_granular_visit_cells_in_row(df: Any, row_index: int, start_col: int) -> int:
    """Count how many cells in this row look like granular visit IDs (numeric, e.g. 1, 20, 110, 240/EoT)."""
    try:
        ncols = len(df.columns)
    except Exception:
        return 0
    count = 0
    for c in range(start_col, ncols):
        cell = str(df.iloc[row_index, c]).strip()
        if not cell or cell.lower() in ("nan", "none", ""):
            continue
        clean = re.sub(r"\s+", " ", cell).strip()
        if re.match(r"^\d+(\s*[\/\-]\s*[A-Za-z0-9\s\/]+)?$", clean):
            count += 1
        elif len(clean) <= 10 and (re.match(r"^[dDwW]\d+", clean) or _SOA_TIMEPOINT_HEADER_PATTERN.match(clean.lower())):
            count += 1
    return count


def _row_has_granular_visit_signature(df: Any, row_index: int, start_col: int) -> bool:
    """True if this row contains at least one cell with 240/EoT, 1999/EoS, UPV6, etc. (strong indicator of visit row)."""
    try:
        ncols = len(df.columns)
    except Exception:
        return False
    for c in range(start_col, ncols):
        cell = str(df.iloc[row_index, c]).strip()
        if _GRANULAR_VISIT_SIGNATURE.search(cell):
            return True
    return False


def _count_period_like_cells_in_row(df: Any, row_index: int, start_col: int) -> int:
    """Count cells that look like period names (Screening, Double-blind treatment, etc.). Prefer rows with few of these."""
    try:
        ncols = len(df.columns)
    except Exception:
        return 0
    count = 0
    for c in range(start_col, ncols):
        cell = str(df.iloc[row_index, c]).strip()
        if not cell or cell.lower() in ("nan", "none", ""):
            continue
        clean = re.sub(r"\s+", " ", cell).strip()
        if _SOA_PERIOD_LIKE.match(clean):
            count += 1
    return count


def _best_row_for_visit_names(
    df: Any, visit_row_index: int, procedure_col_index: int, max_look_ahead: int = 5
) -> int:
    """When the table has hierarchical headers (Period then Visit then 1, 20, 110), pick the row that
    has the most granular visit IDs (numeric) and fewest period-like labels (Screening, Double-blind treatment)."""
    try:
        nrows = len(df)
    except Exception:
        return visit_row_index
    best_row = visit_row_index
    best_score = -1
    start_col = procedure_col_index + 1
    for offset in range(0, min(max_look_ahead, nrows - visit_row_index)):
        r = visit_row_index + offset
        granular = _count_granular_visit_cells_in_row(df, r, start_col)
        period_like = _count_period_like_cells_in_row(df, r, start_col)
        # Prefer rows with many numeric visit IDs and few period-only labels
        score = granular - period_like * 2
        # Strong preference: row containing 240/EoT, 1999/EoS, UPV6 etc. is the real visit header
        if _row_has_granular_visit_signature(df, r, start_col):
            score += 50
        if score > best_score:
            best_score = score
            best_row = r
    return best_row


def _normalize_visit_name(name: str) -> str:
    """Fix common OCR/layout reversals: e.g. 6VPU -> UPV6 (Unplanned Visit 6)."""
    if not name or len(name) > 20:
        return name
    s = name.strip()
    if re.match(r"^6\s*V\s*P\s*U$", s, re.I) or s.upper() == "6VPU":
        return "UPV6"
    if re.match(r"^\d+\s*VPU$", s, re.I):
        return "UPV" + re.match(r"^(\d+)\s*VPU$", s, re.I).group(1)
    return s


def _extract_visit_names_from_row(df: Any, row_index: int, start_col: int = 0) -> List[List[str]]:
    """Extract visit/timepoint names from a row (typically the visit header row), one list per column.
    When a cell contains multiple timepoint tokens (e.g. OCR collapse: 'W2 W3 W4' or '4M 6M 12M'), that column gets multiple names.
    Merged headers (one label spanning N columns) are expanded so each column gets a copy of that label (no None)."""
    result: List[List[str]] = []
    try:
        ncols = len(df.columns)
    except Exception:
        return result
    for c in range(start_col, ncols):
        cell = str(df.iloc[row_index, c]).strip()
        if not cell or cell.lower() in ("nan", "none", "", "null"):
            result.append([])
            continue
        clean = re.sub(r"<s>.*?</s>", "", cell)
        clean = re.sub(r"[\[\]\(\)\*]+", "", clean)
        clean = re.sub(r"\s+", " ", clean).strip()
        if not clean:
            result.append([])
            continue
        # Numeric visit IDs (e.g. "1", "20", "110", "240/ EoT/ TD", "1999/ EoS/PSD") — keep as visit name
        if re.match(r"^\d+(\s*[\/\-]\s*[A-Za-z0-9\s\/]+)?$", clean):
            result.append([_normalize_visit_name(clean)])
            continue
        if len(clean) <= 1:
            result.append([])
            continue
        # If cell looks like multiple visit labels (e.g. "W2 W3 W4" or "4M 6M 12M"), split; one column -> multiple visits
        split_tokens = _split_visit_tokens_from_cell(clean)
        if len(split_tokens) >= 1:
            result.append([_normalize_visit_name(t) for t in split_tokens])
            continue
        # Single-label path: accept section headers like "Double-blind treatment" so they expand over following empty cols
        if len(clean) > 50 or not (_is_timepoint_name(clean) or _SOA_TIMEPOINT_HEADER_PATTERN.match(clean.lower())):
            if len(clean) <= 10 and re.match(r"^[dDwW]\d+", clean):
                result.append([_normalize_visit_name(clean)])
            else:
                # Long or non-timepoint label (e.g. "Double-blind treatment") still gets one entry; expansion will duplicate
                result.append([_normalize_visit_name(clean)])
            continue
        result.append([_normalize_visit_name(clean)])
    # Expand merged headers: empty columns get the previous column's label so every column has a visit name
    return _expand_merged_headers(result)


def _cell_has_mark(cell: str) -> bool:
    """True if cell contains a mark indicating procedure is performed.
    Accepts: X, XS, S, dot (• or .), checkmarks; X with footnotes (X1, X5, XS7, XS8, XS*, etc.).
    Avoids false positives like X-ray."""
    if not cell:
        return False
    s = str(cell).strip()
    if len(s) > 25:
        return False  # Long cell: likely not a mark (e.g. sentence)
    if re.search(r"x\s*-\s*ray|x-axis|x\s*ray", s, re.IGNORECASE):
        return False
    s_upper = s.upper()
    # Exact marks: X, XS, S, dot, checkmarks (Urticaria protocol uses X, XS, S in grid)
    if s_upper in ("X", "XS", "S", "✓", "✔", "✗", "*", "Y", "YES", "•", "."):
        return True
    # Footnote-style marks: X1, X5, XS7, XS8, XS10, XS*, X9, etc.
    if re.match(r"^(?:X|XS|S)\s*\d*\s*\*?\s*$", s_upper) and len(s_upper) <= 10:
        return True
    if re.match(r"^\(?[X✓✔✗*S]\)?S?\s*\d*[\*\s]*$", s_upper):
        return True
    # Single dot or bullet only
    if re.match(r"^[.•]\s*$", s):
        return True
    # (X), [X], (X)e, (X)†, X*, XS, (S), [S], etc.
    if re.match(r"^\(?[X✓✔✗*S]\)?S?$", s_upper):
        return True
    if re.match(r"^\[[X✓✔✗*S]\]S?$", s_upper):
        return True
    # X/checkmark with optional parens/brackets and optional footnote
    if re.search(r"[\(\[]?\s*[Xx✓✔✗*]\s*[\)\]]?\s*[a-zA-Z0-9¹²³†‡*\s]*$", s):
        return True
    # XS or S as mark (e.g. "XS", "(S)", "S")
    if re.match(r"^\(?[XS]\)?$", s_upper):
        return True
    # Short cell containing an X, XS, S or checkmark anywhere (e.g. "(X)e")
    if re.search(r"[Xx✓✔✗*]|^XS$|^S$", s_upper):
        return True
    return False


def _extract_dataset_visit_mapping_from_table(
    df: Any, visit_row_index: int, procedure_col_index: int
) -> Dict[str, List[str]]:
    """Extract dataset→visit mapping from SoA table structure.
    Reads X marks in cells to determine which procedures are performed at which visits.
    Returns dict mapping dataset_name -> list of visit names."""
    mapping: Dict[str, List[str]] = {}
    try:
        nrows = len(df)
        ncols = len(df.columns)
    except Exception:
        return mapping
    if visit_row_index < 0 or procedure_col_index < 0 or visit_row_index >= nrows or procedure_col_index >= ncols:
        return mapping
    # Use the row with the most granular visit IDs (e.g. 1, 20, 110) when table has hierarchical headers (Period / Visit / Day)
    visit_names_row = _best_row_for_visit_names(df, visit_row_index, procedure_col_index)
    visit_names_per_col = _extract_visit_names_from_row(df, visit_names_row, start_col=procedure_col_index + 1)
    if not visit_names_per_col:
        return mapping
    # For each procedure row, check which visit columns have marks; one mark in a merged header applies to all visits in that column
    for row_idx in range(visit_row_index + 1, nrows):
        # Universal marker check: only keep rows that have at least one X/S/XS/dot in visit columns (discard "Victim drug", section headers, etc.)
        if not _row_has_any_mark_in_visit_columns(df, row_idx, procedure_col_index):
            continue
        procedure_cell = str(df.iloc[row_idx, procedure_col_index]).strip()
        if not procedure_cell or procedure_cell.lower() in ("nan", "none", "", "null"):
            continue
        clean_proc = re.sub(r"<s>.*?</s>", "", procedure_cell)
        clean_proc = re.sub(r"[\[\]\(\)\*]+", "", clean_proc)
        clean_proc = re.sub(r"\s+", " ", clean_proc).strip()
        clean_proc = _clean_soa_label(clean_proc)  # Remove (e.g. instructions) from names
        if not clean_proc or len(clean_proc) <= 2:
            continue
        if _is_timepoint_name(clean_proc):
            continue
        if len(clean_proc) > _MAX_DATASET_LABEL_LEN:
            continue
        low = clean_proc.lower()
        if low in _SOA_EXCLUDE_EXACT or _SOA_EXCLUDE_PATTERNS.search(low):
            continue
        # Keyword scoring: optionally only include rows that look like clinical data-bearing assessments
        min_score = _soa_clinical_score_min()
        if min_score > 0 and _clinical_data_bearing_score(clean_proc) < min_score:
            continue
        # Check which visit columns have marks for this procedure
        procedure_visits: List[str] = []
        for visit_idx, names_for_column in enumerate(visit_names_per_col):
            col_idx = procedure_col_index + 1 + visit_idx
            if col_idx >= ncols:
                break
            cell = str(df.iloc[row_idx, col_idx]).strip()
            if _cell_has_mark(cell) and names_for_column:
                procedure_visits.extend(names_for_column)
        if procedure_visits:
            mapping[clean_proc] = procedure_visits
    return mapping




def _dataframe_to_soa_rows(df: Any, max_rows: int = 200) -> Optional[List[List[str]]]:
    """Convert a DataFrame to a list of rows (list of cell strings) for API/UI. Caps rows to avoid huge payloads."""
    try:
        nrows = min(len(df), max_rows)
        ncols = len(df.columns)
        return [
            [str(df.iloc[r, c]).strip() if not (isinstance(df.iloc[r, c], float) and (df.iloc[r, c] != df.iloc[r, c])) else ""
             for c in range(ncols)]
            for r in range(nrows)
        ]
    except Exception:
        return None


def _extract_soa_table_title_from_text(page_text: str) -> Optional[str]:
    """Extract SoA table title from page text, e.g. 'Table 8-1 Assessment schedule'."""
    if not page_text or not isinstance(page_text, str):
        return None
    # Table N-N Title (e.g. Table 8-1 Assessment schedule, Table 8.1 Visit schedule)
    m = re.search(
        r"(Table\s+\d+\s*[\-.]\s*\d+\s+[^\n]+?(?:assessment\s+schedule|visit\s+schedule|schedule\s+of\s+assessments?|schedule\s+of\s+activities)[^\n]*)",
        page_text,
        re.IGNORECASE,
    )
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"(Table\s+\d+\s*[\-.]\s*\d+\s+[^\n]{3,120})", page_text, re.IGNORECASE)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    return None


# Phrases that must appear on the page (or preceding the table) to treat a table as SoA.
# Many protocols use different names for the same grid (visit × assessments with X marks).
_SOA_TITLE_PATTERNS = re.compile(
    r"schedule\s+of\s+(assessments|activities|events|procedures|visits?|evaluations|tests)\b"
    r"|schedule\s+of\s+visit\s"
    r"|\bassessment\s+schedule\b"
    r"|\bvisit\s+schedule\b"
    r"|\bstudy\s+schedule\b"
    r"|\bstudy\s+calendar\b"
    r"|\bstudy\s+flow\b|\bflow\s+chart\b|\bflowchart\b"
    r"|\bevaluation\s+schedule\b|\bprocedure\s+schedule\b"
    r"|table\s*\d+[-\s]*\d*\s*(assessment\s+)?schedule"
    r"|table\s*\d+[-\s]*\d*\s*(visit|study)\s+schedule"
    r"|\bsoa\b.*\b(schedule|table)\b|\b(schedule|table)\b.*\bsoa\b",
    re.IGNORECASE,
)


def _page_has_soa_title(page_text: str) -> bool:
    """True if the page text contains a Schedule of Assessments/Activities/Events title.
    Uses built-in patterns plus optional SOA_TITLE_EXTRA env (comma-separated phrases, e.g. 'study timeline, visit matrix')."""
    if not page_text or not isinstance(page_text, str):
        return False
    if _SOA_TITLE_PATTERNS.search(page_text):
        return True
    extra = os.getenv("SOA_TITLE_EXTRA", "").strip()
    if extra:
        for phrase in extra.split(","):
            phrase = phrase.strip()
            if phrase and phrase.lower() in page_text.lower():
                return True
    return False


def _table_has_glossary_headers(df: Any, max_header_rows: int = 3) -> bool:
    """True if the table looks like a Glossary (Term / Definition columns). Reject such tables as SoA."""
    try:
        nrows = min(max_header_rows, len(df))
        ncols = len(df.columns)
        for r in range(nrows):
            row_text = " ".join(str(df.iloc[r, c]).strip().lower() for c in range(ncols))
            if re.search(r"\bterm\b", row_text) and re.search(r"\bdefinition\b", row_text):
                return True
        return False
    except Exception:
        return False


def _table_looks_like_soa(df: Any, max_header_rows: int = 5) -> bool:
    """True if the table's first rows contain Schedule of Activities/Events wording (so we prefer real SoA).
    Accepts many common alternative names (visit schedule, study calendar, flow chart, etc.).
    Returns False if the table has Glossary-style headers (Term / Definition)."""
    try:
        if _table_has_glossary_headers(df, max_header_rows):
            return False
        nrows = min(max_header_rows, len(df))
        ncols = len(df.columns)
        text = ""
        for r in range(nrows):
            for c in range(ncols):
                text += " " + str(df.iloc[r, c]).lower()
        text = re.sub(r"\s+", " ", text)
        return bool(
            re.search(r"schedule\s+of\s+(activities|events|assessments|procedures|evaluations|tests)", text)
            or re.search(r"soa\s*\(|activities\s+schedule", text)
            or re.search(r"assessment\s+schedule|visit\s+schedule|study\s+schedule|study\s+calendar|evaluation\s+schedule|procedure\s+schedule", text)
            or re.search(r"table\s*\d+[-\s]*\d*\s*(assessment|visit|study)?\s*schedule", text)
            or re.search(r"flow\s*chart|flowchart|study\s+flow", text)
            or (re.search(r"\bschedule\b", text) and (re.search(r"\bvisit\b", text) or re.search(r"\bperiod\b", text) or re.search(r"\bday\b|\bweek\b", text)))
        )
    except Exception:
        return False


def _stitch_soa_tables_consecutive_pages(
    tables: List[Tuple[int, Any]],
) -> List[Tuple[int, Any]]:
    """Cross-page table reconstruction: when SoA table continues on next page with same column count,
    stitch body rows from the next page onto the first table so headers from page N apply to page N+1.
    Returns list of (page_num, df) with consecutive same-column tables merged."""
    if not tables or len(tables) < 2:
        return list(tables)
    try:
        import pandas as pd
    except ImportError:
        return list(tables)
    sorted_tables = sorted(tables, key=lambda x: (x[0], 0))
    result: List[Tuple[int, Any]] = []
    header_words = _soa_continuation_header_words()
    for page_num, df in sorted_tables:
        if not hasattr(df, "columns") or len(df) == 0:
            result.append((page_num, df))
            continue
        ncols = len(df.columns)
        if result:
            prev_page, prev_df = result[-1]
            if prev_page == page_num - 1 and len(prev_df.columns) == ncols and len(prev_df) > 0:
                # Continuation: same columns, next page. Append rows from this page (skip first row if it looks like header).
                start = 0
                if len(df) > 0 and ncols > 0:
                    first_cell = str(df.iloc[0, 0]).strip().lower()
                    if first_cell in header_words or (len(first_cell) < 25 and re.search(r"visit|v\s*\d|activity|assessment|procedure", first_cell)):
                        start = 1
                if start < len(df):
                    try:
                        tail = df.iloc[start:]
                        merged = pd.concat([prev_df, tail], ignore_index=True)
                        result[-1] = (prev_page, merged)
                    except Exception:
                        result.append((page_num, df))
                else:
                    result.append((page_num, df))
                continue
        result.append((page_num, df))
    return result


def _extract_datasets_from_tables(
    pdf_path: str,
    tables: Optional[List[Tuple[int, Any]]] = None,
    pages: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[List[str], Optional[List[List[str]]], Dict[str, List[str]]]:
    """Extract unique dataset names and visit mappings from Schedule of Activities (SoA) tables.

    Returns (list of dataset names, optional SoA table as list of rows for UI, dataset→visit mapping).

    Process:
    1. Only consider tables on pages whose text contains "Schedule of Assessments" or "Schedule of Activities" or "schedule of visits" (when pages provided).
    2. Reject tables with Glossary-style headers (Term / Definition).
    3. Check for GPT-extracted datasets from image-based SoA tables (if available).
    4. Prefer tables whose first rows contain SoA wording.
    5. For each table: try orientations until one is understood (has a visit row).
    6. Only include rows that have at least one X, S, XS, or dot in the visit columns.
    7. Extract visit mappings by reading X/S/dot marks in table cells.
    """
    global _gpt_image_datasets_cache
    collected: List[str] = []
    seen: set = set()
    soa_table_rows: Optional[List[List[str]]] = None
    table_visit_mapping: Dict[str, List[str]] = {}

    # Build page text map for SoA title anchoring (only consider tables on pages with SoA section title)
    page_text_by_num: Dict[int, str] = {}
    if pages:
        for p in pages:
            if isinstance(p, dict):
                page_num = p.get("page", 0)
                page_text_by_num[page_num] = (p.get("text") or "").strip()

    # If GPT image cache has content → merge it immediately (no "not tables" check). Do not return early;
    # continue processing all tables (text + OCR) below for best combined output.
    if _gpt_image_datasets_cache:
        gpt_datasets_count = 0
        for page_num, gpt_result in _gpt_image_datasets_cache.items():
            datasets = gpt_result.get("datasets", [])
            mapping = gpt_result.get("dataset_visit_mapping", {})
            for dataset in datasets:
                key = dataset.lower().strip()
                if key and key not in seen:
                    seen.add(key)
                    collected.append(dataset)
                    gpt_datasets_count += 1
            # Merge visit mappings (GPT results take precedence for same dataset)
            for dataset, visits in mapping.items():
                key = dataset.lower().strip()
                if key and visits:
                    table_visit_mapping[key] = visits
        # Clear cache after use
        _gpt_image_datasets_cache = {}
        if gpt_datasets_count > 0:
            logger.info("Merged GPT-extracted datasets from image SoA tables: %d datasets", gpt_datasets_count)
    
    if tables is None:
        tables = _extract_tables_camelot_raw(pdf_path)

    if not tables:
        logger.warning("Dataset extraction: no tables found from PDF (pdfplumber/Camelot/OCR)")
        return (collected, soa_table_rows, table_visit_mapping)

    # Cross-page reconstruction: stitch tables that continue on next page (same column count); reuse headers from first page
    # IMPORTANT: Stitch BEFORE filtering by SoA title, so continuation pages are included even if they don't have the title text
    tables = _stitch_soa_tables_consecutive_pages(tables)

    # Anchor to SoA title: include tables on SoA pages and all continuation pages (SoA can span 10+ pages)
    if page_text_by_num and tables:
        soa_page_nums = {p for p, text in page_text_by_num.items() if _page_has_soa_title(text)}
        # Include every page that is in or follows an SoA page (run of up to SOA_CONTINUATION_MAX_PAGES after each SoA page)
        try:
            continuation_max = min(30, max(10, int(os.getenv("SOA_CONTINUATION_MAX_PAGES", "20"))))
        except ValueError:
            continuation_max = 20
        included_pages = set()
        max_page_in_tables = max((t[0] for t in tables), default=0)
        for sp in soa_page_nums:
            for q in range(sp, min(sp + continuation_max, max_page_in_tables + 2)):
                included_pages.add(q)
        if soa_page_nums:
            tables_on_soa_pages = [(p, df) for p, df in tables if p in included_pages]
            if tables_on_soa_pages:
                logger.info("Filtered to %d SoA tables (pages %s–%s) from %d total tables", len(tables_on_soa_pages), min(included_pages), max(included_pages), len(tables))
                tables = tables_on_soa_pages
            else:
                logger.warning("No tables on SoA/continuation pages; using all %d tables as fallback", len(tables))
        else:
            logger.warning(
                "No pages with 'Schedule of Assessments/Activities/Visits' title; using all %d tables as fallback",
                len(tables),
            )

    # Reject Glossary tables (Term / Definition); prefer tables that look like SoA by title
    soa_tables = [(p, df) for p, df in tables if _table_looks_like_soa(df) and not _table_has_glossary_headers(df)]
    other_soa_layout_tables = [(p, df) for p, df in tables if (p, df) not in soa_tables and not _table_has_glossary_headers(df)]
    for _page_num, df in soa_tables + other_soa_layout_tables:
        df_work, visit_row, procedure_col = _soa_table_with_rotation(df)
        if visit_row is not None:
            if soa_table_rows is None:
                soa_table_rows = _dataframe_to_soa_rows(df_work)
            names, _ = _extract_dataset_names_from_soa_table_best_column(df_work, visit_row)
            for name in names:
                key = name.lower().strip()
                if key and key not in seen:
                    seen.add(key)
                    collected.append(name)
            # Extract visit mappings from table structure (X marks)
            mapping = _extract_dataset_visit_mapping_from_table(df_work, visit_row, procedure_col)
            for dataset, visits in mapping.items():
                key = dataset.lower().strip()
                if key:
                    # Merge with existing mappings (table takes precedence)
                    if key not in table_visit_mapping or not table_visit_mapping[key]:
                        table_visit_mapping[key] = visits
        else:
            # No visit row: treat as continuation of SoA, or single table with no detected header row — still try to get names from first column
            start_row = -1
            try:
                if len(df) > 0 and len(df.columns) > 0:
                    first_cell = str(df.iloc[0, 0]).lower().strip()
                    header_words = _soa_continuation_header_words()
                    if first_cell in header_words or (len(first_cell) < 20 and re.search(r"visit|v\s*\d", first_cell)):
                        start_row = 0
            except Exception:
                pass
            # _extract_dataset_names_from_soa_table uses second arg as visit_row_index: -1 => use all rows, 0 => skip first row
            for name in _extract_dataset_names_from_soa_table(df, start_row):
                key = name.lower().strip()
                if key and key not in seen:
                    seen.add(key)
                    collected.append(name)
    if not collected and tables:
        logger.warning(
            "Dataset extraction: 0 datasets from %d table(s). Possible causes: no visit row detected in table structure, "
            "or no rows with X/S/dot marks in visit columns, or SOA_CLINICAL_SCORE_MIN filtering out rows. "
            "Check that the Schedule of Assessments table has a clear header row and X (or similar) marks in the grid.",
            len(tables),
        )
    return collected, soa_table_rows, table_visit_mapping


# ---------------------------------------------------------------------------
# Step 3 — Visit extraction (text + optional table via Camelot)
# ---------------------------------------------------------------------------

def _is_valid_visit_name(name: str) -> bool:
    """Reject garbage: single char, 'Visit N', 'Day N', timepoint-in-name, or too short."""
    if not name or len(name) < 4:
        return False
    name = name.strip()
    if re.match(r"^Visit\s+\d+$", name, re.IGNORECASE):
        return False
    if re.match(r"^Day\s+-?\d+", name, re.IGNORECASE):
        return False
    # Reject names that contain timepoint (e.g. "R - Day 0", "Screening Day -28")
    if re.search(r"\bDay\s+-?\d+", name, re.IGNORECASE) or re.search(r"\bWeek\s+\d+", name, re.IGNORECASE):
        return False
    if re.match(r"^[A-Za-z]\s*[-–]\s*", name):  # single letter + dash e.g. "R - "
        return False
    if name in ("R", "S", "E", "(", ")", ",", "•", "–", "-", "B", "A", "T", "W", "a", "f", "m", "d", "1", "t"):
        return False
    if re.match(r"^[^\w\s]{0,2}$", name):
        return False
    return True


def _day_from_timepoint(timepoint: str, visit_name: str, index: int) -> Optional[int]:
    """Infer study day from timepoint string or visit name."""
    if not timepoint:
        timepoint = ""
    timepoint_lower = timepoint.lower()
    name_lower = (visit_name or "").lower()
    # Days -28 to -1, Before screening, etc.
    m = re.search(r"day\s*(-?\d+)", timepoint_lower)
    if m:
        return int(m.group(1))
    m = re.search(r"days?\s*(-?\d+)\s*to\s*(-?\d+)", timepoint_lower)
    if m:
        return int(m.group(1))  # use start day
    m = re.search(r"week\s*(\d+)", timepoint_lower)
    if m:
        return int(m.group(1)) * 7
    if "screening" in name_lower or "screen" in name_lower:
        return -28 if "day" not in timepoint_lower else -14
    if "baseline" in name_lower or "randomi" in name_lower:
        return 0
    if "end of treatment" in name_lower or "eot" in name_lower or "eos" in name_lower:
        return 84  # typical 12 weeks
    if "follow" in name_lower or "safety" in name_lower:
        return 105  # e.g. Day 105
    if "run-in" in name_lower or "optional" in name_lower:
        return -42  # before screening
    return index * 28  # fallback

def extract_visits_from_narrative(pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Extract visits from narrative text using explicit patterns. Expands ranges (Visits 3-7 → V3..V7).
    Supports: "Visit N : Name", "Visits N - M : Name", "Name (Visit N)", "Name (Visits X to Y)".
    Returns list of dicts with: visit_id (V1), visit_num (int), visit_name, study_day (int or string), evidence, confidence.
    Scans per-page so evidence includes the correct page number.
    """
    visits: List[Dict[str, Any]] = []
    seen_ids: set = set()
    pat_visit = re.compile(
        r"(?:^|\n|\u2022|\•)\s*Visit\s+(\d+)\s*:\s*([^\n]+)",
        re.IGNORECASE,
    )
    pat_range = re.compile(
        r"Visits\s+(\d+)\s*-\s*(\d+)\s*:\s*([^(\n]+?)(?=\s*\.|,|\n|$)",
        re.IGNORECASE,
    )
    # Name (Visit N) e.g. "Baseline Visit (Visit 2)"
    pat_heading_visit = re.compile(
        r"([^\n(]+?)\s*\(\s*Visit\s+(\d+)\s*\)",
        re.IGNORECASE,
    )
    # Name (Visits X to Y) or Name (Visits X-Y) e.g. "12-week Treatment Period (Visits 3 to 8)"
    pat_heading_range_to = re.compile(
        r"([^\n(]+?)\s*\(\s*Visits\s+(\d+)\s+to\s+(\d+)\s*\)",
        re.IGNORECASE,
    )
    pat_heading_range_hyphen = re.compile(
        r"([^\n(]+?)\s*\(\s*Visits\s+(\d+)\s*[-–]\s*(\d+)\s*\)",
        re.IGNORECASE,
    )

    for p in pages:
        text = p.get("text") or ""
        page_num = p.get("page", 0)
        # Visit N : Name
        for m in pat_visit.finditer(text):
            num_str = m.group(1)
            line = (m.group(2) or "").strip()
            line = re.sub(r"\s+", " ", line).strip()

            day_str = None
            window = None

            win_m = re.search(r"\bDays?\s+(-?\d+)\s+to\s+(-?\d+)\b", line, re.IGNORECASE)
            if win_m:
                window = f"Days {win_m.group(1)} to {win_m.group(2)}"
            else:
                day_m = re.search(r"\bDay\s*(-?\d+)\b", line, re.IGNORECASE)
                if day_m:
                    day_str = day_m.group(1)

            name = line.split(",")[0].strip()

            if not name or len(name) > 80 or not _is_valid_visit_name(name):
                continue
            vid = f"V{num_str}"
            if vid in seen_ids:
                continue
            seen_ids.add(vid)
            day: Any = int(day_str) if day_str else None
            if day is None and window:
                day_m = re.search(r"(-?\d+)\s+to\s+-?\d+", window)
                if day_m:
                    day = int(day_m.group(1))
            study_day: Any = day if day is not None else (window.strip() if window else None)
            visits.append({
                "visit_id": vid,
                "visit_num": int(num_str),
                "visit_name": name,
                "name": name,
                "study_day": study_day,
                "day": day,
                "timepoint": f"Day {day}" if isinstance(day, int) else (window or None),
                "evidence": _evidence(page_num, m.group(0)[:200]),
                "confidence": 0.85,
                "raw_source": "narrative",
            })
        # Visits N - M : Name
        for m in pat_range.finditer(text):
            start, end, name = int(m.group(1)), int(m.group(2)), (m.group(3) or "").strip()
            name = re.sub(r"\s+", " ", name).strip()
            if not name or len(name) > 80:
                continue
            if start > end:
                start, end = end, start
            for num in range(start, end + 1):
                vid = f"V{num}"
                if vid in seen_ids:
                    continue
                seen_ids.add(vid)
                visits.append({
                    "visit_id": vid,
                    "visit_num": num,
                    "visit_name": name,
                    "name": name,
                    "study_day": None,
                    "day": None,
                    "timepoint": None,
                "evidence": _evidence(page_num, m.group(0)[:200]),
                "confidence": 0.75,
                "raw_source": "narrative",
            })

        # Name (Visit N) e.g. "Baseline Visit (Visit 2)"
        for m in pat_heading_visit.finditer(text):
            name = (m.group(1) or "").strip()
            name = re.sub(r"\s+", " ", name).strip()
            num_str = m.group(2)
            if not name or len(name) > 80 or not _is_valid_visit_name(name):
                continue
            vid = f"V{num_str}"
            if vid in seen_ids:
                continue
            seen_ids.add(vid)
            visits.append({
                "visit_id": vid,
                "visit_num": int(num_str),
                "visit_name": name,
                "name": name,
                "study_day": None,
                "day": None,
                "timepoint": None,
                "evidence": _evidence(page_num, m.group(0)[:200]),
                "confidence": 0.8,
                "raw_source": "narrative",
            })

        # Name (Visits X to Y) or (Visits X-Y) e.g. "12-week Treatment Period (Visits 3 to 8)"
        for m in pat_heading_range_to.finditer(text):
            name = (m.group(1) or "").strip()
            name = re.sub(r"\s+", " ", name).strip()
            start, end = int(m.group(2)), int(m.group(3))
            if start > end:
                start, end = end, start
            if not name or len(name) > 80:
                continue
            for num in range(start, end + 1):
                vid = f"V{num}"
                if vid in seen_ids:
                    continue
                seen_ids.add(vid)
                visits.append({
                    "visit_id": vid,
                    "visit_num": num,
                    "visit_name": name,
                    "name": name,
                    "study_day": None,
                    "day": None,
                    "timepoint": None,
                    "evidence": _evidence(page_num, m.group(0)[:200]),
                    "confidence": 0.75,
                    "raw_source": "narrative",
                })
        for m in pat_heading_range_hyphen.finditer(text):
            name = (m.group(1) or "").strip()
            name = re.sub(r"\s+", " ", name).strip()
            start, end = int(m.group(2)), int(m.group(3))
            if start > end:
                start, end = end, start
            if not name or len(name) > 80:
                continue
            for num in range(start, end + 1):
                vid = f"V{num}"
                if vid in seen_ids:
                    continue
                seen_ids.add(vid)
                visits.append({
                    "visit_id": vid,
                    "visit_num": num,
                    "visit_name": name,
                    "name": name,
                    "study_day": None,
                    "day": None,
                    "timepoint": None,
                    "evidence": _evidence(page_num, m.group(0)[:200]),
                    "confidence": 0.75,
                    "raw_source": "narrative",
                })

    visits.sort(key=lambda v: (v.get("visit_num") or 999, v.get("visit_id") or ""))
    return visits


def derive_visit_days(
    visits: List[Dict[str, Any]], full_text: str
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Anchor extraction from narrative: dosing days (Days 0, 14, 28,...), Day 105, Baseline→Day 0.
    Week N → N*7. Compute days_since_previous_visit when both adjacent have integer study_day.
    Returns (visits_with_updated_days, visit_interval_summary).
    """
    text_lower = full_text.lower()
    # Dosing day list: "Days 0, 14, 28, 42, 56, 70" or "on Days 0, 14, 28..."
    dosing_days: List[int] = []
    dosing_m = re.search(
        r"days?\s+(-?\d+(?:\s*,\s*-?\d+)*)",
        full_text,
        re.IGNORECASE,
    )
    if dosing_m:
        dosing_days = [int(x.strip()) for x in re.findall(r"-?\d+", dosing_m.group(1))]
        dosing_days = sorted(set(dosing_days))

    # Day 105 for follow-up / safety
    if re.search(r"day\s+105", text_lower):
        if 105 not in dosing_days:
            dosing_days = sorted(set(dosing_days + [105]))

    visits = [dict(v) for v in visits]
    # Map visit names to days: Baseline/Randomisation → 0; Week N → N*7; assign from dosing_days by order
    for i, v in enumerate(visits):
        name = (v.get("visit_name") or v.get("name") or "").lower()
        if v.get("day") is not None and isinstance(v.get("day"), (int, float)):
            continue
        if "baseline" in name or "randomi" in name:
            v["day"] = 0
            v["study_day"] = 0
        elif "screening" in name or "screen" in name:
            if v.get("day") is None:
                v["day"] = -28
                v["study_day"] = -28
        elif "follow" in name or "safety" in name:
            v["day"] = 105
            v["study_day"] = 105
        elif "week" in name:
            w = re.search(r"week\s*(\d+)", name)
            if w:
                d = int(w.group(1)) * 7
                v["day"] = d
                v["study_day"] = d
        elif dosing_days and i < len(dosing_days):
            v["day"] = dosing_days[i]
            v["study_day"] = dosing_days[i]

    # days_since_previous_visit and interval summary
    intervals_days: List[Optional[int]] = []
    for i in range(1, len(visits)):
        prev_day = visits[i - 1].get("day")
        curr_day = visits[i].get("day")
        if prev_day is not None and isinstance(prev_day, (int, float)) and curr_day is not None and isinstance(curr_day, (int, float)):
            gap = int(curr_day) - int(prev_day)
            intervals_days.append(gap)
            visits[i]["days_since_previous_visit"] = gap
        else:
            intervals_days.append(None)
            visits[i]["days_since_previous_visit"] = None

    # Mode of intervals (most common)
    int_intervals = [x for x in intervals_days if x is not None]
    most_common_interval_days: Optional[int] = None
    if int_intervals:
        from collections import Counter
        counts = Counter(int_intervals)
        most_common_interval_days = counts.most_common(1)[0][0]

    visit_interval_summary = {
        "intervals_days": intervals_days,
        "most_common_interval_days": most_common_interval_days,
    }
    return visits, visit_interval_summary


# Footnote letters to strip from dataset names (narrative bullets)
_FOOTNOTE_LETTERS = re.compile(r"^[a-k]\s*$|[\s,]\s*[a-k]\s*$", re.IGNORECASE)


def _normalize_dataset_name_for_narrative(name: str) -> str:
    """Strip footnote letters (b, c, d, e, f, g, h, i, j, k) from end of dataset name."""
    name = (name or "").strip()
    name = re.sub(r"\s*[a-k]\s*$", "", name, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", name).strip()


def _expand_visit_ref_to_ids(ref: str) -> List[str]:
    """Expand (Visit 8), (Visits 3-7), (Visits 4, 6 and 8) to [V8], [V3,V4,V5,V6,V7], [V4,V6,V8]."""
    ref = (ref or "").strip()
    if not ref:
        return []
    ids: List[str] = []
    # Visits 3-7 or Visit 3 - 7
    range_m = re.search(r"Visits?\s*(\d+)\s*[-–]\s*(\d+)", ref, re.IGNORECASE)
    if range_m:
        lo, hi = int(range_m.group(1)), int(range_m.group(2))
        if lo > hi:
            lo, hi = hi, lo
        for n in range(lo, hi + 1):
            ids.append(f"V{n}")
        return ids
    # List: Visits 4, 6 and 8 or Visit 4, 6, 8 (check before single so we get all numbers)
    nums = re.findall(r"\d+", ref)
    if len(nums) > 1:
        return [f"V{n}" for n in nums]
    # Single Visit 8 or V8
    single_m = re.search(r"Visit\s*(\d+)|V\s*(\d+)", ref, re.IGNORECASE)
    if single_m:
        n = single_m.group(1) or single_m.group(2)
        return [f"V{n}"]
    if nums:
        return [f"V{n}" for n in nums]
    return ids


def extract_dataset_visit_mapping_from_narrative(pages: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """
    Parse narrative bullets with parenthetical visit refs: (Visit 8), (Visits 3-7), (Visits 4, 6 and 8).
    Normalize dataset names (strip footnote letters). Expand visit ranges. Only assign when explicit.
    """
    mapping: Dict[str, List[str]] = {}
    # Pattern: bullet line ending with (Visit N) or (Visits N-M) or (Visits N, M and P)
    visit_ref_pat = re.compile(
        r"\(Visits?\s*\d+(?:\s*[-–]\s*\d+|\s*,\s*\d+(?:\s+and\s+\d+)*)?\)|\(all\s+visits?\)",
        re.IGNORECASE,
    )
    for p in pages:
        text = p.get("text") or ""
        page_num = p.get("page", 0)
        for line in text.splitlines():
            line = line.strip()
            if not line or len(line) < 10:
                continue
            # Find parenthetical visit reference(s)
            refs = visit_ref_pat.findall(line)
            if not refs:
                continue
            # Dataset name = line before the first (Visit ...), normalized
            before = re.sub(r"\(Visits?[^)]*\)", "", line, count=1).strip()
            before = re.sub(r"^[\s•\-*]\s*", "", before)
            dataset_name = _normalize_dataset_name_for_narrative(before)
            if not dataset_name or len(dataset_name) < 3:
                continue
            if dataset_name.lower() in ("all", "none", "n/a", "other"):
                continue
            visit_ids: List[str] = []
            for ref in refs:
                ref_clean = ref.strip("()")
                if re.match(r"all\s+visits?", ref_clean, re.IGNORECASE):
                    continue  # "all visits" → don't expand to specific list; skip or add all later if needed
                visit_ids.extend(_expand_visit_ref_to_ids(ref_clean))
            visit_ids = sorted(set(visit_ids), key=lambda x: (len(x), x))
            if visit_ids:
                mapping[dataset_name] = list(visit_ids)
    return mapping


def _extract_visits_from_text(pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Parse visit schedule from Study Flowchart, Visit Schedule, Schedule of Assessments, etc."""
    visit_keywords = re.compile(
        r"Visit\s+Schedule|Schedule\s+of\s+Assessments|Study\s+Schedule|Assessment\s+Schedule|Study\s+Flowchart|Study\s+Flow|Visit\s+description|Visit\s+Name|Visit\s+\d+",
        re.IGNORECASE
    )
    # Table-like: "Visit 0" / "Visit 1" then FULL name then timepoint (greedy name so we get "Screening" not "S")
    # Name is (.+?) minimal until we hit timepoint; require name at least 4 chars
    visit_table_row = re.compile(
        r"Visit\s+(\d+)\s+(.+?)\s+(Before\s+screening|Days?\s+(-?\d+)(?:\s+to\s+-?\d+)?|Day\s+(-?\d+)|Week\s+(\d+))",
        re.IGNORECASE
    )
    simple_visit = re.compile(
        r"Visit\s+(\d+)\s*[\.:\s]+\s*(.+?)(?:\s+[-–]\s+)?(?:Before\s+screening|Days?\s+(-?\d+)(?:\s+to\s+-?\d+)?|Day\s+(-?\d+)|Week\s+(\d+))?",
        re.IGNORECASE | re.MULTILINE
    )
    # Multi-line table: "Visit 0" on one line, next line "Run-in (optional)", then "Before screening"
    visits: List[Dict[str, Any]] = []
    seen: set = set()

    for pg in pages:
        lines = pg["text"].splitlines()
        for i, line in enumerate(lines):
            line_stripped = line.strip()
            visit_num_m = re.match(r"^Visit\s+(\d+)\s*$", line_stripped, re.IGNORECASE)
            if visit_num_m:
                # Prefer indented next line(s) as visit name (table layout); else any valid next line
                name_candidate = None
                for j in range(i + 1, min(i + 4, len(lines))):
                    candidate_raw = lines[j]
                    candidate = re.sub(r"\s+", " ", candidate_raw.strip())
                    if not candidate or len(candidate) > 80:
                        continue
                    if _is_valid_visit_name(candidate):
                        # Prefer line that was indented (2+ spaces or tab) as it's likely the name column
                        if re.match(r"^[\s\t]{2,}.+", candidate_raw):
                            name_candidate = candidate
                            break
                        if name_candidate is None:
                            name_candidate = candidate
                if name_candidate and 4 <= len(name_candidate) <= 80:
                    num = visit_num_m.group(1)
                    key = (num, name_candidate)
                    if key not in seen:
                        seen.add(key)
                        day = _day_from_timepoint("", name_candidate, len(visits))
                        visits.append({
                            "visit_id": f"V{num}",
                            "visit_name": name_candidate,
                            "timepoint": f"Day {day}" if day is not None else None,
                            "window": None,
                            "day": day,
                            "raw_source": "text",
                            "evidence": _evidence(pg["page"], line_stripped + " / " + name_candidate[:100]),
                        })
        t = pg["text"]
        page_num = pg["page"]
        # Try table-style rows first (Visit N  Name  Timepoint)
        for m in visit_table_row.finditer(t):
            num = m.group(1)
            name = (m.group(2) or "").strip()
            name = re.sub(r"\s+", " ", name).strip()
            # Timepoint: group 3 = "Before screening" or full match; 4,5,6 = day/week numbers
            before_screen = m.group(3) and "before" in (m.group(3) or "").lower()
            d1 = m.group(4)  # Days -28 to -1
            d2 = m.group(5)  # Day 0
            w = m.group(6)   # Week 12
            if len(name) > 80:
                name = name[:80]
            if not _is_valid_visit_name(name):
                continue
            day = None
            if before_screen:
                day = -42
            elif d1:
                day = int(d1)
            elif d2:
                day = int(d2)
            elif w:
                day = int(w) * 7
            if day is None and "screening" in name.lower():
                day = -28
            elif day is None and "baseline" in name.lower():
                day = 0
            key = (num, name)
            if key not in seen:
                seen.add(key)
                timepoint_str = f"Day {day}" if day is not None else (m.group(0)[-40:] if m.group(0) else None)
                visits.append({
                    "visit_id": f"V{num}",
                    "visit_name": name,
                    "timepoint": timepoint_str,
                    "window": None,
                    "day": day,
                    "raw_source": "text",
                    "evidence": _evidence(page_num, m.group(0)[:200]),
                })
        # Simple pattern: Visit N  Name  Day X / Week X
        for m in simple_visit.finditer(t):
            num, name, d1, d2, w = m.group(1), (m.group(2) or "").strip(), m.group(3), m.group(4), m.group(5)
            name = re.sub(r"\s+", " ", name).strip()
            if not name or len(name) > 80 or not _is_valid_visit_name(name):
                continue
            key = (num, name)
            if key in seen:
                continue
            day_str = d1 or d2 or w
            day = int(d1) if d1 else (int(d2) if d2 else (int(w) * 7 if w else None))
            if day is None:
                day = _day_from_timepoint("", name, len(visits))
            seen.add(key)
            visits.append({
                "visit_id": f"V{num}",
                "visit_name": name,
                "timepoint": f"Day {day}" if day is not None else None,
                "window": None,
                "day": day,
                "raw_source": "text",
                "evidence": _evidence(page_num, m.group(0)[:200]),
            })
        # If we have flowchart/schedule section but no table match, try line-by-line.
        # Strip timepoint from end of line so "Visit 1 R - Day 0" -> name rejected; "Visit 1 Screening Day -28" -> name = "Screening"
        if visit_keywords.search(t):
            for line in t.splitlines():
                line = line.strip()
                mm = re.match(r"Visit\s+(\d+)\s+(.+)", line, re.IGNORECASE)
                if mm:
                    rest = mm.group(2).strip()
                    # If line ends with timepoint (Day N, Week N, Before screening), take name as part before it
                    tp_match = re.search(
                        r"\s+(Before\s+screening|Days?\s+(-?\d+)(?:\s+to\s+-?\d+)?|Day\s+(-?\d+)|Week\s+(\d+))\s*$",
                        rest, re.IGNORECASE
                    )
                    if tp_match:
                        name = rest[: tp_match.start()].strip()
                        name = re.sub(r"\s+", " ", name)
                        # Groups: 1=full timepoint, 2=Days range first number (d1), 3=Day single (d2), 4=Week N (w)
                        d1 = tp_match.group(2)
                        d2 = tp_match.group(3)
                        w = tp_match.group(4)
                        day = -42 if (tp_match.group(1) and "before" in tp_match.group(1).lower()) else (
                            int(d1) if d1 else (int(d2) if d2 else (int(w) * 7 if w else None)))
                    else:
                        name = re.sub(r"\s+", " ", rest)
                        day = _day_from_timepoint(name, name, len(visits))
                    if 4 <= len(name) <= 80 and _is_valid_visit_name(name) and (mm.group(1), name) not in seen:
                        seen.add((mm.group(1), name))
                        visits.append({
                            "visit_id": f"V{mm.group(1)}",
                            "visit_name": name,
                            "timepoint": f"Day {day}" if day is not None else None,
                            "window": None,
                            "day": day,
                            "raw_source": "text",
                            "evidence": _evidence(page_num, line[:200]),
                        })
    # Sort by day when available
    def sort_key(v):
        d = v.get("day")
        if d is not None:
            return (0, d)
        return (1, 0)
    visits.sort(key=sort_key)
    return visits


def _extract_visits_from_tables_list(tables: List[Tuple[int, Any]]) -> List[Dict[str, Any]]:
    """Build visit list from pre-extracted (page_num, df) tables. Same logic as table visit parsing."""
    tables_visits: List[Dict[str, Any]] = []
    keywords = ["visit", "week", "day", "window", "cycle", "screening", "baseline", "name", "timepoint"]
    for page_num, df in tables:
        try:
            header_row = df.iloc[0].astype(str).str.strip().str.lower()
            header = " ".join(header_row)
            if not any(kw in header for kw in keywords):
                continue
            col_visit = None
            col_name = None
            col_timepoint = None
            for c, h in enumerate(header_row):
                if re.match(r"^visit\s*(\d*)$", h) or h == "visit":
                    col_visit = c
                if "name" in h and "visit" in h.lower():
                    col_name = c
                elif h == "name" and col_name is None:
                    col_name = c
                if "timepoint" in h or "day" in h or "week" in h:
                    col_timepoint = c if col_timepoint is None else col_timepoint
            if col_name is None:
                col_name = 1 if col_visit == 0 and df.shape[1] > 1 else 0
            if col_visit is None:
                col_visit = 0
            if col_timepoint is None:
                col_timepoint = 2 if df.shape[1] > 2 else 1
            for idx, row in df.iterrows():
                if idx == 0:
                    continue
                visit_cell = str(row.iloc[col_visit]).strip() if col_visit < len(row) else ""
                name_cell = str(row.iloc[col_name]).strip() if col_name < len(row) else ""
                timepoint_cell = str(row.iloc[col_timepoint]).strip() if col_timepoint < len(row) else ""
                if not name_cell or len(name_cell) > 80:
                    continue
                if not _is_valid_visit_name(name_cell):
                    continue
                num_m = re.search(r"(\d+)", visit_cell)
                num = num_m.group(1) if num_m else str(len(tables_visits) + 1)
                day = None
                day_m = re.search(r"day\s*(-?\d+)", timepoint_cell, re.IGNORECASE)
                week_m = re.search(r"week\s*(\d+)", timepoint_cell, re.IGNORECASE)
                if day_m:
                    day = int(day_m.group(1))
                elif week_m:
                    day = int(week_m.group(1)) * 7
                else:
                    day = _day_from_timepoint(timepoint_cell, name_cell, len(tables_visits))
                tables_visits.append({
                    "visit_id": f"V{num}",
                    "visit_name": name_cell,
                    "timepoint": timepoint_cell or (f"Day {day}" if day is not None else None),
                    "window": str(row.iloc[3]).strip() if len(row) > 3 else None,
                    "day": day,
                    "raw_source": "table",
                    "evidence": _evidence(page_num, name_cell[:200]),
                })
        except Exception as e:
            logger.debug("Skip table on page %s: %s", page_num, e)
    return tables_visits


def _extract_visits_from_tables(pdf_path: str, pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Use Camelot to extract schedule tables. Uses only SoA-like tables to avoid noise (e.g. 'Visit 1-6')."""
    tables = _extract_tables_camelot_raw(pdf_path)
    soa_only = [(p, df) for p, df in tables if _table_looks_like_soa(df)]
    return _extract_visits_from_tables_list(soa_only)


# Visit truth source: do not trust table when it looks like timepoints/columns. Prefer narrative.
TABLE_VISIT_COUNT_MAX_PLAUSIBLE = 25
TABLE_VISIT_COUNT_MIN = 3
_VISIT_LABEL_PATTERN = re.compile(
    r"^(Visit\s*\d+|V\s*\d+|Week\s*\d+|Day\s*-?\d+|\d+\s*weeks?|Screening|Baseline|Run-?in|Follow-?up|EoT|EOS)",
    re.IGNORECASE,
)


def _table_visits_look_like_visits(table_visits: List[Dict[str, Any]]) -> bool:
    """True if table visit labels match Visit 1, V1, Week 2, Day 14, etc."""
    if not table_visits:
        return False
    names = [str(v.get("visit_name") or v.get("name") or "").strip() for v in table_visits]
    matches = sum(1 for n in names if n and _VISIT_LABEL_PATTERN.match(n))
    return matches >= min(3, len(names))


def _table_has_anchor_days(table_visits: List[Dict[str, Any]]) -> bool:
    """True if at least one visit has an integer study day (day or timepoint-derived)."""
    for v in table_visits:
        d = v.get("day")
        if d is not None and isinstance(d, (int, float)):
            return True
        tp = v.get("timepoint") or ""
        if re.search(r"day\s*-?\d+", tp, re.IGNORECASE) or re.search(r"week\s*\d+", tp, re.IGNORECASE):
            return True
    return False


def _table_days_monotonic(table_visits: List[Dict[str, Any]]) -> bool:
    """True if visit days are non-decreasing (or all None)."""
    days: List[Optional[int]] = []
    for v in table_visits:
        d = v.get("day")
        if d is not None and isinstance(d, (int, float)):
            days.append(int(d))
        else:
            days.append(None)
    if not days:
        return True
    prev = None
    for d in days:
        if d is not None:
            if prev is not None and d < prev:
                return False
            prev = d
    return True


def choose_visits_source(
    narrative_visits: List[Dict[str, Any]],
    table_visits: List[Dict[str, Any]],
    max_table_plausible: int = TABLE_VISIT_COUNT_MAX_PLAUSIBLE,
    min_table: int = TABLE_VISIT_COUNT_MIN,
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Prefer narrative visits unless table is clearly better. Deterministic, fast.
    Returns (chosen_visits, "narrative"|"table").
    """
    n_narr = len(narrative_visits)
    n_tab = len(table_visits)

    # Count narrative explicit visit IDs (V1, V2, Visit 1, etc.)
    narrative_explicit = sum(
        1 for v in narrative_visits
        if re.search(r"V\d+|Visit\s*\d+", v.get("visit_id") or v.get("visit_name") or "", re.IGNORECASE)
    )

    # Prefer narrative if: >= 3 explicit visit IDs, or table implausible, or table not visit-like, or table days bad
    if n_narr >= 3 and narrative_explicit >= 3:
        return narrative_visits, "narrative"
    if n_tab > max_table_plausible:
        return narrative_visits, "narrative"
    if n_tab >= min_table and not _table_visits_look_like_visits(table_visits):
        return narrative_visits, "narrative"
    if n_tab >= min_table and not _table_days_monotonic(table_visits):
        return narrative_visits, "narrative"
    if n_tab >= min_table and not _table_has_anchor_days(table_visits):
        return narrative_visits, "narrative"

    # Use table only if: labels look like visits, count plausible (3–25), at least one anchor day
    if n_tab >= min_table and n_tab <= max_table_plausible and _table_visits_look_like_visits(table_visits) and _table_has_anchor_days(table_visits) and _table_days_monotonic(table_visits):
        return table_visits, "table"

    return narrative_visits, "narrative"


def _merge_visits_and_summary(
    text_visits: List[Dict], table_visits: List[Dict]
) -> Tuple[List[Dict[str, Any]], int, str]:
    """Choose narrative vs table via choose_visits_source, then compute num_visits and summary."""
    visits, _ = choose_visits_source(text_visits, table_visits)
    num_visits = len(visits)
    if num_visits == 0:
        return [], 0, "No visit schedule extracted."
    names = [v.get("visit_name") or v.get("name") or "Visit" for v in visits]
    if num_visits >= 5:
        head = [names[0], names[1], names[2]] if num_visits >= 3 else names[:2]
        tail = [names[-2], names[-1]] if num_visits >= 2 else ([names[-1]] if names else [])
        mid_count = num_visits - len(head) - len(tail)
        if mid_count > 2:
            summary = " → ".join(head) + " → Treatment visits every 2 weeks ×" + str(mid_count) + " → " + " → ".join(tail)
        else:
            summary = " → ".join(names[:12])
    else:
        summary = " → ".join(names[:12])
    if len(names) > 12:
        summary += " ..."
    return visits, num_visits, summary


# ---------------------------------------------------------------------------
# Step 4 — Confidence scoring (already applied in _field)
# ---------------------------------------------------------------------------

# Step 5 — Backend-only TA/Indication validation (Ollama): correct from indication → TA thought process
def _normalize_indication_typos(text: str) -> str:
    """Fix common OCR/PDF typos in indication (e.g. 'C olitis' -> 'Colitis', 'U lcerative' -> 'Ulcerative')."""
    if not text or not text.strip():
        return text
    # Fix broken word: single letter + space + rest (e.g. "C olitis" -> "Colitis", "U lcerative" -> "Ulcerative")
    def _merge(m: re.Match) -> str:
        a, b = m.group(1), m.group(2)
        if len(b) < 2:
            return m.group(0)
        return a + b.capitalize()
    text = re.sub(r"\b([A-Za-z])\s+([a-z]+)\b", _merge, text)
    text = re.sub(r"\b([A-Z])\s+([A-Za-z][a-z]+)\b", lambda m: m.group(1) + m.group(2), text)
    return text.strip()


def _infer_ta_from_indication(indication: str) -> Optional[str]:
    """Infer Therapeutic Area from indication when Ollama is not used or fails. E.g. Ulcerative Colitis → Gastroenterology."""
    if not indication:
        return None
    ind_lower = re.sub(r"\s+", " ", indication.lower())
    if any(x in ind_lower for x in ("ulcerative colitis", "crohn", "ibd", "colitis", "inflammatory bowel", "ibs", "gerd", "barrett")):
        return "Gastroenterology"
    if any(x in ind_lower for x in ("nsclc", "carcinoma", "oncology", "cancer", "tumor", "melanoma", "leukemia", "lymphoma")):
        return "Oncology"
    if any(x in ind_lower for x in ("rheumatoid", "arthritis", "lupus", "psoriasis", "ankylosing")):
        return "Rheumatology"
    if any(x in ind_lower for x in ("diabetes", "metabolic", "obesity", "thyroid")):
        return "Metabolism / Endocrinology"
    if any(x in ind_lower for x in ("hypertension", "heart failure", "cardiovascular", "atrial fibrillation")):
        return "Cardiovascular"
    if any(x in ind_lower for x in ("alzheimer", "parkinson", "ms ", "multiple sclerosis", "neurology")):
        return "Neurology"
    return None


def _tables_to_text(tables: List[Tuple[int, Any]], max_chars: int = 50000) -> str:
    """
    Serialize full table content (all lines and cells) to a single string for LLM (ChatGPT/Ollama).
    Format: "Page N:\nRow 0: cell0 | cell1 | cell2\nRow 1: ..."
    """
    if not tables:
        return ""
    out: List[str] = []
    total = 0
    for page_num, df in tables:
        if total >= max_chars:
            break
        try:
            nrows = len(df)
            ncols = len(df.columns)
        except Exception:
            continue
        block = [f"Page {page_num}:"]
        for r in range(nrows):
            if total >= max_chars:
                break
            row_cells = []
            for c in range(ncols):
                try:
                    cell = str(df.iloc[r, c]).strip()
                except Exception:
                    cell = ""
                row_cells.append(cell if cell else "")
            line = "Row " + str(r) + ": " + " | ".join(row_cells)
            block.append(line)
            total += len(line) + 1
        out.append("\n".join(block))
    return "\n\n".join(out)


def _parse_llm_soa_table_structure(rag_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Parse the complete Schedule of Events table structure returned by the LLM (soa_column_headers, soa_rows).
    Derives visit_names, datasets, and dataset_visit_mapping generically from cell content using _cell_has_mark.
    Returns dict with keys: visit_names, datasets, dataset_visit_mapping, soa_table_rows (for UI).
    """
    out: Dict[str, Any] = {
        "visit_names": [],
        "datasets": [],
        "dataset_visit_mapping": {},
        "soa_table_rows": None,
    }
    # Ensure rag_result is a dict (defensive check)
    if not isinstance(rag_result, dict):
        logger.warning("_parse_llm_soa_table_structure received non-dict: %s", type(rag_result))
        return out
    headers = rag_result.get("soa_column_headers") or rag_result.get("visit_names")
    rows = rag_result.get("soa_rows")
    if not isinstance(headers, list) or not headers or not isinstance(rows, list):
        return out
    visit_names = [str(h).strip() for h in headers if (h is not None and str(h).strip())]
    if not visit_names:
        return out
    out["visit_names"] = visit_names
    datasets: List[str] = []
    mapping: Dict[str, List[str]] = {}
    table_rows: List[List[str]] = [visit_names]
    for row in rows:
        if not isinstance(row, dict):
            continue
        label = _clean_soa_label((row.get("label") or "").strip())
        cells = row.get("cells")
        if not isinstance(cells, list):
            cells = []
        cells = [str(c).strip() if c is not None else "" for c in cells]
        if not label or len(label) > _MAX_DATASET_LABEL_LEN:
            continue
        if _is_timepoint_name(label):
            continue
        low = label.lower()
        if low in _SOA_EXCLUDE_EXACT or _SOA_EXCLUDE_PATTERNS.search(low):
            continue
        # Only include rows that have at least one X, S, XS, or dot in the visit columns
        procedure_visits: List[str] = []
        for i, cell in enumerate(cells):
            if i < len(visit_names) and _cell_has_mark(cell):
                procedure_visits.append(visit_names[i])
        if not procedure_visits:
            continue  # Skip section headers and rows with no data marks
        # Keyword scoring: optionally only include rows that look like clinical data-bearing assessments
        min_score = _soa_clinical_score_min()
        if min_score > 0 and _clinical_data_bearing_score(label) < min_score:
            continue
        datasets.append(label)
        mapping[label] = procedure_visits
        table_rows.append([label] + cells)
    out["datasets"] = datasets
    out["dataset_visit_mapping"] = mapping
    out["soa_table_rows"] = table_rows
    return out


def _ollama_extract_datasets_from_table_content(table_content: str, timeout: int = 45) -> List[str]:
    """
    Send full Schedule of Activities table content (all lines and cells) to Ollama.
    Ollama interprets the table and returns only data collection / dataset names.
    """
    if not table_content or not table_content.strip():
        return []
    prompt = (
        "Below is the raw content of Schedule of Activities table(s) from a clinical trial protocol. "
        "Each block is 'Page N:' followed by 'Row i: cell1 | cell2 | ...' for every row and cell.\n\n"
        "From this table, extract every data collection activity or dataset/assessment name: "
        "e.g. Informed consent, Inclusion/exclusion criteria, Demographics, Vital Signs, Lab, ECG, "
        "Adverse Events, Concomitant medications, Physical exam, Procedures, Drug accountability, ePRO/Questionnaires. "
        "Ignore: version numbers (V1.0), section headers (Document, SYNOPSIS, TABLE OF CONTENTS), "
        "and long prose. Return a JSON array of strings: short labels only (e.g. 'Demographics'). "
        "Reply with nothing but the JSON array, e.g. [\"Informed consent\", \"Demographics\", \"Lab\"].\n\n"
        "Table content:\n" + table_content[:12000]
    )
    try:
        import requests
    except ImportError:
        return []
    try:
        resp = requests.post(
            "http://localhost:11434/api/generate",
            json={
                "model": "llama3.2",
                "prompt": prompt,
                "stream": False,
                "options": {"num_predict": 1000, "temperature": 0.1},
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        j = resp.json()
        full = (j.get("response") or "").strip()
        m = re.search(r"\[[\s\S]*?\]", full)
        if not m:
            return []
        parsed = json.loads(m.group(0))
        if isinstance(parsed, list) and len(parsed) > 0:
            out = [str(x).strip() for x in parsed if x and len(str(x).strip()) <= _MAX_DATASET_LABEL_LEN]
            return out
    except Exception as e:
        logger.debug("Ollama extract datasets from table failed: %s", e)
    return []


def _openai_filter_dataset_names(candidates: List[str], timeout: int = 25) -> List[str]:
    """
    Use OpenAI to keep only strings that can be dataset/assessment names (data collection activities).
    Returns filtered list; on failure returns original list.
    """
    if not candidates or len(candidates) > 150:
        return candidates
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return candidates
    candidates_str = "\n".join(f"- {s}" for s in candidates[:100])
    prompt = (
        "You are given a list of row labels from a clinical trial protocol (e.g. Schedule of Activities). "
        "Return ONLY those that can be data collection / dataset / assessment names "
        "(e.g. Demographics, Vital Signs, Laboratory, Adverse Events, Concomitant Medications, ePRO). "
        "Exclude: section headers, document titles, version strings (V1.0), generic words (Document, SYNOPSIS, TABLE OF CONTENTS). "
        "Reply with nothing but a JSON array of the valid dataset names, preserving original wording. "
        "Example: [\"Demographics\", \"Vital Signs\", \"Lab\"].\n\nLabels:\n" + candidates_str
    )
    try:
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            timeout=timeout,
        )
        text = (resp.choices[0].message.content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```\w*\n?", "", text).replace("```", "").strip()
        m = re.search(r"\[[\s\S]*?\]", text)
        if m:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, list) and len(parsed) > 0:
                out = [str(x).strip() for x in parsed if x and len(str(x).strip()) <= _MAX_DATASET_LABEL_LEN]
                if out:
                    return out
    except Exception as e:
        logger.debug("OpenAI filter dataset names failed: %s", e)
    return candidates


def _filter_dataset_names_with_llm(candidates: List[str]) -> List[str]:
    """
    Use LLM to keep only names that can be dataset/assessment names.
    Tries OpenAI first (if API key set), then Ollama. Returns original list if both fail.
    """
    if not candidates:
        return candidates
    filtered = _openai_filter_dataset_names(candidates)
    if filtered != candidates:
        logger.info("Filtered dataset names with OpenAI: %d -> %d", len(candidates), len(filtered))
        return filtered
    filtered = _ollama_structure_datasets(candidates)
    if filtered != candidates:
        logger.info("Filtered dataset names with Ollama: %d -> %d", len(candidates), len(filtered))
        return filtered
    return candidates


def _ollama_structure_datasets(raw_candidates: List[str], timeout: int = 20) -> List[str]:
    """
    Fallback: send raw row labels to Ollama when full table content was not used.
    """
    if not raw_candidates or len(raw_candidates) > 200:
        return raw_candidates
    candidates_str = "\n".join(f"- {s}" for s in raw_candidates[:100])
    prompt = (
        "You are given a list of row labels from a clinical trial Schedule of Activities table. "
        "Keep ONLY actual data collection activities or SDTM-style dataset/assessment names. "
        "Return a JSON array of strings. Reply with nothing but the JSON array.\n\nLabels:\n" + candidates_str
    )
    try:
        import requests
    except ImportError:
        return raw_candidates
    try:
        resp = requests.post(
            "http://localhost:11434/api/generate",
            json={"model": "llama3.2", "prompt": prompt, "stream": False, "options": {"num_predict": 800, "temperature": 0.1}},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return raw_candidates
        full = (resp.json().get("response") or "").strip()
        m = re.search(r"\[[\s\S]*?\]", full)
        if not m:
            return raw_candidates
        parsed = json.loads(m.group(0))
        if isinstance(parsed, list) and len(parsed) > 0:
            out = [str(x).strip() for x in parsed if x and len(str(x).strip()) <= _MAX_DATASET_LABEL_LEN]
            if out:
                return out
    except Exception as e:
        logger.debug("Ollama structure datasets failed: %s", e)
    return raw_candidates


def _ollama_extract_study_design(
    study_design_text: str,
    table_content: Optional[str] = None,
    timeout: int = 90,
) -> Dict[str, Any]:
    """
    Send Study Design section (and optional table) to Ollama.
    Returns same structure as run_chatgpt_study_design: study_id, protocol_title, indication,
    phase, therapeutic_area, sample_size, num_visits, visit_names, days_between_visits, datasets, dataset_visit_mapping.
    """
    from .chatgpt_rag import _build_study_design_prompt, _parse_study_design_response, _empty_study_design_result

    text_snippet = (study_design_text or "").strip()
    if not text_snippet:
        return _empty_study_design_result()
    prompt = _build_study_design_prompt(text_snippet, (table_content or "").strip() or None)
    try:
        import requests
    except ImportError:
        return _empty_study_design_result()
    try:
        resp = requests.post(
            "http://localhost:11434/api/generate",
            json={
                "model": "llama3.2",
                "prompt": prompt,
                "stream": False,
                "options": {"num_predict": 4096, "temperature": 0.1},
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return _empty_study_design_result()
        full = (resp.json().get("response") or "").strip()
        result = _parse_study_design_response(full)
        # Ensure we always return a dict
        if not isinstance(result, dict):
            logger.warning("Ollama study design returned non-dict: %s", type(result))
            return _empty_study_design_result()
        return result
    except Exception as e:
        logger.debug("Ollama study design extraction failed: %s", e)
        return _empty_study_design_result()


def _run_llm_study_design(
    study_design_text: str,
    table_content: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run LLM to extract protocol ID, title, indication, phase, sample size, num_visits, visit names, days_between.
    Tries ChatGPT first (if OPENAI_API_KEY), then Ollama. Returns empty-style result if both fail.
    """
    from .chatgpt_rag import run_chatgpt_study_design, _empty_study_design_result

    if not (study_design_text or "").strip():
        return _empty_study_design_result()
    # Reduced timeout from 60s to 30s to prevent long hangs
    timeout = int(os.getenv("CHATGPT_STUDY_DESIGN_TIMEOUT", "30"))
    result = run_chatgpt_study_design(
        study_design_text=study_design_text.strip(),
        table_content=(table_content or "").strip() or None,
        timeout=timeout,
    )
    # Ensure result is a dict (defensive check)
    if not isinstance(result, dict):
        logger.warning("run_chatgpt_study_design returned non-dict: %s", type(result))
        result = {}
    # Consider "has result" if we got at least one key field
    has_any = (
        result.get("study_id")
        or result.get("protocol_title")
        or result.get("num_visits", 0) > 0
        or (result.get("visit_names") and len(result["visit_names"]) > 0)
    )
    if has_any:
        logger.info("Study design extracted with ChatGPT")
        return result
    result = _ollama_extract_study_design(
        study_design_text=study_design_text.strip(),
        table_content=(table_content or "").strip() or None,
        timeout=90,
    )
    # Ensure result is a dict (defensive check)
    if not isinstance(result, dict):
        logger.warning("_ollama_extract_study_design returned non-dict: %s", type(result))
        result = {}
    if (
        result.get("study_id")
        or result.get("protocol_title")
        or result.get("num_visits", 0) > 0
        or (result.get("visit_names") and len(result["visit_names"]) > 0)
    ):
        logger.info("Study design extracted with Ollama")
    return result


def _llm_ta_from_indication_expert(indication: str, timeout: int = 20) -> Optional[str]:
    """
    Ask LLM as a medical and clinical trial expert: given this indication, what is the therapeutic area?
    Returns TA string for UI; tries OpenAI then Ollama. Returns None if unavailable or parse fails.
    """
    if not indication or not str(indication).strip():
        return None
    ind_clean = re.sub(r"\s+", " ", str(indication).strip())[:200]
    prompt = (
        "You are a medical and clinical trial expert. "
        "Answer only with the therapeutic area name.\n\n"
        "The protocol indication is: " + ind_clean + "\n\n"
        "What is the appropriate therapeutic area for this indication? "
        "Reply with only the therapeutic area name (e.g. Gastroenterology, Oncology, Rheumatology, Cardiology, Neurology). "
        "One short phrase only, no explanation."
    )
    # Try OpenAI first
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI
            client = OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                timeout=timeout,
            )
            text = (resp.choices[0].message.content or "").strip()
            if text:
                ta = text.split("\n")[0].strip()
                if 2 <= len(ta) <= 80 and not ta.lower().startswith("the "):
                    return ta
                if 2 <= len(ta) <= 80:
                    return ta
        except Exception as e:
            logger.debug("OpenAI TA-from-indication expert failed: %s", e)
    # Ollama
    try:
        import requests
        resp = requests.post(
            "http://localhost:11434/api/generate",
            json={"model": "llama3.2", "prompt": prompt, "stream": False, "options": {"num_predict": 80, "temperature": 0.1}},
            timeout=timeout,
        )
        if resp.status_code == 200:
            text = (resp.json().get("response") or "").strip()
            if text:
                ta = text.split("\n")[0].strip()
                if 2 <= len(ta) <= 80:
                    return ta
    except Exception as e:
        logger.debug("Ollama TA-from-indication expert failed: %s", e)
    return None


def _ollama_validate_ta_indication(ta: str, indication: str, timeout: int = 15) -> Dict[str, Any]:
    """
    Use Ollama to validate and correct: think from indication → TA (e.g. Active Ulcerative Colitis → Gastroenterology).
    Returns: consistent, suggested_ta, suggested_indication (typo-corrected), message.
    """
    result = {"consistent": True, "suggested_ta": None, "suggested_indication": None, "message": None}
    if not ta or not indication or not ta.strip() or not indication.strip():
        return result
    # Normalize indication typos before sending to LLM (e.g. "C olitis" -> "Colitis")
    ind_normalized = _normalize_indication_typos(indication.strip())
    ta_clean = re.sub(r"\s+", " ", ta.strip())[:120]
    ind_clean = ind_normalized[:120]

    prompt = (
        "In clinical trials:\n"
        "- Therapeutic Area (TA) = medical specialty, e.g. Gastroenterology, Oncology, Rheumatology.\n"
        "- Indication = specific condition, e.g. Ulcerative Colitis, NSCLC, Rheumatoid Arthritis.\n"
        "Think step by step: From the indication, what should the correct TA be? "
        "E.g. 'Active Ulcerative Colitis' or 'Ulcerative Colitis' → TA should be Gastroenterology. "
        "E.g. 'NSCLC' or 'Non-small cell lung cancer' → TA should be Oncology.\n"
        "If the indication has a typo (e.g. space inside a word like 'C olitis'), correct it to 'Colitis'.\n\n"
        "Reply with exactly one line:\n"
        "- YES (if the given TA and indication already match and make sense).\n"
        "- NO then on the next line write the correction: either 'TA: <correct therapeutic area>' "
        "or 'Indication: <corrected indication>' or both. Use 'TA:' and 'Indication:' as labels.\n\n"
        f"Therapeutic Area: {ta_clean}\nIndication: {ind_clean}"
    )
    try:
        import requests
    except ImportError:
        _apply_indication_ta_fallback(result, ta_clean, ind_clean, ind_normalized)
        return result
    try:
        resp = requests.post(
            "http://localhost:11434/api/generate",
            json={
                "model": "llama3.2",
                "prompt": prompt,
                "stream": False,
                "options": {"num_predict": 150, "temperature": 0.1},
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            _apply_indication_ta_fallback(result, ta_clean, ind_clean, ind_normalized)
            return result
        j = resp.json()
        full = (j.get("response") or "").strip()
        reply_upper = full.upper()
        if "NO" in reply_upper[:60] or "NOT CONSISTENT" in reply_upper[:100]:
            result["consistent"] = False
            result["message"] = full[:300]
            ind_m = re.search(r"Indication\s*:\s*([^\n.]+)", full, re.IGNORECASE)
            ta_m = re.search(r"TA\s*:\s*([^\n.]+)|Therapeutic\s+Area\s*:\s*([^\n.]+)", full, re.IGNORECASE)
            if ind_m:
                result["suggested_indication"] = ind_m.group(1).strip()[:150]
            if ta_m:
                result["suggested_ta"] = (ta_m.group(1) or ta_m.group(2) or "").strip()[:150]
        # If LLM did not suggest TA but we inferred from indication, use it
        if not result["suggested_ta"] and (result["consistent"] or result["suggested_indication"]):
            inferred = _infer_ta_from_indication(result["suggested_indication"] or ind_clean)
            if inferred and inferred.lower() != ta_clean.lower():
                result["suggested_ta"] = inferred
                result["consistent"] = False
        # Always apply indication typo fix when we normalized (e.g. "C olitis" -> "Colitis")
        if ind_normalized != indication.strip() and not result.get("suggested_indication"):
            result["suggested_indication"] = ind_normalized
            result["consistent"] = False
    except Exception as e:
        logger.debug("Ollama TA/Indication validation failed: %s", e)
        _apply_indication_ta_fallback(result, ta_clean, ind_clean, ind_normalized)
    return result


def _apply_indication_ta_fallback(
    result: Dict[str, Any], ta: str, ind_raw: str, ind_normalized: str
) -> None:
    """When Ollama is unavailable or fails: fix indication typos and infer TA from indication."""
    if ind_normalized != ind_raw:
        result["suggested_indication"] = ind_normalized
        result["consistent"] = False
    inferred_ta = _infer_ta_from_indication(ind_normalized)
    if inferred_ta and inferred_ta.lower() != (ta or "").lower():
        result["suggested_ta"] = inferred_ta
        result["consistent"] = False
        if not result.get("message"):
            result["message"] = f"Inferred TA from indication: {inferred_ta}"


def _llm_fallback(raw: Dict[str, Any], pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Backend-only: (1) Ask LLM as medical/clinical trial expert: if indication is X, what is therapeutic area? Return TA in UI.
    (2) Optionally validate TA vs Indication and apply typo corrections to indication.
    """
    ta_field = raw.get("therapeutic_area")
    ind_field = raw.get("indication")
    if not isinstance(ind_field, dict):
        return raw
    ind_val = ind_field.get("value") if isinstance(ind_field.get("value"), str) else None
    out = dict(raw)
    ta_val = ta_field.get("value") if isinstance(ta_field, dict) and isinstance(ta_field.get("value"), str) else None

    expert_ta: Optional[str] = None
    if ind_val:
        expert_ta = _llm_ta_from_indication_expert(ind_val)
        if expert_ta:
            out["therapeutic_area"] = _field(
                expert_ta,
                0.9,
                {"page": None, "excerpt": "LLM (medical/clinical trial expert): therapeutic area from indication"},
            )

    if ta_val and ind_val:
        validation = _ollama_validate_ta_indication(ta_val, ind_val)
        if not validation.get("consistent") or validation.get("suggested_indication") or validation.get("suggested_ta"):
            note = validation.get("message") or "TA/Indication corrected from protocol context."
            suggested_ta = validation.get("suggested_ta")
            suggested_indication = validation.get("suggested_indication")
            if suggested_indication:
                out["indication"] = _field(
                    suggested_indication,
                    ind_field.get("confidence", 0.8),
                    {**ind_field.get("evidence", {}), "llm_note": note},
                )
            if suggested_ta and not expert_ta:
                out["therapeutic_area"] = _field(
                    suggested_ta,
                    ta_field.get("confidence", 0.8),
                    {**ta_field.get("evidence", {}), "llm_note": note},
                )
    return out


# ---------------------------------------------------------------------------
# Main API
# ---------------------------------------------------------------------------

def extract_and_to_legacy(pdf_path: str, use_llm: bool = False) -> Dict[str, Any]:
    """
    Run the same extraction logic and return legacy format in one call.
    Use this from the API and tests for a single extract → legacy flow.
    """
    try:
        extracted = extract_protocol_fields(pdf_path, use_llm=use_llm)
    except Exception as e:
        logger.exception("extract_protocol_fields failed: %s", e)
        return _minimal_legacy_protocol_data(error=str(e))
    if not isinstance(extracted, dict):
        logger.warning("extract_protocol_fields returned non-dict: %s", type(extracted))
        return _minimal_legacy_protocol_data(error="extraction returned invalid type")
    return to_legacy_protocol_data(extracted)


def _minimal_legacy_protocol_data(error: Optional[str] = None) -> Dict[str, Any]:
    """Return a minimal legacy-format dict when extraction fails or returns invalid type."""
    return {
        "protocol_number": None,
        "study_title": None,
        "therapeutic_area": None,
        "indication": None,
        "phase": None,
        "sample_size_from_protocol": None,
        "visit_schedule": [],
        "num_scheduled_visits": 0,
        "eligibility": {"age_min": None, "age_max": None, "gender": None, "key_inclusion": [], "key_exclusion": []},
        "extraction_status": "error",
        "datasets_from_protocol": [],
        "dataset_visit_mapping": {},
        "extraction_details": {},
        "sdtm_mapping_debug": {"raw_response": "", "error": error or "Unknown error"},
    }


def get_sample_protocol_data() -> Dict[str, Any]:
    """
    Return a minimal, deterministic sample protocol dict (no PDF).
    Use for tests, demos, or when no file is available.
    Same structure as to_legacy_protocol_data(extract_protocol_fields(...)).
    """
    return {
        "protocol_number": "SAMPLE-001",
        "study_title": "A Phase 2 Randomized, Double-Blind, Placebo-Controlled Study (Sample)",
        "therapeutic_area": "Gastroenterology",
        "indication": "Ulcerative Colitis",
        "phase": None,
        "sample_size_from_protocol": None,
        "visit_schedule": [
            {"name": "Screening", "day": -28, "window": None},
            {"name": "Baseline", "day": 0, "window": None},
            {"name": "Week 4", "day": 28, "window": None},
            {"name": "Week 12 (EoT)", "day": 84, "window": None},
        ],
        "num_scheduled_visits": 4,
        "eligibility": {
            "age_min": None,
            "age_max": None,
            "gender": None,
            "key_inclusion": [
                "Age 18–75 years",
                "Confirmed diagnosis of Ulcerative Colitis",
                "Written informed consent",
            ],
            "key_exclusion": [
                "Pregnant or breastfeeding",
                "History of total colectomy",
                "Concurrent biologic therapy",
            ],
        },
        "extraction_status": "sample",
        "datasets_from_protocol": [],
        "dataset_visit_mapping": {},
        "extraction_details": {
            "study_id": None,
            "protocol_title": None,
            "therapeutic_area": None,
            "indication": None,
            "visits_structure_summary": None,
            "datasets_from_protocol": None,
            "dataset_visit_mapping": None,
        },
    }


def extract_protocol_fields(pdf_path: str, use_llm: bool = None) -> Dict[str, Any]:
    """
    Extract protocol fields from a clinical protocol PDF.
    
    Args:
        pdf_path: Path to PDF file
        use_llm: If True, use LLM to filter/refine dataset names and extract fields.
                 If None, reads from USE_LLM env var (defaults to False if not set).
                 WARNING: LLM calls can be slow (2-5 minutes total). Set USE_LLM_FAST=true to skip slow calls.

    Returns a single JSON-compatible dict with:
    - study_id, protocol_title, therapeutic_area, indication
    - eligibility_criteria: { inclusion, exclusion } (each with value, confidence, evidence)
    - visits (list), num_visits (int), visits_structure_summary (str)
    Each field has: value, confidence (0-1), evidence (page + excerpt).
    """
    # Default use_llm from env var if not provided
    if use_llm is None:
        use_llm = os.getenv("USE_LLM", "false").lower() in ("true", "1", "yes")
    # Fast mode: skip slow LLM calls (study design, filtering) - only use table extraction
    use_llm_fast = os.getenv("USE_LLM_FAST", "false").lower() in ("true", "1", "yes")
    
    # No page limit: read full protocol so title and metadata can be found anywhere.
    page_count = _get_pdf_page_count(pdf_path)
    max_pages = page_count if page_count > 0 else VISIT_PHASE_MAX_PAGES
    cap = os.getenv("PROTOCOL_MAX_PAGES", "").strip()
    if cap:
        try:
            max_pages = min(max_pages, max(1, int(cap)))
        except ValueError:
            pass
    pages = _extract_pages(pdf_path, max_pages=max_pages)
    # Metadata (protocol number, title, TA, indication, phase) is usually in the first 10 pages
    try:
        _meta_n = min(len(pages), max(1, int(os.getenv("METADATA_MAX_PAGES", str(METADATA_MAX_PAGES)))))
    except (ValueError, TypeError):
        _meta_n = min(len(pages), METADATA_MAX_PAGES)
    metadata_pages = pages[:_meta_n]

    # Ensure we scan enough pages for tables (Efficacy/Diary may be on later pages; SoA can span many)
    table_scan_pages = max(max_pages, _get_table_scan_max_pages())
    tables_from_pdf = _extract_tables_pdfplumber_only(pdf_path, max_pages=table_scan_pages)
    # Merge in Camelot tables so we don't miss pages where pdfplumber didn't detect a table (e.g. continuation pages)
    camelot_limit = min(table_scan_pages, _get_camelot_max_pages())
    if camelot_limit >= 10:
        camelot_tables = _extract_tables_camelot_raw(pdf_path, max_pages=camelot_limit)
        if camelot_tables:
            pages_with_pdfplumber = {t[0] for t in tables_from_pdf}
            for page_num, df in camelot_tables:
                if page_num not in pages_with_pdfplumber and df is not None and not df.empty:
                    tables_from_pdf.append((page_num, df))
                    logger.debug("Added Camelot table for page %d (pdfplumber had none)", page_num)
            if camelot_tables and not tables_from_pdf:
                tables_from_pdf = list(camelot_tables)
    if not tables_from_pdf:
        tables_from_pdf = _extract_tables_camelot_raw(pdf_path, max_pages=max(15, min(table_scan_pages, _get_camelot_max_pages())))

    # Check for image-based SoA tables only if no text tables found (or SKIP_OCR_IF_TEXT_TABLES is false)
    # OCR is slow (8-20s per page with rotations), so skip when text tables exist unless explicitly needed
    skip_ocr_if_text_tables = os.getenv("SKIP_OCR_IF_TEXT_TABLES", "true").lower() in ("true", "1", "yes")
    if not tables_from_pdf or not skip_ocr_if_text_tables:
        image_tables = _extract_tables_with_ocr_fallback(pdf_path, max_pages=max(15, min(table_scan_pages, _get_camelot_max_pages())))
        if image_tables:
            # Merge image-based tables with text-based tables
            tables_from_pdf = (tables_from_pdf or []) + image_tables

    if not pages:
        return {
            "study_id": _null_field("no_pages"),
            "protocol_title": _null_field("no_pages"),
            "phase": _null_field("no_pages"),
            "therapeutic_area": _null_field("no_pages"),
            "indication": _null_field("no_pages"),
            "eligibility_criteria": {
                "inclusion": _null_field(),
                "exclusion": _null_field(),
            },
            "visits": [],
            "num_visits": 0,
            "visits_structure_summary": _field(None, 0.0, {"page": None, "excerpt": "no_pages"}),
            "visit_interval_summary": "",
            "datasets_from_protocol": _null_field("no_pages"),
            "dataset_visit_mapping": {},
            "sample_size_from_protocol": None,
            "form_tables": [],
        }
    # Metadata extraction: ChatGPT is PRIMARY when use_llm=True, regex is FALLBACK
    # Extract with regex first (as fallback), then ChatGPT will override if available
    study_id_regex = _extract_study_id(metadata_pages)
    protocol_title_regex = _extract_protocol_title(metadata_pages)
    therapeutic_area_regex = _extract_therapeutic_area(metadata_pages)
    indication_regex = _extract_indication(metadata_pages)

    # Derive indication and phase from title when label-based regex missed them (title is usually in first 10 pages)
    title_val = protocol_title_regex.get("value") if isinstance(protocol_title_regex, dict) else None
    if title_val:
        if not (indication_regex.get("value") if isinstance(indication_regex, dict) else None):
            ind_from_title = _extract_indication_from_title(title_val)
            if ind_from_title:
                indication_regex = _field(
                    ind_from_title, 0.75, {"page": None, "excerpt": "Derived from protocol title (first 10 pages)"}
                )

    # Cross-fill: if indication found but not TA, use indication as TA; if TA found but not indication, use TA as indication
    ta_val = therapeutic_area_regex.get("value") if isinstance(therapeutic_area_regex, dict) else None
    ind_val = indication_regex.get("value") if isinstance(indication_regex, dict) else None
    if ind_val and not ta_val:
        therapeutic_area_regex = _field(ind_val, 0.6, indication_regex.get("evidence", {}))
    elif ta_val and not ind_val:
        indication_regex = _field(ta_val, 0.6, therapeutic_area_regex.get("evidence", {}))
    # Eligibility is often in a later section (e.g. Section 5); use full pages, not just metadata
    eligibility_criteria = _extract_eligibility_criteria(pages)
    sample_size_from_protocol: Optional[int] = None
    
    # Initialize with regex results (will be overridden by ChatGPT if available)
    study_id = study_id_regex
    protocol_title = protocol_title_regex
    therapeutic_area = therapeutic_area_regex
    indication = indication_regex

    # Visit and phase extraction use expanded page list (up to ~70 pages)
    narrative_visits = extract_visits_from_narrative(pages)
    text_visits = narrative_visits if len(narrative_visits) >= 3 else _extract_visits_from_text(pages)
    # Only extract visits from SoA-like tables on pages that contain "Schedule of Assessments/Activities/Visits"
    _page_text_map = {p.get("page"): (p.get("text") or "").strip() for p in pages} if pages else {}
    soa_tables_for_visits = [
        (p, df) for p, df in (tables_from_pdf or [])
        if _table_looks_like_soa(df) and (not _page_text_map or _page_has_soa_title(_page_text_map.get(p, "")))
    ]
    soa_table_title: Optional[str] = None
    if soa_tables_for_visits and _page_text_map:
        for p, _ in soa_tables_for_visits:
            soa_table_title = _extract_soa_table_title_from_text(_page_text_map.get(p, ""))
            if soa_table_title:
                break
    table_visits = _extract_visits_from_tables_list(soa_tables_for_visits)
    visits, num_visits, summary_str = _merge_visits_and_summary(text_visits, table_visits)

    # Anchor study days from narrative (dosing days, Day 105, Baseline→0) and compute intervals
    full_text = _full_text(pages)
    visits, visit_interval_summary = derive_visit_days(visits, full_text)

    visits_structure_summary = _field(
        summary_str if num_visits > 0 else None,
        0.9 if num_visits >= 3 else (0.6 if num_visits > 0 else 0.0),
        {"page": pages[0]["page"] if pages else None, "excerpt": summary_str[:200]},
    )

    # Phase: prefer protocol title (usually in first 10 pages), then metadata pages, then full text
    title_val = protocol_title.get("value") if isinstance(protocol_title, dict) else None
    phase_val = _extract_phase_from_text(title_val) if title_val else None
    if not phase_val and metadata_pages:
        phase_val = _extract_phase_from_text(_full_text(metadata_pages))
    if not phase_val and pages:
        phase_val = _extract_phase_from_text(_full_text(pages))
    if not phase_val and metadata_pages:
        m = re.search(r"\bPhase\s*:?\s*(I{1,3}|IV|V|VI|1|2|3|4)\b",
                      _full_text(metadata_pages),
                      re.IGNORECASE)
        if m:
            phase_val = _extract_phase_from_text("Phase " + m.group(1))
    phase_field = (
        _field(phase_val, 0.9, _evidence(pages[0]["page"] if pages else None, (title_val or "")[:200]))
        if phase_val
        else _null_field("not_found")
    )

    # Dataset names: from Schedule of Events (Schedule of Activities table); only from pages with SoA title
    datasets_from_protocol, soa_table_rows, table_visit_mapping = _extract_datasets_from_tables(
        pdf_path, tables=tables_from_pdf, pages=pages
    )
    table_datasets_from_soa = list(datasets_from_protocol) if datasets_from_protocol else []
    # Extract SoA table title (e.g. "Table 8-1 Assessment schedule") from pages with SoA tables
    soa_table_title: Optional[str] = None
    if soa_table_rows or table_datasets_from_soa:
        for p in pages:
            page_text = p.get("text", "") or ""
            if _page_has_soa_title(page_text):
                title = _extract_soa_table_title_from_text(page_text)
                if title:
                    soa_table_title = title
                    break
    # CRF/form-style tables (row labels + columns) for display; structure preserved
    try:
        _form_max = min(25, max(table_scan_pages, 1))
        form_tables = _extract_form_tables_structured(pdf_path, max_pages=_form_max, page_text_map=_page_text_map)
    except Exception:
        form_tables = []
    _dataset_source = "Schedule of Events (Schedule of Activities table)" if datasets_from_protocol else "none"
    datasets_from_protocol_field = _field(
        datasets_from_protocol if datasets_from_protocol else None,
        0.85 if datasets_from_protocol else 0.0,
        {"page": pages[0]["page"] if pages else None, "excerpt": _dataset_source},
    )

    # Narrative dataset→visit mapping from bullet lists (e.g. "Efficacy evaluation (Visits 3-8)") on expanded pages
    dataset_visit_mapping = extract_dataset_visit_mapping_from_narrative(pages)
    # Merge table-based visit mappings (from X marks in SoA table) - table mappings take precedence
    # Store under both original-case and lowercase so display lookup by protocol_name finds visits reliably
    for dataset, visits in table_visit_mapping.items():
        if not dataset or not visits:
            continue
        key_lower = dataset.strip().lower()
        if key_lower:
            dataset_visit_mapping[key_lower] = visits
        if dataset.strip():
            dataset_visit_mapping[dataset.strip()] = visits

    # LLM: extract protocol number, title, indication, phase, TA from first pages (no regex for metadata when use_llm=True)
    # Send first 10 pages (metadata_pages) to LLM so it sees Protocol Title, Protocol Number, Indication, etc.
    if use_llm:
        import time
        t0 = time.perf_counter()
        logger.info("Calling LLM for metadata extraction (protocol number, title, indication, phase, TA)...")
        # Use first 10 pages text so LLM sees cover/front matter where title and protocol number usually are
        metadata_text = _full_text(metadata_pages)[:STUDY_DESIGN_CONTEXT_CHARS]
        table_content_for_llm = _tables_to_text(tables_from_pdf) if tables_from_pdf else ""
        llm_design = _run_llm_study_design(metadata_text, table_content_for_llm)
        elapsed = time.perf_counter() - t0
        logger.info("LLM metadata extraction completed in %.1fs", elapsed)
        
        # LLM is primary for metadata; use regex only when LLM did not return a value
        if llm_design.get("study_id"):
            study_id = _field(llm_design["study_id"], 0.9, {"page": None, "excerpt": "ChatGPT (Primary)"})
        else:
            study_id = study_id_regex  # Fallback to regex if ChatGPT didn't find it
        
        if llm_design.get("protocol_title"):
            protocol_title = _field(llm_design["protocol_title"], 0.9, {"page": None, "excerpt": "ChatGPT (Primary)"})
        else:
            protocol_title = protocol_title_regex  # Fallback to regex
        
        if llm_design.get("indication"):
            indication = _field(llm_design["indication"], 0.9, {"page": None, "excerpt": "ChatGPT (Primary)"})
        else:
            indication = indication_regex  # Fallback to regex
        
        if llm_design.get("therapeutic_area"):
            therapeutic_area = _field(llm_design["therapeutic_area"], 0.9, {"page": None, "excerpt": "ChatGPT (Primary)"})
        else:
            therapeutic_area = therapeutic_area_regex  # Fallback to regex
        
        if llm_design.get("phase"):
            phase_field = _field(llm_design["phase"], 0.9, {"page": None, "excerpt": "ChatGPT (Primary)"})
        
        if llm_design.get("sample_size") is not None:
            sample_size_from_protocol = llm_design["sample_size"]
        if llm_design.get("num_visits", 0) > 0 and llm_design.get("visit_names"):
            days_between = llm_design.get("days_between_visits") or []
            visits = []
            for i, vname in enumerate(llm_design["visit_names"]):
                name = re.sub(r"\s+", " ", str(vname)).strip() or f"Visit {i + 1}"
                if i == 0:
                    cum_day = -14 if "screen" in name.lower() else (0 if "baseline" in name.lower() else 0)
                elif i - 1 < len(days_between):
                    cum_day = (cum_day or 0) + int(days_between[i - 1])
                else:
                    cum_day = (cum_day or 0) + 28
                visits.append({"visit_name": name, "name": name, "day": cum_day or 0, "timepoint": f"Day {cum_day}"})
            num_visits = len(visits)
            names = [v.get("visit_name") or v.get("name") for v in visits]
            summary_str = ", ".join(names) if names else ""
            if num_visits >= 5:
                summary_str = f"{names[0]}, {names[1]}, {names[2]}, ... ({num_visits - 4} more), {names[-2]}, {names[-1]}"
            visits_structure_summary = _field(summary_str, 0.9, {"page": None, "excerpt": "LLM (Study Design)"})
            visit_interval_summary = ", ".join(str(d) for d in days_between) if days_between else ""
        # Prefer table-derived datasets over LLM: only use LLM datasets when table extraction returned none
        if llm_design.get("datasets") and not table_datasets_from_soa:
            datasets_from_protocol = llm_design["datasets"]
            datasets_from_protocol_field = _field(
                datasets_from_protocol, 0.9, {"page": None, "excerpt": "Schedule of Events (LLM Study Design)"}
            )
        # Don't overwrite table-derived visit mapping with LLM; only add when table had no mapping for that key
        if isinstance(llm_design.get("dataset_visit_mapping"), dict) and llm_design["dataset_visit_mapping"]:
            for k, v in llm_design["dataset_visit_mapping"].items():
                key_lower = (k or "").strip().lower()
                if not key_lower or key_lower not in {x.lower() for x in dataset_visit_mapping}:
                    dataset_visit_mapping[k] = v

    # LLM: send ONLY extracted table to ChatGPT (no PDF text). Get complete table (column_headers + rows with cells) and parse generically.
    if use_llm and tables_from_pdf and os.getenv("OPENAI_API_KEY", "").strip():
        try:
            import time
            t0 = time.perf_counter()
            from .chatgpt_rag import run_chatgpt_table_only
            table_content = _tables_to_text(tables_from_pdf)
            if table_content:
                logger.info("Calling ChatGPT table extraction (timeout: 30s)...")
                rag_result = run_chatgpt_table_only(table_content=table_content)
                elapsed = time.perf_counter() - t0
                logger.info("ChatGPT table extraction completed in %.1fs", elapsed)
                # Ensure rag_result is a dict (handle edge cases where API returns unexpected format)
                if not isinstance(rag_result, dict):
                    logger.warning("ChatGPT returned non-dict result, using empty result: %s", type(rag_result))
                    rag_result = {}
                # When LLM returns complete table structure (soa_column_headers, soa_rows), parse it generically (mark detection, no filtering)
                parsed = _parse_llm_soa_table_structure(rag_result)
                if parsed.get("visit_names") or parsed.get("datasets"):
                    if parsed.get("visit_names"):
                        rag_result["visit_names"] = parsed["visit_names"]
                    if parsed.get("datasets"):
                        rag_result["datasets"] = parsed["datasets"]
                    if parsed.get("dataset_visit_mapping"):
                        rag_result["dataset_visit_mapping"] = parsed["dataset_visit_mapping"]
                    if parsed.get("soa_table_rows") and not soa_table_rows:
                        soa_table_rows = parsed["soa_table_rows"]
                if rag_result.get("num_visits", 0) > 0:
                    num_visits = rag_result["num_visits"]
                if rag_result.get("visit_names"):
                    days_between = rag_result.get("days_between_visits") or []
                    visits = []
                    cum_day: Optional[int] = None
                    for i, vname in enumerate(rag_result["visit_names"]):
                        name = re.sub(r"\s+", " ", str(vname)).strip() or f"Visit {i + 1}"
                        if i == 0:
                            cum_day = -14 if "screen" in name.lower() else (0 if "baseline" in name.lower() else 0)
                        elif i - 1 < len(days_between):
                            cum_day = (cum_day or 0) + int(days_between[i - 1])
                        else:
                            cum_day = (cum_day or 0) + 28
                        visits.append({"visit_name": name, "name": name, "day": cum_day or 0, "timepoint": f"Day {cum_day}"})
                # Prefer table-derived datasets: only merge RAG datasets when table extraction returned none
                if rag_result.get("datasets") and not table_datasets_from_soa:
                    datasets_from_protocol = rag_result["datasets"]
                    datasets_from_protocol_field = _field(
                        datasets_from_protocol,
                        0.9,
                        {"page": pages[0]["page"] if pages else None, "excerpt": "ChatGPT table from Schedule of Activities"},
                    )
                elif rag_result.get("datasets") and table_datasets_from_soa:
                    # Table had datasets; add RAG-only names that we don't already have (no overwrite)
                    from_table_lower = {n.strip().lower(): n for n in datasets_from_protocol}
                    for d in rag_result["datasets"] or []:
                        key = (d or "").strip()
                        if key and key.lower() not in from_table_lower:
                            from_table_lower[key.lower()] = key
                    datasets_from_protocol = list(from_table_lower.values())
                    datasets_from_protocol_field = _field(
                        datasets_from_protocol,
                        0.9,
                        {"page": pages[0]["page"] if pages else None, "excerpt": "SoA table + ChatGPT"},
                    )
                if isinstance(rag_result.get("dataset_visit_mapping"), dict) and rag_result["dataset_visit_mapping"]:
                    existing_keys_lower = {str(x).strip().lower() for x in dataset_visit_mapping}
                    for k, v in rag_result["dataset_visit_mapping"].items():
                        if k and (k.strip().lower() not in existing_keys_lower):
                            dataset_visit_mapping[k] = v
                            existing_keys_lower.add(k.strip().lower())
        except Exception as e:
            logger.debug("ChatGPT table-only skipped or failed: %s", e)

    # When use_llm is True, filter parsed dataset names with LLM so only valid dataset/assessment names remain
    # Skip slow filtering in fast mode (saves 25-45s)
    if use_llm and datasets_from_protocol and not use_llm_fast:
        datasets_from_protocol = _filter_dataset_names_with_llm(datasets_from_protocol)
        conf = datasets_from_protocol_field.get("confidence", 0.85) if isinstance(datasets_from_protocol_field, dict) else 0.85
        evidence = datasets_from_protocol_field.get("evidence", {}) if isinstance(datasets_from_protocol_field, dict) else {"excerpt": "Schedule of Events"}
        datasets_from_protocol_field = _field(datasets_from_protocol, conf, evidence)

    # When we have indication, always ask GPT to give therapeutic area (indication → TA)
    _ind_val = indication.get("value") if isinstance(indication, dict) else None
    if _ind_val and str(_ind_val).strip():
        expert_ta = _llm_ta_from_indication_expert(str(_ind_val).strip())
        if expert_ta:
            therapeutic_area = _field(
                expert_ta, 0.9, {"page": None, "excerpt": "TA from indication (GPT)"}
            )

    result = {
        "study_id": study_id,
        "protocol_title": protocol_title,
        "phase": phase_field,
        "therapeutic_area": therapeutic_area,
        "indication": indication,
        "eligibility_criteria": eligibility_criteria,
        "visits": visits,
        "num_visits": num_visits,
        "visits_structure_summary": visits_structure_summary,
        "visit_interval_summary": visit_interval_summary,
        "datasets_from_protocol": datasets_from_protocol_field,
        "dataset_visit_mapping": dataset_visit_mapping,
        "sample_size_from_protocol": sample_size_from_protocol,
        "pages_extracted": len(pages),
        "soa_table": soa_table_rows,
        "soa_table_title": soa_table_title,
        "form_tables": form_tables,
    }
    # Skip slow LLM fallback (TA/indication validation) in fast mode (saves 20-35s)
    if use_llm and not use_llm_fast:
        result = _llm_fallback(result, pages)
    return result


def to_legacy_protocol_data(extracted: Dict[str, Any]) -> Dict[str, Any]:
    """
    Map extract_protocol_fields() output to the legacy format expected by
    ClinicalDataGenerator and the API (protocol_number, study_title, visit_schedule, eligibility, etc.).
    """
    if not isinstance(extracted, dict):
        logger.warning("to_legacy_protocol_data received non-dict: %s", type(extracted))
        return _minimal_legacy_protocol_data(error="extraction result was not a dict")

    def v(f: Dict) -> Any:
        return f.get("value") if isinstance(f, dict) else f

    visits_raw = extracted.get("visits") or []
    if not isinstance(visits_raw, list):
        visits_raw = []
    visit_schedule = []
    for vi in visits_raw:
        if not isinstance(vi, dict):
            continue
        name = vi.get("visit_name") or vi.get("name") or "Visit"
        name = re.sub(r"\s+", " ", str(name)).strip()  # normalize spaces
        day = vi.get("day")  # use precomputed day when present
        if day is None:
            timepoint = vi.get("timepoint") or ""
            if isinstance(timepoint, str):
                day_m = re.search(r"day\s*(-?\d+)", timepoint, re.IGNORECASE)
                week_m = re.search(r"week\s*(\d+)", timepoint, re.IGNORECASE)
                if day_m:
                    day = int(day_m.group(1))
                elif week_m:
                    day = int(week_m.group(1)) * 7
            if day is None:
                if "screening" in name.lower():
                    day = -14
                elif "baseline" in name.lower():
                    day = 0
                else:
                    day = len(visit_schedule) * 28
        window = vi.get("window")
        if window is None:
            window = 2  # default ±2 days when protocol does not specify
        visit_schedule.append({"name": name, "day": day, "window": window})

    elig = extracted.get("eligibility_criteria") or {}
    if not isinstance(elig, dict):
        elig = {}
    inc = elig.get("inclusion") or {}
    exc = elig.get("exclusion") or {}
    inclusion_list = v(inc) if isinstance(v(inc), list) else []
    exclusion_list = v(exc) if isinstance(v(exc), list) else []

    datasets_from_protocol_raw = extracted.get("datasets_from_protocol")
    datasets_from_protocol_list = (
        v(datasets_from_protocol_raw) if isinstance(datasets_from_protocol_raw, dict) else (datasets_from_protocol_raw if isinstance(datasets_from_protocol_raw, list) else [])
    )
    if not isinstance(datasets_from_protocol_list, list):
        datasets_from_protocol_list = []

    dataset_visit_mapping = extracted.get("dataset_visit_mapping")
    if not isinstance(dataset_visit_mapping, dict):
        dataset_visit_mapping = {}

    # Parse age and gender from eligibility text; return None if not found (no defaults)
    parsed = _parse_eligibility_age_and_gender(extracted)
    age_min = parsed.get("age_min")  # None if not found in protocol
    age_max = parsed.get("age_max")  # None if not found in protocol
    gender = parsed.get("gender")  # None if not found in protocol

    sample_size = extracted.get("sample_size_from_protocol")
    if not isinstance(sample_size, (int, float)) or sample_size < 0:
        sample_size = None
    elif isinstance(sample_size, float):
        sample_size = int(sample_size)

    legacy = {
        "protocol_number": v(extracted.get("study_id")),
        "study_title": v(extracted.get("protocol_title")),
        "therapeutic_area": v(extracted.get("therapeutic_area")),
        "indication": v(extracted.get("indication")),
        "phase": v(extracted.get("phase")),
        "sample_size_from_protocol": sample_size,
        "visit_schedule": visit_schedule,
        "num_scheduled_visits": extracted.get("num_visits") or len(visit_schedule),
        "datasets_from_protocol": datasets_from_protocol_list,
        "dataset_visit_mapping": dataset_visit_mapping,
        "eligibility": {
            "age_min": age_min,
            "age_max": age_max,
            "gender": gender,
            "key_inclusion": inclusion_list,
            "key_exclusion": exclusion_list,
        },
        "extraction_status": "success",
        "extraction_details": {
            "study_id": extracted.get("study_id"),
            "protocol_title": extracted.get("protocol_title"),
            "therapeutic_area": extracted.get("therapeutic_area"),
            "indication": extracted.get("indication"),
            "visits_structure_summary": extracted.get("visits_structure_summary"),
            "visit_interval_summary": extracted.get("visit_interval_summary"),
            "datasets_from_protocol": extracted.get("datasets_from_protocol"),
            "dataset_visit_mapping": extracted.get("dataset_visit_mapping"),
            "form_tables": extracted.get("form_tables"),
            "soa_table_title": extracted.get("soa_table_title"),
        },
        "soa_table": extracted.get("soa_table"),
    }
    return legacy


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Extract protocol fields from a clinical protocol PDF")
    parser.add_argument("pdf_path", help="Path to the protocol PDF")
    parser.add_argument("--use-llm", action="store_true", help="Use LLM fallback for extraction")
    parser.add_argument("--legacy", action="store_true", help="Print legacy format (for API compatibility)")
    args = parser.parse_args()
    result = extract_protocol_fields(args.pdf_path, use_llm=args.use_llm)
    if args.legacy:
        print(json.dumps(to_legacy_protocol_data(result), indent=2, default=str))
    else:
        print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    _main()
