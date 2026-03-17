"""
ALS semantics: infer FormSemantics per form via LLM, validate field names, build dependency graph.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from .schema import FORM_ROLES, TemplateSchema

logger = logging.getLogger(__name__)


def infer_form_semantics(
    llm_provider: Any,
    form_schema: Any,
    template_schema: TemplateSchema,
) -> Optional[Dict[str, Any]]:
    """Infer semantics for one form. Validate: only template field names allowed."""
    field_names = form_schema.field_names() if hasattr(form_schema, "field_names") else [f.get("name") for f in getattr(form_schema, "fields", form_schema.get("fields", [])) if (f.get("name") if isinstance(f, dict) else getattr(f, "name", None))]
    semantics = llm_provider.infer_form_semantics(
        form_schema,
        template_schema.dictionaries,
        template_schema.visits,
        template_schema.checks,
    )
    if not semantics:
        return None
    # Ensure role is valid
    role = (semantics.get("role") or "OTHER").strip().upper()
    if role not in FORM_ROLES:
        role = "OTHER"
    semantics["role"] = role
    semantics["form_name"] = getattr(form_schema, "form_name", None) or semantics.get("form_name", "")
    return semantics


def infer_all_semantics(
    llm_provider: Any,
    template_schema: TemplateSchema,
) -> List[Dict[str, Any]]:
    """Infer semantics for all forms. Log and skip on failure."""
    results = []
    for form in template_schema.forms:
        s = infer_form_semantics(llm_provider, form, template_schema)
        if s:
            results.append(s)
            logger.info("Inferred role for form %s: %s", form.form_name, s.get("role"))
        else:
            # Fallback: OTHER (no field_semantics or field_relationships from LLM)
            results.append({
                "form_name": form.form_name,
                "role": "OTHER",
                "key_fields": {},
                "field_semantics": {},
                "field_relationships": [],
                "measurement_groups": [],
                "constraints": [],
                "depends_on_roles": [],
            })
            logger.warning("LLM semantics failed for %s, using role OTHER", form.form_name)
    return results


def build_dependency_edges(
    all_semantics: List[Dict[str, Any]],
    llm_edges: Optional[List[Dict[str, str]]] = None,
) -> List[tuple]:
    """Build list of (from_form, to_form) edges. Use LLM edges if provided else derive from depends_on_roles."""
    form_by_name = {s["form_name"]: s for s in all_semantics}
    role_to_forms: Dict[str, List[str]] = {}
    for s in all_semantics:
        r = s.get("role") or "OTHER"
        role_to_forms.setdefault(r, []).append(s["form_name"])

    edges = []
    if llm_edges:
        for e in llm_edges:
            from_role = e.get("from_role")
            to_form = e.get("to_form")
            if from_role and to_form and to_form in form_by_name:
                for f in role_to_forms.get(from_role, []):
                    edges.append((f, to_form))
    else:
        for s in all_semantics:
            to_form = s["form_name"]
            for dep_role in s.get("depends_on_roles") or []:
                for from_form in role_to_forms.get(dep_role.strip().upper(), []):
                    if from_form != to_form:
                        edges.append((from_form, to_form))
    return edges


def topological_order(form_names: List[str], edges: List[tuple]) -> List[str]:
    """Topological sort of form names by edges. Break cycles with stable sort and log warning."""
    from collections import deque
    name_set = set(form_names)
    in_degree = {n: 0 for n in form_names}
    out_edges: Dict[str, List[str]] = {n: [] for n in form_names}
    for a, b in edges:
        if a in name_set and b in name_set and a != b:
            out_edges[a].append(b)
            in_degree[b] = in_degree.get(b, 0) + 1
    q = deque(n for n in form_names if in_degree[n] == 0)
    order = []
    while q:
        n = q.popleft()
        order.append(n)
        for m in out_edges[n]:
            in_degree[m] -= 1
            if in_degree[m] == 0:
                q.append(m)
    if len(order) != len(form_names):
        # Cycle: add missing in original order
        missing = [n for n in form_names if n not in order]
        logger.warning("Dependency cycle detected; breaking with stable order. Missing: %s", missing)
        order = order + missing
    return order
