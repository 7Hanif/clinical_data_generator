"""
Storage and job state.
Single place for upload/output paths and in-memory job store.
"""
from pathlib import Path
from typing import Dict, Any

from .config import UPLOAD_DIR, OUTPUT_DIR

# In-memory job store (per process). For multi-worker, use Redis or DB in production.
jobs: Dict[str, Dict[str, Any]] = {}


def ensure_dirs() -> None:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
