"""
SDTM Generator - Main FastAPI Server
This wraps your notebook functions with a web API
WITH AI PATTERN LEARNING INTEGRATED
"""

import os
import re
import sys
import json

# Fix encoding for Windows console
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
import shutil
import zipfile
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional
import uuid
import traceback
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError

# Configure debug logging
DEBUG_MODE = os.getenv('DEBUG', 'true').lower() == 'true'
logging.basicConfig(
    level=logging.DEBUG if DEBUG_MODE else logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('debug.log') if DEBUG_MODE else logging.NullHandler()
    ]
)
logger = logging.getLogger(__name__)

# Silence noisy PDF and HTTP libs (pdfminer getobj/Page spam, urllib3 connection logs)
_SILENCE_DEBUG = (
    "pdfminer", "pdfminer.parser", "pdfminer.pdfparser", "pdfminer.pdfpage",
    "pdfminer.pdfdocument", "pdfminer.converter", "pdfminer.pdfinterp",
    "pdfminer.psparser", "pdfminer.utils", "pdfplumber", "pdfdocument",
    "camelot", "PIL", "urllib3", "urllib3.connectionpool",
)
for _name in _SILENCE_DEBUG:
    logging.getLogger(_name).setLevel(logging.WARNING)
# Block any DEBUG from pdfminer/pdfplumber/urllib3 (catches sub-loggers created later)
_root = logging.getLogger()
class _NoThirdPartyDebug(logging.Filter):
    def filter(self, rec):
        if rec.levelno != logging.DEBUG:
            return True
        n = (rec.name or "")
        if "pdfminer" in n or "pdfplumber" in n or "pdfdocument" in n or "urllib3" in n:
            return False
        return True
_root.addFilter(_NoThirdPartyDebug())

# ===== AI PATTERN LEARNING IMPORT (llm package) =====
try:
    from llm import LLMPatternLearner
    LLM_AVAILABLE = LLMPatternLearner is not None
except ImportError as e:
    print(f"Warning: LLM Pattern Learning not available: {e}")
    print("   AI pattern learning features will be disabled")
    LLM_AVAILABLE = False
    LLMPatternLearner = None
except Exception as e:
    print(f"Warning: Error loading LLM Pattern Learning: {e}")
    print("   AI pattern learning features will be disabled")
    LLM_AVAILABLE = False
    LLMPatternLearner = None

# Core config and storage (single source of truth for env and paths)
from core.config import CORS_ORIGINS, API_HOST, API_PORT, OPENAI_API_KEY
from core.storage import jobs, ensure_dirs, UPLOAD_DIR, OUTPUT_DIR

# core.config already loaded backend/.env with override=True; don't load again (could overwrite from wrong cwd)
if OPENAI_API_KEY:
    os.environ["OPENAI_API_KEY"] = OPENAI_API_KEY
    print(f"✅ OpenAI API key loaded from .env (length: {len(OPENAI_API_KEY)})")
    if len(OPENAI_API_KEY) < 40:
        print("⚠️  OpenAI keys are usually ~51 chars; if you get 401, check backend/.env has the full key (no spaces/newlines).")
else:
    print("⚠️  Warning: OPENAI_API_KEY not found in .env file")
    print("   AI features will be disabled")


def _check_openai_connection():
    """Verify OpenAI API key works with a minimal API call. Prints result to console."""
    if not OPENAI_API_KEY or not OPENAI_API_KEY.strip():
        return
    try:
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY.strip())
        # List models (cheap, no tokens) to verify key and connectivity
        next(iter(client.models.list()), None)
        print("✅ OpenAI API key verified (connection OK)")
    except Exception as e:
        err = str(e).strip()
        if "401" in err or "invalid_api_key" in (getattr(e, "code", None) or ""):
            print("❌ OpenAI returned 401: key invalid, revoked, or account/billing issue.")
            print("   Check: https://platform.openai.com/account/api-keys and ensure backend/.env has the full key (no spaces).")
        elif "connection" in err.lower() or "timeout" in err.lower():
            print("⚠️  OpenAI connection failed (network/timeout). AI features may fail at runtime.")
        else:
            print(f"⚠️  OpenAI check failed: {err[:120]}")


# Run connection check at startup (only if key is set)
if OPENAI_API_KEY and OPENAI_API_KEY.strip():
    _check_openai_connection()

# FastAPI
from fastapi import FastAPI, File, UploadFile, HTTPException, BackgroundTasks, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Data processing
import pandas as pd
import numpy as np

# Import discrepancy package (taxonomy, engine, injector, error summary)
from sdtm_mapping import map_protocol_to_catalog_chatgpt, map_protocol_to_catalog_ollama, dataset_to_catalog_from_sdtm_mapping, SDTM_DOMAIN_LIBRARY
from discrepancy import COMPLETE_TAXONOMY, DiscrepancyInjector
from discrepancy import (
    inject_discrepancies,
    build_legacy_report,
    export_error_summary_excel,
    export_error_summary_from_generic_report,
)
DISCREPANCY_ENGINE_AVAILABLE = inject_discrepancies is not None and build_legacy_report is not None

# Import protocol extractor (parsers package)
try:
    from parsers import extract_and_to_legacy, extract_protocol_fields, get_sample_protocol_data, to_legacy_protocol_data
    PROTOCOL_EXTRACTOR_AVAILABLE = True
except ImportError as e:
    print(f"Warning: Protocol Extractor not available: {e}")
    PROTOCOL_EXTRACTOR_AVAILABLE = False
    extract_and_to_legacy = None
    extract_protocol_fields = None
    get_sample_protocol_data = None
    to_legacy_protocol_data = None

# Import dataset configuration (catalog package)
try:
    from catalog import get_datasets_for_therapeutic_area, get_dataset_description, get_sdtm_domain_generation_config, get_sdtm_domain_record_config
    DATASET_CONFIG_AVAILABLE = True
except ImportError as e:
    print(f"Warning: Dataset Config not available: {e}")
    DATASET_CONFIG_AVAILABLE = False

# Import ALS data generator (als package)
try:
    from als import generate_from_als_template, ALSTemplateParser
    ALS_GENERATOR_AVAILABLE = True
    try:
        from als.pipeline import run_als_pipeline
        from als.discrepancy_llm import inject_discrepancies_llm_config
    except ImportError as e2:
        print(f"Warning: ALS new pipeline modules not available: {e2}")
        print("   Using legacy ALS generator only")
        run_als_pipeline = None
        inject_discrepancies_llm_config = None
except ImportError as e:
    print(f"Warning: ALS Generator not available: {e}")
    import traceback
    traceback.print_exc()
    ALS_GENERATOR_AVAILABLE = False
    generate_from_als_template = None
    run_als_pipeline = None
    inject_discrepancies_llm_config = None
    GenericALSParser = None

# Import clinical data generator
try:
    from clinical_data_generator import ClinicalDataGenerator
    CLINICAL_GENERATOR_AVAILABLE = True
except ImportError as e:
    print(f"Warning: Clinical Data Generator not available: {e}")
    CLINICAL_GENERATOR_AVAILABLE = False
    ClinicalDataGenerator = None

# Check Ollama status on startup
def check_ollama_status():
    """Check if Ollama is running and available"""
    try:
        import requests
        response = requests.get('http://localhost:11434/api/tags', timeout=5)
        if response.status_code == 200:
            models = response.json().get('models', [])
            available = [m.get('name', '') for m in models]
            if available:
                print(f"✅ Ollama is running - Available models: {', '.join(available)}")
                return {"available": True, "models": available}
            else:
                print("⚠️  Ollama is running but no models found")
                return {"available": True, "models": []}
        else:
            print(f"⚠️  Ollama check returned status {response.status_code}")
            return {"available": False, "error": f"HTTP {response.status_code}"}
    except requests.exceptions.ConnectionError:
        print("❌ Ollama is not running - Please start Ollama: ollama serve")
        return {"available": False, "error": "Connection refused - Ollama not running"}
    except Exception as e:
        print(f"⚠️  Ollama check failed: {e}")
        return {"available": False, "error": str(e)}

# Check Ollama on startup
OLLAMA_STATUS = check_ollama_status()

# Print startup message
print("\n" + "="*70)
print("SDTM Generator API Server")
print("="*70)
print(f"Ollama Status: {'✅ Available' if OLLAMA_STATUS['available'] else '❌ Not Available'}")
if OLLAMA_STATUS['available'] and OLLAMA_STATUS.get('models'):
    print(f"Available Models: {', '.join(OLLAMA_STATUS['models'])}")
elif not OLLAMA_STATUS['available']:
    print(f"Error: {OLLAMA_STATUS.get('error', 'Unknown error')}")
    print("⚠️  AI features will not work without Ollama")
    print("   To start Ollama: ollama serve")
print("="*70 + "\n")

app = FastAPI(title="SDTM Generator API", version="2.0.0")

# CORS - Must be added before routes
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# Add middleware to log all requests for debugging
@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log all incoming requests for debugging"""
    print(f"📥 {request.method} {request.url.path}")
    if request.method in ["POST", "OPTIONS"] and "/api/parse-protocol" in str(request.url.path):
        print(f"   Headers: {dict(request.headers)}")
        if request.method == "POST":
            print(f"   Content-Type: {request.headers.get('content-type', 'Not set')}")
    response = await call_next(request)
    print(f"📤 {request.method} {request.url.path} -> {response.status_code}")
    return response

# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler to catch all unhandled exceptions"""
    import traceback
    error_trace = traceback.format_exc()
    print(f"\n❌ UNHANDLED EXCEPTION in {request.method} {request.url.path}")
    print(f"   Error: {str(exc)}")
    print(f"   Traceback:\n{error_trace}")
    
    # Return proper error response
    if isinstance(exc, HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers={"Access-Control-Allow-Origin": "*"}
        )
    
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"Internal server error: {str(exc)}",
            "path": str(request.url.path),
            "method": request.method
        },
        headers={"Access-Control-Allow-Origin": "*"}
    )

# Pydantic models (from api package - single responsibility)
from api.schemas import GenerationConfig, JobStatus, ALSGenerationConfig, SuggestCustomDatasetVariablesRequest

# Health and root routes (from api package)
from api.routes.health import router as health_router
app.include_router(health_router)

# Ensure upload/output dirs exist (cloud-ready)
ensure_dirs()

# ============================================================================
# HELPER FUNCTIONS
# ============================================================================

def _json_sanitize(obj):
    """Convert numpy/pandas types to native Python for JSON serialization."""
    if obj is None:
        return None
    try:
        import numpy as np
        if isinstance(obj, (np.integer, np.int64, np.int32)):
            return int(obj)
        if isinstance(obj, (np.floating, np.float64, np.float32)):
            return float(obj)
        if isinstance(obj, np.bool_):
            return bool(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
    except Exception:
        pass
    if isinstance(obj, dict):
        return {k: _json_sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_sanitize(v) for v in obj]
    return obj

def read_dataframe(file_path, file_ext, nrows=None):
    """Read dataframe from various formats"""
    try:
        if file_ext == '.csv' or file_ext == '.txt' or file_ext == '.tsv':
            return pd.read_csv(file_path, nrows=nrows)
        elif file_ext == '.xlsx' or file_ext == '.xls':
            return pd.read_excel(file_path, nrows=nrows)
        elif file_ext == '.parquet':
            return pd.read_parquet(file_path)
        elif file_ext == '.json':
            return pd.read_json(file_path)
        else:
            return None
    except Exception as e:
        print(f"Error reading {file_path}: {e}")
        return None

def get_file_row_count(file_path, file_ext):
    """Get total row count. Uses fast path for CSV/TSV/Parquet to avoid loading entire file into memory."""
    path = Path(file_path) if not isinstance(file_path, Path) else file_path
    ext = (file_ext if file_ext.startswith('.') else f'.{file_ext}').lower()
    try:
        # Fast path: CSV / TXT / TSV – count lines (no pandas)
        if ext in ('.csv', '.txt', '.tsv'):
            with open(path, 'rb') as f:
                line_count = 0
                for _ in f:
                    line_count += 1
                    if line_count > 50_000_000:  # safety cap
                        return 50_000_000
            return max(0, line_count - 1)  # subtract header
        # Fast path: Parquet – read row count from metadata only (no data load)
        if ext == '.parquet':
            try:
                import pyarrow.parquet as pq
                pf = pq.ParquetFile(path)
                if pf.metadata and hasattr(pf.metadata, 'num_rows'):
                    return pf.metadata.num_rows
            except Exception:
                pass
        # Fallback: load with pandas (Excel/JSON – cap rows so upload does not hang)
        if ext in ('.xlsx', '.xls'):
            df = read_dataframe(path, ext, nrows=100_000)
            return len(df) if df is not None else 0
        if ext == '.json':
            df = read_dataframe(path, ext)
            return len(df) if df is not None else 0
        df = read_dataframe(path, ext)
        return len(df) if df is not None else 0
    except Exception:
        return 0

def save_dataframe(df, output_file, output_format):
    """Save dataframe in specified format"""
    # Normalize format name (frontend sends 'excel', backend uses 'xlsx')
    if output_format == 'excel':
        output_format = 'xlsx'
    
    if output_format == 'csv':
        df.to_csv(output_file, index=False)
    elif output_format == 'xlsx':
        df.to_excel(output_file, index=False)
    elif output_format == 'parquet':
        df.to_parquet(output_file, index=False)
    elif output_format == 'json':
        df.to_json(output_file, orient='records', indent=2)

def get_file_extension(format_name):
    """Get file extension for format"""
    # Normalize format name (frontend sends 'excel', backend uses 'xlsx')
    if format_name == 'excel':
        format_name = 'xlsx'
    
    format_map = {
        'csv': '.csv',
        'xlsx': '.xlsx',
        'parquet': '.parquet',
        'json': '.json'
    }
    return format_map.get(format_name, '.csv')


def write_generation_metadata(output_path, job_id, created_at_iso, generation_method, total_files, output_format, mode="standard"):
    """Persist generation metadata so stored runs can be listed and retrieved by timestamp."""
    meta = {
        "job_id": job_id,
        "created_at": created_at_iso,
        "generation_method": generation_method,
        "total_files": total_files,
        "output_format": output_format,
        "mode": mode,
    }
    meta_file = output_path / "metadata.json"
    try:
        with open(meta_file, "w") as f:
            json.dump(meta, f, indent=2)
    except Exception as e:
        print(f"Warning: could not write metadata for {job_id}: {e}")


# ============================================================================
# MAIN GENERATION FUNCTION WITH AI PATTERN LEARNING
# ============================================================================

def run_raw_data_generation(job_id: str, config: GenerationConfig):
    """Generate SDTM data with AI pattern learning and comprehensive discrepancy injection"""
    global pd
    import time
    
    # Ensure num_subjects is never None in any code path (avoids "NoneType + int")
    try:
        _safe_n = getattr(config, "num_subjects", None)
        _safe_n = 100 if _safe_n is None else max(1, int(_safe_n))
    except (TypeError, ValueError):
        _safe_n = 100
    # #region agent log
    try:
        _dl = open(r"c:\Users\jahna\OneDrive\Desktop\gen_syn\sdtm-platform-complete\.cursor\debug.log", "a"); _dl.write('{"id":"run_raw_entry","timestamp":' + str(int(__import__("time").time()*1000)) + ',"location":"start_server.run_raw_data_generation","message":"entry","data":{"config_num_subjects":' + str(repr(getattr(config,"num_subjects",None))) + ',"_safe_n":' + str(_safe_n) + '},"hypothesisId":"H1"}\n'); _dl.close()
    except Exception: pass
    # #endregion
    
    try:
        # Ensure job exists
        if job_id not in jobs:
            print(f"⚠️  Job {job_id} not found, creating it...")
            jobs[job_id] = {
                'status': 'processing',
                'progress': 0,
                'message': 'Initializing...',
                'domains': {},
                'protocol_data': config.protocol_data if hasattr(config, 'protocol_data') else None,
                'created_at': datetime.now().isoformat()
            }
        
        # Initialize
        jobs[job_id]['status'] = 'processing'
        jobs[job_id]['progress'] = 5
        jobs[job_id]['message'] = 'Initializing...'
        jobs[job_id]['error'] = None
        print(f"🚀 Starting generation for job {job_id}")
        time.sleep(0.5)
        
        # Setup paths
        upload_path = UPLOAD_DIR / job_id
        output_path = OUTPUT_DIR / job_id
        output_path.mkdir(exist_ok=True)
        
        clean_dir = output_path / "clean"
        discrepant_dir = output_path / "discrepant"
        clean_dir.mkdir(exist_ok=True)
        discrepant_dir.mkdir(exist_ok=True)
        
        # ===== PROTOCOL-BASED GENERATION =====
        if config.use_protocol_generation and config.protocol_data and CLINICAL_GENERATOR_AVAILABLE:
            _num_subjects = _safe_n  # use already-normalized value from top of function
            jobs[job_id]['progress'] = 10
            jobs[job_id]['message'] = '🤖 Checking Ollama connection...'
            
            # Verify Ollama is running
            try:
                import requests
                ollama_check = requests.get('http://localhost:11434/api/tags', timeout=5)
                if ollama_check.status_code != 200:
                    raise Exception("Ollama is not responding")
                models = ollama_check.json().get('models', [])
                if not models:
                    raise Exception("No Ollama models available")
                print(f"✅ Ollama verified - {len(models)} model(s) available")
            except Exception as e:
                error_msg = f"Ollama is required but not available: {e}. Please start Ollama: ollama serve"
                jobs[job_id]['status'] = 'failed'
                jobs[job_id]['error'] = error_msg
                jobs[job_id]['message'] = '❌ ' + error_msg
                raise Exception(error_msg)
            
            jobs[job_id]['progress'] = 15
            jobs[job_id]['message'] = '🤖 Starting protocol-based AI generation...'
            
            try:
                # Merge CDASH IG + user variable_metadata into protocol_info for generation
                protocol_info = dict(config.protocol_data or {})
                from cdash_ig_loader import load_cdash_ig_variable_metadata, get_variable_metadata_merged
                cdash_ig = load_cdash_ig_variable_metadata()
                if cdash_ig:
                    protocol_info["_cdash_ig_variable_metadata"] = cdash_ig
                user_meta = getattr(config, "variable_metadata", None) or {}
                if user_meta:
                    protocol_info["variable_metadata"] = user_meta
                merged = {}
                for domain in set(list(cdash_ig.keys()) + list(user_meta.keys())):
                    merged[domain] = get_variable_metadata_merged(domain, user_meta.get(domain))
                if merged:
                    protocol_info["_variable_metadata_merged"] = merged
                # Metadata-first: ask ChatGPT for full variable metadata per dataset (indication, TA, dataset name, CDASH domain), then generate from it
                display = protocol_info.get("protocol_datasets_display") or []
                if display and isinstance(display, list):
                    try:
                        from parsers.chatgpt_rag import get_variable_metadata_for_datasets_from_chatgpt
                        _ind = protocol_info.get("indication")
                        indication = (_ind.get("value") if isinstance(_ind, dict) else _ind) or ""
                        _ta = protocol_info.get("therapeutic_area")
                        therapeutic_area = (_ta.get("value") if isinstance(_ta, dict) else _ta) or ""
                        cdash_ig = protocol_info.get("_cdash_ig_variable_metadata") or cdash_ig
                        meta_list = get_variable_metadata_for_datasets_from_chatgpt(
                            indication=str(indication)[:300],
                            therapeutic_area=str(therapeutic_area)[:200],
                            dataset_list=display,
                            cdash_reference=cdash_ig,
                            timeout=60,
                        )
                        if meta_list:
                            by_proto = {(item.get("protocol_dataset_name") or "").strip(): item for item in meta_list}
                            by_proto_lower = {(k or "").lower(): v for k, v in by_proto.items()}
                            for row in display:
                                name = (row.get("protocol_name") or "").strip()
                                info = by_proto.get(name) or by_proto_lower.get(name.lower())
                                if info and isinstance(info.get("variable_metadata"), list) and info["variable_metadata"]:
                                    row["variable_metadata"] = info["variable_metadata"]
                                    if not row.get("variables"):
                                        row["variables"] = [v.get("name") for v in info["variable_metadata"] if v.get("name")]
                            jobs[job_id]['message'] = '🤖 Got variable metadata from ChatGPT for generation...'
                            print("   - Generation: ChatGPT variable metadata per dataset (metadata-first)")
                    except Exception as e:
                        print(f"   - Generation: ChatGPT metadata-first skipped: {e}")
                generator = ClinicalDataGenerator(
                    protocol_info=protocol_info,
                    use_ollama=True,  # Always use Ollama for protocol generation
                    seed=42
                )
                
                jobs[job_id]['progress'] = 20
                jobs[job_id]['message'] = f'🤖 Generating data for {_num_subjects} subjects...'
                
                # Set selected non-EDC sources if provided
                if config.selected_non_edc_sources:
                    generator.selected_non_edc_sources = config.selected_non_edc_sources
                
                # Create progress callback function
                def update_progress(progress_pct: int, message: str):
                    """Update job progress"""
                    if job_id in jobs:
                        jobs[job_id]['progress'] = progress_pct
                        jobs[job_id]['message'] = message
                        print(f"📊 Progress update [{job_id}]: {progress_pct}% - {message}")
                
                # Attach progress callback to generator
                generator.progress_callback = lambda pct, msg: update_progress(pct, msg)
                
                # Generate datasets with error handling
                try:
                    # #region agent log
                    try:
                        _dl = open(r"c:\Users\jahna\OneDrive\Desktop\gen_syn\sdtm-platform-complete\.cursor\debug.log", "a"); _dl.write('{"id":"pre_generate_all","timestamp":' + str(int(__import__("time").time()*1000)) + ',"location":"start_server.before generate_all_datasets","message":"calling with _num_subjects","data":{"_num_subjects":' + str(_num_subjects) + ',"type":' + str(repr(type(_num_subjects).__name__)) + '},"hypothesisId":"H1,H2"}\n'); _dl.close()
                    except Exception: pass
                    # #endregion
                    datasets = generator.generate_all_datasets(
                        num_subjects=_num_subjects,
                        selected_datasets=config.selected_datasets,
                        records_per_dataset=config.records_per_dataset,
                        unplanned_visit_pct=config.unplanned_visit_pct,
                        domain_knobs=config.domain_knobs,
                        job_id=job_id,
                        custom_datasets=getattr(config, "custom_datasets", None),
                        sv_attendance_pct=getattr(config, "sv_attendance_pct", None)
                    )
                except TypeError as gen_error:
                    # #region agent log
                    import traceback
                    try:
                        _tb = traceback.format_exc(); _dl = open(r"c:\Users\jahna\OneDrive\Desktop\gen_syn\sdtm-platform-complete\.cursor\debug.log", "a"); _dl.write('{"id":"typeerror_catch","timestamp":' + str(int(__import__("time").time()*1000)) + ',"location":"start_server.generate_all_datasets except","message":"' + str(gen_error).replace('"','\'')[:200] + '","data":{"traceback":' + repr(_tb[:1500]) + ',"_num_subjects":' + str(_num_subjects) + '},"hypothesisId":"H1-H5"}\n'); _dl.close()
                    except Exception: pass
                    # #endregion
                    raise
                except Exception as gen_error:
                    print(f"❌ Error during dataset generation: {gen_error}")
                    import traceback
                    traceback.print_exc()
                    jobs[job_id]['status'] = 'failed'
                    jobs[job_id]['error'] = str(gen_error)
                    jobs[job_id]['message'] = f'Generation failed: {str(gen_error)}'
                    raise
                
                jobs[job_id]['progress'] = 60
                jobs[job_id]['message'] = 'Saving generated datasets...'
                
                # Save datasets: non-EDC under clean/non_edc/<source_key>/ (like ePRO)
                from catalog.dataset_config import get_non_edc_source_for_dataset
                output_ext = get_file_extension(config.output_format)
                generated_files = []
                for dataset_name, df in datasets.items():
                    source_key = get_non_edc_source_for_dataset(dataset_name)
                    if source_key:
                        subdir = clean_dir / "non_edc" / source_key
                        subdir.mkdir(parents=True, exist_ok=True)
                        clean_file = subdir / f"{dataset_name}{output_ext}"
                    else:
                        clean_file = clean_dir / f"{dataset_name}{output_ext}"
                    save_dataframe(df, clean_file, config.output_format)
                    generated_files.append(str(clean_file))
                    print(f"  ✅ Saved {dataset_name}: {len(df)} rows")
                
                jobs[job_id]['progress'] = 80
                jobs[job_id]['message'] = 'Applying discrepancies...'
                
                # Apply discrepancies if requested
                if config.inject_discrepancies:
                    injector = DiscrepancyInjector(seed=42)
                    # Convert datasets dict to format expected by inject_all_discrepancies
                    domains_dict = datasets.copy()
                    # Inject discrepancies using the all-domains method
                    domains_dict = injector.inject_all_discrepancies(domains_dict, config.discrepancy_config)
                    # Save discrepant versions
                    for dataset_name, discrepant_df in domains_dict.items():
                        discrepant_file = discrepant_dir / f"{dataset_name}{output_ext}"
                        save_dataframe(discrepant_df, discrepant_file, config.output_format)
                
                jobs[job_id]['progress'] = 100
                jobs[job_id]['status'] = 'completed'
                jobs[job_id]['message'] = '✅ Generation complete!'
                jobs[job_id]['files'] = generated_files
                created_at = datetime.now().isoformat()
                # Use explicit generation_mode from request so Datasets list shows correct mode (protocol vs therapeutic_area)
                saved_mode = (getattr(config, "generation_mode", None) or "").strip() or "protocol"
                if saved_mode not in ("protocol", "therapeutic_area"):
                    saved_mode = "protocol"
                write_generation_metadata(
                    output_path, job_id, created_at,
                    generation_method="Protocol-based AI",
                    total_files=len(generated_files),
                    output_format=config.output_format,
                    mode=saved_mode,
                )
                return
                
            except Exception as e:
                print(f"❌ Protocol-based generation failed: {e}")
                print(traceback.format_exc())
                raise
        
        # ===== ORIGINAL TEMPLATE-BASED GENERATION =====
        # Get job info
        job_info = jobs[job_id]
        domains_info = job_info.get('domains', {})
        
        if not domains_info:
            raise Exception("No file information found")
        
        # Determine which files to process
        selected_files = config.selected_files if config.selected_files else list(domains_info.keys())
        
        jobs[job_id]['progress'] = 15
        jobs[job_id]['message'] = 'Loading templates...'
        time.sleep(0.5)
        
        # Find uploaded files
        zip_files = list(upload_path.glob("*.zip"))
        individual_files = []
        for ext in ['.csv', '.xlsx', '.xls', '.parquet', '.json', '.txt', '.tsv']:
            individual_files.extend(upload_path.glob(f"*{ext}"))
        
        # ===== STEP 1: LOAD ALL TEMPLATE DOMAINS =====
        jobs[job_id]['progress'] = 20
        jobs[job_id]['message'] = 'Loading template domains...'
        
        template_domains = {}
        
        for domain in selected_files:
            if domain not in domains_info:
                print(f"⚠️  Domain {domain} not found, skipping")
                continue
            
            try:
                domain_info = domains_info[domain]
                filename = domain_info.get('filename', f"{domain}.csv")
                original_format = domain_info.get('format', 'csv')
                
                # Read source file
                df = None
                
                # Check ZIP files
                if zip_files:
                    with zipfile.ZipFile(zip_files[0], 'r') as zf:
                        for name in zf.namelist():
                            if Path(name).name == filename or Path(name).stem.upper() == domain:
                                temp_path = upload_path / f"temp_{filename}"
                                with zf.open(name) as source:
                                    with open(temp_path, 'wb') as f:
                                        f.write(source.read())
                                
                                file_ext = f".{original_format}"
                                df = read_dataframe(temp_path, file_ext)
                                
                                if temp_path.exists():
                                    temp_path.unlink()
                                break
                
                # Check individual files
                if df is None:
                    for file_path in individual_files:
                        if file_path.name == filename or file_path.stem.upper() == domain:
                            file_ext = file_path.suffix.lower()
                            df = read_dataframe(file_path, file_ext)
                            break
                
                if df is not None and len(df) > 0:
                    template_domains[domain] = df
                    print(f"  ✅ Loaded {domain}: {len(df)} rows")
                else:
                    print(f"⚠️  Could not read {domain}, skipping")
                    
            except Exception as e:
                print(f"Error loading {domain}: {e}")
                continue
        
        if len(template_domains) == 0:
            raise Exception("No template domains could be loaded")
        
        # ===== STEP 2: DECIDE AI OR SIMPLE GENERATION =====
        
        use_simple_generation = True  # Default to simple
        generated_domains = {}
        generation_method = "Simple Replication"
        
        if config.use_ai_patterns and LLM_AVAILABLE:
            # Verify Ollama before starting
            try:
                import requests
                ollama_check = requests.get('http://localhost:11434/api/tags', timeout=5)
                if ollama_check.status_code != 200:
                    raise Exception("Ollama is not responding")
                models = ollama_check.json().get('models', [])
                if not models:
                    raise Exception("No Ollama models available")
                print(f"✅ Ollama verified for pattern learning - {len(models)} model(s) available")
            except Exception as e:
                error_msg = f"Ollama is required for AI pattern learning but not available: {e}. Please start Ollama: ollama serve"
                print(f"❌ {error_msg}")
                jobs[job_id]['message'] = '⚠️  Ollama unavailable, using simple method...'
                use_simple_generation = True
                generation_method = "Simple Replication (Ollama not available)"
            else:
                try:
                    jobs[job_id]['progress'] = 30
                    jobs[job_id]['message'] = '🤖 Initializing AI pattern learner...'
                    time.sleep(0.5)
                    
                    print("\n" + "="*60)
                    print("🤖 STARTING AI PATTERN LEARNING")
                    print("="*60)
                    
                    # Initialize AI learner
                    learner = LLMPatternLearner(
                        llm_provider='ollama',
                        model=config.llm_model,
                        seed=42
                    )
                    
                    jobs[job_id]['progress'] = 35
                    jobs[job_id]['message'] = '🤖 AI analyzing template structure...'
                    print("🔍 AI is analyzing your template structure...")
                    time.sleep(0.5)
                    
                    jobs[job_id]['progress'] = 45
                    jobs[job_id]['message'] = '🤖 AI discovering relationships...'
                    print("🔗 AI is discovering cross-domain relationships...")
                    time.sleep(0.5)
                    
                    jobs[job_id]['progress'] = 55
                    jobs[job_id]['message'] = '🤖 AI generating realistic data with preserved relationships...'
                    print("✨ AI is generating data...")
                    
                    # Generate with AI (preserves relationships!) – with timeout to avoid hanging
                    AI_GENERATION_TIMEOUT_SEC = int(os.getenv("AI_GENERATION_TIMEOUT_SEC", "300"))
                    try:
                        with ThreadPoolExecutor(max_workers=1) as executor:
                            future = executor.submit(
                                learner.generate_data,
                                template_domains,
                                _safe_n
                            )
                            generated_domains = future.result(timeout=AI_GENERATION_TIMEOUT_SEC)
                    except (FuturesTimeoutError, Exception) as e:
                        if isinstance(e, FuturesTimeoutError):
                            print(f"\n⚠️  AI generation timed out after {AI_GENERATION_TIMEOUT_SEC}s")
                            jobs[job_id]['message'] = f'⚠️  AI timed out after {AI_GENERATION_TIMEOUT_SEC}s, using simple method...'
                        raise
                    
                    jobs[job_id]['progress'] = 65
                    jobs[job_id]['message'] = '✅ AI generation complete! Saving data...'
                    print("✅ AI generation completed successfully!")
                    print("="*60 + "\n")
                    
                    use_simple_generation = False  # AI succeeded!
                    generation_method = f"AI Pattern Learning ({config.llm_model})"
                    
                except Exception as e:
                    print(f"\n⚠️  AI generation failed: {e}")
                    print(traceback.format_exc())
                    print("Falling back to simple replication...\n")
                    
                    jobs[job_id]['message'] = '⚠️  AI unavailable, using simple method...'
                    time.sleep(1)
                    
                    use_simple_generation = True  # Fall back to simple
                    generation_method = "Simple Replication (AI fallback)"
        elif config.use_ai_patterns and not LLM_AVAILABLE:
            print("\n⚠️  AI Pattern Learning requested but not available")
            print("   Falling back to simple replication...\n")
            jobs[job_id]['message'] = '⚠️  AI not available, using simple method...'
            use_simple_generation = True
            generation_method = "Simple Replication (AI not available)"
        
        # ===== STEP 3: SIMPLE GENERATION (IF NEEDED) =====
        
        if use_simple_generation:
            jobs[job_id]['progress'] = 35
            jobs[job_id]['message'] = 'Generating data (simple replication)...'
            
            print("\nUsing simple replication method...")
            
            for domain, df_template in template_domains.items():
                # Determine target rows
                domain_info = domains_info.get(domain, {})
                default_rows = domain_info.get('total_rows', len(df_template))
                target_rows = config.rows_per_domain.get(domain, default_rows)
                
                # Sample/replicate
                if len(df_template) < target_rows:
                    df_generated = df_template.sample(n=target_rows, replace=True, random_state=42)
                else:
                    df_generated = df_template.sample(n=target_rows, replace=False, random_state=42)
                
                df_generated = df_generated.reset_index(drop=True)
                generated_domains[domain] = df_generated
                
                print(f"  Generated {domain}: {len(df_generated)} rows")
            
            jobs[job_id]['progress'] = 65
        
        # Fill missing lab test names with default (sample data and AI-generated)
        _default_lab_test = "Default Safety Lab Test"
        for _dname, _df in generated_domains.items():
            if _df is None or _df.empty:
                continue
            for _col in _df.columns:
                if (_col or "").upper() in ("LBTEST", "TEST", "TEST NAME", "LAB TEST"):
                    _df[_col] = _df[_col].replace("", _default_lab_test)
                    _df[_col] = _df[_col].fillna(_default_lab_test)
                    break
        
        # ===== STEP 4: SAVE GENERATED DATA =====
        
        jobs[job_id]['progress'] = 70
        jobs[job_id]['message'] = 'Saving clean data...'
        
        output_ext = get_file_extension(config.output_format)
        generated_files = []
        
        for domain_name, df_generated in generated_domains.items():
            output_filename = f"{domain_name}{output_ext}"
            output_file = clean_dir / output_filename
            save_dataframe(df_generated, output_file, config.output_format)
            generated_files.append(output_filename)
            print(f"  ✅ Saved {domain_name}: {len(df_generated)} rows")
        
        time.sleep(0.5)
        
        # ===== STEP 5: APPLY DISCREPANCY INJECTION =====
        
        jobs[job_id]['progress'] = 75
        jobs[job_id]['message'] = 'Injecting comprehensive discrepancies...'
        time.sleep(0.5)
        
        disc_report = {}
        
        if config.inject_discrepancies:
            try:
                # Use the already-generated domains
                domains_dict = generated_domains.copy()
                
                if len(domains_dict) > 0:
                    # Initialize and run generic injector
                    print("\n🔍 Starting generic discrepancy injection...")
                    jobs[job_id]['progress'] = 76
                    jobs[job_id]['message'] = 'Initializing discrepancy injector...'
                    
                    injector = DiscrepancyInjector(seed=42)
                    
                    # Inject ALL discrepancies (automatic pattern detection)
                    print("💉 Calling inject_all_discrepancies...")
                    jobs[job_id]['progress'] = 77
                    jobs[job_id]['message'] = 'Applying discrepancy patterns...'
                    
                    domains_dict = injector.inject_all_discrepancies(domains_dict, config.discrepancy_config)
                    
                    print("✅ inject_all_discrepancies completed")
                    jobs[job_id]['progress'] = 85
                    jobs[job_id]['message'] = 'Saving discrepant data...'
                    
                    # Save discrepant versions
                    print(f"💾 Saving {len(domains_dict)} discrepant domains...")
                    for idx, (domain_name, df) in enumerate(domains_dict.items(), 1):
                        output_file = discrepant_dir / f'{domain_name}{output_ext}'
                        save_dataframe(df, output_file, config.output_format)
                        print(f"  [{idx}/{len(domains_dict)}] Saved {domain_name}")
                        # Update progress
                        progress = 85 + int((idx / len(domains_dict)) * 5)
                        jobs[job_id]['progress'] = progress
                    
                    # Get comprehensive report
                    disc_report = injector.get_report()
                    disc_report['method'] = 'Generic pattern-based detection'
                    disc_report['generation_method'] = generation_method
                    disc_report['note'] = 'Automatically works with ANY domains and columns - no hardcoding!'
                    
                    print(f"✅ Injected {disc_report.get('total_discrepancies', 0)} discrepancies")
                else:
                    disc_report = {'note': 'No domains to process'}
                    
            except Exception as e:
                print(f"❌ Error in generic injection: {e}")
                print(traceback.format_exc())
                jobs[job_id]['message'] = f'Error injecting discrepancies: {str(e)[:100]}'
                jobs[job_id]['progress'] = 80
                disc_report = {'error': str(e), 'note': 'Discrepancy injection failed, but clean data is available'}
                
                # Fallback: simple injection
                for domain_name, df in generated_domains.items():
                    try:
                        # Simple fallback: 5% nulls
                        if len(df) > 0 and len(df.columns) > 0:
                            n_nulls = int(len(df) * 0.05)
                            for _ in range(min(n_nulls, len(df))):
                                row = np.random.randint(0, len(df))
                                col = np.random.randint(0, len(df.columns))
                                df.iloc[row, col] = np.nan
                        
                        output_file = discrepant_dir / f'{domain_name}{output_ext}'
                        save_dataframe(df, output_file, config.output_format)
                    except:
                        pass
                
                disc_report = {
                    'method': 'Fallback (simple injection)',
                    'note': 'Generic injection failed, used simple 5% null injection',
                    'error': str(e)
                }
        else:
            disc_report = {'note': 'Discrepancy injection disabled'}
        
        # No report files: only clean and discrepant data outputs
        saved_mode = (getattr(config, "generation_mode", None) or "").strip() or "standard"
        if saved_mode not in ("standard", "protocol", "therapeutic_area"):
            saved_mode = "standard"
        
        # ===== COMPLETE =====
        
        jobs[job_id]['status'] = 'completed'
        jobs[job_id]['progress'] = 100
        
        if config.use_ai_patterns and not use_simple_generation:
            jobs[job_id]['message'] = f'✅ Complete! AI generated {len(generated_files)} files with preserved relationships!'
        else:
            jobs[job_id]['message'] = f'✅ Complete! Generated {len(generated_files)} files.'
        
        # List files
        clean_files = [f.name for f in clean_dir.glob(f'*{output_ext}')]
        discrepant_files = [f.name for f in discrepant_dir.glob('*')]
        jobs[job_id]['files'] = {
            'clean': clean_files,
            'discrepant': discrepant_files
        }
        
        # Do not store discrepancy summary (no report; clean + discrepant data only)
        jobs[job_id]['discrepancy_summary'] = None
        
        # Persist metadata for stored generations list (use explicit generation_mode from request)
        created_at = datetime.now().isoformat()
        write_generation_metadata(
            output_path, job_id, created_at,
            generation_method=generation_method,
            total_files=len(generated_files),
            output_format=config.output_format,
            mode=saved_mode,
        )
        
        print(f"\n{'='*60}")
        print(f"✅ Job {job_id} completed!")
        print(f"   Method: {generation_method}")
        print(f"   Clean: {len(clean_files)} files")
        print(f"   Discrepant: {len(discrepant_files)} files")
        print(f"{'='*60}\n")
        
    except Exception as e:
        import traceback
        error_trace = traceback.format_exc()
        error_msg = str(e)
        
        print(f"\n❌ Generation error for job {job_id}:")
        print(f"   Error: {error_msg}")
        print(f"   Traceback:\n{error_trace}")
        
        # Ensure job exists before updating
        if job_id not in jobs:
            jobs[job_id] = {
                'status': 'failed',
                'progress': 0,
                'message': f'Failed: {error_msg}',
                'error': error_msg,
                'created_at': datetime.now().isoformat()
            }
        else:
            jobs[job_id]['status'] = 'failed'
            jobs[job_id]['error'] = error_msg
            jobs[job_id]['message'] = f'Failed: {error_msg}'
            jobs[job_id]['progress'] = 0

# Alias for backward compatibility (e.g. cached imports or other references)
run_sdtm_data_generation = run_raw_data_generation

# ============================================================================
# API ENDPOINTS
# ============================================================================

# Root and /health are in api.routes.health

@app.get("/favicon.ico")
async def favicon():
    """Handle favicon requests to prevent 405 errors"""
    # Return empty 204 No Content response (standard for missing favicon)
    from fastapi.responses import Response
    return Response(
        status_code=204,
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "*",
            "Cache-Control": "public, max-age=3600"
        }
    )

@app.options("/favicon.ico")
async def options_favicon():
    """Handle CORS preflight for favicon"""
    return JSONResponse(
        status_code=200,
        content={},
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, OPTIONS",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Max-Age": "3600",
        }
    )

@app.options("/api/parse-protocol")
async def options_parse_protocol():
    """Handle CORS preflight for parse-protocol"""
    print("📥 Received OPTIONS request to /api/parse-protocol")
    return JSONResponse(
        status_code=200,
        content={},
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Max-Age": "3600",
        }
    )

@app.options("/{full_path:path}")
async def options_handler(full_path: str, request: Request):
    """Handle CORS preflight for other routes"""
    # Ignore favicon requests
    if full_path == "favicon.ico":
        return JSONResponse(
            status_code=200,
            content={},
            headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, OPTIONS",
                "Access-Control-Allow-Headers": "*",
            }
        )
    print(f"📥 Received OPTIONS request to /{full_path}")
    return JSONResponse(
        status_code=200,
        content={},
        headers={
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, PATCH, OPTIONS",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Max-Age": "3600",
        }
    )

@app.get("/api/discrepancy-taxonomy")
async def get_taxonomy():
    """Get complete discrepancy taxonomy"""
    return COMPLETE_TAXONOMY

@app.get("/api/ollama-status")
async def get_ollama_status():
    """Check Ollama status"""
    status = check_ollama_status()
    return status

@app.post("/api/upload")
async def upload_files(files: List[UploadFile] = File(...)):
    """Upload SDTM template files"""
    job_id = str(uuid.uuid4())
    job_dir = UPLOAD_DIR / job_id
    job_dir.mkdir(exist_ok=True)
    
    try:
        print(f"📤 Upload: {len(files)} file(s)")
        domains = {}
        file_info = []
        
        if not files or len(files) == 0:
            raise HTTPException(status_code=400, detail="No files provided")
        
        for file in files:
            if not file.filename:
                continue
            
            print(f"  Processing: {file.filename}")
            file_path = job_dir / file.filename
            file_ext = Path(file.filename).suffix.lower()
            
            content = await file.read()
            if len(content) == 0:
                continue
            
            with open(file_path, "wb") as f:
                f.write(content)
            
            # Analyze ZIP
            if file_ext == '.zip':
                with zipfile.ZipFile(file_path, 'r') as zf:
                    for name in zf.namelist():
                        if name.endswith('/') or Path(name).name.startswith(('.', '__')):
                            continue
                        
                        inner_ext = Path(name).suffix.lower()
                        if inner_ext in ['.csv', '.xlsx', '.xls', '.parquet', '.json', '.txt', '.tsv']:
                            try:
                                temp_path = job_dir / f"temp_{Path(name).name}"
                                with zf.open(name) as source:
                                    with open(temp_path, 'wb') as target:
                                        target.write(source.read())
                                
                                df = read_dataframe(temp_path, inner_ext, nrows=5)
                                if df is not None and len(df) > 0:
                                    domain = Path(name).stem.upper().split('/')[-1].split('\\')[-1]
                                    row_count = get_file_row_count(temp_path, inner_ext)
                                    
                                    domains[domain] = {
                                        'columns': len(df.columns),
                                        'sample_rows': 5,
                                        'total_rows': row_count,
                                        'filename': Path(name).name,
                                        'format': inner_ext[1:]
                                    }
                                    file_info.append({
                                        'domain': domain,
                                        'filename': Path(name).name,
                                        'format': inner_ext[1:],
                                        'rows': row_count,
                                        'columns': len(df.columns)
                                    })
                                    print(f"    Found: {domain} ({row_count} rows)")
                                
                                if temp_path.exists():
                                    temp_path.unlink()
                            except Exception as e:
                                print(f"    ⚠️  Error: {e}")
            
            # Analyze individual files
            elif file_ext in ['.csv', '.xlsx', '.xls', '.parquet', '.json', '.txt', '.tsv']:
                try:
                    df = read_dataframe(file_path, file_ext, nrows=5)
                    if df is not None and len(df) > 0:
                        domain = Path(file.filename).stem.upper()
                        row_count = get_file_row_count(file_path, file_ext)
                        
                        domains[domain] = {
                            'columns': len(df.columns),
                            'sample_rows': 5,
                            'total_rows': row_count,
                            'filename': file.filename,
                            'format': file_ext[1:]
                        }
                        file_info.append({
                            'domain': domain,
                            'filename': file.filename,
                            'format': file_ext[1:],
                            'rows': row_count,
                            'columns': len(df.columns)
                        })
                        print(f"  ✅ {domain} ({row_count} rows)")
                except Exception as e:
                    print(f"  ⚠️  Error: {e}")
        
        if len(domains) == 0:
            raise HTTPException(status_code=400, detail="No supported files found")
        
        jobs[job_id] = {
            'status': 'uploaded',
            'domains': domains,
            'file_info': file_info,
            'created_at': datetime.now().isoformat()
        }
        
        print(f"✅ Upload complete: {job_id}")
        
        return {
            'job_id': job_id,
            'domains': domains,
            'file_info': file_info,
            'message': f'Detected {len(domains)} files'
        }
        
    except HTTPException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    except Exception as e:
        print(f"❌ Upload error: {e}")
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/parse-protocol")
async def parse_protocol(file: UploadFile = File(...)):
    """Parse protocol PDF and extract information. Backend runs TA/Indication validation automatically (no frontend option)."""
    print(f"📥 Received POST request to /api/parse-protocol")
    print(f"   File: {file.filename if file else 'None'}")
    print(f"   Content-Type: {file.content_type if file else 'None'}")
    
    if not PROTOCOL_EXTRACTOR_AVAILABLE:
        print("❌ Protocol extractor not available")
        raise HTTPException(status_code=503, detail="Protocol extractor not available")
    
    job_id = str(uuid.uuid4())
    job_dir = UPLOAD_DIR / job_id
    job_dir.mkdir(exist_ok=True)
    
    file_path = job_dir / (file.filename or "protocol.pdf")
    print(f"💾 Saving file to: {file_path}")
    
    try:
        content = await file.read()
        print(f"📄 File size: {len(content)} bytes")
        with open(file_path, "wb") as f:
            f.write(content)
        print(f"✅ File saved successfully")
        
        # Extract protocol fields; backend always runs TA/Indication validation (Ollama when available)
        print("🔍 Extracting protocol fields...")
        import time
        t0 = time.perf_counter()
        # Use fast LLM mode by default (skip slow calls) - can override with USE_LLM_FAST=false
        use_llm_fast_default = os.getenv("USE_LLM_FAST", "true").lower() in ("true", "1", "yes")
        result = extract_and_to_legacy(str(file_path), use_llm=True)
        if not isinstance(result, dict):
            print(f"❌ Protocol extraction returned non-dict: {type(result)}")
            result = {"extraction_status": "error", "protocol_number": None, "study_title": None, "therapeutic_area": None,
                      "indication": None, "visit_schedule": [], "eligibility": {}, "datasets_from_protocol": [],
                      "dataset_visit_mapping": {}, "sdtm_mapping_debug": {"error": "extraction returned invalid type"}}
        # Note: Fast mode is controlled via USE_LLM_FAST env var in extract_protocol_fields
        parse_time_seconds = round(time.perf_counter() - t0, 2)
        print(f"✅ Protocol extraction completed in {parse_time_seconds}s")
        print(f"📊 Extraction results:")
        print(f"   - Protocol Number: {result.get('protocol_number')}")
        print(f"   - Study Title: {result.get('study_title')}")
        print(f"   - Therapeutic Area: {result.get('therapeutic_area')}")
        print(f"   - Indication: {result.get('indication')}")
        print(f"   - Visit Schedule: {result.get('visit_schedule')}")
        print(f"   - Eligibility: {result.get('eligibility')}")

        # Map protocol → SDTM domain → catalogue dataset. If protocol item contains comma, treat each part as separate.
        protocol_names_raw = result.get("datasets_from_protocol") or []
        protocol_names = []
        for x in protocol_names_raw if isinstance(protocol_names_raw, list) else []:
            if isinstance(x, dict):
                protocol_names.append((x.get("name") or x.get("value") or "").strip() or str(x).strip())
            else:
                protocol_names.append((x or "").strip())
        protocol_names = [n for n in protocol_names if n]
        # Unique dataset names (order preserved) so UI and mapping show each dataset once
        seen_protocol = set()
        protocol_names_unique = []
        for n in protocol_names:
            key = (n or "").strip().lower()
            if key and key not in seen_protocol:
                seen_protocol.add(key)
                protocol_names_unique.append(n)
        protocol_names = protocol_names_unique
        result["datasets_from_protocol"] = protocol_names  # unique list for UI and generation
        # Split by comma so "HIV, Hepatitis B" becomes two items for the LLM (each mapped separately)
        protocol_names_flat = [p.strip() for n in protocol_names for p in n.split(",") if p.strip()]
        # Build catalog dataset codes (EDC + non-EDC) for this therapeutic area
        catalog_dataset_codes = []
        if DATASET_CONFIG_AVAILABLE:
            ta_raw = result.get("therapeutic_area")
            ta = (ta_raw if isinstance(ta_raw, str) else (ta_raw.get("value") if isinstance(ta_raw, dict) else "") or "").strip()
            if ta:
                datasets_config = get_datasets_for_therapeutic_area(ta)
                catalog_dataset_codes = list(datasets_config.get("edc") or [])
                non_edc_catalog = datasets_config.get("non_edc_catalog") or {}
                for source_info in non_edc_catalog.values():
                    catalog_dataset_codes.extend(source_info.get("datasets") or [])
                catalog_dataset_codes = sorted(set(catalog_dataset_codes))
        if protocol_names_flat:
            # Use ChatGPT only if API key is set and valid; otherwise use Ollama (no key required)
            mapping_result = None
            provider = None
            # Timeouts: 60s mapping, 90s variables (increase if parsing large protocols or many datasets)
            _mapping_timeout = int(os.getenv("PARSE_MAPPING_TIMEOUT", "60"))
            if OPENAI_API_KEY and OPENAI_API_KEY.strip():
                mapping_result = map_protocol_to_catalog_chatgpt(protocol_names_flat, catalog_dataset_codes=catalog_dataset_codes or None, timeout=_mapping_timeout)
                if isinstance(mapping_result, dict) and mapping_result.get("mapping"):
                    provider = "ChatGPT"
            if mapping_result is None or not isinstance(mapping_result, dict) or not mapping_result.get("mapping"):
                mapping_result = map_protocol_to_catalog_ollama(protocol_names_flat, catalog_dataset_codes=catalog_dataset_codes or None, timeout=_mapping_timeout, model="llama3")
                if isinstance(mapping_result, dict) and mapping_result.get("mapping"):
                    provider = "Ollama"
            if not isinstance(mapping_result, dict):
                mapping_result = {"mapping": None, "raw_response": "", "error": "Invalid mapping response"}
            # Always expose raw response and error for debugging
            result["sdtm_mapping_debug"] = {
                "raw_response": mapping_result.get("raw_response", ""),
                "error": mapping_result.get("error"),
            }
            mapping_list = mapping_result.get("mapping")
            if mapping_list:
                result["sdtm_assessment_mapping"] = mapping_list
                allowed = set(catalog_dataset_codes) if catalog_dataset_codes else None
                result["dataset_to_catalog_mapping"] = dataset_to_catalog_from_sdtm_mapping(
                    mapping_list, protocol_names, allowed_codes=allowed
                )
                visit_mapping = result.get("dataset_visit_mapping") or {}
                if not isinstance(visit_mapping, dict):
                    visit_mapping = {}
                # Visit mapping keys from extractor are lowercase; look up case-insensitively so every row gets visits when present
                visit_by_lower = {str(k).strip().lower(): v for k, v in visit_mapping.items() if k}
                def _visits_for_name(n):
                    v = visit_mapping.get(n)
                    if isinstance(v, list):
                        return v
                    v = visit_by_lower.get((n or "").strip().lower())
                    return v if isinstance(v, list) else None
                # CDASH code = raw dataset name (how EDC/raw data identifies the dataset)
                result["protocol_datasets_display"] = [
                    {
                        "protocol_name": name,
                        "sdtm_code": result["dataset_to_catalog_mapping"].get(name),  # CDASH/catalog code (raw dataset id)
                        "sdtm_full_name": SDTM_DOMAIN_LIBRARY.get((result["dataset_to_catalog_mapping"].get(name) or "").strip().upper(), ""),
                        "visits": _visits_for_name(name),
                    }
                    for name in protocol_names if name and (name or "").strip()
                ]
                print(f"   - Protocol->CDASH/catalogue mapping: {provider or 'Ollama'}")
            else:
                result["sdtm_assessment_mapping"] = []
                result["dataset_to_catalog_mapping"] = {}
                visit_mapping = result.get("dataset_visit_mapping") or {}
                if not isinstance(visit_mapping, dict):
                    visit_mapping = {}
                visit_by_lower = {str(k).strip().lower(): v for k, v in visit_mapping.items() if k}
                def _visits_for_name(n):
                    v = visit_mapping.get(n)
                    if isinstance(v, list):
                        return v
                    v = visit_by_lower.get((n or "").strip().lower())
                    return v if isinstance(v, list) else None
                result["protocol_datasets_display"] = [
                    {"protocol_name": name, "sdtm_code": None, "sdtm_full_name": "", "visits": _visits_for_name(name)}
                    for name in protocol_names if name and (name or "").strip()
                ]
                err = mapping_result.get("error") or "no mapping returned"
                print(f"   - Dataset mapping: none ({err})")
        else:
            result["dataset_to_catalog_mapping"] = {}
            result["sdtm_assessment_mapping"] = []
            result["protocol_datasets_display"] = []
            result["sdtm_mapping_debug"] = {"raw_response": "", "error": "No protocol dataset names to map"}

        # ChatGPT: dataset names and variable names per form (raw data metadata), with CDASH IG as reference.
        # Set SKIP_CHATGPT_VARIABLES_AT_PARSE=true to skip this step (faster parse); metadata is then fetched at generation time.
        cdash_ig = None
        try:
            from cdash_ig_loader import load_cdash_ig_variable_metadata, get_variable_metadata_by_names
            cdash_ig = load_cdash_ig_variable_metadata()
        except Exception:
            cdash_ig = None
        _skip_variables_at_parse = os.getenv("SKIP_CHATGPT_VARIABLES_AT_PARSE", "false").lower() in ("true", "1", "yes")
        if protocol_names and OPENAI_API_KEY and OPENAI_API_KEY.strip() and not _skip_variables_at_parse:
            try:
                from parsers.chatgpt_rag import get_dataset_names_and_variables_from_chatgpt
                _pt = result.get("protocol_title")
                protocol_title = (_pt.get("value") if isinstance(_pt, dict) else _pt) or ""
                _ind = result.get("indication")
                indication = (_ind.get("value") if isinstance(_ind, dict) else _ind) or ""
                _ta = result.get("therapeutic_area")
                therapeutic_area = (_ta.get("value") if isinstance(_ta, dict) else _ta) or ""
                _variables_timeout = int(os.getenv("PARSE_VARIABLES_TIMEOUT", "90"))
                cv = get_dataset_names_and_variables_from_chatgpt(
                    protocol_title=str(protocol_title)[:500],
                    indication=str(indication)[:300],
                    therapeutic_area=str(therapeutic_area)[:200],
                    dataset_names=protocol_names,
                    cdash_reference=cdash_ig,
                    timeout=_variables_timeout,
                )
                if cv:
                    by_name = {(item.get("protocol_dataset_name") or "").strip(): item for item in cv}
                    by_name_lower = {(k or "").lower(): v for k, v in by_name.items()}
                    for row in result.get("protocol_datasets_display") or []:
                        name = (row.get("protocol_name") or "").strip()
                        info = by_name.get(name) or by_name_lower.get(name.lower())
                        if info:
                            if info.get("suggested_dataset_name"):
                                row["suggested_dataset_name"] = info["suggested_dataset_name"]
                            if isinstance(info.get("variables"), list):
                                row["variables"] = info["variables"]
                            # Raw data metadata: enrich variable names with CDASH (label, datatype, length, format)
                            suggested = (info.get("suggested_dataset_name") or row.get("suggested_dataset_name") or "").strip() or name
                            vars_list = info.get("variables") or row.get("variables") or []
                            if vars_list and cdash_ig is not None:
                                row["variable_metadata"] = get_variable_metadata_by_names(
                                    suggested_domain=suggested,
                                    variable_names=vars_list,
                                    cdash_ig=cdash_ig,
                                )
                            elif vars_list:
                                row["variable_metadata"] = [
                                    {"name": v, "label": v, "datatype": "text", "length": None, "format": None}
                                    for v in vars_list if v
                                ]
                    print(f"   - ChatGPT: dataset names and variables for {len(cv)} forms (CDASH as reference)")
            except Exception as e:
                print(f"   - ChatGPT dataset/variables skipped: {e}")

        # Fallback: when CDASH IG is available, add variable_metadata from CDASH for datasets that have sdtm_code but no variable_metadata
        if cdash_ig:
            try:
                from cdash_ig_loader import get_variable_metadata_for_domain
                for row in result.get("protocol_datasets_display") or []:
                    if row.get("variable_metadata") is not None:
                        continue
                    code = (row.get("sdtm_code") or "").strip().upper()[:2]
                    if not code:
                        continue
                    vars_meta = get_variable_metadata_for_domain(code)
                    if vars_meta:
                        row["variable_metadata"] = vars_meta
                        if not row.get("variables"):
                            row["variables"] = [v.get("name") for v in vars_meta if v.get("name")]
            except Exception:
                pass

        jobs[job_id] = {
            'status': 'completed',
            'protocol_data': result,
            'file_path': str(file_path)
        }
        
        return {
            'job_id': job_id,
            'parsed_data': result,
            'parse_time_seconds': parse_time_seconds,
        }
        
    except Exception as e:
        print(f"❌ Protocol extraction error: {e}")
        print(traceback.format_exc())
        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/cdash-ig-metadata")
async def get_cdash_ig_metadata(domain: Optional[str] = None):
    """Get variable metadata from CDASH IG Excel (reference/ or project root). Optional ?domain=DM for one domain."""
    try:
        from cdash_ig_loader import load_cdash_ig_variable_metadata, get_variable_metadata_for_domain
        if domain:
            variables = get_variable_metadata_for_domain(domain)
            return {"domain": (domain or "").strip().upper()[:2], "variables": variables, "source": "CDASH IG"}
        all_meta = load_cdash_ig_variable_metadata()
        return {"domains": list(all_meta.keys()), "variable_metadata": all_meta, "source": "CDASH IG"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# Essential SDTM identifier variables for custom datasets (suggest adds only these if missing).
ESSENTIAL_SUGGEST_VARIABLES = [
    {"name": "STUDYID", "label": "Study Identifier", "datatype": "text", "length": 20, "format": None},
    {"name": "DOMAIN", "label": "Domain Abbreviation", "datatype": "text", "length": 2, "format": None},
    {"name": "USUBJID", "label": "Unique Subject Identifier", "datatype": "text", "length": 30, "format": None},
    {"name": "SUBJID", "label": "Subject Identifier for the Study", "datatype": "text", "length": 20, "format": None},
    {"name": "SITEID", "label": "Study Site Identifier", "datatype": "text", "length": 10, "format": None},
]


@app.post("/api/suggest-custom-dataset-variables")
@app.post("/api/suggest-custom-dataset-variables/")  # allow trailing slash to avoid 405 from redirect
async def suggest_custom_dataset_variables(body: SuggestCustomDatasetVariablesRequest):
    """Suggest essential identifier variables only (STUDYID, DOMAIN, USUBJID, SUBJID, SITEID). No LLM; user adds the rest."""
    code = (body.code or "").strip().upper()[:8]
    return {"variables": list(ESSENTIAL_SUGGEST_VARIABLES), "code": code}


@app.get("/api/datasets/{therapeutic_area}")
async def get_datasets(therapeutic_area: str):
    """Get available EDC and non-EDC datasets for a therapeutic area"""
    if not DATASET_CONFIG_AVAILABLE:
        raise HTTPException(status_code=503, detail="Dataset configuration not available")
    
    datasets = get_datasets_for_therapeutic_area(therapeutic_area)
    
    # Extract non-EDC datasets from catalog (union all datasets from all sources)
    non_edc_catalog = datasets.get('non_edc_catalog', {})
    non_edc_dataset_codes = set()
    for source_info in non_edc_catalog.values():
        source_datasets = source_info.get('datasets', [])
        non_edc_dataset_codes.update(source_datasets)
    
    # Add descriptions
    result = {
        'therapeutic_area': therapeutic_area,
        'edc_datasets': [
            {
                'code': code,
                'name': code,
                'description': get_dataset_description(code),
                'type': 'EDC'
            }
            for code in datasets.get('edc', [])
        ],
        'non_edc_datasets': [
            {
                'code': code,
                'name': code,
                'description': get_dataset_description(code),
                'type': 'Non-EDC'
            }
            for code in sorted(non_edc_dataset_codes)
        ],
        'non_edc_catalog': non_edc_catalog,  # Also include catalog for source selection
        'special_datasets': datasets.get('special', []),
        'sdtm_domain_generation_config': get_sdtm_domain_generation_config() if DATASET_CONFIG_AVAILABLE else {},
        'sdtm_domain_record_config': get_sdtm_domain_record_config() if DATASET_CONFIG_AVAILABLE else []
    }
    
    return result

@app.post("/api/generate")
async def generate_data(config: GenerationConfig, background_tasks: BackgroundTasks):
    """Start data generation"""
    try:
        print(f"\n📥 Received generation request for job: {config.job_id}")
        print(f"   Mode: {'Protocol' if config.use_protocol_generation else 'Standard'}")
        print(f"   Subjects: {config.num_subjects}")
        print(f"   Inject discrepancies: {config.inject_discrepancies}")
        
        # Create job if it doesn't exist (for protocol-based generation)
        if config.job_id not in jobs:
            jobs[config.job_id] = {
                'status': 'pending',
                'progress': 0,
                'message': 'Initializing...',
                'domains': {},
                'protocol_data': config.protocol_data,
                'created_at': datetime.now().isoformat()
            }
            print(f"✅ Created new job: {config.job_id}")
        else:
            print(f"ℹ️  Using existing job: {config.job_id}")
        
        # Update job status
        jobs[config.job_id]['status'] = 'processing'
        jobs[config.job_id]['progress'] = 0
        jobs[config.job_id]['message'] = 'Starting generation...'
        jobs[config.job_id]['error'] = None  # Clear any previous errors
        
        # Add background task (run_sdtm_data_generation is alias of run_raw_data_generation)
        background_tasks.add_task(run_sdtm_data_generation, config.job_id, config)
        print(f"✅ Background task queued for job: {config.job_id}")
        
        # Return status
        try:
            return JobStatus(
                job_id=config.job_id,
                status='processing',
                progress=0,
                message='Generation started'
            )
        except Exception as e:
            print(f"⚠️  Error creating JobStatus response: {e}")
            # Return simple dict if JobStatus fails
            return {
                'job_id': config.job_id,
                'status': 'processing',
                'progress': 0,
                'message': 'Generation started'
            }
            
    except Exception as e:
        print(f"❌ Error in generate_data endpoint: {e}")
        import traceback
        traceback.print_exc()
        
        # Try to update job status if it exists
        if config.job_id in jobs:
            jobs[config.job_id]['status'] = 'failed'
            jobs[config.job_id]['error'] = str(e)
            jobs[config.job_id]['message'] = f'Failed to start: {str(e)}'
        
        raise HTTPException(status_code=500, detail=f"Failed to start generation: {str(e)}")

@app.get("/api/status/{job_id}")
async def get_status(job_id: str):
    """Get job status"""
    try:
        if job_id not in jobs:
            # Return 404 with proper JSON response
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found. It may not have been created yet or may have expired.")
        
        job = jobs[job_id]
        # Ensure progress is native float for JSON (avoid numpy int64/float64)
        progress = job.get('progress', 0)
        try:
            progress = float(progress)
        except (TypeError, ValueError):
            progress = 0.0
        # No report: do not return discrepancy summary
        disc_summary = None
        # Safely extract job data with defaults
        try:
            status_response = JobStatus(
                job_id=job_id,
                status=job.get('status', 'unknown'),
                progress=progress,
                message=job.get('message', ''),
                files=job.get('files'),
                error=job.get('error'),
                discrepancy_summary=disc_summary
            )
            return status_response
        except Exception as e:
            # If JobStatus creation fails, return a simple dict (all JSON-serializable)
            print(f"⚠️  Error creating JobStatus for {job_id}: {e}")
            import traceback
            traceback.print_exc()
            return JSONResponse(
                status_code=200,
                content={
                    'job_id': job_id,
                    'status': job.get('status', 'unknown'),
                    'progress': progress,
                    'message': job.get('message', ''),
                    'files': job.get('files'),
                    'error': job.get('error') or str(e),
                    'discrepancy_summary': None
                },
                headers={"Access-Control-Allow-Origin": "*"}
            )
    except HTTPException as he:
        # Return proper JSON response for 404
        return JSONResponse(
            status_code=he.status_code,
            content={"detail": he.detail},
            headers={"Access-Control-Allow-Origin": "*"}
        )
    except Exception as e:
        print(f"❌ Error in get_status for {job_id}: {e}")
        import traceback
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={
                "detail": f"Error retrieving job status: {str(e)}",
                "job_id": job_id
            },
            headers={"Access-Control-Allow-Origin": "*"}
        )

def _list_job_output_files(job_id: str):
    """List generated dataset files for a job (from disk). Returns { clean: [...], discrepant: [...] } with { name, relative_path }."""
    base = OUTPUT_DIR / job_id
    if not base.exists():
        return {"clean": [], "discrepant": []}
    exts = (".csv", ".xlsx", ".parquet", ".json")
    result = {"clean": [], "discrepant": []}
    # Prefer standard/protocol layout (clean/ and discrepant/ under job)
    if (base / "clean").exists():
        for folder, key in [("clean", "clean"), ("discrepant", "discrepant")]:
            d = base / folder
            if d.exists():
                for f in d.rglob("*"):
                    if f.is_file() and f.suffix.lower() in exts:
                        rel = f.relative_to(d)
                        result[key].append({"name": f.name, "relative_path": str(rel).replace("\\", "/")})
    # Else ALS: als_data/CLEAN and als_data/WITH_DISCREPANCIES
    als_base = base / "als_data"
    if als_base.exists() and not result["clean"]:
        for folder, key in [("CLEAN", "clean"), ("WITH_DISCREPANCIES", "discrepant")]:
            d = als_base / folder
            if d.exists():
                for f in d.rglob("*"):
                    if f.is_file() and f.suffix.lower() in exts:
                        rel = f.relative_to(d)
                        result[key].append({"name": f.name, "relative_path": str(rel).replace("\\", "/")})
    return result


def _list_stored_generations():
    """List all stored generations (from disk) with metadata, sorted by created_at desc."""
    if not OUTPUT_DIR.exists():
        return []
    entries = []
    for path in OUTPUT_DIR.iterdir():
        if not path.is_dir():
            continue
        job_id = path.name
        meta_file = path / "metadata.json"
        created_at = None
        generation_method = "Unknown"
        total_files = 0
        output_format = "csv"
        mode = "standard"
        if meta_file.exists():
            try:
                with open(meta_file) as f:
                    meta = json.load(f)
                created_at = meta.get("created_at")
                generation_method = meta.get("generation_method", "Unknown")
                total_files = meta.get("total_files", 0)
                output_format = meta.get("output_format", "csv")
                mode = meta.get("mode", "standard")
            except Exception:
                pass
        if not created_at:
            report_file = path / "clean" / "GENERATION_REPORT.json"
            if report_file.exists():
                try:
                    with open(report_file) as f:
                        report = json.load(f)
                    created_at = report.get("generated_at")
                    generation_method = report.get("generation_method", "Unknown")
                    total_files = len(report.get("files_generated", []))
                    mode = report.get("mode") or mode
                except Exception:
                    pass
        if not created_at:
            try:
                created_at = datetime.fromtimestamp(path.stat().st_mtime).isoformat() + "Z"
            except Exception:
                created_at = ""
        job_files = _list_job_output_files(job_id)
        if job_files["clean"] or job_files["discrepant"]:
            entries.append({
                "job_id": job_id,
                "created_at": created_at or "",
                "generation_method": generation_method,
                "total_files": total_files,
                "output_format": output_format,
                "mode": mode,
            })
    entries.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return entries


@app.get("/api/generations")
async def list_stored_generations():
    """List all stored generations so user can select one to view, preview, or download."""
    return _list_stored_generations()


@app.get("/api/jobs/{job_id}/files")
async def list_job_files(job_id: str):
    """List generated dataset files for viewing/preview (clean and discrepant)."""
    files = _list_job_output_files(job_id)
    if not files["clean"] and not files["discrepant"]:
        raise HTTPException(status_code=404, detail="No generated files found for this job")
    return files


@app.get("/api/jobs/{job_id}/preview")
async def preview_job_file(job_id: str, type: str = "clean", file: str = "", rows: int = 100):
    """Preview first N rows of a generated file as JSON. type=clean|discrepant, file=relative path (e.g. DM.csv)."""
    if not file or ".." in file or file.startswith("/"):
        raise HTTPException(status_code=400, detail="Invalid file parameter")
    base = OUTPUT_DIR / job_id
    # Standard / protocol
    target_dir = base / type
    if not target_dir.exists():
        target_dir = base / "als_data" / ("CLEAN" if type == "clean" else "WITH_DISCREPANCIES")
    if not target_dir.exists():
        raise HTTPException(status_code=404, detail="Output folder not found")
    file_path = (target_dir / file).resolve()
    try:
        file_path.relative_to(target_dir.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid file path")
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    ext = file_path.suffix.lower()
    df = read_dataframe(file_path, ext, nrows=rows)
    if df is None:
        raise HTTPException(status_code=400, detail="Could not read file")
    total = len(df)
    # Estimate total rows in file for display (optional: read one more time with nrows=None just to get len - expensive; skip)
    cols = list(df.columns)
    rows_data = df.fillna("").to_dict("records")
    for r in rows_data:
        for k, v in r.items():
            if hasattr(v, "isoformat"):
                r[k] = v.isoformat()
    return {"columns": cols, "rows": rows_data, "row_count": total, "file": file}


@app.get("/api/download/{job_id}/{file_type}")
async def download_files(job_id: str, file_type: str):
    """Download generated files (clean or discrepant). Works for current job or any stored generation."""
    if file_type not in ("clean", "discrepant"):
        raise HTTPException(status_code=400, detail="file_type must be clean or discrepant")
    output_dir = OUTPUT_DIR / job_id / file_type
    if not output_dir.exists():
        # ALS layout
        output_dir = OUTPUT_DIR / job_id / "als_data" / ("CLEAN" if file_type == "clean" else "WITH_DISCREPANCIES")
    if not output_dir.exists():
        raise HTTPException(status_code=404, detail="Files not found for this job")
    
    zip_path = OUTPUT_DIR / job_id / f'{file_type}_data.zip'
    
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for file in output_dir.rglob('*'):
            if file.is_file():
                zipf.write(file, file.relative_to(output_dir))
    
    return FileResponse(
        zip_path,
        media_type='application/zip',
        filename=f'sdtm_{file_type}_data.zip'
    )

@app.get("/api/discrepancy-report/{job_id}")
async def get_discrepancy_report(job_id: str):
    """Get detailed discrepancy report for a job."""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    
    # Try to load report from file
    output_dir = OUTPUT_DIR / job_id / "discrepant"
    report_file = output_dir / "DISCREPANCY_REPORT.json"
    table_file = output_dir / "DISCREPANCY_TABLE.csv"
    excel_file = output_dir / "DISCREPANCY_REPORT.xlsx"
    
    if report_file.exists():
        import json
        with open(report_file, 'r') as f:
            report = json.load(f)
        
        # Also include CSV table if available (pd is module-level)
        if table_file.exists():
            df_table = pd.read_csv(table_file)
            report['table'] = df_table.to_dict('records')
        
        # Add Excel file info
        report['excel_file_available'] = excel_file.exists()
        
        return report
    else:
        raise HTTPException(status_code=404, detail="Discrepancy report not found for this job")

@app.get("/api/download-discrepancy-report/{job_id}")
async def download_discrepancy_report(job_id: str):
    """Download discrepancy report Excel file"""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    
    # Check both standard location and ALS location
    excel_file = OUTPUT_DIR / job_id / "discrepant" / "DISCREPANCY_REPORT.xlsx"
    if not excel_file.exists():
        # Try ALS location
        excel_file = OUTPUT_DIR / job_id / "als_data" / "WITH_DISCREPANCIES" / "DISCREPANCY_REPORT.xlsx"
    
    if not excel_file.exists():
        raise HTTPException(status_code=404, detail="Discrepancy report Excel file not found")
    
    return FileResponse(
        excel_file,
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        filename=f'DISCREPANCY_REPORT_{job_id}.xlsx'
    )

@app.get("/api/download-error-summary/{job_id}")
async def download_error_summary(job_id: str):
    """Download Error Summary Excel file (template-matching format: Summary + Details sheets)."""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    excel_file = OUTPUT_DIR / job_id / "discrepant" / "ErrorSummary.xlsx"
    if not excel_file.exists():
        excel_file = OUTPUT_DIR / job_id / "als_data" / "WITH_DISCREPANCIES" / "ErrorSummary.xlsx"
    if not excel_file.exists():
        raise HTTPException(status_code=404, detail="Error Summary file not found for this job")
    return FileResponse(
        excel_file,
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        filename=f'ErrorSummary_{job_id}.xlsx'
    )

@app.post("/api/upload-als-template")
async def upload_als_template(file: UploadFile = File(...)):
    """Upload ALS template Excel file"""
    if not ALS_GENERATOR_AVAILABLE:
        raise HTTPException(
            status_code=503,
            detail="ALS Generator not available. Check backend logs for import errors."
        )
    
    if not file.filename or not file.filename.endswith(('.xlsx', '.xls')):
        raise HTTPException(status_code=400, detail="Please upload an Excel file (.xlsx or .xls)")
    
    job_id = str(uuid.uuid4())
    job_dir = UPLOAD_DIR / job_id
    job_dir.mkdir(exist_ok=True)
    
    try:
        file_path = job_dir / file.filename
        content = await file.read()
        
        with open(file_path, "wb") as f:
            f.write(content)
        
        # Parse template to get structure info
        parser = ALSTemplateParser(str(file_path))
        structure = parser.parse()
        
        # Store full structure for preview
        jobs[job_id] = {
            'status': 'uploaded',
            'progress': 0,
            'message': 'ALS template uploaded successfully',
            'als_template_path': str(file_path),
            'als_structure': {
                'num_forms': len(structure.get('forms', [])),
                'num_fields': len(structure.get('fields', [])),
                'num_visits': len(structure.get('visits', [])),
                'form_names': [f.get('formname') or f.get('form_name') for f in structure.get('forms', [])],
                # Include full structure for preview
                'forms': structure.get('forms', []),
                'fields': structure.get('fields', []),
                'fields_by_form': structure.get('fields_by_form', {}),
                'visits': structure.get('visits', []),
                'data_dictionaries': structure.get('data_dictionaries', {}),
            },
            'created_at': datetime.now().isoformat()
        }
        
        print(f"✅ ALS template uploaded: {job_id}")
        
        # Debug: Log structure keys for troubleshooting
        print(f"DEBUG: structure keys from parser: {list(structure.keys())}")
        print(f"DEBUG: structure has 'forms': {'forms' in structure}")
        print(f"DEBUG: structure has 'fields': {'fields' in structure}")
        print(f"DEBUG: structure has 'fields_by_form': {'fields_by_form' in structure}")
        print(f"DEBUG: forms count: {len(structure.get('forms', []))}")
        print(f"DEBUG: fields count: {len(structure.get('fields', []))}")
        print(f"DEBUG: fields_by_form count: {len(structure.get('fields_by_form', {}))}")
        
        fields_by_form = structure.get('fields_by_form', {})
        form_names = jobs[job_id]['als_structure']['form_names']
        print(f"DEBUG: form_names from Forms sheet: {form_names}")
        print(f"DEBUG: fields_by_form keys: {list(fields_by_form.keys())[:10]}")  # First 10 keys
        
        if structure.get('forms') and len(structure.get('forms', [])) > 0:
            sample_form = structure.get('forms', [])[0]
            print(f"DEBUG: Sample form keys: {list(sample_form.keys())}")
            print(f"DEBUG: Sample form formname: {sample_form.get('formname')}, form_name: {sample_form.get('form_name')}")
        
        if structure.get('fields') and len(structure.get('fields', [])) > 0:
            sample_field = structure.get('fields', [])[0]
            print(f"DEBUG: Sample field keys: {list(sample_field.keys())}")
            print(f"DEBUG: Sample field formname: {sample_field.get('formname')}, form_name: {sample_field.get('form_name')}, formoid: {sample_field.get('formoid')}")
            print(f"DEBUG: Sample field variablename: {sample_field.get('variablename')}, variable_nam: {sample_field.get('variable_nam')}")
            print(f"DEBUG: Sample field fieldlabel: {sample_field.get('fieldlabel')}, field_label: {sample_field.get('field_label')}")
        
        # Build response structure explicitly - use stored structure which has full data
        stored_structure = jobs[job_id]['als_structure']
        response_structure = {
            'num_forms': stored_structure['num_forms'],
            'num_fields': stored_structure['num_fields'],
            'num_visits': stored_structure['num_visits'],
            'form_names': stored_structure['form_names'],
            # Include full data for preview from stored structure
            'forms': stored_structure.get('forms', []),
            'fields': stored_structure.get('fields', []),
            'fields_by_form': stored_structure.get('fields_by_form', {}),
            'visits': stored_structure.get('visits', []),
            'data_dictionaries': stored_structure.get('data_dictionaries', {}),
        }
        
        print(f"DEBUG: Response structure keys: {list(response_structure.keys())}")
        print(f"DEBUG: Response forms length: {len(response_structure.get('forms', []))}")
        print(f"DEBUG: Response fields length: {len(response_structure.get('fields', []))}")
        print(f"DEBUG: Response fields_by_form keys: {list(response_structure.get('fields_by_form', {}).keys())[:10]}")
        
        return {
            'job_id': job_id,
            'message': 'ALS template uploaded successfully',
            'structure': response_structure
        }
    
    except Exception as e:
        print(f"❌ ALS template upload error: {e}")
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Error uploading ALS template: {str(e)}")

@app.post("/api/generate-als-data")
async def generate_als_data(config: ALSGenerationConfig, background_tasks: BackgroundTasks):
    """Generate data from ALS template"""
    if not ALS_GENERATOR_AVAILABLE:
        raise HTTPException(status_code=503, detail="ALS Generator not available")
    
    if config.job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found. Please upload ALS template first.")
    
    job = jobs[config.job_id]
    if 'als_template_path' not in job:
        raise HTTPException(status_code=400, detail="No ALS template found for this job")
    
    jobs[config.job_id]['status'] = 'processing'
    jobs[config.job_id]['progress'] = 0
    jobs[config.job_id]['message'] = f'Generating data for {config.num_subjects} subjects...'
    
    background_tasks.add_task(run_als_generation, config.job_id, config)
    
    return JobStatus(
        job_id=config.job_id,
        status='processing',
        progress=0,
        message=f'Started generating data for {config.num_subjects} subjects'
    )

def run_als_generation(job_id: str, config: ALSGenerationConfig):
    """Background task to generate ALS data"""
    global pd
    try:
        job = jobs[job_id]
        template_path = job['als_template_path']
        output_dir = OUTPUT_DIR / job_id / "als_data"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        clean_dir = output_dir / "CLEAN"
        clean_dir.mkdir(exist_ok=True)
        discrepant_dir = output_dir / "WITH_DISCREPANCIES"
        discrepant_dir.mkdir(exist_ok=True)
        
        jobs[job_id]['progress'] = 10
        jobs[job_id]['message'] = 'Parsing ALS template...'
        
        filepaths = {}
        domains_dict = {}
        validation_results = {}
        use_new_pipeline = getattr(config, 'use_new_pipeline', True) and run_als_pipeline is not None
        
        if use_new_pipeline:
            # New pipeline: schema, LLM semantics, dependency order, SubjectState, validator, messiness
            jobs[job_id]['progress'] = 20
            jobs[job_id]['message'] = 'Running ALS pipeline (schema, semantics, validation)...'
            try:
                output_format = getattr(config, 'output_format', 'csv')
                result = run_als_pipeline(
                    template_path,
                    num_subjects=config.num_subjects,
                    output_dir=str(clean_dir),
                    use_llm=getattr(config, 'use_llm', True),
                    use_ollama=config.use_ollama,
                    use_openai=getattr(config, 'use_openai', False),
                    openai_model=(config.openai_model or 'gpt-4o-mini') if getattr(config, 'openai_model', None) else 'gpt-4o-mini',
                    ollama_model=(config.ollama_model or 'llama3.2') if getattr(config, 'ollama_model', None) else 'llama3.2',
                    messiness_pct=getattr(config, 'messiness_pct', 0.0),
                    seed=42,
                    output_format=output_format,
                )
                clean_domains = result.get('clean_domains') or {}
                filepaths = result.get('filepaths') or {}
                validation_results = result.get('validation_results') or {}
                domains_dict = {fn: df for fn, df in clean_domains.items()}
                jobs[job_id]['validation_results'] = {k: {'ok': ok, 'errors': errs[:20]} for k, (ok, errs) in validation_results.items()}
                jobs[job_id]['progress'] = 60
                jobs[job_id]['message'] = 'Data generation and validation complete.'
                print(f"✅ ALS new pipeline complete: {len(domains_dict)} forms, validation run")
            except Exception as e:
                import traceback
                traceback.print_exc()
                print(f"⚠️ New ALS pipeline failed, falling back to legacy: {e}")
                use_new_pipeline = False
        
        if not use_new_pipeline:
            jobs[job_id]['progress'] = 30
            jobs[job_id]['message'] = f'Generating data for {config.num_subjects} subjects...'
            output_format = getattr(config, 'output_format', 'csv')
            filepaths = generate_from_als_template(
                als_file_path=template_path,
                num_subjects=config.num_subjects,
                output_dir=str(clean_dir),
                use_ollama=config.use_ollama,
                output_format=output_format
            )
            jobs[job_id]['progress'] = 60
            jobs[job_id]['message'] = 'Data generation complete. Processing files...'
            # Read files based on format
            # Normalize format name (frontend sends 'excel', backend uses 'xlsx')
            read_format = 'xlsx' if output_format == 'excel' else output_format
            for form_name, filepath in filepaths.items():
                if read_format == 'csv':
                    df = pd.read_csv(filepath)
                elif read_format == 'xlsx':
                    df = pd.read_excel(filepath)
                elif read_format == 'parquet':
                    df = pd.read_parquet(filepath)
                elif read_format == 'json':
                    df = pd.read_json(filepath)
                else:
                    df = pd.read_csv(filepath)  # Default to CSV
                domains_dict[form_name] = df
        
        # Generate custom datasets (same generator as protocol/TA) and merge into domains_dict
        custom_datasets = getattr(config, 'custom_datasets', None) or []
        if custom_datasets and len(custom_datasets) > 0:
            try:
                jobs[job_id]['progress'] = 58
                jobs[job_id]['message'] = 'Generating custom datasets...'
                custom_codes = [c.get("code") for c in custom_datasets if c.get("code")]
                custom_codes = [str(c).strip().upper() for c in custom_codes if isinstance(c, str)]
                if custom_codes:
                    als_structure = job.get('als_structure') or {}
                    num_visits = als_structure.get('num_visits') or 5
                    visit_schedule = []
                    for i in range(max(1, int(num_visits))):
                        if i == 0:
                            visit_schedule.append({'name': 'Screening', 'day': -14, 'window': 7})
                            visit_schedule.append({'name': 'Baseline', 'day': 0, 'window': 3})
                        else:
                            day = 28 * i
                            visit_schedule.append({'name': f'Visit {i + 1}', 'day': day, 'window': 7})
                    if len(visit_schedule) == 0:
                        visit_schedule = [{'name': 'Baseline', 'day': 0, 'window': 3}]
                    unplanned_pct = getattr(config, 'unplanned_visit_pct', None)
                    if unplanned_pct is not None and unplanned_pct > 1:
                        unplanned_pct = float(unplanned_pct) / 100.0
                    elif unplanned_pct is None:
                        unplanned_pct = 0.1
                    minimal_protocol = {
                        'protocol_number': f'ALS-{job_id}',
                        'visit_schedule': visit_schedule,
                        'therapeutic_area': 'General',
                    }
                    from clinical_data_generator import ClinicalDataGenerator
                    generator = ClinicalDataGenerator(protocol_info=minimal_protocol, use_ollama=False, seed=42)
                    custom_dfs = generator.generate_all_datasets(
                        num_subjects=config.num_subjects,
                        selected_datasets=custom_codes,
                        custom_datasets=custom_datasets,
                        domain_knobs=getattr(config, 'domain_knobs', None) or {},
                        unplanned_visit_pct=unplanned_pct,
                    )
                    output_format_als = getattr(config, 'output_format', 'csv')
                    output_ext_als = get_file_extension(output_format_als)
                    for code, df_custom in custom_dfs.items():
                        domains_dict[code] = df_custom
                        custom_path = clean_dir / f"{code}{output_ext_als}"
                        save_dataframe(df_custom, custom_path, output_format_als)
                        filepaths[code] = str(custom_path)
                        print(f"  ✅ Custom dataset {code}: {len(df_custom)} rows")
                jobs[job_id]['progress'] = 60
                jobs[job_id]['message'] = 'Data generation and validation complete.'
            except Exception as e:
                import traceback
                traceback.print_exc()
                print(f"⚠️ Custom dataset generation failed: {e}")
                jobs[job_id]['progress'] = 60
        
        # Inject discrepancies: LLM-based, percentages only (no rule-based)
        disc_report = {}
        discrepancies_injected = False
        discrepant_domains_dict = {}
        disc_log_for_excel = None
        
        if config.inject_discrepancies and len(domains_dict) > 0 and inject_discrepancies_llm_config is not None:
            jobs[job_id]['progress'] = 70
            jobs[job_id]['message'] = 'Injecting discrepancies (LLM)...'
            discrepancy_config = config.discrepancy_config if config.discrepancy_config is not None else {}
            if not discrepancy_config:
                discrepancy_config = {'pct': 10}
            try:
                from als.discrepancy_llm import _pct_from_taxonomy_config
                derived_pct = (
                    discrepancy_config.get('pct') or discrepancy_config.get('discrepancy_pct')
                    or _pct_from_taxonomy_config(discrepancy_config)
                )
                if derived_pct is None:
                    derived_pct = 10.0
                discrepant_domains_dict = inject_discrepancies_llm_config(
                    {k: v.copy() for k, v in domains_dict.items()},
                    discrepancy_config,
                    use_openai=getattr(config, 'use_openai', False),
                    use_ollama=config.use_ollama,
                    seed=42,
                )
                disc_report = {
                    'method': 'LLM-based',
                    'total_discrepancies': 0,
                    'discrepancy_pct_used': float(derived_pct),
                    'discrepancy_config': config.discrepancy_config or {},
                    'note': 'Discrepancies applied by LLM from user percentage (taxonomy or pct/missing_pct/...)',
                }
                discrepancies_injected = len(discrepant_domains_dict) > 0
                jobs[job_id]['progress'] = 85
                jobs[job_id]['message'] = 'Saving discrepant data...'
                print(f"✅ LLM discrepancy injection complete for {len(discrepant_domains_dict)} forms (pct={derived_pct}%)")
            except Exception as e:
                print(f"⚠️ LLM discrepancy injection failed: {e}")
                import traceback
                traceback.print_exc()
                disc_report = {'method': 'LLM Failed', 'error': str(e), 'note': 'Using copy of clean as discrepant', 'discrepancy_config': config.discrepancy_config or {}}
                discrepant_domains_dict = {k: v.copy() for k, v in domains_dict.items()}
                discrepancies_injected = True
        elif config.inject_discrepancies and len(domains_dict) > 0:
            discrepant_domains_dict = {k: v.copy() for k, v in domains_dict.items()}
            disc_report = {'method': 'None', 'note': 'LLM discrepancy module not available; clean copy saved as discrepant'}
            discrepancies_injected = True
        
        clean_filepaths = {}
        for form_name, original_path in filepaths.items():
            clean_path = clean_dir / Path(original_path).name
            if clean_path.exists():
                clean_filepaths[form_name] = str(clean_path)
        
        discrepant_filepaths = {}
        if config.inject_discrepancies and len(discrepant_domains_dict) > 0:
            discrepant_dir.mkdir(parents=True, exist_ok=True)
            output_format = getattr(config, 'output_format', 'csv')
            output_ext = get_file_extension(output_format)
            for form_name, df in discrepant_domains_dict.items():
                discrepant_path = discrepant_dir / f"{form_name.lower().replace(' ', '_')}_raw{output_ext}"
                save_dataframe(df, discrepant_path, output_format)
                discrepant_filepaths[form_name] = str(discrepant_path)
                print(f"💾 Saved discrepant data: {form_name} ({len(df)} rows)")
        
        jobs[job_id]['progress'] = 90
        jobs[job_id]['message'] = 'Creating ZIP files...'
        
        # Create zip files
        clean_zip_path = output_dir / f"als_data_clean_{job_id}.zip"
        with zipfile.ZipFile(clean_zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for form_name, filepath in clean_filepaths.items():
                zipf.write(filepath, Path(filepath).name)
        
        discrepant_zip_path = None
        if config.inject_discrepancies and len(discrepant_filepaths) > 0:
            discrepant_zip_path = output_dir / f"als_data_discrepant_{job_id}.zip"
            with zipfile.ZipFile(discrepant_zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                for form_name, filepath in discrepant_filepaths.items():
                    zipf.write(filepath, Path(filepath).name)
            print(f"📦 Created discrepant ZIP: {discrepant_zip_path}")
        elif config.inject_discrepancies and not discrepancies_injected:
            print("⚠️ Discrepancies were requested but none were injected - discrepant ZIP not created")
        
        # No report files: clean and discrepant data only
        jobs[job_id]['status'] = 'completed'
        jobs[job_id]['progress'] = 100
        jobs[job_id]['message'] = f'Successfully generated {len(filepaths)} forms for {config.num_subjects} subjects'
        
        # Persist metadata for stored generations list
        output_path_als = OUTPUT_DIR / job_id
        created_at_als = datetime.now().isoformat()
        output_format = getattr(config, 'output_format', 'csv')
        write_generation_metadata(
            output_path_als, job_id, created_at_als,
            generation_method="ALS template-based",
            total_files=len(filepaths),
            output_format=output_format,
            mode="als",
        )
        
        # Build files dictionary
        files_dict = {
            'forms': list(filepaths.keys()),
            'csv_files': {form: str(path) for form, path in filepaths.items()},
            'zip_file': str(clean_zip_path),
            'clean_zip_file': str(clean_zip_path),
            'num_subjects': config.num_subjects,
            'num_forms': len(filepaths),
            'clean': [Path(f).name for f in clean_filepaths.values()],
        }
        
        # Add discrepant files if they exist
        if discrepancies_injected and len(discrepant_filepaths) > 0:
            files_dict['discrepant'] = [Path(f).name for f in discrepant_filepaths.values()]
            files_dict['discrepant_zip_file'] = str(discrepant_zip_path)
            print(f"✅ Added {len(discrepant_filepaths)} discrepant files to job status")
        else:
            files_dict['discrepant'] = []
            files_dict['discrepant_zip_file'] = None
            print(f"⚠️ No discrepant files to add (injected={discrepancies_injected}, count={len(discrepant_filepaths)})")
        
        jobs[job_id]['files'] = files_dict
        
        # No report: clean and discrepant data only
        jobs[job_id]['discrepancy_summary'] = None
        
        print(f"✅ ALS data generation complete: {job_id}")
        print(f"   Clean files: {len(clean_filepaths)}")
        if config.inject_discrepancies:
            if discrepancies_injected:
                print(f"   Discrepant files: {len(discrepant_filepaths)}")
                print(f"   Total discrepancies injected: {disc_report.get('total_discrepancies', 0)}")
            else:
                print(f"   ⚠️ Discrepancies requested but none were injected")
        
    except Exception as e:
        print(f"❌ ALS generation error: {e}")
        import traceback
        traceback.print_exc()
        jobs[job_id]['status'] = 'error'
        jobs[job_id]['error'] = str(e)
        jobs[job_id]['message'] = f'Error: {str(e)}'

def _build_als_zip_from_disk(job_id: str, type: str):
    """Build ALS ZIP from disk (for stored generations). Returns (path, filename) or (None, None)."""
    import zipfile
    import tempfile
    base = OUTPUT_DIR / job_id / "als_data"
    if not base.exists():
        return None, None
    clean_dir = base / "CLEAN"
    discrepant_dir = base / "WITH_DISCREPANCIES"
    if type == "clean":
        if not clean_dir.exists():
            return None, None
        temp_zip = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
        zip_path = Path(temp_zip.name)
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in clean_dir.rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(clean_dir))
        return zip_path, f'als_data_clean_{job_id}.zip'
    if type == "discrepant":
        if not discrepant_dir.exists():
            return None, None
        temp_zip = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
        zip_path = Path(temp_zip.name)
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in discrepant_dir.rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(discrepant_dir))
        return zip_path, f'als_data_discrepant_{job_id}.zip'
    if type == "both":
        if not clean_dir.exists():
            return None, None
        temp_zip = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
        zip_path = Path(temp_zip.name)
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in clean_dir.rglob("*"):
                if f.is_file():
                    zf.write(f, f"CLEAN/{f.relative_to(clean_dir)}")
            if discrepant_dir.exists():
                for f in discrepant_dir.rglob("*"):
                    if f.is_file():
                        zf.write(f, f"WITH_DISCREPANCIES/{f.relative_to(discrepant_dir)}")
        return zip_path, f'als_data_combined_{job_id}.zip'
    return None, None


@app.get("/api/download-als-data/{job_id}")
async def download_als_data(job_id: str, type: str = "clean"):
    """Download generated ALS data as ZIP file. Works for current job or stored generations."""
    import zipfile
    import tempfile
    job = jobs.get(job_id) if job_id in jobs else None
    use_disk = job is None or job.get('files') is None

    if use_disk:
        zip_path, filename = _build_als_zip_from_disk(job_id, type)
        if zip_path is None:
            raise HTTPException(status_code=404, detail="ALS data not found for this job.")
        return FileResponse(zip_path, media_type='application/zip', filename=filename)

    # In-memory job with files
    if type == "both":
        clean_zip_str = job['files'].get('clean_zip_file') or job['files'].get('zip_file')
        discrepant_zip_str = job['files'].get('discrepant_zip_file')
        if not clean_zip_str:
            raise HTTPException(status_code=404, detail="Clean ALS data not found.")
        temp_zip = tempfile.NamedTemporaryFile(delete=False, suffix='.zip')
        temp_zip_path = Path(temp_zip.name)
        with zipfile.ZipFile(temp_zip_path, 'w', zipfile.ZIP_DEFLATED) as combined_zip:
            clean_zip_path = Path(clean_zip_str)
            if clean_zip_path.exists():
                with zipfile.ZipFile(clean_zip_path, 'r') as clean_zip:
                    for file_info in clean_zip.infolist():
                        combined_zip.writestr(f"CLEAN/{file_info.filename}", clean_zip.read(file_info.filename))
            if discrepant_zip_str:
                discrepant_zip_path = Path(discrepant_zip_str)
                if discrepant_zip_path.exists():
                    with zipfile.ZipFile(discrepant_zip_path, 'r') as discrepant_zip:
                        for file_info in discrepant_zip.infolist():
                            combined_zip.writestr(f"WITH_DISCREPANCIES/{file_info.filename}", discrepant_zip.read(file_info.filename))
        return FileResponse(temp_zip_path, media_type='application/zip', filename=f'als_data_combined_{job_id}.zip')

    if type == "discrepant":
        zip_path_str = job['files'].get('discrepant_zip_file')
        if not zip_path_str:
            raise HTTPException(status_code=404, detail="Discrepant ALS data not found.")
        filename = f'als_data_discrepant_{job_id}.zip'
    else:
        zip_path_str = job['files'].get('clean_zip_file') or job['files'].get('zip_file')
        if not zip_path_str:
            raise HTTPException(status_code=404, detail="Clean ALS data not found.")
        filename = f'als_data_clean_{job_id}.zip'
    zip_path = Path(zip_path_str)
    if not zip_path.exists():
        raise HTTPException(status_code=404, detail="ZIP file not found")
    return FileResponse(zip_path, media_type='application/zip', filename=filename)

@app.delete("/api/job/{job_id}")
async def delete_job(job_id: str):
    """Delete a job"""
    if job_id in jobs:
        del jobs[job_id]
    
    for dir_path in [UPLOAD_DIR / job_id, OUTPUT_DIR / job_id]:
        if dir_path.exists():
            shutil.rmtree(dir_path)
    
    return {"message": "Job deleted"}

# ============================================================================
# RUN SERVER
# ============================================================================

if __name__ == "__main__":
    import uvicorn
    print("\n" + "="*60)
    print("🚀 SDTM Generator with AI Pattern Learning")
    print("="*60)
    print("Features:")
    print("  • Generic Discrepancy Injection (60+ domains)")
    print("  • AI Pattern Learning (preserves relationships)")
    print("  • Multiple output formats (CSV, Excel, Parquet, JSON)")
    print("="*60 + "\n")
    uvicorn.run(app, host=API_HOST, port=API_PORT, log_level="info")