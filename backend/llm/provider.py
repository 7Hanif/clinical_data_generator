"""
Optional Ollama integration for realistic verbatim/coding variants.
Deterministic when seeded (cache or control randomness). No PHI. Off by default.
"""

from __future__ import annotations

import hashlib
import json
import random
from typing import List, Optional


_ollama_cache: dict = {}  # hash(prompt+seed) -> response


def _cache_key(prompt: str, seed: int, n: int, style: str) -> str:
    return hashlib.sha256(f"{prompt}|{seed}|{n}|{style}".encode()).hexdigest()


def generate_variants(
    text: str,
    n: int = 1,
    style: str = "typo",
    seed: Optional[int] = None,
    use_ollama: bool = False,
) -> List[str]:
    """
    Generate n variants of text (e.g. typo, verbatim-like). If use_ollama=False (default),
    uses local deterministic rules only. No PHI generation.
    """
    if not text or not text.strip():
        return []
    rng = random.Random(seed)
    if use_ollama:
        try:
            return _ollama_variants(text, n, style, seed, rng)
        except Exception:
            pass
    return _local_variants(text, n, style, rng)


def _local_variants(text: str, n: int, style: str, rng: random.Random) -> List[str]:
    out = []
    for _ in range(n):
        if style == "typo":
            out.append(_typo_once(text, rng))
        elif style == "verbatim":
            out.append(_verbatim_like(text, rng))
        else:
            out.append(_typo_once(text, rng))
    return out


def _typo_once(s: str, rng: random.Random) -> str:
    s = s.strip()
    if len(s) < 3:
        return s
    i = rng.randint(0, len(s) - 2)
    if rng.random() < 0.5:
        return s[:i] + s[i + 1] + s[i] + s[i + 2:]
    return s[:i] + s[i + 1:]


def _verbatim_like(s: str, rng: random.Random) -> str:
    s = s.strip()
    if len(s) < 4:
        return s
    i = rng.randint(1, len(s) - 2)
    return s[:i] + s[i + 1:] if rng.random() < 0.5 else s[:i] + s[i + 1] + s[i] + s[i + 2:]


def _ollama_variants(text: str, n: int, style: str, seed: Optional[int], rng: random.Random) -> List[str]:
    try:
        import requests
    except ImportError:
        return _local_variants(text, n, style, rng)
    prompt = f"Generate {n} realistic variant(s) of this clinical term (one per line, no numbering, no explanation): {text[:200]}"
    key = _cache_key(prompt, seed or 0, n, style)
    if key in _ollama_cache:
        return _ollama_cache[key]
    try:
        resp = requests.post(
            "http://localhost:11434/api/generate",
            json={"model": "llama2", "prompt": prompt, "stream": False, "options": {"seed": seed or 42}},
            timeout=30,
        )
        if resp.status_code != 200:
            return _local_variants(text, n, style, rng)
        j = resp.json()
        reply = (j.get("response") or "").strip()
        lines = [ln.strip() for ln in reply.splitlines() if ln.strip() and not ln.strip()[0].isdigit()]
        variants = lines[:n]
        if len(variants) < n:
            while len(variants) < n:
                variants.append(_typo_once(text, rng))
        _ollama_cache[key] = variants
        return variants
    except Exception:
        return _local_variants(text, n, style, rng)
