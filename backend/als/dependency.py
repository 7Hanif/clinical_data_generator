"""
ALS dependency graph: build from semantics, topological sort for generation order.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

from .semantics import build_dependency_edges, topological_order

logger = logging.getLogger(__name__)


def get_generation_order(
    form_names: List[str],
    all_semantics: List[dict],
    llm_provider: Any = None,
) -> List[str]:
    """Return form names in generation order (topological sort)."""
    edges = build_dependency_edges(
        all_semantics,
        llm_provider.infer_dependencies(all_semantics) if llm_provider and hasattr(llm_provider, "infer_dependencies") else None,
    )
    logger.info("Dependency edges: %s", edges)
    return topological_order(form_names, edges)
