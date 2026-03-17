"""
ALS discrepancy injection via LLM: user provides only percentages.
LLM decides what to change (missing, wrong date, wrong value, etc.) and we apply.
"""
from __future__ import annotations

import json
import logging
import random
from typing import Any, Dict, List, Optional

import pandas as pd

logger = logging.getLogger(__name__)


def _get_llm_provider(use_openai: bool = False, use_ollama: bool = True):
    from .llm_provider import get_llm_provider
    return get_llm_provider(use_llm=True, use_openai=use_openai, use_ollama=use_ollama)


def _ask_llm_for_discrepancy_plan(
    form_name: str,
    columns: List[str],
    num_rows: int,
    discrepancy_pct: float,
    provider: Any,
) -> Optional[List[Dict[str, Any]]]:
    """Ask LLM to return a list of edits: [{row_index, column, action, value?}]. action: missing|wrong_date|wrong_numeric|wrong_text."""
    if discrepancy_pct <= 0 or num_rows == 0:
        return []
    num_edits = max(1, int(num_rows * len(columns) * (discrepancy_pct / 100.0)))
    num_edits = min(num_edits, num_rows * len(columns))
    user = f"""Form: {form_name}. Columns: {json.dumps(columns)}. Rows: {num_rows}.
We need to inject about {num_edits} discrepancies ({discrepancy_pct}% target).

Apply EVERY type of discrepancy — do NOT use only "missing". Use a balanced mix:
- missing: set cell to empty/null (omit "value")
- wrong_date: set an invalid or wrong date, include "value" e.g. "1999-99-99" or "2020-01-01" when it should be 2024
- wrong_numeric: set wrong number, include "value" e.g. 9999 or -1 or wrong unit
- wrong_text: set wrong/invalid text, include "value" e.g. "INVALID" or wrong term

Return a JSON array of edits. Each edit: {{"row_index": 0-based, "column": "colname", "action": "missing"|"wrong_date"|"wrong_numeric"|"wrong_text", "value": only for wrong_*}}.
Use only row_index in [0, {num_rows-1}] and column from the list. Use all four action types (roughly 25% each). Generate exactly {min(num_edits, 50)} edits. Output only the JSON array."""
    try:
        system = "Output only a JSON array of edit objects. No markdown or explanation."
        if hasattr(provider, "complete"):
            raw = provider.complete(system, user, temperature=0.3)
        elif hasattr(provider, "_call"):
            raw = provider._call(system, user, temperature=0.3)
        else:
            raw = provider.generate_text_value({"prompt": user})
        if not raw:
            return None
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.replace("```json", "").replace("```", "").strip()
        arr = json.loads(raw)
        if not isinstance(arr, list):
            return []
        out = []
        for e in arr:
            if isinstance(e, dict) and "row_index" in e and "column" in e and e["column"] in columns:
                if 0 <= e["row_index"] < num_rows:
                    out.append(e)
        out = out[:num_edits]
        # If LLM returned only "missing", convert some to wrong_* so every discrepancy type is applied
        out = _ensure_varied_actions(out, columns, num_rows)
        return out
    except Exception as ex:
        logger.warning("LLM discrepancy plan failed: %s", ex)
        return None


def _ensure_varied_actions(
    edits: List[Dict[str, Any]], columns: List[str], num_rows: int
) -> List[Dict[str, Any]]:
    """If edits are mostly 'missing', convert some to wrong_date/wrong_numeric/wrong_text so all types are applied."""
    if not edits:
        return edits
    missing_count = sum(1 for e in edits if (e.get("action") or "missing").strip().lower() == "missing")
    if missing_count < 0.8 * len(edits):
        return edits  # already varied
    # Convert ~3/4 of missing edits to wrong_* (round-robin by index)
    actions_cycle = ["wrong_date", "wrong_numeric", "wrong_text"]
    result = []
    wrong_idx = 0
    for e in edits:
        action = (e.get("action") or "missing").strip().lower()
        if action == "missing" and wrong_idx < len(edits) * 3 // 4:
            new_action = actions_cycle[wrong_idx % len(actions_cycle)]
            result.append({
                "row_index": e["row_index"],
                "column": e["column"],
                "action": new_action,
                "value": e.get("value"),
            })
            wrong_idx += 1
        else:
            result.append(e)
    return result


def _apply_edits(df: pd.DataFrame, edits: List[Dict[str, Any]]) -> pd.DataFrame:
    """Apply list of edits to DataFrame. inplace-style but return copy."""
    out = df.copy()
    for e in edits:
        r = e.get("row_index", 0)
        c = e.get("column")
        action = (e.get("action") or "missing").strip().lower()
        if c not in out.columns or r < 0 or r >= len(out):
            continue
        if action == "missing":
            out.iloc[r, out.columns.get_loc(c)] = pd.NA
        elif action in ("wrong_date", "wrong_numeric", "wrong_text"):
            if "value" in e and e["value"] is not None:
                out.iloc[r, out.columns.get_loc(c)] = e["value"]
            else:
                # LLM omitted value: apply a wrong value by type
                out.iloc[r, out.columns.get_loc(c)] = _wrong_value_for_action(action, out, c, r)
    return out


def _column_looks_date(col_name: str, series: pd.Series) -> bool:
    """Heuristic: column is date-like by name or sample values."""
    c = (col_name or "").upper()
    if "DTC" in c or "DATE" in c or "DT" == c or "BRTH" in c:
        return True
    try:
        sample = series.dropna().head(5)
        if len(sample) == 0:
            return False
        for v in sample:
            s = str(v).strip()
            if len(s) >= 8 and ("-" in s or "/" in s) and any(c.isdigit() for c in s):
                return True
    except Exception:
        pass
    return False


def _column_looks_numeric(col_name: str, series: pd.Series) -> bool:
    """Heuristic: column is numeric by dtype or sample."""
    if pd.api.types.is_numeric_dtype(series):
        return True
    try:
        sample = series.dropna().head(5)
        for v in sample:
            try:
                float(str(v).replace(",", ""))
                return True
            except (ValueError, TypeError):
                pass
    except Exception:
        pass
    return False


def _wrong_value_for_action(action: str, df: pd.DataFrame, col: str, row: int) -> Any:
    """Generate a wrong value for wrong_date, wrong_numeric, wrong_text when LLM did not provide value."""
    series = df[col]
    if action == "wrong_date":
        return "1999-99-99"  # invalid date
    if action == "wrong_numeric":
        if _column_looks_numeric(col, series):
            return 999999
        return "999"
    # wrong_text or fallback
    return "INVALID"


def inject_discrepancies_llm(
    domains: Dict[str, pd.DataFrame],
    discrepancy_pct: float = 10.0,
    use_openai: bool = False,
    use_ollama: bool = True,
    seed: Optional[int] = None,
) -> Dict[str, pd.DataFrame]:
    """
    Inject discrepancies using LLM. User only specifies overall percentage.
    Returns new dict of DataFrames with discrepancies applied.
    """
    if seed is not None:
        random.seed(seed)

    def apply_fallback(df: pd.DataFrame, form_name: str, pct: float) -> pd.DataFrame:
        """Apply varied discrepancies (missing, wrong_date, wrong_numeric, wrong_text) when LLM not used or returns nothing."""
        if df.empty or pct <= 0:
            return df.copy()
        columns = list(df.columns)
        n_cells = len(df) * len(columns)
        n_edits = max(1, int(n_cells * (pct / 100.0)))
        n_edits = min(n_edits, n_cells)
        out_df = df.copy()
        # Use all four action types: ~25% each so every discrepancy type is applied
        actions = ["missing", "wrong_date", "wrong_numeric", "wrong_text"]
        counts = {a: 0 for a in actions}
        for _ in range(n_edits):
            r = random.randint(0, len(df) - 1)
            c = random.choice(columns)
            # Pick action in round-robin style so we get a mix (not only missing)
            action = actions[_ % len(actions)]
            counts[action] = counts.get(action, 0) + 1
            col_series = out_df[c]
            if action == "missing":
                out_df.iloc[r, out_df.columns.get_loc(c)] = pd.NA
            elif action == "wrong_date":
                out_df.iloc[r, out_df.columns.get_loc(c)] = "1999-99-99" if _column_looks_date(c, col_series) else random.choice(["1900-01-01", "2099-12-31", "INVALID"])
            elif action == "wrong_numeric":
                if _column_looks_numeric(c, col_series):
                    out_df.iloc[r, out_df.columns.get_loc(c)] = 999999
                else:
                    out_df.iloc[r, out_df.columns.get_loc(c)] = "999"
            else:  # wrong_text
                out_df.iloc[r, out_df.columns.get_loc(c)] = random.choice(["INVALID", "WRONG", "OUT_OF_RANGE", "ERR"])
        logger.info("Injected %d varied discrepancies into %s (fallback): %s", n_edits, form_name, counts)
        return out_df

    provider = _get_llm_provider(use_openai=use_openai, use_ollama=use_ollama)
    if not provider:
        logger.warning("No LLM provider for discrepancy injection; using random-missing fallback")
        return {form_name: apply_fallback(df, form_name, discrepancy_pct) for form_name, df in domains.items()}

    out = {}
    for form_name, df in domains.items():
        if df.empty:
            out[form_name] = df
            continue
        columns = list(df.columns)
        edits = _ask_llm_for_discrepancy_plan(form_name, columns, len(df), discrepancy_pct, provider)
        if edits:
            out[form_name] = _apply_edits(df, edits)
            logger.info("Injected %d LLM-driven discrepancies into %s", len(edits), form_name)
        else:
            out[form_name] = apply_fallback(df, form_name, discrepancy_pct)
    return out


def _pct_from_taxonomy_config(config: Dict[str, Any]) -> Optional[float]:
    """
    Derive a single overall percentage from frontend taxonomy-shaped config.
    Structure: { category_id: { enabled, subcategories: { sub_id: { checks: { check_id: { percentage?, enabled? } } } } } }
    Returns average of enabled check percentages, or None if none found.
    """
    if not config or not isinstance(config, dict):
        return None
    percentages = []
    for cat_id, cat_val in config.items():
        if cat_id in ("pct", "discrepancy_pct", "missing_pct", "date_pct", "numeric_pct", "text_pct"):
            continue
        if not isinstance(cat_val, dict):
            continue
        if not (cat_val.get("enabled") if isinstance(cat_val.get("enabled"), bool) else True):
            continue
        subcats = cat_val.get("subcategories") or {}
        if not isinstance(subcats, dict):
            continue
        for sub_id, sub_val in subcats.items():
            if not isinstance(sub_val, dict):
                continue
            if sub_val.get("enabled") is False:
                continue
            checks = sub_val.get("checks") or {}
            if not isinstance(checks, dict):
                continue
            for check_id, check_val in checks.items():
                if not isinstance(check_val, dict):
                    continue
                if check_val.get("enabled") is False:
                    continue
                p = check_val.get("percentage")
                if p is not None:
                    try:
                        percentages.append(float(p))
                    except (TypeError, ValueError):
                        pass
    if not percentages:
        return None
    return min(100.0, max(0.0, sum(percentages) / len(percentages)))


def inject_discrepancies_llm_config(
    domains: Dict[str, pd.DataFrame],
    config: Dict[str, Any],
    use_openai: bool = False,
    use_ollama: bool = True,
    seed: Optional[int] = None,
) -> Dict[str, pd.DataFrame]:
    """
    Config keys: pct (overall), or missing_pct, date_pct, numeric_pct, text_pct.
    Also accepts taxonomy-shaped config from frontend (categories -> subcategories -> checks with percentage).
    If config is empty or no percentages set, default to 10% so some discrepancies are always added.
    """
    pct = config.get("pct") or config.get("discrepancy_pct")
    if pct is not None:
        return inject_discrepancies_llm(domains, discrepancy_pct=float(pct), use_openai=use_openai, use_ollama=use_ollama, seed=seed)
    # Per-type: use average or max as target
    missing_pct = float(config.get("missing_pct") or 0)
    date_pct = float(config.get("date_pct") or 0)
    numeric_pct = float(config.get("numeric_pct") or 0)
    text_pct = float(config.get("text_pct") or 0)
    overall = (missing_pct + date_pct + numeric_pct + text_pct) / 4.0 if (missing_pct or date_pct or numeric_pct or text_pct) else None
    if overall is None:
        # Taxonomy-shaped config from UI (categories/subcategories/checks with percentage)
        overall = _pct_from_taxonomy_config(config)
    if overall is None:
        overall = 10.0  # default so ALS always gets some discrepancies when requested
    return inject_discrepancies_llm(domains, discrepancy_pct=float(overall), use_openai=use_openai, use_ollama=use_ollama, seed=seed)
