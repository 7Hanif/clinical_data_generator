"""
Application configuration from environment.
Single source of truth for dev, local, and cloud deployment.
"""
import os
from pathlib import Path
from typing import List

# Load .env early when this module is first imported
from dotenv import load_dotenv

# Resolve backend dir so we load backend/.env even when process cwd is project root
_BACKEND_DIR = Path(__file__).resolve().parent.parent
_env_path = _BACKEND_DIR / ".env"
# override=True so .env file wins over any existing env var (e.g. old placeholder in shell)
load_dotenv(_env_path, override=True)
# Also load from cwd so overrides (e.g. in project root) still work
load_dotenv(override=True)


def _read_openai_key_from_env_file() -> str:
    """Read OPENAI_API_KEY from .env; prefer backend/.env (full key), utf-8-sig to avoid BOM truncation."""
    candidates = []
    # Prefer backend/.env first so we never use a short placeholder from cwd
    for base in (_BACKEND_DIR, Path.cwd()):
        p = (base / ".env").resolve()
        try:
            if p.exists():
                # utf-8-sig strips BOM so "OPENAI_API_KEY=..." is found correctly
                with open(p, "r", encoding="utf-8-sig", errors="replace") as f:
                    for line in f:
                        line = line.strip().lstrip("\ufeff")
                        if line.startswith("#"):
                            continue
                        if line.startswith("OPENAI_API_KEY="):
                            value = line.split("=", 1)[1].strip().strip('"').strip("'").replace("\r", "").replace("\n", "").strip()
                            if value:
                                candidates.append((len(value), value))
                            break
        except Exception:
            pass
    if candidates:
        # Prefer longest (real keys are ~51 chars; placeholders are shorter)
        return max(candidates, key=lambda x: x[0])[1]
    return ""


def _env_bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in ("true", "1", "yes")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_list(name: str, default: List[str]) -> List[str]:
    raw = os.getenv(name, "")
    if not raw:
        return default
    return [x.strip() for x in raw.split(",") if x.strip()]


# Environment: development | local | production
ENV = os.getenv("ENV", "local").lower()
DEBUG = _env_bool("DEBUG", "true" if ENV != "production" else "false")

# Server
API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = _env_int("API_PORT", 8000)

# Paths (allow override for cloud / container)
BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(BASE_DIR / "uploads")))
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", str(BASE_DIR / "outputs")))

# CORS: comma-separated origins; "*" for allow all (dev/local)
CORS_ORIGINS_RAW = os.getenv("CORS_ORIGINS", "*")
CORS_ORIGINS: List[str] = ["*"] if CORS_ORIGINS_RAW.strip() == "*" else [x.strip() for x in CORS_ORIGINS_RAW.split(",") if x.strip()]

# Optional: OpenAI — read directly from backend/.env so system OPENAI_API_KEY cannot override
OPENAI_API_KEY = _read_openai_key_from_env_file().strip()
if not OPENAI_API_KEY:
    OPENAI_API_KEY = (os.getenv("OPENAI_API_KEY", "") or "").strip()
