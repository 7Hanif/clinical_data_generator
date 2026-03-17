"""
Clinical Trial Data Generator using Ollama
Generates realistic RAW clinical trial datasets based on:
- Protocol information (from protocol parser)
- Therapeutic Area configurations
- Visit schedule
- Ollama AI for realistic values

IMPROVED VERSION with:
- Subject-specific timelines
- Visit windows and missingness
- Cross-dataset consistency
- Better Ollama integration
- Structured data generation
"""

import os
import random
import re
import json
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional, Tuple
import logging
import requests

try:
    import requests
    OLLAMA_AVAILABLE = True
except ImportError:
    OLLAMA_AVAILABLE = False

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ClinicalDataGenerator:
    """
    Generates realistic clinical trial RAW data using Ollama AI.
    Improved version with subject timelines and consistency.
    """
    
    def __init__(self, protocol_info: Dict[str, Any], use_ollama: bool = True, seed: Optional[int] = None):
        """
        Initialize data generator.
        
        Args:
            protocol_info: Dict with protocol details from parser
            use_ollama: Whether to use Ollama for data generation
            seed: Random seed for reproducibility
        """
        # Progress callback for status updates
        self.progress_callback = None
        self.protocol = protocol_info
        self.use_ollama = use_ollama and OLLAMA_AVAILABLE
        self.ollama_model = "llama3.2"
        self.use_chatgpt = bool(os.getenv("OPENAI_API_KEY", "").strip())
        
        # Set seed for reproducibility
        if seed is not None:
            random.seed(seed)
            np.random.seed(seed)
            self.seed = seed
        else:
            self.seed = random.randint(1, 1000000)
            random.seed(self.seed)
            np.random.seed(self.seed)
        
        # Get TA configuration
        self.ta = protocol_info.get('therapeutic_area', 'Oncology')
        
        # Study dates
        self.study_start_date = datetime(2024, 1, 1)
        
        # Subject timelines (generated per subject)
        self.subject_timelines = {}
        
        # Visit instances per subject
        self.subject_visits = {}
        
        # Cache for generated values
        self.cache = {
            'adverse_events': None,
            'medical_terms': None,
            'medications': None,
            'lab_tests': None
        }
        
        # Domain generation plans (knobs)
        self.domain_plans = {}
        
        # Non-EDC source selection
        self.selected_non_edc_sources = []
        
        # Demographics knobs
        self.demographics_knobs = {}
        
        # When generating a dataset, set so _visit_rows / _pick_visit filter by dataset_visit_mapping (which visits collect this dataset)
        self._current_dataset_name: Optional[str] = None
        # When generating from protocol list: current protocol assessment name (e.g. "HIV test") so LB/values match that assessment
        self._current_protocol_dataset_name: Optional[str] = None
        
        logger.info(f"Data Generator initialized for {self.ta} (seed: {self.seed})")
        logger.info(f"Indication: {protocol_info.get('indication', 'Not specified')}")
        logger.info(f"Using Ollama: {self.use_ollama}, ChatGPT for generation: {self.use_chatgpt}")
    
    def _use_chatgpt(self, prompt: str, max_tokens: int = 2000, timeout: int = 60) -> Optional[str]:
        """Use ChatGPT for generation when API key is set. Returns response text or None."""
        if not self.use_chatgpt:
            return None
        try:
            api_key = os.getenv("OPENAI_API_KEY", "").strip()
            if not api_key:
                return None
            import openai
            client = openai.OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                max_tokens=max_tokens,
                timeout=timeout,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception as e:
            logger.warning(f"ChatGPT generation failed: {e}")
            return None
    
    def _get_protocol_dataset_names_for_domain(self, domain: str) -> List[str]:
        """Return protocol assessment names that map to this SDTM domain (e.g. LB, AE)."""
        names = []
        mapping = self.protocol.get("dataset_to_catalog_mapping") or {}
        display = self.protocol.get("protocol_datasets_display") or []
        for proto_name, code in mapping.items():
            if (code or "").strip().upper() == domain.strip().upper():
                names.append((proto_name or "").strip())
        if not names and display:
            for row in display:
                if isinstance(row, dict) and (row.get("sdtm_code") or "").strip().upper() == domain.strip().upper():
                    names.append((row.get("protocol_name") or "").strip())
        return [n for n in names if n]
    
    def _get_chatgpt_lab_tests_from_protocol(self, protocol_lb_names: List[str]) -> Dict[str, Dict]:
        """Ask ChatGPT for realistic LB tests that include protocol-named assessments (e.g. HIV test -> include HIV)."""
        if not protocol_lb_names or not self.use_chatgpt:
            return {}
        ta = self.protocol.get("therapeutic_area", "General")
        indication = self.protocol.get("indication", "")
        prompt = f"""You are a clinical trials data expert. Generate lab tests for SDTM LB that are realistic and MUST include tests implied by these protocol assessment names: {protocol_lb_names}.

Therapeutic area: {ta}. Indication: {indication}.

Return ONLY a JSON object with key "tests", value an array of objects. Each object: "lbtestcd" (short code, e.g. HIVAB), "name" (full name, e.g. HIV Antibody), "unit", "normal_low" (number), "normal_high" (number). Include tests that match the protocol names (e.g. "HIV test" -> HIV antibody/serology; "TB test" -> TB test/IGRA; "HBV" -> Hepatitis B surface antigen). Use standard SDTM-style test codes. Provide 5-15 tests that cover the protocol names and standard chemistry/haematology."""
        out = self._use_chatgpt(prompt, max_tokens=1500, timeout=45)
        if not out:
            return {}
        try:
            text = out.replace("```json", "").replace("```", "").strip()
            data = json.loads(text)
            tests = data.get("tests") or data.get("lab_tests") or []
            result = {}
            for t in tests:
                if not isinstance(t, dict):
                    continue
                code = (t.get("lbtestcd") or t.get("LBTESTCD") or t.get("code") or "").strip().upper()
                if not code or len(code) > 8:
                    continue
                name = (t.get("name") or t.get("LBTEST") or t.get("lbtest") or code).strip()
                unit = (t.get("unit") or t.get("LBORRESU") or "Unknown").strip()
                try:
                    lo = float(t.get("normal_low", 0))
                except (TypeError, ValueError):
                    lo = 0
                try:
                    hi = float(t.get("normal_high", 1))
                except (TypeError, ValueError):
                    hi = 1
                result[code] = {"name": name, "normal_low": lo, "normal_high": hi, "unit": unit}
            return result
        except Exception as e:
            logger.warning(f"ChatGPT lab tests parse failed: {e}")
            return {}
    
    def _check_ollama(self) -> bool:
        """Check if Ollama is available."""
        try:
            response = requests.get('http://localhost:11434/api/tags', timeout=5)
            if response.status_code == 200:
                models = response.json().get('models', [])
                available = [m.get('name', '') for m in models]
                if available:
                    logger.info(f"Ollama models: {', '.join(available)}")
                    return True
            return False
        except Exception as e:
            logger.warning(f"Ollama check failed: {e}")
            return False
    
    def _use_ollama(self, prompt: str) -> Optional[str]:
        """Use Ollama to generate data with structured output."""
        if not self.use_ollama:
            return None
        
        try:
            response = requests.post(
                'http://localhost:11434/api/generate',
                json={
                    'model': self.ollama_model,
                    'prompt': prompt,
                    'stream': False,
                    'options': {'temperature': 0.7, 'num_predict': 500}
                },
                timeout=60
            )
            
            if response.status_code == 200:
                result = response.json().get('response', '').strip()
                return result
            return None
        except Exception as e:
            logger.warning(f"Ollama generation failed: {e}")
            return None
    
    # ========================================================================
    # CDASH HELPER METHODS
    # ========================================================================
    
    def get_default_domain_knobs(self) -> Dict[str, str]:
        """Get default domain knob settings from catalog (SDTM domain generation defaults)."""
        try:
            from catalog import get_default_domain_knobs_for_generator
            return get_default_domain_knobs_for_generator()
        except Exception:
            return {
                'AE': 'event_rate:0.3@2',
                'CM': 'event_rate:0.4@3',
                'VS': 'per_visit:1',
                'LB': 'per_visit:1',
                'MH': 'event_rate:0.5@2',
            }
    
    def ask_non_edc_sources_once(self, catalog: dict, defaults: Optional[List[str]] = None) -> List[str]:
        """
        Ask ONCE for non-EDC source selection.
        Accepts comma-separated codes or JSON list. Blank input = none (only EDC).
        """
        print("\n" + "="*60)
        print("Non-EDC Source Selection")
        print("="*60)
        print("Select non-EDC data sources (comma-separated codes):")
        print("\nAvailable sources:")
        for code, info in catalog.items():
            datasets_str = ", ".join(info["datasets"]) if info["datasets"] else "(no datasets)"
            print(f"  {code:20s} - {info['label']:40s} → {datasets_str}")
        print("\nExample: CENTRAL_LAB,ECG_CORE,EPRO_ECOA,IVRS")
        print("Or JSON: [\"CENTRAL_LAB\",\"ECG_CORE\"]")
        print("\nEnter non-EDC sources (or press Enter for none, EDC only): ", end='')
        
        try:
            user_input = input().strip()
            if not user_input:
                return []
            
            # Try JSON first
            if user_input.startswith('['):
                try:
                    parsed = json.loads(user_input)
                    if isinstance(parsed, list):
                        sources = [s.strip().upper() for s in parsed if isinstance(s, str)]
                        # Validate against catalog
                        valid_sources = [s for s in sources if s in catalog]
                        return valid_sources
                except json.JSONDecodeError:
                    pass
            
            # Try comma-separated
            sources = [s.strip().upper() for s in user_input.split(',')]
            # Validate against catalog
            valid_sources = [s for s in sources if s in catalog]
            return valid_sources
        except Exception as e:
            logger.warning(f"Error parsing non-EDC sources: {e}, using none")
            return []
    
    def _non_edc_datasets_from_sources(self) -> List[str]:
        """Get datasets from selected non-EDC sources."""
        from catalog import get_non_edc_source_catalog
        catalog = get_non_edc_source_catalog()
        datasets = set()
        for source in self.selected_non_edc_sources:
            if source in catalog:
                datasets.update(catalog[source]["datasets"])
        return sorted(list(datasets))
    
    def ask_demographics_knobs_once(self, defaults: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Ask ONCE for demographics knobs: male_ratio, age_min, age_max.
        """
        if defaults is None:
            defaults = {
                "male_ratio": 0.5,
                "age_min": 18,
                "age_max": 75
            }
        
        print("\n" + "="*60)
        print("Demographics Configuration")
        print("="*60)
        print("Configure subject demographics:")
        print(f"  Male ratio: {defaults.get('male_ratio', 0.5)} (0.0-1.0, proportion of males)")
        print(f"  Age min: {defaults.get('age_min', 18)}")
        print(f"  Age max: {defaults.get('age_max', 75)}")
        print("\nEnter demographics (JSON or comma-separated):")
        print('  JSON: {"male_ratio":0.6,"age_min":21,"age_max":65}')
        print('  CSV:  male_ratio=0.6,age_min=21,age_max=65')
        print("\nPress Enter to use defaults: ", end='')
        
        try:
            user_input = input().strip()
            if not user_input:
                return defaults
            
            result = defaults.copy()
            
            # Try JSON first
            if user_input.startswith('{'):
                try:
                    parsed = json.loads(user_input)
                    result.update(parsed)
                    return result
                except json.JSONDecodeError:
                    pass
            
            # Try CSV style
            for pair in user_input.split(','):
                pair = pair.strip()
                if '=' in pair:
                    key, value = pair.split('=', 1)
                    key = key.strip()
                    value = value.strip()
                    if key == 'male_ratio':
                        result['male_ratio'] = float(value)
                    elif key == 'age_min':
                        result['age_min'] = int(value)
                    elif key == 'age_max':
                        result['age_max'] = int(value)
            
            return result
        except Exception as e:
            logger.warning(f"Error parsing demographics knobs: {e}, using defaults")
            return defaults
    
    def ask_domain_knobs_once(self, defaults: Dict[str, str]) -> Dict[str, str]:
        """
        Prompt ONCE for all domain knobs.
        Accepts JSON or CSV style input. Blank input keeps defaults.
        """
        print("\n" + "="*60)
        print("Domain Generation Knobs")
        print("="*60)
        print("Configure how many rows each domain generates:")
        print("  Format options:")
        print("    JSON: {\"AE\":\"event_rate:0.3@2\",\"VS\":\"per_visit:1\"}")
        print("    CSV:  AE=event_rate:0.3@2,VS=per_visit:1")
        print("\nSupported knobs:")
        print("  per_subject:N     - N rows per subject")
        print("  per_visit:N       - N rows per visit")
        print("  event_rate:P@MAX  - P probability per subject, up to MAX rows")
        print("  random_total:N    - N total rows across all subjects")
        print("\nDefaults:")
        for dom, knob in defaults.items():
            print(f"  {dom}: {knob}")
        print("\nEnter domain knobs (or press Enter to use defaults): ", end='')
        
        try:
            user_input = input().strip()
            if not user_input:
                return defaults
            
            # Try JSON first
            if user_input.startswith('{'):
                try:
                    parsed = json.loads(user_input)
                    merged = defaults.copy()
                    merged.update(parsed)
                    return merged
                except json.JSONDecodeError:
                    pass
            
            # Try CSV style: "AE=event_rate:0.3@2,VS=per_visit:1"
            merged = defaults.copy()
            for pair in user_input.split(','):
                pair = pair.strip()
                if '=' in pair:
                    dom, knob = pair.split('=', 1)
                    dom = dom.strip().upper()
                    knob = knob.strip()
                    merged[dom] = knob
            
            return merged
        except Exception as e:
            logger.warning(f"Error parsing domain knobs: {e}, using defaults")
            return defaults
    
    def _parse_knob(self, knob_str: str) -> Dict[str, Any]:
        """Parse a knob string into a structured dict."""
        knob_str = (knob_str or "").strip()
        if not knob_str:
            return {"mode": "per_subject", "value": 1, "use_average": True}
        
        # per_subject:N or per_subject:avg:N (average N per subject, min 1)
        if knob_str.startswith("per_subject:"):
            try:
                rest = knob_str.split(":", 1)[1]
                if rest.startswith("avg:"):
                    n = int(rest.split(":")[1])
                    return {"mode": "per_subject", "value": max(1, n), "use_average": True}
                n = int(rest)
                return {"mode": "per_subject", "value": n, "use_average": False}
            except:
                return {"mode": "per_subject", "value": 1, "use_average": False}
        
        # per_visit:N
        if knob_str.startswith("per_visit:"):
            try:
                n = int(knob_str.split(":")[1])
                return {"mode": "per_visit", "value": n}
            except:
                return {"mode": "per_visit", "value": 1}
        
        # event_rate:P@MAX
        if knob_str.startswith("event_rate:"):
            try:
                rest = knob_str.split(":")[1]
                if "@" in rest:
                    p_str, max_str = rest.split("@", 1)
                    p = float(p_str)
                    max_val = int(max_str)
                    return {"mode": "event_rate", "probability": p, "max": max_val}
                else:
                    p = float(rest)
                    return {"mode": "event_rate", "probability": p, "max": 2}
            except:
                return {"mode": "event_rate", "probability": 0.3, "max": 2}
        
        # random_total:N
        if knob_str.startswith("random_total:"):
            try:
                n = int(knob_str.split(":")[1])
                return {"mode": "random_total", "value": n}
            except:
                return {"mode": "random_total", "value": 100}
        
        # Fallback: per_subject average 1, min 1 per subject
        return {"mode": "per_subject", "value": 1, "use_average": True}
    
    def _plan_for(self, domain: str) -> Dict[str, Any]:
        """Get parsed plan for domain (fallback to default). Ensures value, probability, max are never None."""
        if domain in self.domain_plans:
            raw = self.domain_plans[domain]
        else:
            defaults = self.get_default_domain_knobs()
            default_knob = defaults.get(domain, "per_subject:avg:1")
            raw = self._parse_knob(default_knob)
        # Normalize so arithmetic never sees None (e.g. value from API can be null)
        plan = dict(raw) if isinstance(raw, dict) else {}
        v = plan.get('value')
        if v is None:
            plan['value'] = 1
        else:
            try:
                plan['value'] = max(1, int(v))
            except (TypeError, ValueError):
                plan['value'] = 1
        if plan.get('probability') is None:
            plan['probability'] = 0.3
        else:
            try:
                plan['probability'] = float(plan['probability'])
            except (TypeError, ValueError):
                plan['probability'] = 0.3
        if plan.get('max') is None:
            plan['max'] = 2
        else:
            try:
                plan['max'] = max(1, int(plan['max']))
            except (TypeError, ValueError):
                plan['max'] = 2
        return plan
    
    def _per_subject_count(self, plan: Dict[str, Any]) -> int:
        """Number of records per subject for per_subject mode. If use_average, random with min 1."""
        if not plan or plan.get('mode') != 'per_subject':
            return 1
        n = plan.get('value')
        if n is None:
            n = 1
        try:
            n = int(n)
        except (TypeError, ValueError):
            n = 1
        if plan.get('use_average'):
            return max(1, int(round(random.gammavariate(max(1, n), 1))))
        return max(1, n)
    
    def _rand_time_hhmm(self) -> str:
        """Random HH:MM time for CDASH *TIM variables."""
        h = random.randint(7, 17)
        m = random.choice([0, 5, 10, 15, 20, 30, 40, 45, 50, 55])
        return f"{h:02d}:{m:02d}"
    
    def _split_ymd(self, ymd: str):
        """Split YYYY-MM-DD into (YYYY, MM, DD)."""
        if not ymd:
            return (None, None, None)
        try:
            dt = datetime.strptime(ymd, "%Y-%m-%d")
            return (dt.strftime("%Y"), dt.strftime("%m"), dt.strftime("%d"))
        except:
            return (None, None, None)
    
    def _ctcae_grade_from_sev(self, sev: str) -> str:
        """Simple mapping to populate AETOXGR."""
        sev = (sev or "").upper()
        if sev == "MILD":
            return "1"
        if sev == "MODERATE":
            return "2"
        if sev == "SEVERE":
            return random.choice(["3", "4"])
        return "1"
    
    def _lb_cat(self, testcd: str) -> str:
        """Populate LBCAT/LBSCAT."""
        testcd = (testcd or "").upper()
        heme = {"HGB", "WBC", "PLT"}
        chem = {"CREAT", "ALT", "AST", "BILI", "CRP", "ESR", "VLOAD", "CHOL", "LDL", "HDL", "TRIG", "BNP", "TROPI"}
        if testcd in heme:
            return "HEMATOLOGY"
        if testcd in chem:
            return "CHEMISTRY"
        return "LABORATORY"
    
    def _nr_ind(self, result: float, lo: float, hi: float) -> str:
        """Populate LBNRIND."""
        try:
            if result < lo:
                return "LOW"
            if result > hi:
                return "HIGH"
            return "NORMAL"
        except:
            return None
    
    def _ymd(self, dt: datetime) -> str:
        """Format datetime as YYYY-MM-DD."""
        return dt.strftime("%Y-%m-%d")
    
    def _subject_basedt(self, subjid: str) -> datetime:
        """Get baseline date for subject."""
        return datetime.strptime(self.subject_timelines[subjid]["BASEDT"], "%Y-%m-%d")
    
    def _subject_eosdt(self, subjid: str) -> datetime:
        """Get end of study date for subject."""
        return datetime.strptime(self.subject_timelines[subjid]["EOSDT"], "%Y-%m-%d")
    
    def _siteid(self, subjid: str) -> str:
        """Get site ID for subject."""
        return self.subject_timelines[subjid]["SITE"]
    
    def _studyid(self) -> str:
        """Get study ID."""
        return self.protocol.get("protocol_number", "STUDY-001")
    
    def _usubjid(self, subjid: str) -> str:
        """Get unique subject ID."""
        return f"{self._studyid()}.{subjid}"
    
    # Protocol dataset_visit_mapping: keys are names like "Vital Signs", "Laboratory". Map domain code to possible keys.
    _DOMAIN_TO_DATASET_KEYS: Dict[str, List[str]] = {
        "VS": ["Vital Signs", "Vital signs", "VS"],
        "LB": ["Laboratory", "Lab", "Laboratory Tests", "LB"],
        "AE": ["Adverse Events", "Adverse events", "AE"],
        "EG": ["ECG", "Electrocardiogram", "EG"],
        "PE": ["Physical Exam", "Physical examination", "PE"],
        "QS": ["Questionnaires", "ePRO", "Patient Reported", "QS"],
        "MH": ["Medical History", "Medical history", "MH"],
        "CM": ["Concomitant Medications", "Conmeds", "CM"],
        "EX": ["Exposure", "Drug accountability", "EX"],
        "SV": ["Subject Visits", "Visits", "SV"],
        "FA": ["Findings About", "FA"],
        "MB": ["Microbiology", "MB"],
        "TU": ["Tumor Assessment", "TU"],
    }
    
    def _get_visits_for_dataset(self, dataset_name: str) -> Optional[List[str]]:
        """
        Return list of visit names at which this dataset is collected (from protocol dataset_visit_mapping).
        If no mapping or dataset not in mapping, return None (meaning use all visits).
        """
        mapping = self.protocol.get("dataset_visit_mapping") or {}
        if not mapping:
            return None
        # Try domain code and common display names
        keys_to_try = [dataset_name] + self._DOMAIN_TO_DATASET_KEYS.get(dataset_name, [])
        for key in keys_to_try:
            if key in mapping:
                visits = mapping[key]
                if isinstance(visits, list) and visits:
                    return [str(v).strip() for v in visits if v]
                if isinstance(visits, str) and visits.strip():
                    return [visits.strip()]
        return None
    
    def _visit_rows(self, subjid: str) -> List[Dict[str, Any]]:
        """Get visit rows for subject. When _current_dataset_name is set, only visits at which that dataset is collected (protocol dataset_visit_mapping)."""
        rows = self.subject_visits.get(subjid, [])
        if not self._current_dataset_name:
            return rows
        allowed = self._get_visits_for_dataset(self._current_dataset_name)
        if allowed is None:
            return rows
        return [v for v in rows if (v.get("VISIT") or "").strip() in allowed]
    
    def _pick_visit(self, subjid: str, allow_unscheduled: bool = True) -> Optional[Dict[str, Any]]:
        """Pick a random visit for subject (respects dataset_visit_mapping when _current_dataset_name is set)."""
        visits = self._visit_rows(subjid)
        if not visits:
            return None
        if allow_unscheduled:
            return random.choice(visits)
        planned = [v for v in visits if (v.get("VISIT") != "Unscheduled")]
        return random.choice(planned) if planned else random.choice(visits)
    
    def _ensure_columns(self, df: pd.DataFrame, cols: List[str]) -> pd.DataFrame:
        """Ensure DataFrame has specified columns."""
        for c in cols:
            if c not in df.columns:
                df[c] = None
        return df

    def _deduplicate_columns(self, df: pd.DataFrame) -> pd.DataFrame:
        """Remove duplicate column names (keep first occurrence). Fixes repeated variables in TA/protocol generation."""
        if df is None or df.empty:
            return df
        if df.columns.duplicated().any():
            df = df.loc[:, ~df.columns.duplicated()]
            logger.debug("Deduplicated duplicate column names in dataset")
        return df
    
    def generate_subject_timelines(self, num_subjects: int) -> Dict[str, Dict]:
        """
        Generate subject-specific timelines (common state: one per subject).
        Each subject has: ENRLDT, BASEDT, EOSDT, DOB, AGE, SEX, etc. (common variables kept consistent).
        Baseline (BASEDT) is the reference for visit days: visit date = baseline + study_day ± window (buffer).
        EOSDT uses last visit day + buffer from visit_schedule. Same pattern as ALS: demographics and dates common, then dataset/visit linkage.
        """
        try:
            num_subjects = max(1, int(num_subjects)) if num_subjects is not None else 100
        except (TypeError, ValueError):
            num_subjects = 100
        timelines = {}
        
        # Get demographics knobs (use if set in protocol, otherwise get from protocol or defaults)
        if not self.demographics_knobs:
            # Check if protocol has demographics_knobs directly
            if 'demographics_knobs' in self.protocol:
                self.demographics_knobs = self.protocol['demographics_knobs']
            else:
                # In API mode, use defaults instead of prompting (prevents blocking on input())
                protocol_defaults = {
                    "male_ratio": 0.5,
                    "age_min": self.protocol.get('eligibility', {}).get('age_min', 18),
                    "age_max": self.protocol.get('eligibility', {}).get('age_max', 75)
                }
                # Don't prompt interactively in API mode - just use defaults
                logger.info(f"Using default demographics knobs: {protocol_defaults}")
                self.demographics_knobs = protocol_defaults
        
        male_ratio = self.demographics_knobs.get('male_ratio', 0.5)
        if male_ratio is None:
            male_ratio = 0.5
        try:
            male_ratio = float(male_ratio)
        except (TypeError, ValueError):
            male_ratio = 0.5
        male_ratio = max(0.0, min(1.0, male_ratio))
        try:
            age_min = self.demographics_knobs.get('age_min', 18)
            age_min = 18 if age_min is None else max(18, min(120, int(age_min)))
        except (TypeError, ValueError):
            age_min = 18
        try:
            age_max = self.demographics_knobs.get('age_max', 75)
            age_max = 75 if age_max is None else max(18, min(120, int(age_max)))
        except (TypeError, ValueError):
            age_max = 75
        if age_min > age_max:
            age_min, age_max = age_max, age_min
        
        # Get gender constraint from protocol (if forces single sex, override male_ratio)
        eligibility = self.protocol.get('eligibility', {}) or {}
        gender = eligibility.get('gender') or 'Both'  # .get('gender', 'Both') returns None when key exists with value None
        if not isinstance(gender, str) or not gender.strip():
            gender = 'Both'
        
        # Bulletproof before range(): ensure num_subjects is never None (avoids "NoneType + int")
        try:
            num_subjects = max(1, int(num_subjects)) if num_subjects is not None else 100
        except (TypeError, ValueError):
            num_subjects = 100
        # #region agent log
        try:
            _dp = r"c:\Users\jahna\OneDrive\Desktop\gen_syn\sdtm-platform-complete\.cursor\debug.log"; f = open(_dp, "a"); f.write('{"id":"timelines_before_range","timestamp":' + str(int(__import__("time").time()*1000)) + ',"location":"clinical_data_generator.generate_subject_timelines","message":"before range(1,num_subjects+1)","data":{"num_subjects":' + str(num_subjects) + ',"type":' + str(repr(type(num_subjects).__name__)) + '},"hypothesisId":"H2"}\n'); f.close()
        except Exception: pass
        # #endregion
        for i in range(1, num_subjects + 1):
            subjid = f"SUBJ-{i:04d}"
            
            # Enrollment date (staggered over enrollment period)
            enrollment_period_days = 180  # 6 months enrollment
            enroll_offset = random.randint(0, enrollment_period_days)
            enrldt = self.study_start_date + timedelta(days=enroll_offset)
            
            # Baseline date (screening + baseline window)
            screening_offset = random.randint(-21, -7)  # Screening 1-3 weeks before baseline
            basedt = enrldt + timedelta(days=abs(screening_offset))
            
            # End of study date (based on visit schedule)
            visit_schedule = self.protocol.get('visit_schedule', [])
            if visit_schedule:
                def _day_int(v):
                    d = v.get('day')
                    if d is None:
                        return 0
                    try:
                        return int(d)
                    except (TypeError, ValueError):
                        return 0
                last_visit_day = max((_day_int(v) for v in visit_schedule), default=0)
                # #region agent log
                try:
                    _dp = r"c:\Users\jahna\OneDrive\Desktop\gen_syn\sdtm-platform-complete\.cursor\debug.log"; f = open(_dp, "a"); f.write('{"id":"before_eosdt","timestamp":' + str(int(__import__("time").time()*1000)) + ',"location":"clinical_data_generator.generate_subject_timelines","message":"before last_visit_day+30","data":{"last_visit_day":' + str(last_visit_day) + ',"type":' + str(repr(type(last_visit_day).__name__)) + '},"hypothesisId":"H3"}\n'); f.close()
                except Exception: pass
                # #endregion
                eosdt = basedt + timedelta(days=last_visit_day + 30)  # 30 days after last visit
            else:
                eosdt = basedt + timedelta(days=365)
            
            # Randomization date (if applicable)
            randdt = basedt if random.random() < 0.8 else None
            
            # Discontinuation (some subjects discontinue early)
            if random.random() < 0.15:  # 15% discontinuation
                disc_days = random.randint(30, int((eosdt - basedt).days * 0.7))
                discdt = basedt + timedelta(days=disc_days)
            else:
                discdt = None
            
            # Demographics - use knobs
            age = random.randint(age_min, age_max)
            dob = datetime.now() - timedelta(days=age*365 + random.randint(0, 365))
            
            # Determine sex based on male_ratio (unless protocol forces single sex)
            if gender == 'Both' or not gender:
                sex = 'M' if random.random() < (male_ratio or 0.5) else 'F'
            else:
                sex = (gender or 'M')[0]  # Protocol forces single sex; never subscript None
            
            timelines[subjid] = {
                'SUBJID': subjid,
                'SITE': f"SITE-{random.randint(1, 10):03d}",
                'ENRLDT': enrldt.strftime('%Y-%m-%d'),
                'BASEDT': basedt.strftime('%Y-%m-%d'),
                'EOSDT': eosdt.strftime('%Y-%m-%d'),
                'RANDDT': randdt.strftime('%Y-%m-%d') if randdt else None,
                'DISCONT': 'Y' if discdt else 'N',
                'DISCDT': discdt.strftime('%Y-%m-%d') if discdt else None,
                'DOB': dob.strftime('%Y-%m-%d'),
                'AGE': age,
                'SEX': sex,
                'INITIALS': f"{chr(random.randint(65, 90))}{chr(random.randint(65, 90))}",
            }
        
        self.subject_timelines = timelines
        logger.info(f"Generated timelines for {len(timelines)} subjects")
        return timelines
    
    def generate_visits(self, num_subjects: int, unplanned_visit_pct: float = 0.1) -> Dict[str, List[Dict]]:
        """
        Generate visit instances for each subject (after timelines).
        Planned date = baseline + visit_day; actual date = planned ± window (protocol window/buffer, default ±2 days).
        Uses visit_schedule from protocol (day, window). Days between visits and buffer (window) from protocol are respected.
        Each dataset then uses only visits from dataset_visit_mapping when set. Aligns with ALS: common dates first, then per-dataset visits.
        """
        try:
            num_subjects = max(1, int(num_subjects)) if num_subjects is not None else 100
        except (TypeError, ValueError):
            num_subjects = 100
        visit_schedule = self.protocol.get('visit_schedule', [])
        if not visit_schedule:
            # Default: create a simple schedule if none provided
            visit_schedule = [
                {'name': 'Screening', 'day': -14, 'window': 7},
                {'name': 'Baseline', 'day': 0, 'window': 3},
                {'name': 'Visit 2', 'day': 28, 'window': 7},
                {'name': 'Visit 3', 'day': 56, 'window': 7},
                {'name': 'End of Study', 'day': 84, 'window': 7}
            ]
        
        subject_visits = {}
        
        for subjid, timeline in self.subject_timelines.items():
            basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
            visits = []
            
            visit_num = 1
            for planned_visit in visit_schedule:
                try:
                    visit_day = int(planned_visit.get('day')) if planned_visit.get('day') is not None else 0
                except (TypeError, ValueError):
                    visit_day = 0
                visit_name = planned_visit.get('name', f'Visit {visit_num}')
                window = planned_visit.get('window')
                if window is None:
                    window = 2  # default ±2 days (protocol / days-between consistent)
                
                # Calculate planned date (baseline + study day)
                planned_date = basedt + timedelta(days=visit_day)
                
                # Check if visit is missed (10% chance for non-baseline visits)
                if visit_day != 0 and random.random() < 0.1:
                    continue  # Skip this visit
                
                # Actual date = planned date ± window days (protocol window, e.g. ±2 days)
                window_days = 2
                if isinstance(window, (int, float)):
                    window_days = int(window)
                elif isinstance(window, str) and '±' in window:
                    try:
                        window_days = int(window.split('±')[1].split()[0])
                    except Exception:
                        window_days = 2
                offset = random.randint(-window_days, window_days)
                actual_date = planned_date + timedelta(days=offset)
                
                # Ensure visit is within study period
                eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                if actual_date > eosdt:
                    continue
                
                visits.append({
                    'VISITNUM': visit_num,
                    'VISIT': visit_name,
                    'VISITDY': visit_day,
                    'PLANDT': planned_date.strftime('%Y-%m-%d'),
                    'VISITDT': actual_date.strftime('%Y-%m-%d'),
                    'EPOCH': self._get_epoch(visit_name, visit_day)
                })
                visit_num += 1
            
            # Sort by visit day (unplanned visits added below as percentage of total)
            visits.sort(key=lambda x: x.get('VISITDY') if x.get('VISITDY') is not None else -9999)
            subject_visits[subjid] = visits
        
        # Unplanned visits: X% of total planned visit records (e.g. 100 subjects * 10 visits = 1000, 10% = 100)
        total_planned_records = num_subjects * len(visit_schedule)
        num_unplanned_total = int(total_planned_records * unplanned_visit_pct) if unplanned_visit_pct > 0 else 0
        if num_unplanned_total > 0:
            subject_ids = list(subject_visits.keys())
            for _ in range(num_unplanned_total):
                subjid = random.choice(subject_ids)
                timeline = self.subject_timelines[subjid]
                basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                days_from_baseline = (eosdt - basedt).days
                if days_from_baseline <= 1:
                    continue
                unplanned_day = random.randint(1, days_from_baseline - 1)
                unplanned_date = basedt + timedelta(days=unplanned_day)
                visits_list = subject_visits[subjid]
                visit_num = max((v.get('VISITNUM') if v.get('VISITNUM') is not None else 0 for v in visits_list), default=0) + 1
                visits_list.append({
                    'VISITNUM': visit_num,
                    'VISIT': 'Unscheduled',
                    'VISITDY': unplanned_day,
                    'PLANDT': None,
                    'VISITDT': unplanned_date.strftime('%Y-%m-%d'),
                    'EPOCH': 'TREATMENT'
                })
                visits_list.sort(key=lambda x: x.get('VISITDY') if x.get('VISITDY') is not None else -9999)
        
        self.subject_visits = subject_visits
        logger.info(f"Generated visits for {len(subject_visits)} subjects")
        return subject_visits
    
    def _get_epoch(self, visit_name: str, visit_day: int) -> str:
        """Determine epoch from visit name and day."""
        visit_lower = visit_name.lower()
        if 'screen' in visit_lower or visit_day < 0:
            return 'SCREENING'
        elif 'baseline' in visit_lower or visit_day == 0:
            return 'BASELINE'
        elif 'follow' in visit_lower or 'end' in visit_lower:
            return 'FOLLOW-UP'
        else:
            return 'TREATMENT'
    
    def generate_all_datasets(self, 
                             num_subjects: int,
                             selected_datasets: Optional[List[str]] = None,
                             records_per_dataset: Optional[Dict[str, int]] = None,
                             unplanned_visit_pct: float = 0.1,
                             domain_knobs: Optional[Dict[str, str]] = None,
                             job_id: Optional[str] = None,
                             custom_datasets: Optional[List[Dict[str, Any]]] = None,
                             sv_attendance_pct: Optional[float] = None) -> Dict[str, pd.DataFrame]:
        """
        Generate all selected datasets.
        
        Args:
            num_subjects: Number of subjects to generate
            selected_datasets: List of dataset names to generate
            records_per_dataset: Dict of {dataset: num_records} (None = auto)
            unplanned_visit_pct: Percentage of unplanned visits
            domain_knobs: Optional dict of domain knob settings (e.g., {"AE": "event_rate:0.3@2"})
                         If None, will prompt interactively. If provided, skips prompt.
        
        Returns:
            Dict of {dataset_name: DataFrame}
        """
        # #region agent log
        try:
            _dp = r"c:\Users\jahna\OneDrive\Desktop\gen_syn\sdtm-platform-complete\.cursor\debug.log"; f = open(_dp, "a"); f.write('{"id":"gen_all_entry","timestamp":' + str(int(__import__("time").time()*1000)) + ',"location":"clinical_data_generator.generate_all_datasets","message":"entry","data":{"num_subjects_raw":' + str(repr(num_subjects)) + ',"type":' + str(repr(type(num_subjects).__name__)) + '},"hypothesisId":"H1,H2"}\n'); f.close()
        except Exception: pass
        # #endregion
        # Guard: ensure num_subjects is a positive int (API may send null or omit)
        try:
            num_subjects = max(1, int(num_subjects)) if num_subjects is not None else 100
        except (TypeError, ValueError):
            num_subjects = 100
        # #region agent log
        try:
            _dp = r"c:\Users\jahna\OneDrive\Desktop\gen_syn\sdtm-platform-complete\.cursor\debug.log"; f = open(_dp, "a"); f.write('{"id":"gen_all_after_guard","timestamp":' + str(int(__import__("time").time()*1000)) + ',"location":"clinical_data_generator.generate_all_datasets","message":"after guard","data":{"num_subjects":' + str(num_subjects) + '},"hypothesisId":"H2"}\n'); f.close()
        except Exception: pass
        # #endregion
        logger.info(f"Generating data for {num_subjects} subjects")
        
        # Progress callback helper
        def progress_update(pct: int, msg: str):
            if hasattr(self, 'progress_callback') and self.progress_callback:
                self.progress_callback(pct, msg)
        
        progress_update(25, f'Generating subject timelines for {num_subjects} subjects...')
        
        # Generate subject timelines first
        self.generate_subject_timelines(num_subjects)
        
        progress_update(30, f'Generating visit schedules...')
        
        # Generate visits
        self.generate_visits(num_subjects, unplanned_visit_pct)
        
        # Get dataset configuration
        try:
            from catalog import (
                get_datasets_for_therapeutic_area,
                get_default_edc_datasets,
                get_non_edc_source_catalog
            )
            config = get_datasets_for_therapeutic_area(self.ta)
            defaults_edc = config.get('edc', get_default_edc_datasets())
            catalog = config.get('non_edc_catalog', get_non_edc_source_catalog())
        except Exception as e:
            logger.warning(f"Error loading dataset config: {e}, using fallback")
            defaults_edc = ['DM', 'SV', 'DS', 'IE', 'EX', 'AE', 'CM', 'MH', 'VS', 'PE', 'PR', 'DV', 'SC', 'FA', 'DA']
            catalog = {
                "CENTRAL_LAB": {"label": "Central Lab", "datasets": ["LB"]},
                "ECG_CORE": {"label": "ECG Core Lab", "datasets": ["EG"]},
                "IMAGING_CORE": {"label": "Imaging Core", "datasets": ["TU"]},
                "EPRO_ECOA": {"label": "ePRO/eCOA", "datasets": ["QS"]},
                "MICRO_LAB": {"label": "Microbiology Lab", "datasets": ["MB"]},
                "WEARABLES": {"label": "Wearables / Sensors", "datasets": []},
                "IVRS": {"label": "IVRS (Interactive Voice Response System)", "datasets": []},
            }
        
        # Ask once for non-EDC sources (if not provided via API)
        if not hasattr(self, 'selected_non_edc_sources') or not self.selected_non_edc_sources:
            # In API mode, don't prompt interactively - use empty list (no non-EDC sources by default)
            # This prevents blocking on input() calls in background tasks
            logger.info("No non-EDC sources selected, using empty list (API mode)")
            self.selected_non_edc_sources = []
        
        # Compute non-EDC datasets from selected sources
        non_edc_datasets = self._non_edc_datasets_from_sources()
        
        # Reclassify: remove from EDC if in non-EDC
        edc_datasets = [d for d in defaults_edc if d not in non_edc_datasets]
        
        # Custom user-defined datasets (code, name, variables)
        custom_codes = []
        if custom_datasets:
            self.custom_datasets = custom_datasets
            custom_codes = [c.get("code") for c in custom_datasets if c.get("code")]
            custom_codes = [c.strip().upper() for c in custom_codes if isinstance(c, str)]
        else:
            self.custom_datasets = []
        # Combine EDC, non-EDC, and custom
        all_datasets = sorted(set(edc_datasets + non_edc_datasets + custom_codes))
        
        logger.info(f"NON-EDC sources selected: {', '.join(self.selected_non_edc_sources) if self.selected_non_edc_sources else 'None'}")
        logger.info(f"NON-EDC datasets enabled: {', '.join(non_edc_datasets) if non_edc_datasets else 'None'}")
        logger.info(f"EDC datasets: {', '.join(edc_datasets)}")
        
        # Get domain knobs - use provided knobs or defaults (no interactive prompt)
        defaults = self.get_default_domain_knobs()
        if domain_knobs is not None and len(domain_knobs) > 0:
            # Use provided knobs (from API/UI)
            merged = defaults.copy()
            merged.update(domain_knobs)
            logger.info(f"Using provided domain knobs: {domain_knobs}")
        else:
            # Use defaults automatically (no prompt)
            merged = defaults
            logger.info(f"Using default domain knobs: {defaults}")
        self.domain_plans = {dom: self._parse_knob(merged.get(dom, defaults.get(dom, "per_subject:avg:1"))) for dom in all_datasets}
        
        # Visit-based: when protocol or ALS defines visits, per_visit domains use num_visits (no user input)
        visit_schedule = self.protocol.get('visit_schedule') or []
        num_scheduled = len(visit_schedule)
        if num_scheduled > 0:
            for dom in all_datasets:
                plan = self.domain_plans.get(dom)
                if plan and plan.get('mode') == 'per_visit':
                    plan['value'] = num_scheduled
            logger.info(f"Visit-based: per_visit domains use num_visits={num_scheduled} from protocol")
        
        # Prefer protocol dataset list so output has same count and names as protocol (e.g. "HIV test" -> one dataset with HIV lab variables/values)
        protocol_display = self.protocol.get("protocol_datasets_display") or []
        protocol_driven: List[Tuple[str, str, Optional[str]]] = []  # (output_key, sdtm_code, protocol_name)
        if protocol_display and isinstance(protocol_display, list):
            seen_keys: Dict[str, int] = {}
            for row in protocol_display:
                if not isinstance(row, dict):
                    continue
                proto_name = (row.get("protocol_name") or "").strip()
                if not proto_name:
                    continue
                code = (row.get("sdtm_code") or row.get("suggested_dataset_name") or "").strip().upper()
                if not code or len(code) > 2:
                    code = (code or "XX")[:2]
                if code not in all_datasets:
                    code = "XX"  # generic generator
                key = re.sub(r"[^\w\s\-.]", "", proto_name).strip() or "dataset"
                key = re.sub(r"\s+", "_", key)[:80]
                cnt = seen_keys.get(key, 0) + 1
                seen_keys[key] = cnt
                output_key = key if cnt == 1 else f"{key}_{cnt}"
                protocol_driven.append((output_key, code, proto_name))
            if protocol_driven:
                logger.info(f"Protocol-driven: generating {len(protocol_driven)} datasets (same as protocol)")
        
        # Use selected or all (deduplicate to avoid repeated datasets/variables)
        if protocol_driven:
            datasets_to_generate = protocol_driven  # list of (output_key, sdtm_code, protocol_name)
        elif selected_datasets is None:
            datasets_to_generate = [(d, d, None) for d in all_datasets]
        else:
            datasets_to_generate = [(d, d, None) for d in list(dict.fromkeys([ds for ds in selected_datasets if ds in all_datasets]))]
        
        logger.info(f"Generating datasets: {len(datasets_to_generate)} total")
        
        # Generate each dataset with progress updates
        results = {}
        total_datasets = max(1, len(datasets_to_generate))  # avoid division by zero
        base_progress = 35  # Start after timelines/visits (25-30%)
        progress_range = 55 - base_progress  # Use 35-55% for dataset generation
        
        for idx, item in enumerate(datasets_to_generate):
            output_key = item[0]
            sdtm_code = item[1]
            protocol_name = item[2] if len(item) > 2 else None
            dataset_progress = base_progress + int((idx / total_datasets) * progress_range)
            progress_update(dataset_progress, f'Generating {output_key} ({sdtm_code}) ({idx + 1}/{total_datasets})...')
            
            logger.info(f"Generating {output_key} (domain {sdtm_code})...")
            self._current_protocol_dataset_name = protocol_name
            
            try:
                # Get number of records for this dataset
                num_records = None
                if records_per_dataset and (output_key in records_per_dataset or sdtm_code in records_per_dataset):
                    num_records = records_per_dataset.get(output_key) or records_per_dataset.get(sdtm_code)
                
                df = self.generate_dataset(sdtm_code, num_subjects, num_records)
                results[output_key] = df
                logger.info(f"  → Generated {len(df)} rows")
            except Exception as e:
                logger.error(f"  ❌ Error generating {output_key}: {e}")
                import traceback
                traceback.print_exc()
                # Continue with other datasets instead of failing completely
                progress_update(dataset_progress, f'⚠️ Skipped {output_key} due to error: {str(e)[:50]}')
            finally:
                self._current_protocol_dataset_name = None
        
        progress_update(55, f'Completed generating {len(results)} datasets')
        return results
    
    def generate_dataset(self, dataset_name: str, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate a single dataset."""
        try:
            num_subjects = max(1, int(num_subjects)) if num_subjects is not None else 100
        except (TypeError, ValueError):
            num_subjects = 100
        # Map dataset names
        dataset_map = {
            'DM': self._generate_demographics,
            'SV': self._generate_subject_visits,
            'DS': self._generate_disposition,
            'IE': self._generate_inclusion_exclusion,
            'EX': self._generate_exposure,
            'AE': self._generate_adverse_events,
            'CM': self._generate_conmeds,
            'MH': self._generate_medical_history,
            'VS': self._generate_vital_signs,
            'LB': self._generate_laboratory,
            'EG': self._generate_ecg,
            'PE': self._generate_physical_exam,
            'PR': self._generate_procedures,
            'QS': self._generate_questionnaires,
            'DV': self._generate_protocol_deviations,
            'DA': self._generate_drug_accountability,
            'SC': self._generate_subject_characteristics,
            'FA': self._generate_findings_about,
            'MB': self._generate_microbiology,
            'TU': self._generate_tumor_assessment,
        }
        
        generator_func = dataset_map.get(dataset_name)
        self._current_dataset_name = dataset_name
        try:
            if generator_func:
                df = generator_func(num_subjects, num_records)
                df = self._deduplicate_columns(df)
                df = self._validate_data_quality(df, dataset_name)
                return df
            else:
                df = self._generate_generic_dataset(dataset_name, num_subjects, num_records)
                df = self._deduplicate_columns(df)
                df = self._validate_data_quality(df, dataset_name)
                return df
        finally:
            self._current_dataset_name = None
    
    def _generate_demographics(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate demographics dataset."""
        data = []
        
        eligibility = self.protocol.get('eligibility', {})
        
        for subjid, timeline in self.subject_timelines.items():
            row = {
                'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                'DOMAIN': 'DM',
                'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                'SUBJID': subjid,
                'SITEID': timeline['SITE'],
                'INITIALS': timeline['INITIALS'],
                'RFSTDTC': timeline['ENRLDT'],
                'RFENDTC': timeline['EOSDT'],
                'BRTHDTC': timeline['DOB'],
                'AGE': timeline['AGE'],
                'AGEU': 'YEARS',
                'SEX': timeline['SEX'],
                'RACE': random.choice(['WHITE', 'BLACK OR AFRICAN AMERICAN', 'ASIAN', 'AMERICAN INDIAN OR ALASKA NATIVE', 'OTHER']),
                'ETHNIC': random.choice(['HISPANIC OR LATINO', 'NOT HISPANIC OR LATINO']),
            }
            
            # Add TA-specific fields
            if self.ta == 'Oncology':
                row['CANCER_TYPE'] = self.protocol.get('indication', 'Cancer')
                row['STAGE'] = random.choice(['I', 'II', 'III', 'IV'])
                row['ECOG'] = random.choice(['0', '1', '2'])
            
            # Add CDASH mandatory variables
            brthyy, brthmo, brthdd = self._split_ymd(row.get("BRTHDTC"))
            row["BRTHDAT"] = row.get("BRTHDTC")              # CDASH date (kept same as BRTHDTC)
            row["BRTHYY"] = brthyy
            row["BRTHMO"] = brthmo
            row["BRTHDD"] = brthdd
            row["DMDAT"] = row.get("RFSTDTC")                # Demography collection date (use RFSTDTC)
            row["CRACE"] = row.get("RACE")                   # Collected Race (store value used in RACE)
            
            data.append(row)
        
        return pd.DataFrame(data)
    
    def _generate_adverse_events(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate adverse events with realistic terms."""
        data = []
        
        # Get AE terms
        if self.cache['adverse_events'] is None:
            self.cache['adverse_events'] = self._get_ae_terms()
        
        ae_terms = self.cache['adverse_events']
        plan = self._plan_for('AE')
        
        # Collect all rows first for random_total mode
        all_rows = []
        subject_seq_map = {}  # Track AESEQ per subject
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
            eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
            
            if subjid not in subject_seq_map:
                subject_seq_map[subjid] = 0
            
            num_aes = 0
            
            # Apply plan mode
            if plan['mode'] == 'per_subject':
                num_aes = self._per_subject_count(plan)
                # Use BASEDT or random date within timeline
                if visits:
                    visit = self._pick_visit(subjid)
                else:
                    visit = None
            elif plan['mode'] == 'per_visit':
                num_aes = plan['value'] * len(visits)
                visit = None  # Will be set per row
            elif plan['mode'] == 'event_rate':
                # Only some subjects get AEs
                if random.random() < plan['probability']:
                    num_aes = random.randint(1, plan['max'])
                visit = self._pick_visit(subjid) if visits else None
            elif plan['mode'] == 'random_total':
                # Will be handled after collecting all subjects
                continue
            
            if num_records is not None:
                num_aes = min(num_aes, num_records)
            
            for _ in range(num_aes):
                subject_seq_map[subjid] += 1
                ae_seq = subject_seq_map[subjid]
                
                # Determine date and visit
                if plan['mode'] == 'per_visit' and visits:
                    visit = random.choice(visits)
                    ae_start = datetime.strptime(visit['VISITDT'], '%Y-%m-%d')
                elif visit and visit.get('VISITDT'):
                    ae_start = datetime.strptime(visit['VISITDT'], '%Y-%m-%d')
                else:
                    # Random date between BASEDT and EOSDT
                    ae_start_days = random.randint(0, max(1, (eosdt - basedt).days - 1))
                    ae_start = basedt + timedelta(days=ae_start_days)
                
                # AE end date (1-30 days after start, or ongoing)
                if random.random() < 0.3:  # 30% ongoing
                    ae_end = None
                else:
                    ae_end_days = random.randint(1, 30)
                    ae_end = ae_start + timedelta(days=ae_end_days)
                    if ae_end > eosdt:
                        ae_end = None  # Ongoing beyond study
                
                row = {
                    'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                    'DOMAIN': 'AE',
                    'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                    'SUBJID': subjid,
                    'AESEQ': ae_seq,
                    'AETERM': random.choice(ae_terms),
                    'AESTDTC': ae_start.strftime('%Y-%m-%d'),
                    'AEENDTC': ae_end.strftime('%Y-%m-%d') if ae_end else None,
                    'AESEV': random.choices(['MILD', 'MODERATE', 'SEVERE'], weights=[60, 30, 10])[0],
                    'AESER': random.choices(['Y', 'N'], weights=[10, 90])[0],
                    'AEREL': random.choices(['RELATED', 'POSSIBLY RELATED', 'NOT RELATED'], weights=[20, 30, 50])[0],
                    'AEOUT': random.choices(['RECOVERED', 'RECOVERING', 'NOT RECOVERED', 'FATAL'], weights=[60, 25, 14, 1])[0],
                }
                
                # Add visit fields if visit-based
                if plan['mode'] == 'per_visit' and visit:
                    row['VISITNUM'] = visit.get('VISITNUM')
                    row['VISIT'] = visit.get('VISIT')
                    row['VISITDY'] = visit.get('VISITDY')
                    row['EPOCH'] = visit.get('EPOCH')
                elif visit:
                    # For other modes, optionally add visit if available
                    row['VISITNUM'] = visit.get('VISITNUM')
                    row['VISIT'] = visit.get('VISIT')
                    row['VISITDY'] = visit.get('VISITDY')
                    row['EPOCH'] = visit.get('EPOCH')
                elif visits:
                    # Pick a random visit for visit fields
                    v = self._pick_visit(subjid)
                    if v:
                        row['VISITNUM'] = v.get('VISITNUM')
                        row['VISIT'] = v.get('VISIT')
                        row['VISITDY'] = v.get('VISITDY')
                        row['EPOCH'] = v.get('EPOCH')
                
                # Add CDASH mandatory variables
                row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                row["AESTDAT"] = row.get("AESTDTC")              # CDASH Start Date
                row["AESTTIM"] = self._rand_time_hhmm()          # CDASH Start Time
                row["AEENDAT"] = row.get("AEENDTC")              # CDASH End Date
                row["AEENTIM"] = self._rand_time_hhmm() if row.get("AEENDTC") else None
                row["AETOXGR"] = self._ctcae_grade_from_sev(row.get("AESEV"))
                
                # Seriousness criteria flags (R/C in CDASH)
                aeser = (row.get("AESER") or "N")
                row["AESDTH"] = "Y" if (aeser == "Y" and row.get("AEOUT") == "FATAL") else "N"
                row["AESLIFE"] = "Y" if (aeser == "Y" and random.random() < 0.10) else "N"
                row["AESHOSP"] = "Y" if (aeser == "Y" and random.random() < 0.20) else "N"
                row["AESDISAB"] = "Y" if (aeser == "Y" and random.random() < 0.05) else "N"
                row["AESCONG"] = "N"                               # congenital anomaly (rare; default N)
                row["AESMIE"] = "Y" if (aeser == "Y" and random.random() < 0.05) else "N"  # medically important
                
                # Action taken (CDASH AEACN) + AEMODIFY
                row["AEACN"] = random.choice(["NONE", "DRUG WITHDRAWN", "DOSE REDUCED", "DOSE INCREASED", "UNKNOWN"])
                row["AEMODIFY"] = "Y" if row["AEACN"] in ["DOSE REDUCED", "DOSE INCREASED"] else "N"
                
                # MedDRA coding placeholders (keep consistent with term; no external coding dictionary)
                term = row.get("AETERM")
                row["AELLT"] = term
                row["AELLTCD"] = None
                row["AEPTCD"] = None
                row["AEHLT"] = None
                row["AEHLTCD"] = None
                row["AEHLGT"] = None
                row["AEHLGTCD"] = None
                row["AESOC"] = None
                row["AESOCCD"] = None
                
                all_rows.append(row)
        
        # Handle random_total mode
        if plan['mode'] == 'random_total':
            total_needed = min(plan['value'], len(all_rows) if all_rows else 0)
            if total_needed > 0:
                # Redistribute across subjects
                all_rows = []
                subject_seq_map = {}
                subjects_list = list(self.subject_timelines.keys())
                for i in range(total_needed):
                    subjid = random.choice(subjects_list)
                    if subjid not in subject_seq_map:
                        subject_seq_map[subjid] = 0
                    subject_seq_map[subjid] += 1
                    
                    timeline = self.subject_timelines[subjid]
                    visits = self.subject_visits.get(subjid, [])
                    basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                    eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                    
                    visit = self._pick_visit(subjid) if visits else None
                    if visit and visit.get('VISITDT'):
                        ae_start = datetime.strptime(visit['VISITDT'], '%Y-%m-%d')
                    else:
                        ae_start_days = random.randint(0, max(1, (eosdt - basedt).days - 1))
                        ae_start = basedt + timedelta(days=ae_start_days)
                    
                    if random.random() < 0.3:
                        ae_end = None
                    else:
                        ae_end_days = random.randint(1, 30)
                        ae_end = ae_start + timedelta(days=ae_end_days)
                        if ae_end > eosdt:
                            ae_end = None
                    
                    row = {
                        'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                        'DOMAIN': 'AE',
                        'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                        'SUBJID': subjid,
                        'AESEQ': subject_seq_map[subjid],
                        'AETERM': random.choice(ae_terms),
                        'AESTDTC': ae_start.strftime('%Y-%m-%d'),
                        'AEENDTC': ae_end.strftime('%Y-%m-%d') if ae_end else None,
                        'AESEV': random.choices(['MILD', 'MODERATE', 'SEVERE'], weights=[60, 30, 10])[0],
                        'AESER': random.choices(['Y', 'N'], weights=[10, 90])[0],
                        'AEREL': random.choices(['RELATED', 'POSSIBLY RELATED', 'NOT RELATED'], weights=[20, 30, 50])[0],
                        'AEOUT': random.choices(['RECOVERED', 'RECOVERING', 'NOT RECOVERED', 'FATAL'], weights=[60, 25, 14, 1])[0],
                    }
                    
                    if visit:
                        row['VISITNUM'] = visit.get('VISITNUM')
                        row['VISIT'] = visit.get('VISIT')
                        row['VISITDY'] = visit.get('VISITDY')
                        row['EPOCH'] = visit.get('EPOCH')
                    elif visits:
                        v = self._pick_visit(subjid)
                        if v:
                            row['VISITNUM'] = v.get('VISITNUM')
                            row['VISIT'] = v.get('VISIT')
                            row['VISITDY'] = v.get('VISITDY')
                            row['EPOCH'] = v.get('EPOCH')
                    
                    row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                    row["AESTDAT"] = row.get("AESTDTC")
                    row["AESTTIM"] = self._rand_time_hhmm()
                    row["AEENDAT"] = row.get("AEENDTC")
                    row["AEENTIM"] = self._rand_time_hhmm() if row.get("AEENDTC") else None
                    row["AETOXGR"] = self._ctcae_grade_from_sev(row.get("AESEV"))
                    aeser = (row.get("AESER") or "N")
                    row["AESDTH"] = "Y" if (aeser == "Y" and row.get("AEOUT") == "FATAL") else "N"
                    row["AESLIFE"] = "Y" if (aeser == "Y" and random.random() < 0.10) else "N"
                    row["AESHOSP"] = "Y" if (aeser == "Y" and random.random() < 0.20) else "N"
                    row["AESDISAB"] = "Y" if (aeser == "Y" and random.random() < 0.05) else "N"
                    row["AESCONG"] = "N"
                    row["AESMIE"] = "Y" if (aeser == "Y" and random.random() < 0.05) else "N"
                    row["AEACN"] = random.choice(["NONE", "DRUG WITHDRAWN", "DOSE REDUCED", "DOSE INCREASED", "UNKNOWN"])
                    row["AEMODIFY"] = "Y" if row["AEACN"] in ["DOSE REDUCED", "DOSE INCREASED"] else "N"
                    term = row.get("AETERM")
                    row["AELLT"] = term
                    row["AELLTCD"] = None
                    row["AEPTCD"] = None
                    row["AEHLT"] = None
                    row["AEHLTCD"] = None
                    row["AEHLGT"] = None
                    row["AEHLGTCD"] = None
                    row["AESOC"] = None
                    row["AESOCCD"] = None
                    all_rows.append(row)
        
        return pd.DataFrame(all_rows)
    
    def _generate_vital_signs(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate vital signs for each visit."""
        data = []
        plan = self._plan_for('VS')
        subject_seq_map = {}
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
            eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
            
            if subjid not in subject_seq_map:
                subject_seq_map[subjid] = 0
            
            # Generate baseline vitals
            baseline_vitals = {
                'TEMP': round(random.uniform(36.0, 37.5), 1),
                'PULSE': random.randint(60, 90),
                'SYSBP': random.randint(110, 140),
                'DIABP': random.randint(70, 90),
                'RESP': random.randint(12, 18),
                'WEIGHT': round(random.uniform(50, 100), 1),
                'HEIGHT': round(random.uniform(150, 190), 1),
                'SPO2': random.randint(96, 100)
            }
            
            rows_to_generate = []
            
            # Apply plan mode
            if plan['mode'] == 'per_subject':
                # N rows per subject (or random with average, min 1)
                for _ in range(self._per_subject_count(plan)):
                    visit = self._pick_visit(subjid) if visits else None
                    if visit:
                        rows_to_generate.append(visit)
                    else:
                        # Create a pseudo-visit for date
                        days_offset = random.randint(0, max(1, (eosdt - basedt).days - 1))
                        pseudo_visit = {
                            'VISITNUM': None,
                            'VISIT': None,
                            'VISITDY': days_offset,
                            'VISITDT': (basedt + timedelta(days=days_offset)).strftime('%Y-%m-%d'),
                            'EPOCH': 'TREATMENT'
                        }
                        rows_to_generate.append(pseudo_visit)
            elif plan['mode'] == 'per_visit':
                # N rows per visit (duplicate with seq increment and small variation)
                for visit in visits:
                    for _ in range(plan['value']):
                        rows_to_generate.append(visit)
            elif plan['mode'] == 'event_rate':
                # Only some subjects get rows
                if random.random() < plan['probability']:
                    num_rows = random.randint(1, plan['max'])
                    for _ in range(num_rows):
                        visit = self._pick_visit(subjid) if visits else None
                        if visit:
                            rows_to_generate.append(visit)
                        else:
                            days_offset = random.randint(0, max(1, (eosdt - basedt).days - 1))
                            pseudo_visit = {
                                'VISITNUM': None,
                                'VISIT': None,
                                'VISITDY': days_offset,
                                'VISITDT': (basedt + timedelta(days=days_offset)).strftime('%Y-%m-%d'),
                                'EPOCH': 'TREATMENT'
                            }
                            rows_to_generate.append(pseudo_visit)
            elif plan['mode'] == 'random_total':
                # Will be handled after collecting all subjects
                continue
            
            for visit_info in rows_to_generate:
                if num_records and subject_seq_map[subjid] >= num_records:
                    break
                
                subject_seq_map[subjid] += 1
                
                row = {
                    'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                    'DOMAIN': 'VS',
                    'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                    'SUBJID': subjid,
                    'VSSEQ': subject_seq_map[subjid],
                    'VISITNUM': visit_info.get('VISITNUM'),
                    'VISIT': visit_info.get('VISIT'),
                    'VSDTC': visit_info.get('VISITDT'),
                    'EPOCH': visit_info.get('EPOCH'),
                    'VISITDY': visit_info.get('VISITDY'),
                }
                
                # Add vital signs with small variation
                for vital, baseline in baseline_vitals.items():
                    variation = baseline * random.uniform(-0.05, 0.05)
                    row[vital] = round(baseline + variation, 1)
                
                # Add CDASH mandatory variables
                row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                row["VISDAT"] = row.get("VSDTC")
                row["VSDAT"] = row.get("VSDTC")
                row["VSTIM"] = self._rand_time_hhmm()
                row["VSTPT"] = "SITTING"
                row["VSTEST"] = "MULTIPLE"
                row["VSORRES"] = None
                row["VSORRESU"] = None
                row["VSPOS"] = "SITTING"
                
                # CDASH pattern variables: [VSTESTCD]_*
                for v in ["TEMP", "PULSE", "SYSBP", "DIABP", "RESP", "WEIGHT", "HEIGHT", "SPO2"]:
                    row[f"{v}_VSDAT"] = row.get("VSDTC")
                    row[f"{v}_VSTIM"] = row.get("VSTIM")
                    row[f"{v}_VSTPT"] = row.get("VSTPT")
                    row[f"{v}_VSORRES"] = row.get(v)
                    unit_map = {
                        "TEMP": "C",
                        "PULSE": "beats/min",
                        "SYSBP": "mmHg",
                        "DIABP": "mmHg",
                        "RESP": "breaths/min",
                        "WEIGHT": "kg",
                        "HEIGHT": "cm",
                        "SPO2": "%",
                    }
                    row[f"{v}_VSORRESU"] = unit_map.get(v)
                    row[f"{v}_VSPOS"] = row.get("VSPOS")
                
                data.append(row)
        
        # Handle random_total mode
        if plan['mode'] == 'random_total':
            total_needed = min(plan['value'], len(data) if data else 0)
            if total_needed > 0:
                # Redistribute
                data = []
                subject_seq_map = {}
                subjects_list = list(self.subject_timelines.keys())
                for i in range(total_needed):
                    subjid = random.choice(subjects_list)
                    if subjid not in subject_seq_map:
                        subject_seq_map[subjid] = 0
                    subject_seq_map[subjid] += 1
                    
                    timeline = self.subject_timelines[subjid]
                    visits = self.subject_visits.get(subjid, [])
                    basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                    eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                    
                    visit = self._pick_visit(subjid) if visits else None
                    if visit:
                        visit_info = visit
                    else:
                        days_offset = random.randint(0, max(1, (eosdt - basedt).days - 1))
                        visit_info = {
                            'VISITNUM': None,
                            'VISIT': None,
                            'VISITDY': days_offset,
                            'VISITDT': (basedt + timedelta(days=days_offset)).strftime('%Y-%m-%d'),
                            'EPOCH': 'TREATMENT'
                        }
                    
                    baseline_vitals = {
                        'TEMP': round(random.uniform(36.0, 37.5), 1),
                        'PULSE': random.randint(60, 90),
                        'SYSBP': random.randint(110, 140),
                        'DIABP': random.randint(70, 90),
                        'RESP': random.randint(12, 18),
                        'WEIGHT': round(random.uniform(50, 100), 1),
                        'HEIGHT': round(random.uniform(150, 190), 1),
                        'SPO2': random.randint(96, 100)
                    }
                    
                    row = {
                        'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                        'DOMAIN': 'VS',
                        'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                        'SUBJID': subjid,
                        'VSSEQ': subject_seq_map[subjid],
                        'VISITNUM': visit_info.get('VISITNUM'),
                        'VISIT': visit_info.get('VISIT'),
                        'VSDTC': visit_info.get('VISITDT'),
                        'EPOCH': visit_info.get('EPOCH'),
                        'VISITDY': visit_info.get('VISITDY'),
                    }
                    
                    for vital, baseline in baseline_vitals.items():
                        variation = baseline * random.uniform(-0.05, 0.05)
                        row[vital] = round(baseline + variation, 1)
                    
                    row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                    row["VISDAT"] = row.get("VSDTC")
                    row["VSDAT"] = row.get("VSDTC")
                    row["VSTIM"] = self._rand_time_hhmm()
                    row["VSTPT"] = "SITTING"
                    row["VSTEST"] = "MULTIPLE"
                    row["VSORRES"] = None
                    row["VSORRESU"] = None
                    row["VSPOS"] = "SITTING"
                    
                    for v in ["TEMP", "PULSE", "SYSBP", "DIABP", "RESP", "WEIGHT", "HEIGHT", "SPO2"]:
                        row[f"{v}_VSDAT"] = row.get("VSDTC")
                        row[f"{v}_VSTIM"] = row.get("VSTIM")
                        row[f"{v}_VSTPT"] = row.get("VSTPT")
                        row[f"{v}_VSORRES"] = row.get(v)
                        unit_map = {
                            "TEMP": "C",
                            "PULSE": "beats/min",
                            "SYSBP": "mmHg",
                            "DIABP": "mmHg",
                            "RESP": "breaths/min",
                            "WEIGHT": "kg",
                            "HEIGHT": "cm",
                            "SPO2": "%",
                        }
                        row[f"{v}_VSORRESU"] = unit_map.get(v)
                        row[f"{v}_VSPOS"] = row.get("VSPOS")
                    
                    data.append(row)
        
        return pd.DataFrame(data)
    
    def _generate_laboratory(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate laboratory results."""
        data = []
        
        lab_tests = self._get_lab_tests_for_ta()
        plan = self._plan_for('LB')
        subject_seq_map = {}
        all_test_codes = list(lab_tests.keys())
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
            eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
            
            if subjid not in subject_seq_map:
                subject_seq_map[subjid] = 0
            
            rows_to_generate = []
            
            # Apply plan mode
            if plan['mode'] == 'per_subject':
                # N rows per subject (or random with average, min 1)
                visit = self._pick_visit(subjid) if visits else None
                n_tests = min(self._per_subject_count(plan), len(all_test_codes))
                selected_tests = random.sample(all_test_codes, n_tests) if n_tests > 0 else []
                for test_code in selected_tests:
                    if visit:
                        rows_to_generate.append((visit, test_code))
                    else:
                        days_offset = random.randint(0, max(1, (eosdt - basedt).days - 1))
                        pseudo_visit = {
                            'VISITNUM': None,
                            'VISIT': None,
                            'VISITDY': days_offset,
                            'VISITDT': (basedt + timedelta(days=days_offset)).strftime('%Y-%m-%d'),
                            'EPOCH': 'TREATMENT'
                        }
                        rows_to_generate.append((pseudo_visit, test_code))
            elif plan['mode'] == 'per_visit':
                # N tests per visit (sample subset of lab_tests of size N)
                for visit in visits:
                    n_tests = min(plan['value'], len(all_test_codes))
                    selected_tests = random.sample(all_test_codes, n_tests) if n_tests > 0 else []
                    for test_code in selected_tests:
                        rows_to_generate.append((visit, test_code))
            elif plan['mode'] == 'event_rate':
                # Only some subjects get rows
                if random.random() < plan['probability']:
                    num_rows = random.randint(1, plan['max'])
                    visit = self._pick_visit(subjid) if visits else None
                    for _ in range(num_rows):
                        test_code = random.choice(all_test_codes)
                        if visit:
                            rows_to_generate.append((visit, test_code))
                        else:
                            days_offset = random.randint(0, max(1, (eosdt - basedt).days - 1))
                            pseudo_visit = {
                                'VISITNUM': None,
                                'VISIT': None,
                                'VISITDY': days_offset,
                                'VISITDT': (basedt + timedelta(days=days_offset)).strftime('%Y-%m-%d'),
                                'EPOCH': 'TREATMENT'
                            }
                            rows_to_generate.append((pseudo_visit, test_code))
            elif plan['mode'] == 'random_total':
                # Will be handled after collecting all subjects
                continue
            
            for visit_info, test_code in rows_to_generate:
                if num_records and subject_seq_map[subjid] >= num_records:
                    break
                
                subject_seq_map[subjid] += 1
                test_info = lab_tests[test_code]
                
                # Generate result (80% normal, 20% abnormal)
                if random.random() < 0.8:
                    result = random.uniform(test_info['normal_low'], test_info['normal_high'])
                else:
                    if random.random() < 0.5:
                        result = random.uniform(test_info['normal_low'] * 0.7, test_info['normal_low'])
                    else:
                        result = random.uniform(test_info['normal_high'], test_info['normal_high'] * 1.3)
                
                row = {
                    'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                    'DOMAIN': 'LB',
                    'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                    'SUBJID': subjid,
                    'LBSEQ': subject_seq_map[subjid],
                    'VISITNUM': visit_info.get('VISITNUM'),
                    'VISIT': visit_info.get('VISIT'),
                    'LBDTC': visit_info.get('VISITDT'),
                    'EPOCH': visit_info.get('EPOCH'),
                    'VISITDY': visit_info.get('VISITDY'),
                    'LBTESTCD': test_code,
                    'LBTEST': test_info['name'],
                    'LBRESULT': round(result, 2),
                    'LBUNIT': test_info['unit'],
                    'LBORNRLO': test_info['normal_low'],
                    'LBORNRHI': test_info['normal_high'],
                }
                
                # Add CDASH mandatory variables
                row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                row["VISDAT"] = row.get("LBDTC")
                row["LBDAT"] = row.get("LBDTC")
                row["LBTIM"] = self._rand_time_hhmm()
                row["LBCAT"] = self._lb_cat(row.get("LBTESTCD"))
                row["LBSCAT"] = "LOCAL LAB"
                row["LBSPEC"] = "BLOOD"
                row["LBTPT"] = "UNKNOWN"
                row["LBCOND"] = "FASTING" if random.random() < 0.30 else "NON-FASTING"
                row["LBFAST"] = "Y" if row["LBCOND"] == "FASTING" else "N"
                row["LBREFID"] = f"LAB-{random.randint(100000, 999999)}"
                row["LBPERF"] = "Y"
                row["LBORRES"] = row.get("LBRESULT")
                row["LBORRESU"] = row.get("LBUNIT")
                row["LBNRIND"] = self._nr_ind(row.get("LBRESULT"), row.get("LBORNRLO"), row.get("LBORNRHI"))
                row["LBCLSIG"] = "Y" if row["LBNRIND"] in ["LOW", "HIGH"] and random.random() < 0.30 else "N"
                row["LBNAM"] = "LOCAL LAB"
                
                data.append(row)
        
        # Handle random_total mode
        if plan['mode'] == 'random_total':
            total_needed = min(plan['value'], len(data) if data else 0)
            if total_needed > 0:
                # Redistribute
                data = []
                subject_seq_map = {}
                subjects_list = list(self.subject_timelines.keys())
                for i in range(total_needed):
                    subjid = random.choice(subjects_list)
                    if subjid not in subject_seq_map:
                        subject_seq_map[subjid] = 0
                    subject_seq_map[subjid] += 1
                    
                    timeline = self.subject_timelines[subjid]
                    visits = self.subject_visits.get(subjid, [])
                    basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                    eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                    
                    visit = self._pick_visit(subjid) if visits else None
                    if visit:
                        visit_info = visit
                    else:
                        days_offset = random.randint(0, max(1, (eosdt - basedt).days - 1))
                        visit_info = {
                            'VISITNUM': None,
                            'VISIT': None,
                            'VISITDY': days_offset,
                            'VISITDT': (basedt + timedelta(days=days_offset)).strftime('%Y-%m-%d'),
                            'EPOCH': 'TREATMENT'
                        }
                    
                    test_code = random.choice(all_test_codes)
                    test_info = lab_tests[test_code]
                    
                    if random.random() < 0.8:
                        result = random.uniform(test_info['normal_low'], test_info['normal_high'])
                    else:
                        if random.random() < 0.5:
                            result = random.uniform(test_info['normal_low'] * 0.7, test_info['normal_low'])
                        else:
                            result = random.uniform(test_info['normal_high'], test_info['normal_high'] * 1.3)
                    
                    row = {
                        'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                        'DOMAIN': 'LB',
                        'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                        'SUBJID': subjid,
                        'LBSEQ': subject_seq_map[subjid],
                        'VISITNUM': visit_info.get('VISITNUM'),
                        'VISIT': visit_info.get('VISIT'),
                        'LBDTC': visit_info.get('VISITDT'),
                        'EPOCH': visit_info.get('EPOCH'),
                        'VISITDY': visit_info.get('VISITDY'),
                        'LBTESTCD': test_code,
                        'LBTEST': test_info['name'],
                        'LBRESULT': round(result, 2),
                        'LBUNIT': test_info['unit'],
                        'LBORNRLO': test_info['normal_low'],
                        'LBORNRHI': test_info['normal_high'],
                    }
                    
                    row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                    row["VISDAT"] = row.get("LBDTC")
                    row["LBDAT"] = row.get("LBDTC")
                    row["LBTIM"] = self._rand_time_hhmm()
                    row["LBCAT"] = self._lb_cat(row.get("LBTESTCD"))
                    row["LBSCAT"] = "LOCAL LAB"
                    row["LBSPEC"] = "BLOOD"
                    row["LBTPT"] = "UNKNOWN"
                    row["LBCOND"] = "FASTING" if random.random() < 0.30 else "NON-FASTING"
                    row["LBFAST"] = "Y" if row["LBCOND"] == "FASTING" else "N"
                    row["LBREFID"] = f"LAB-{random.randint(100000, 999999)}"
                    row["LBPERF"] = "Y"
                    row["LBORRES"] = row.get("LBRESULT")
                    row["LBORRESU"] = row.get("LBUNIT")
                    row["LBNRIND"] = self._nr_ind(row.get("LBRESULT"), row.get("LBORNRLO"), row.get("LBORNRHI"))
                    row["LBCLSIG"] = "Y" if row["LBNRIND"] in ["LOW", "HIGH"] and random.random() < 0.30 else "N"
                    row["LBNAM"] = "LOCAL LAB"
                    
                    data.append(row)
        
        return pd.DataFrame(data)
    
    def _generate_conmeds(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate concomitant medications."""
        data = []
        
        if self.cache['medications'] is None:
            self.cache['medications'] = self._get_common_medications()
        
        medications = self.cache['medications']
        plan = self._plan_for('CM')
        subject_seq_map = {}
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
            eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
            
            if subjid not in subject_seq_map:
                subject_seq_map[subjid] = 0
            
            num_meds = 0
            
            # Apply plan mode
            if plan['mode'] == 'per_subject':
                num_meds = self._per_subject_count(plan)
            elif plan['mode'] == 'per_visit':
                num_meds = plan['value'] * len(visits) if visits else plan['value']
            elif plan['mode'] == 'event_rate':
                # Only some subjects get medications
                if random.random() < plan['probability']:
                    num_meds = random.randint(1, plan['max'])
            elif plan['mode'] == 'random_total':
                # Will be handled after collecting all subjects
                continue
            
            if num_records is not None:
                num_meds = min(num_meds, num_records)
            
            for _ in range(num_meds):
                subject_seq_map[subjid] += 1
                med = random.choice(medications)
                
                # Determine date and visit
                visit = self._pick_visit(subjid) if visits else None
                if visit and visit.get('VISITDT'):
                    # Use visit date or random date before/during study
                    visit_date = datetime.strptime(visit['VISITDT'], '%Y-%m-%d')
                    start_days = random.randint(-365, int((visit_date - basedt).days))
                else:
                    # Start before or during study
                    start_days = random.randint(-365, 0)
                
                start_date = basedt + timedelta(days=start_days)
                
                # End date (some ongoing)
                if random.random() < 0.7:
                    end_date = None  # Ongoing
                else:
                    end_days = random.randint(30, 180)
                    end_date = start_date + timedelta(days=end_days)
                    if end_date > eosdt:
                        end_date = None  # Ongoing beyond study
                
                row = {
                    'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                    'DOMAIN': 'CM',
                    'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                    'SUBJID': subjid,
                    'CMSEQ': subject_seq_map[subjid],
                    'CMTRT': med,
                    'CMDOSE': f"{random.choice([5, 10, 20, 50, 100, 250, 500])}",
                    'CMROUTE': random.choice(['ORAL', 'IV', 'IM', 'SC', 'TOPICAL']),
                    'CMFREQ': random.choice(['QD', 'BID', 'TID', 'QID', 'PRN']),
                    'CMSTDTC': start_date.strftime('%Y-%m-%d'),
                    'CMENDTC': end_date.strftime('%Y-%m-%d') if end_date else None,
                }
                
                # Add visit fields if visit-based
                if plan['mode'] == 'per_visit' and visit:
                    row['VISITNUM'] = visit.get('VISITNUM')
                    row['VISIT'] = visit.get('VISIT')
                    row['VISITDY'] = visit.get('VISITDY')
                    row['EPOCH'] = visit.get('EPOCH')
                elif visit:
                    row['VISITNUM'] = visit.get('VISITNUM')
                    row['VISIT'] = visit.get('VISIT')
                    row['VISITDY'] = visit.get('VISITDY')
                    row['EPOCH'] = visit.get('EPOCH')
                elif visits:
                    v = self._pick_visit(subjid)
                    if v:
                        row['VISITNUM'] = v.get('VISITNUM')
                        row['VISIT'] = v.get('VISIT')
                        row['VISITDY'] = v.get('VISITDY')
                        row['EPOCH'] = v.get('EPOCH')
                
                # Add CDASH mandatory variables
                row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                row["CMINDC"] = self.protocol.get("indication", "UNKNOWN")
                row["CMDOSU"] = "mg"
                row["CMSTDAT"] = row.get("CMSTDTC")
                row["CMSTTIM"] = self._rand_time_hhmm()
                row["CMONGO"] = "Y" if row.get("CMENDTC") is None else "N"
                row["CMENDAT"] = row.get("CMENDTC")
                row["CMENTIM"] = self._rand_time_hhmm() if row.get("CMENDTC") else None
                
                data.append(row)
        
        # Handle random_total mode
        if plan['mode'] == 'random_total':
            total_needed = min(plan['value'], len(data) if data else 0)
            if total_needed > 0:
                # Redistribute
                data = []
                subject_seq_map = {}
                subjects_list = list(self.subject_timelines.keys())
                for i in range(total_needed):
                    subjid = random.choice(subjects_list)
                    if subjid not in subject_seq_map:
                        subject_seq_map[subjid] = 0
                    subject_seq_map[subjid] += 1
                    
                    timeline = self.subject_timelines[subjid]
                    visits = self.subject_visits.get(subjid, [])
                    basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                    eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                    
                    med = random.choice(medications)
                    visit = self._pick_visit(subjid) if visits else None
                    
                    if visit and visit.get('VISITDT'):
                        visit_date = datetime.strptime(visit['VISITDT'], '%Y-%m-%d')
                        start_days = random.randint(-365, int((visit_date - basedt).days))
                    else:
                        start_days = random.randint(-365, 0)
                    
                    start_date = basedt + timedelta(days=start_days)
                    
                    if random.random() < 0.7:
                        end_date = None
                    else:
                        end_days = random.randint(30, 180)
                        end_date = start_date + timedelta(days=end_days)
                        if end_date > eosdt:
                            end_date = None
                    
                    row = {
                        'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                        'DOMAIN': 'CM',
                        'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                        'SUBJID': subjid,
                        'CMSEQ': subject_seq_map[subjid],
                        'CMTRT': med,
                        'CMDOSE': f"{random.choice([5, 10, 20, 50, 100, 250, 500])}",
                        'CMROUTE': random.choice(['ORAL', 'IV', 'IM', 'SC', 'TOPICAL']),
                        'CMFREQ': random.choice(['QD', 'BID', 'TID', 'QID', 'PRN']),
                        'CMSTDTC': start_date.strftime('%Y-%m-%d'),
                        'CMENDTC': end_date.strftime('%Y-%m-%d') if end_date else None,
                    }
                    
                    if visit:
                        row['VISITNUM'] = visit.get('VISITNUM')
                        row['VISIT'] = visit.get('VISIT')
                        row['VISITDY'] = visit.get('VISITDY')
                        row['EPOCH'] = visit.get('EPOCH')
                    elif visits:
                        v = self._pick_visit(subjid)
                        if v:
                            row['VISITNUM'] = v.get('VISITNUM')
                            row['VISIT'] = v.get('VISIT')
                            row['VISITDY'] = v.get('VISITDY')
                            row['EPOCH'] = v.get('EPOCH')
                    
                    row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                    row["CMINDC"] = self.protocol.get("indication", "UNKNOWN")
                    row["CMDOSU"] = "mg"
                    row["CMSTDAT"] = row.get("CMSTDTC")
                    row["CMSTTIM"] = self._rand_time_hhmm()
                    row["CMONGO"] = "Y" if row.get("CMENDTC") is None else "N"
                    row["CMENDAT"] = row.get("CMENDTC")
                    row["CMENTIM"] = self._rand_time_hhmm() if row.get("CMENDTC") else None
                    
                    data.append(row)
        
        return pd.DataFrame(data)
    
    def _validate_data_quality(self, df: pd.DataFrame, dataset: str) -> pd.DataFrame:
        """
        Validate and fix data quality issues to ensure logical consistency.
        Ensures start dates are before end dates, dates are within study period, etc.
        """
        if len(df) == 0:
            return df
        
        df = df.copy()
        
        # Get subject timelines for reference
        if not self.subject_timelines:
            return df
        
        # DM dataset validations
        if dataset == 'DM':
            # Ensure RFENDTC >= RFSTDTC
            if 'RFSTDTC' in df.columns and 'RFENDTC' in df.columns:
                for idx in df.index:
                    rfstdtc = pd.to_datetime(df.loc[idx, 'RFSTDTC'], errors='coerce')
                    rfendtc = pd.to_datetime(df.loc[idx, 'RFENDTC'], errors='coerce')
                    if pd.notna(rfstdtc) and pd.notna(rfendtc) and rfendtc < rfstdtc:
                        # Fix: set end date to be after start date
                        df.loc[idx, 'RFENDTC'] = (rfstdtc + timedelta(days=1)).strftime('%Y-%m-%d')
            
            # Ensure AGE matches BRTHDTC
            if 'AGE' in df.columns and 'BRTHDTC' in df.columns:
                for idx in df.index:
                    brthdtc = pd.to_datetime(df.loc[idx, 'BRTHDTC'], errors='coerce')
                    if pd.notna(brthdtc):
                        age_calc = (datetime.now() - brthdtc).days / 365.25
                        if 'AGE' in df.columns and pd.notna(df.loc[idx, 'AGE']):
                            age_recorded = df.loc[idx, 'AGE']
                            if abs(age_calc - age_recorded) > 1:  # More than 1 year difference
                                # Fix: update AGE to match DOB
                                df.loc[idx, 'AGE'] = int(age_calc)
        
        # AE dataset validations
        if dataset == 'AE':
            # Ensure AEENDTC >= AESTDTC
            if 'AESTDTC' in df.columns and 'AEENDTC' in df.columns:
                for idx in df.index:
                    aestdtc = pd.to_datetime(df.loc[idx, 'AESTDTC'], errors='coerce')
                    aeendtc = pd.to_datetime(df.loc[idx, 'AEENDTC'], errors='coerce')
                    if pd.notna(aestdtc) and pd.notna(aeendtc) and aeendtc < aestdtc:
                        # Fix: set end date to be at least 1 day after start
                        df.loc[idx, 'AEENDTC'] = (aestdtc + timedelta(days=1)).strftime('%Y-%m-%d')
            
            # Ensure AESTDTC is within study period
            if 'USUBJID' in df.columns and 'AESTDTC' in df.columns:
                for idx in df.index:
                    usubjid = df.loc[idx, 'USUBJID']
                    # Extract SUBJID from USUBJID
                    subjid = usubjid.split('.')[-1] if '.' in usubjid else usubjid
                    if subjid in self.subject_timelines:
                        timeline = self.subject_timelines[subjid]
                        basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                        eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                        aestdtc = pd.to_datetime(df.loc[idx, 'AESTDTC'], errors='coerce')
                        if pd.notna(aestdtc):
                            if aestdtc < basedt:
                                # Fix: set to baseline date
                                df.loc[idx, 'AESTDTC'] = basedt.strftime('%Y-%m-%d')
                            elif aestdtc > eosdt:
                                # Fix: set to end of study date
                                df.loc[idx, 'AESTDTC'] = eosdt.strftime('%Y-%m-%d')
        
        # CM dataset validations
        if dataset == 'CM':
            # Ensure CMENDTC >= CMSTDTC
            if 'CMSTDTC' in df.columns and 'CMENDTC' in df.columns:
                for idx in df.index:
                    cmstdtc = pd.to_datetime(df.loc[idx, 'CMSTDTC'], errors='coerce')
                    cmendtc = pd.to_datetime(df.loc[idx, 'CMENDTC'], errors='coerce')
                    if pd.notna(cmstdtc) and pd.notna(cmendtc) and cmendtc < cmstdtc:
                        # Fix: set end date to be at least 1 day after start
                        df.loc[idx, 'CMENDTC'] = (cmstdtc + timedelta(days=1)).strftime('%Y-%m-%d')
        
        # VS dataset validations
        if dataset == 'VS':
            # Ensure VSDTC is within study period
            if 'USUBJID' in df.columns and 'VSDTC' in df.columns:
                for idx in df.index:
                    usubjid = df.loc[idx, 'USUBJID']
                    subjid = usubjid.split('.')[-1] if '.' in usubjid else usubjid
                    if subjid in self.subject_timelines:
                        timeline = self.subject_timelines[subjid]
                        basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                        eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                        vsdtc = pd.to_datetime(df.loc[idx, 'VSDTC'], errors='coerce')
                        if pd.notna(vsdtc):
                            if vsdtc < basedt:
                                df.loc[idx, 'VSDTC'] = basedt.strftime('%Y-%m-%d')
                            elif vsdtc > eosdt:
                                df.loc[idx, 'VSDTC'] = eosdt.strftime('%Y-%m-%d')
            
            # Ensure SYSBP > DIABP
            if 'SYSBP' in df.columns and 'DIABP' in df.columns:
                for idx in df.index:
                    sysbp = pd.to_numeric(df.loc[idx, 'SYSBP'], errors='coerce')
                    diabp = pd.to_numeric(df.loc[idx, 'DIABP'], errors='coerce')
                    if pd.notna(sysbp) and pd.notna(diabp) and sysbp <= diabp:
                        # Fix: swap if needed (avoid None + int if values are ever None)
                        s, d = float(sysbp), float(diabp)
                        df.loc[idx, 'SYSBP'] = max(s, d + 10)
                        df.loc[idx, 'DIABP'] = min(d, s - 10)
        
        # LB dataset validations
        if dataset == 'LB':
            # Ensure LBDTC is within study period
            if 'USUBJID' in df.columns and 'LBDTC' in df.columns:
                for idx in df.index:
                    usubjid = df.loc[idx, 'USUBJID']
                    subjid = usubjid.split('.')[-1] if '.' in usubjid else usubjid
                    if subjid in self.subject_timelines:
                        timeline = self.subject_timelines[subjid]
                        basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                        eosdt = datetime.strptime(timeline['EOSDT'], '%Y-%m-%d')
                        lbdtc = pd.to_datetime(df.loc[idx, 'LBDTC'], errors='coerce')
                        if pd.notna(lbdtc):
                            if lbdtc < basedt:
                                df.loc[idx, 'LBDTC'] = basedt.strftime('%Y-%m-%d')
                            elif lbdtc > eosdt:
                                df.loc[idx, 'LBDTC'] = eosdt.strftime('%Y-%m-%d')
            
            # Ensure LBRESULT is numeric when it should be
            if 'LBRESULT' in df.columns:
                for idx in df.index:
                    lbresult = df.loc[idx, 'LBRESULT']
                    if pd.notna(lbresult):
                        try:
                            float(lbresult)
                        except:
                            # Try to extract number from string
                            import re
                            numbers = re.findall(r'\d+\.?\d*', str(lbresult))
                            if numbers:
                                df.loc[idx, 'LBRESULT'] = float(numbers[0])
        
        return df
    
    def _generate_medical_history(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate medical history."""
        data = []
        
        if self.cache['medical_terms'] is None:
            self.cache['medical_terms'] = self._get_medical_history_terms()
        
        terms = self.cache['medical_terms']
        plan = self._plan_for('MH')
        subject_seq_map = {}
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
            
            if subjid not in subject_seq_map:
                subject_seq_map[subjid] = 0
            
            num_items = 0
            
            # Apply plan mode
            if plan['mode'] == 'per_subject':
                num_items = self._per_subject_count(plan)
            elif plan['mode'] == 'per_visit':
                num_items = plan['value'] * len(visits) if visits else plan['value']
            elif plan['mode'] == 'event_rate':
                # Only some subjects get medical history
                if random.random() < plan['probability']:
                    num_items = random.randint(1, plan['max'])
            elif plan['mode'] == 'random_total':
                # Will be handled after collecting all subjects
                continue
            
            if num_records is not None:
                num_items = min(num_items, num_records)
            
            for _ in range(num_items):
                subject_seq_map[subjid] += 1
                term = random.choice(terms)
                
                # Past date
                start_days = random.randint(365, 3650)
                start_date = basedt - timedelta(days=start_days)
                
                # Some ongoing, some resolved
                if random.random() < 0.5:
                    end_date = None  # Ongoing
                else:
                    end_days = random.randint(0, 365)
                    end_date = basedt - timedelta(days=end_days)
                
                row = {
                    'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                    'DOMAIN': 'MH',
                    'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                    'SUBJID': subjid,
                    'MHSEQ': subject_seq_map[subjid],
                    'MHTERM': term,
                    'MHSTDTC': start_date.strftime('%Y-%m-%d'),
                    'MHENDTC': end_date.strftime('%Y-%m-%d') if end_date else None,
                    'MHONGO': 'Y' if end_date is None else 'N',
                }
                
                # Add visit fields if visit-based
                if plan['mode'] == 'per_visit' and visits:
                    visit = self._pick_visit(subjid)
                    if visit:
                        row['VISITNUM'] = visit.get('VISITNUM')
                        row['VISIT'] = visit.get('VISIT')
                        row['VISITDY'] = visit.get('VISITDY')
                        row['EPOCH'] = visit.get('EPOCH')
                elif visits:
                    visit = self._pick_visit(subjid)
                    if visit:
                        row['VISITNUM'] = visit.get('VISITNUM')
                        row['VISIT'] = visit.get('VISIT')
                        row['VISITDY'] = visit.get('VISITDY')
                        row['EPOCH'] = visit.get('EPOCH')
                
                # Add CDASH mandatory variables
                row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                row["MHCAT"] = "MEDICAL HISTORY"
                
                data.append(row)
        
        # Handle random_total mode
        if plan['mode'] == 'random_total':
            total_needed = min(plan['value'], len(data) if data else 0)
            if total_needed > 0:
                # Redistribute
                data = []
                subject_seq_map = {}
                subjects_list = list(self.subject_timelines.keys())
                for i in range(total_needed):
                    subjid = random.choice(subjects_list)
                    if subjid not in subject_seq_map:
                        subject_seq_map[subjid] = 0
                    subject_seq_map[subjid] += 1
                    
                    timeline = self.subject_timelines[subjid]
                    visits = self.subject_visits.get(subjid, [])
                    basedt = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                    
                    term = random.choice(terms)
                    start_days = random.randint(365, 3650)
                    start_date = basedt - timedelta(days=start_days)
                    
                    if random.random() < 0.5:
                        end_date = None
                    else:
                        end_days = random.randint(0, 365)
                        end_date = basedt - timedelta(days=end_days)
                    
                    row = {
                        'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                        'DOMAIN': 'MH',
                        'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                        'SUBJID': subjid,
                        'MHSEQ': subject_seq_map[subjid],
                        'MHTERM': term,
                        'MHSTDTC': start_date.strftime('%Y-%m-%d'),
                        'MHENDTC': end_date.strftime('%Y-%m-%d') if end_date else None,
                        'MHONGO': 'Y' if end_date is None else 'N',
                    }
                    
                    if visits:
                        visit = self._pick_visit(subjid)
                        if visit:
                            row['VISITNUM'] = visit.get('VISITNUM')
                            row['VISIT'] = visit.get('VISIT')
                            row['VISITDY'] = visit.get('VISITDY')
                            row['EPOCH'] = visit.get('EPOCH')
                    
                    row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                    row["MHCAT"] = "MEDICAL HISTORY"
                    
                    data.append(row)
        
        return pd.DataFrame(data)
    
    def _generate_tumor_assessment(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate tumor assessments (Oncology)."""
        data = []
        
        if self.ta != 'Oncology':
            return pd.DataFrame()
        
        locations = self._get_tumor_locations()
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            
            num_lesions = random.randint(1, 3)
            if num_records is not None:
                num_lesions = min(num_lesions, num_records)
            
            for lesion_num in range(num_lesions):
                baseline_diameter = random.uniform(15, 80)
                location = random.choice(locations)
                
                seq = 1
                for visit in visits:
                    if num_records and seq > num_records:
                        break
                    
                    # Calculate diameter change
                    if visit['VISITDY'] == 0:
                        diameter = baseline_diameter
                    else:
                        # Treatment effect: shrink 0-50%
                        change = random.uniform(-0.5, 0.1)
                        diameter = baseline_diameter * (1 + change)
                    
                    # Overall response
                    if visit['VISITDY'] == 0:
                        eval_result = 'SD'  # Baseline
                    else:
                        eval_result = random.choices(
                            ['CR', 'PR', 'SD', 'PD'],
                            weights=[5, 40, 45, 10]
                        )[0]
                    
                    row = {
                        'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                        'DOMAIN': 'TU',
                        'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                        'SUBJID': subjid,
                        'TUSEQ': seq,
                        'VISITNUM': visit['VISITNUM'],
                        'VISIT': visit['VISIT'],
                        'TUDTC': visit['VISITDT'],
                        'EPOCH': visit['EPOCH'],
                        'TULOC': location,
                        'TUMETHOD': random.choice(['CT', 'MRI', 'PET']),
                        'TUDIAM': round(diameter, 1),
                        'TUEVAL': eval_result,
                    }
                    
                    # Add CDASH mandatory variables
                    row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                    row["VISDAT"] = row.get("TUDTC")
                    row["TUDAT"] = row.get("TUDTC")
                    row["TULNKID"] = f"LESION-{random.randint(1,999):03d}"
                    row["TUTEST"] = "TARGET LESION DIAMETER"
                    row["TUORRES"] = row.get("TUDIAM")
                    
                    data.append(row)
                    seq += 1
        
        return pd.DataFrame(data)
    
    def _generate_microbiology(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate microbiology results (Infectious Diseases)."""
        data = []
        
        if self.ta != 'Infectious Diseases':
            return pd.DataFrame()
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            
            seq = 1
            for visit in visits:
                if num_records and seq > num_records:
                    break
                
                indication = self.protocol.get('indication', 'COVID-19')
                
                # Baseline often positive, later visits show improvement
                if visit['VISITDY'] == 0:
                    result = random.choices(['POSITIVE', 'NEGATIVE'], weights=[80, 20])[0]
                else:
                    result = random.choices(['POSITIVE', 'NEGATIVE'], weights=[30, 70])[0]
                
                row = {
                    'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                    'DOMAIN': 'MB',
                    'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                    'SUBJID': subjid,
                    'MBSEQ': seq,
                    'VISITNUM': visit['VISITNUM'],
                    'VISIT': visit['VISIT'],
                    'MBDTC': visit['VISITDT'],
                    'EPOCH': visit['EPOCH'],
                    'MBSPEC': random.choice(['BLOOD', 'URINE', 'SPUTUM', 'STOOL']),
                    'MBTEST': 'SARS-CoV-2 PCR' if 'COVID' in indication.upper() else 'Culture',
                    'MBORGANS': 'SARS-CoV-2' if 'COVID' in indication.upper() else random.choice(['E. coli', 'S. aureus', 'None']),
                    'MBRESULT': result,
                }
                
                # Add CDASH mandatory variables
                row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                row["VISDAT"] = row.get("MBDTC")
                row["MBDAT"] = row.get("MBDTC")
                row["MBTIM"] = self._rand_time_hhmm()
                row["MBSPCCND"] = "ADEQUATE"
                row["MBORRES"] = row.get("MBRESULT")
                row["MBORRESU"] = None
                
                data.append(row)
                seq += 1
        
        return pd.DataFrame(data)
    
    def _generate_ecg(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """Generate ECG results."""
        data = []
        
        for subjid, timeline in self.subject_timelines.items():
            visits = self.subject_visits.get(subjid, [])
            
            seq = 1
            for visit in visits:
                if num_records and seq > num_records:
                    break
                
                row = {
                    'STUDYID': self.protocol.get('protocol_number', 'STUDY-001'),
                    'DOMAIN': 'EG',
                    'USUBJID': f"{self.protocol.get('protocol_number', 'STUDY-001')}.{subjid}",
                    'SUBJID': subjid,
                    'EGSEQ': seq,
                    'VISITNUM': visit['VISITNUM'],
                    'VISIT': visit['VISIT'],
                    'EGDTC': visit['VISITDT'],
                    'EPOCH': visit['EPOCH'],
                    'EGHR': random.randint(60, 100),
                    'EGQTC': random.randint(350, 450),
                    'EGPR': random.randint(120, 200),
                    'EGQRS': random.randint(80, 120),
                    'EGEVAL': random.choices(['NORMAL', 'ABNORMAL NCS', 'ABNORMAL CS'], weights=[80, 15, 5])[0],
                }
                
                # Add CDASH mandatory variables
                row["SITEID"] = self.subject_timelines[subjid]["SITE"]
                row["VISDAT"] = row.get("EGDTC")
                row["EGDAT"] = row.get("EGDTC")
                row["EGTIM"] = self._rand_time_hhmm()
                row["EGTPT"] = "SUPINE"
                row["EGPERF"] = "Y"
                row["EGTEST"] = "12-LEAD ECG"
                row["EGORRES"] = row.get("EGEVAL")
                row["EGORRESU"] = None
                row["EGCLSIG"] = "Y" if (row.get("EGEVAL") == "ABNORMAL CS") else "N"
                
                data.append(row)
                seq += 1
        
        return pd.DataFrame(data)
    
    def _generate_subject_visits(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        SV (Subject Visits) - CDASH-style: one record per subject visit instance.
        Mandatory-ish identifiers: STUDYID, DOMAIN, USUBJID, SUBJID, SITEID, VISIT, VISITNUM, VISDAT
        """
        data = []
        for subjid in self.subject_timelines:
            for v in self._visit_rows(subjid):
                row = {
                    "STUDYID": self._studyid(),
                    "DOMAIN": "SV",
                    "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid,
                    "SITEID": self._siteid(subjid),
                    "VISITNUM": v.get("VISITNUM"),
                    "VISIT": v.get("VISIT"),
                    "VISITDY": v.get("VISITDY"),
                    "VISDAT": v.get("VISITDT"),
                    "SVSTDTC": v.get("VISITDT"),     # keep date duplicated for compatibility
                    "SVSTTIM": self._rand_time_hhmm(),
                    "EPOCH": v.get("EPOCH"),
                    "PLANDT": v.get("PLANDT"),
                }
                data.append(row)
        df = pd.DataFrame(data)
        return df
    
    def _generate_disposition(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        DS (Disposition) - CDASH: key milestones (enrolled/randomized/completed/discontinued).
        """
        data = []
        for subjid, tl in self.subject_timelines.items():
            basedt = self._subject_basedt(subjid)
            eosdt = self._subject_eosdt(subjid)

            # Enrollment
            data.append({
                "STUDYID": self._studyid(), "DOMAIN": "DS", "USUBJID": self._usubjid(subjid),
                "SUBJID": subjid, "SITEID": self._siteid(subjid),
                "DSSEQ": 1,
                "DSCAT": "DISPOSITION EVENT",
                "DSSCAT": "ENROLLMENT",
                "DSDECOD": "ENROLLED",
                "DSSTDAT": tl.get("ENRLDT"),
                "DSSTTIM": self._rand_time_hhmm(),
            })

            seq = 2

            # Randomized (if present)
            if tl.get("RANDDT"):
                data.append({
                    "STUDYID": self._studyid(), "DOMAIN": "DS", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "DSSEQ": seq,
                    "DSCAT": "DISPOSITION EVENT",
                    "DSSCAT": "TREATMENT",
                    "DSDECOD": "RANDOMIZED",
                    "DSSTDAT": tl.get("RANDDT"),
                    "DSSTTIM": self._rand_time_hhmm(),
                })
                seq += 1

            # Completion / Discontinuation
            if tl.get("DISCONT") == "Y" and tl.get("DISCDT"):
                data.append({
                    "STUDYID": self._studyid(), "DOMAIN": "DS", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "DSSEQ": seq,
                    "DSCAT": "DISPOSITION EVENT",
                    "DSSCAT": "STUDY PARTICIPATION",
                    "DSDECOD": "DISCONTINUED",
                    "DSSTDAT": tl.get("DISCDT"),
                    "DSSTTIM": self._rand_time_hhmm(),
                    "DSREAS": random.choice(["WITHDREW CONSENT", "ADVERSE EVENT", "LOST TO FOLLOW-UP", "PHYSICIAN DECISION", "OTHER"]),
                })
            else:
                data.append({
                    "STUDYID": self._studyid(), "DOMAIN": "DS", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "DSSEQ": seq,
                    "DSCAT": "DISPOSITION EVENT",
                    "DSSCAT": "STUDY PARTICIPATION",
                    "DSDECOD": "COMPLETED",
                    "DSSTDAT": self._ymd(eosdt),
                    "DSSTTIM": self._rand_time_hhmm(),
                })

        return pd.DataFrame(data)
    
    def _generate_inclusion_exclusion(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        IE (Inclusion/Exclusion) - CDASH: one record per criterion.
        Minimal: IETESTCD/IETEST, IEORRES, IEYN, IEDAT
        """
        data = []
        criteria = [
            ("INC01", "Age meets eligibility"),
            ("INC02", "Confirmed diagnosis per protocol"),
            ("EXC01", "Prohibited medication use"),
            ("EXC02", "Significant comorbidity exclusion"),
        ]
        for subjid in self.subject_timelines:
            v = self._pick_visit(subjid, allow_unscheduled=False)
            iedat = (v.get("VISITDT") if v else self.subject_timelines[subjid]["BASEDT"])
            seq = 1
            for testcd, test in criteria:
                passed = "Y" if random.random() < 0.92 else "N"
                row = {
                    "STUDYID": self._studyid(), "DOMAIN": "IE", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "IESEQ": seq,
                    "IETESTCD": testcd,
                    "IETEST": test,
                    "IECAT": "INCLUSION/EXCLUSION",
                    "IEORRES": "MET" if passed == "Y" else "NOT MET",
                    "IEYN": passed,
                    "IEDAT": iedat,
                    "IETIM": self._rand_time_hhmm(),
                    "VISIT": v.get("VISIT") if v else "Screening",
                    "VISITNUM": v.get("VISITNUM") if v else 0,
                }
                data.append(row)
                seq += 1
        return pd.DataFrame(data)
    
    def _generate_exposure(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        EX (Exposure) - CDASH dosing administration.
        Minimal: EXTRT, EXDOSE, EXDOSU, EXROUTE, EXFREQ, EXSTDAT/EXSTTIM
        """
        data = []
        trt = self.protocol.get("investigational_product", "IP-001")
        for subjid in self.subject_timelines:
            visits = [v for v in self._visit_rows(subjid) if v.get("EPOCH") in ["TREATMENT", "BASELINE"]]
            if not visits:
                continue
            seq = 1
            for v in visits:
                # 80% of visits have a dose record
                if random.random() > 0.80:
                    continue
                row = {
                    "STUDYID": self._studyid(), "DOMAIN": "EX", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "EXSEQ": seq,
                    "EXTRT": trt,
                    "EXDOSE": random.choice([50, 100, 200]),
                    "EXDOSU": "mg",
                    "EXROUTE": random.choice(["ORAL", "IV"]),
                    "EXFREQ": random.choice(["QD", "BID"]),
                    "EXSTDAT": v.get("VISITDT"),
                    "EXSTTIM": self._rand_time_hhmm(),
                    "VISIT": v.get("VISIT"),
                    "VISITNUM": v.get("VISITNUM"),
                    "EPOCH": v.get("EPOCH"),
                    "EXADJ": "N",
                }
                data.append(row)
                seq += 1
                if num_records and seq > num_records:
                    break
        return pd.DataFrame(data)
    
    def _generate_physical_exam(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        PE (Physical Exam) - CDASH.
        Minimal: PETESTCD/PETEST, PEORRES, PEDAT, VISIT
        """
        data = []
        items = [
            ("GEN", "General appearance"),
            ("HEENT", "HEENT"),
            ("RESP", "Respiratory"),
            ("CARD", "Cardiovascular"),
            ("ABD", "Abdomen"),
        ]
        for subjid in self.subject_timelines:
            visits = self._visit_rows(subjid)
            seq = 1
            for v in visits:
                # not every visit has PE
                if random.random() > 0.60:
                    continue
                for testcd, test in items:
                    row = {
                        "STUDYID": self._studyid(), "DOMAIN": "PE", "USUBJID": self._usubjid(subjid),
                        "SUBJID": subjid, "SITEID": self._siteid(subjid),
                        "PESEQ": seq,
                        "PETESTCD": testcd,
                        "PETEST": test,
                        "PEORRES": random.choice(["NORMAL", "ABNORMAL"]),
                        "PEDAT": v.get("VISITDT"),
                        "PETIM": self._rand_time_hhmm(),
                        "VISIT": v.get("VISIT"),
                        "VISITNUM": v.get("VISITNUM"),
                        "EPOCH": v.get("EPOCH"),
                    }
                    data.append(row)
                    seq += 1
                    if num_records and seq > num_records:
                        break
                if num_records and seq > num_records:
                    break
        return pd.DataFrame(data)
    
    def _generate_procedures(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        PR (Procedures) - CDASH.
        Minimal: PRTRT, PRSTDAT/PRSTTIM, VISIT
        """
        data = []
        procedures = ["Chest X-ray", "CT Scan", "Blood Draw", "Pulse Oximetry", "IV Cannulation"]
        for subjid in self.subject_timelines:
            visits = self._visit_rows(subjid)
            seq = 1
            for v in visits:
                if random.random() > 0.35:
                    continue
                row = {
                    "STUDYID": self._studyid(), "DOMAIN": "PR", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "PRSEQ": seq,
                    "PRCAT": "PROCEDURE",
                    "PRTRT": random.choice(procedures),
                    "PRSTDAT": v.get("VISITDT"),
                    "PRSTTIM": self._rand_time_hhmm(),
                    "VISIT": v.get("VISIT"),
                    "VISITNUM": v.get("VISITNUM"),
                    "EPOCH": v.get("EPOCH"),
                }
                data.append(row)
                seq += 1
                if num_records and seq > num_records:
                    break
        return pd.DataFrame(data)
    
    def _generate_questionnaires(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        QS (Questionnaires) - CDASH.
        Minimal: QSCAT, QSTESTCD/QSTEST, QSORRES, QSDAT, VISIT
        """
        data = []
        qs = [
            ("SYMPTOM", "DYSPN", "Dyspnea severity (0-10)"),
            ("SYMPTOM", "COUGH", "Cough severity (0-10)"),
            ("SYMPTOM", "FATIG", "Fatigue severity (0-10)"),
        ]
        for subjid in self.subject_timelines:
            visits = self._visit_rows(subjid)
            seq = 1
            for v in visits:
                if random.random() > 0.70:
                    continue
                for cat, testcd, test in qs:
                    row = {
                        "STUDYID": self._studyid(), "DOMAIN": "QS", "USUBJID": self._usubjid(subjid),
                        "SUBJID": subjid, "SITEID": self._siteid(subjid),
                        "QSSEQ": seq,
                        "QSCAT": cat,
                        "QSTESTCD": testcd,
                        "QSTEST": test,
                        "QSORRES": str(random.randint(0, 10)),
                        "QSDAT": v.get("VISITDT"),
                        "QSTIM": self._rand_time_hhmm(),
                        "VISIT": v.get("VISIT"),
                        "VISITNUM": v.get("VISITNUM"),
                        "EPOCH": v.get("EPOCH"),
                    }
                    data.append(row)
                    seq += 1
                    if num_records and seq > num_records:
                        break
                if num_records and seq > num_records:
                    break
        return pd.DataFrame(data)
    
    def _generate_protocol_deviations(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        DV (Protocol Deviations) - common EDC.
        Minimal: DVTERM, DVDAT, VISIT
        """
        data = []
        terms = ["Visit outside window", "Missed assessment", "Prohibited medication", "Incorrect dose administered"]
        for subjid in self.subject_timelines:
            # low frequency deviations
            if random.random() > 0.18:
                continue
            v = self._pick_visit(subjid, allow_unscheduled=True)
            dvdat = v.get("VISITDT") if v else self.subject_timelines[subjid]["BASEDT"]
            row = {
                "STUDYID": self._studyid(), "DOMAIN": "DV", "USUBJID": self._usubjid(subjid),
                "SUBJID": subjid, "SITEID": self._siteid(subjid),
                "DVSEQ": 1,
                "DVTERM": random.choice(terms),
                "DVCAT": "PROTOCOL DEVIATION",
                "DVSEV": random.choice(["MINOR", "MAJOR"]),
                "DVDAT": dvdat,
                "DVTIM": self._rand_time_hhmm(),
                "VISIT": v.get("VISIT") if v else None,
                "VISITNUM": v.get("VISITNUM") if v else None,
            }
            data.append(row)
        return pd.DataFrame(data)
    
    def _generate_drug_accountability(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        DA (Drug Accountability) - minimal EDC.
        (If your study doesn't use DA, you can keep it empty; but you asked to include all domains.)
        """
        data = []
        for subjid in self.subject_timelines:
            # only for treated subjects (approx)
            if random.random() > 0.70:
                continue
            v = self._pick_visit(subjid, allow_unscheduled=False)
            dadat = v.get("VISITDT") if v else self.subject_timelines[subjid]["BASEDT"]
            disp = random.choice([30, 60, 90])
            ret = random.randint(0, disp)
            row = {
                "STUDYID": self._studyid(), "DOMAIN": "DA", "USUBJID": self._usubjid(subjid),
                "SUBJID": subjid, "SITEID": self._siteid(subjid),
                "DASEQ": 1,
                "DADAT": dadat,
                "DATIM": self._rand_time_hhmm(),
                "DAITEM": self.protocol.get("investigational_product", "IP-001"),
                "DADISP": disp,
                "DARET": ret,
                "DADIF": disp - ret,
                "VISIT": v.get("VISIT") if v else None,
                "VISITNUM": v.get("VISITNUM") if v else None,
            }
            data.append(row)
        return pd.DataFrame(data)
    
    def _generate_subject_characteristics(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        SC (Subject Characteristics) - CDASH/EDC often used for baseline characteristics.
        Minimal: SCTESTCD/SCTEST, SCORRES, SCDAT
        """
        data = []
        tests = [
            ("SMOKE", "Smoking status", ["NEVER", "FORMER", "CURRENT"]),
            ("PREG", "Pregnancy status", ["NEGATIVE", "POSITIVE", "NOT APPLICABLE"]),
        ]
        for subjid, tl in self.subject_timelines.items():
            basedt = tl.get("BASEDT")
            seq = 1
            for testcd, test, vals in tests:
                # pregnancy only relevant for females
                if testcd == "PREG" and tl.get("SEX") != "F":
                    continue
                row = {
                    "STUDYID": self._studyid(), "DOMAIN": "SC", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "SCSEQ": seq,
                    "SCCAT": "SUBJECT CHARACTERISTICS",
                    "SCTESTCD": testcd,
                    "SCTEST": test,
                    "SCORRES": random.choice(vals),
                    "SCDAT": basedt,
                    "SCTIM": self._rand_time_hhmm(),
                }
                data.append(row)
                seq += 1
        return pd.DataFrame(data)
    
    def _generate_findings_about(self, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        FA (Findings About) - used to attach supplemental finding facts.
        Minimal: FATESTCD/FATEST, FAORRES, FADAT, link to a parent record.
        Here we link to AE occasionally.
        """
        data = []
        facts = [
            ("AESERCRIT", "Seriousness criteria met", ["NONE", "HOSPITALIZATION", "LIFE THREATENING", "MEDICALLY IMPORTANT"]),
            ("AESEVER", "Investigator severity rationale", ["EXPECTED", "UNEXPECTED"]),
        ]
        for subjid in self.subject_timelines:
            # low frequency
            if random.random() > 0.25:
                continue
            v = self._pick_visit(subjid, allow_unscheduled=True)
            fadat = v.get("VISITDT") if v else self.subject_timelines[subjid]["BASEDT"]
            seq = 1
            for testcd, test, vals in facts:
                row = {
                    "STUDYID": self._studyid(), "DOMAIN": "FA", "USUBJID": self._usubjid(subjid),
                    "SUBJID": subjid, "SITEID": self._siteid(subjid),
                    "FASEQ": seq,
                    "FACAT": "FINDINGS ABOUT",
                    "FATESTCD": testcd,
                    "FATEST": test,
                    "FAORRES": random.choice(vals),
                    "FADAT": fadat,
                    "FATIM": self._rand_time_hhmm(),
                    # Link placeholders (would link to parent domain record in real SDTM)
                    "FALNKGRP": "AE",
                    "FALNKID": None,
                }
                data.append(row)
                seq += 1
                if num_records and seq > num_records:
                    break
        return pd.DataFrame(data)
    
    _GENERIC_IDENTIFIER_COLUMNS = frozenset({'STUDYID', 'DOMAIN', 'USUBJID', 'SUBJID'})
    
    def _chatgpt_fill_column_values(
        self, variable_name: str, label: str, datatype: str, num_values: int,
        dataset_name: str, length: Optional[int] = None
    ) -> Optional[List[Any]]:
        """Ask ChatGPT to generate exactly num_values realistic values for one column. Returns list or None."""
        if not self.use_chatgpt or num_values <= 0:
            return None
        dtype = (datatype or 'text').lower()
        type_instruction = "short text/code (e.g. codes, categories, short phrases)"
        if dtype in ('integer', 'int'):
            type_instruction = "integers (numbers only; use null for missing)"
        elif dtype in ('float', 'number'):
            type_instruction = "decimals (numbers only; use null for missing)"
        elif dtype in ('date', 'datetime') or 'date' in dtype:
            type_instruction = "dates in YYYY-MM-DD format only"
        elif dtype == 'time':
            type_instruction = "times in HH:MM format only"
        elif dtype == 'boolean':
            type_instruction = "only Y or N"
        prompt = f"""You are a clinical trial data expert. Generate exactly {num_values} realistic values for one column of an SDTM-style dataset.

Dataset domain: {dataset_name}
Variable name: {variable_name}
Variable label: {label}
Data type: {dtype}
Instruction: each value must be {type_instruction}. Return ONLY a JSON array of exactly {num_values} values, one per row. No explanation. Example: ["val1", "val2", ...] or [1, 2, null, ...] for numbers."""
        out = self._use_chatgpt(prompt, max_tokens=4000, timeout=90)
        if not out:
            return None
        try:
            out = out.replace("```json", "").replace("```", "").strip()
            values = json.loads(out)
            if not isinstance(values, list):
                return None
            while len(values) < num_values:
                values.append(None if dtype in ('integer', 'int', 'float', 'number') else '')
            return values[:num_values]
        except Exception as e:
            logger.warning(f"ChatGPT column values parse failed for {variable_name}: {e}")
            return None
    
    def _generate_generic_dataset(self, dataset_name: str, num_subjects: int, num_records: Optional[int] = None) -> pd.DataFrame:
        """
        Generic generation for protocol-derived or unknown datasets.
        Variable metadata fallback order: (1) catalog (N/A for unknown domains),
        (2) CDASH IG, (3) user-provided variables (questionnaire). If not in catalog,
        search CDASH; if not there, use user-provided. Builds columns from that metadata
        when available; otherwise returns minimal STUDYID, DOMAIN, USUBJID, SUBJID.
        When use_chatgpt is True, every non-identifier column is filled via ChatGPT (one call per column).
        """
        data = []
        vars_meta = self._get_variable_metadata_from_protocol(dataset_name)
        subject_ids = list(self.subject_timelines.keys())
        if not subject_ids:
            try:
                n = max(1, int(num_subjects)) if num_subjects is not None else 100
            except (TypeError, ValueError):
                n = 100
            subject_ids = [str(i + 1) for i in range(n)]
        n = num_records if num_records is not None else len(subject_ids)
        subject_ids = subject_ids[:n]
        study_id = self.protocol.get('protocol_number', 'STUDY-001')
        for subjid in subject_ids:
            row = {
                'STUDYID': study_id,
                'DOMAIN': dataset_name,
                'USUBJID': f"{study_id}.{subjid}",
                'SUBJID': subjid,
            }
            timeline = self.subject_timelines.get(subjid, {})
            base_date = None
            if timeline.get('BASEDT'):
                try:
                    base_date = datetime.strptime(timeline['BASEDT'], '%Y-%m-%d')
                except Exception:
                    base_date = self.study_start_date
            else:
                base_date = self.study_start_date
            if vars_meta:
                for v in vars_meta:
                    name = (v.get('name') or '').strip()
                    if not name or name in row:
                        continue
                    if name in self._GENERIC_IDENTIFIER_COLUMNS:
                        continue
                    dtype = (v.get('datatype') or 'text').lower()
                    is_date = v.get('is_date') or dtype in ('date', 'datetime')
                    is_time = v.get('is_time') or dtype == 'time'
                    if dtype in ('integer', 'int'):
                        row[name] = random.randint(0, 100) if random.random() > 0.1 else np.nan
                    elif dtype in ('float', 'number'):
                        row[name] = round(random.uniform(0, 100), 2) if random.random() > 0.1 else np.nan
                    elif is_date or dtype in ('date', 'datetime'):
                        row[name] = (base_date + timedelta(days=random.randint(0, 90))).strftime('%Y-%m-%d')
                    elif is_time or dtype == 'time':
                        row[name] = self._rand_time_hhmm()
                    elif dtype == 'boolean':
                        row[name] = random.choice(['Y', 'N'])
                    else:
                        row[name] = ''
            data.append(row)
        if data and vars_meta and self.use_chatgpt:
            n_rows = len(data)
            for v in vars_meta:
                name = (v.get('name') or '').strip()
                if not name or name in self._GENERIC_IDENTIFIER_COLUMNS:
                    continue
                label = (v.get('label') or name).strip()[:256]
                dtype = (v.get('datatype') or 'text').lower()
                length = v.get('length')
                values = self._chatgpt_fill_column_values(
                    variable_name=name, label=label, datatype=dtype, num_values=n_rows,
                    dataset_name=dataset_name, length=length,
                )
                if values is not None and len(values) >= n_rows:
                    for i, row in enumerate(data):
                        val = values[i] if i < len(values) else None
                        if val is None and dtype in ('integer', 'int', 'float', 'number'):
                            row[name] = np.nan
                        else:
                            row[name] = val if val is not None else ''
        return pd.DataFrame(data)
    
    def _get_ae_terms(self) -> List[str]:
        """Get realistic AE terms using Ollama or fallback."""
        if self.use_ollama:
            indication = self.protocol.get('indication', 'cancer')
            prompt = f"""Generate a JSON object with a list of 20 common adverse events for {indication} patients receiving treatment.

Return ONLY valid JSON in this format:
{{"terms": ["Nausea", "Fatigue", "Headache", ...]}}

Adverse events for {indication}:"""
            
            result = self._use_ollama(prompt)
            if result:
                try:
                    # Clean up response
                    result = result.replace('```json', '').replace('```', '').strip()
                    data = json.loads(result)
                    if isinstance(data, dict) and 'terms' in data:
                        terms = [t.strip() for t in data['terms'] if t.strip()]
                        if len(terms) >= 10:
                            return terms[:20]
                except:
                    pass
        
        # Fallback
        return [
            'Nausea', 'Fatigue', 'Headache', 'Diarrhea', 'Vomiting',
            'Dizziness', 'Rash', 'Constipation', 'Fever', 'Cough',
            'Dyspnea', 'Anemia', 'Thrombocytopenia', 'Neutropenia',
            'Peripheral Neuropathy', 'Mucositis', 'Alopecia'
        ]
    
    def _get_common_medications(self) -> List[str]:
        """Get common medications using Ollama or fallback."""
        if self.use_ollama:
            indication = self.protocol.get('indication', 'general')
            prompt = f"""Generate a JSON object with a list of 15 common concomitant medications for {indication} patients.

Return ONLY valid JSON in this format:
{{"medications": ["Aspirin", "Metformin", ...]}}

Medications for {indication}:"""
            
            result = self._use_ollama(prompt)
            if result:
                try:
                    result = result.replace('```json', '').replace('```', '').strip()
                    data = json.loads(result)
                    if isinstance(data, dict) and 'medications' in data:
                        meds = [m.strip() for m in data['medications'] if m.strip()]
                        if len(meds) >= 10:
                            return meds[:15]
                except:
                    pass
        
        # Fallback
        return [
            'Aspirin', 'Metformin', 'Lisinopril', 'Atorvastatin', 'Omeprazole',
            'Levothyroxine', 'Metoprolol', 'Amlodipine', 'Gabapentin',
            'Losartan', 'Albuterol', 'Prednisone', 'Ibuprofen'
        ]
    
    def _get_medical_history_terms(self) -> List[str]:
        """Get medical history terms."""
        if self.use_ollama:
            prompt = """Generate a JSON object with a list of 15 common medical history conditions.

Return ONLY valid JSON in this format:
{"conditions": ["Hypertension", "Type 2 Diabetes", ...]}

Medical conditions:"""
            
            result = self._use_ollama(prompt)
            if result:
                try:
                    result = result.replace('```json', '').replace('```', '').strip()
                    data = json.loads(result)
                    if isinstance(data, dict) and 'conditions' in data:
                        terms = [t.strip() for t in data['conditions'] if t.strip()]
                        if len(terms) >= 10:
                            return terms[:15]
                except:
                    pass
        
        # Fallback
        return [
            'Hypertension', 'Type 2 Diabetes', 'Hyperlipidemia', 'GERD',
            'Osteoarthritis', 'Asthma', 'Depression', 'Anxiety',
            'Hypothyroidism', 'Chronic Pain', 'Insomnia'
        ]
    
    def _get_tumor_locations(self) -> List[str]:
        """Get tumor locations based on indication."""
        indication = self.protocol.get('indication', 'Cancer').upper()
        
        if 'BREAST' in indication:
            return ['Left Breast', 'Right Breast', 'Axillary Lymph Node', 'Chest Wall']
        elif 'LUNG' in indication:
            return ['Right Upper Lobe', 'Right Lower Lobe', 'Left Upper Lobe', 'Left Lower Lobe', 'Mediastinum']
        elif 'COLON' in indication:
            return ['Ascending Colon', 'Transverse Colon', 'Descending Colon', 'Sigmoid Colon', 'Liver']
        else:
            return ['Primary Site', 'Lymph Node', 'Liver', 'Lung', 'Bone']
    
    def _get_variable_metadata_from_protocol(self, dataset_name: str) -> Optional[List[Dict[str, Any]]]:
        """
        Get variable metadata when not in catalog: (0) custom_datasets (user-added), (1) protocol row variable_metadata,
        (2) CDASH IG, (3) user-provided (questionnaire).
        Returns list of { name, label, datatype, length, format, is_date?, is_time? } or None.
        """
        # 0. Custom user-defined datasets (Custom dataset in UI)
        domain_key = (dataset_name or "").strip().upper()
        custom_list = getattr(self, "custom_datasets", None) or []
        for c in custom_list:
            if (c.get("code") or "").strip().upper() == domain_key:
                vars_list = c.get("variables")
                if not isinstance(vars_list, list):
                    vars_list = []
                # Normalize and validate variable names (alphanumeric + underscore, max 64 chars)
                result_vars = []
                for v in vars_list:
                    name = (v.get("name") or "").strip()
                    if not name:
                        continue
                    name = re.sub(r"[^\w]", "_", name)[:64] or "VAR"
                    result_vars.append({
                        "name": name,
                        "label": (v.get("label") or name).strip()[:256],
                        "datatype": (v.get("datatype") or "text").lower(),
                        "length": v.get("length"),
                        "format": v.get("format"),
                        "is_date": v.get("is_date"),
                        "is_time": v.get("is_time"),
                    })
                return result_vars  # Allow empty list so generic generator still creates STUDYID/DOMAIN/USUBJID/SUBJID
        # 1. Metadata-first: per-dataset variable_metadata from ChatGPT (at generation time)
        proto_name = getattr(self, "_current_protocol_dataset_name", None)
        if proto_name and (proto_name or "").strip():
            display = self.protocol.get("protocol_datasets_display") or []
            for row in display:
                if not isinstance(row, dict):
                    continue
                row_name = (row.get("protocol_name") or "").strip()
                if not row_name or (row_name or "").lower() != (proto_name or "").strip().lower():
                    continue
                vars_list = row.get("variable_metadata")
                if vars_list and isinstance(vars_list, list) and len(vars_list) > 0:
                    return vars_list
                break
        if not domain_key:
            return None
        # 2. CDASH IG (from reference/ or project root)
        cdash = self.protocol.get("_cdash_ig_variable_metadata") or {}
        vars_list = cdash.get(domain_key)
        if vars_list and isinstance(vars_list, list) and len(vars_list) > 0:
            return vars_list
        # 3. User-provided variables (questionnaire) when not in CDASH
        user_meta = self.protocol.get("variable_metadata") or {}
        vars_list = user_meta.get(domain_key)
        if vars_list and isinstance(vars_list, list) and len(vars_list) > 0:
            return vars_list
        return None

    def _load_non_edc_metadata_for_dataset(self, dataset_name: str):
        """
        Load metadata for a dataset: (1) catalog (Nonedc_forms_meta_data Excel), (2) CDASH IG,
        (3) user-provided variables (questionnaire). If not in catalog, search CDASH IG;
        if not there, use user-provided. Returns pandas DataFrame or None.
        """
        try:
            import pandas as pd
            from catalog.dataset_config import get_non_edc_source_for_dataset, get_non_edc_metadata_path
            if dataset_name not in self._non_edc_datasets_from_sources():
                pass  # still try protocol metadata below
            else:
                source_key = get_non_edc_source_for_dataset(dataset_name)
                if source_key:
                    path = get_non_edc_metadata_path(source_key)
                    if path and path.exists():
                        df = pd.read_excel(path, sheet_name=0)
                        if df is not None and not df.empty:
                            return df
            # Fallback: build DataFrame from protocol variable metadata (CDASH IG or questionnaire)
            vars_list = self._get_variable_metadata_from_protocol(dataset_name)
            if vars_list:
                rows = []
                for v in vars_list:
                    if isinstance(v, dict) and v.get("name"):
                        rows.append({
                            "Variable Name": v.get("name"),
                            "Label": v.get("label", v.get("name")),
                            "Data Type": v.get("datatype", "text"),
                            "Length": v.get("length"),
                            "Format": v.get("format"),
                        })
                if rows:
                    return pd.DataFrame(rows)
            return None
        except Exception as e:
            logger.debug("Non-EDC metadata load for %s: %s", dataset_name, e)
            return None

    def _get_lab_tests_from_non_edc_metadata(self) -> Optional[Dict[str, Dict]]:
        """
        Build lab_tests dict from CDASH_LB_Metadata.xlsx when LB is non-EDC.
        Looks for columns like LBTESTCD/Test Code, LBTEST/Name, Unit, normal range.
        """
        df = self._load_non_edc_metadata_for_dataset("LB")
        if df is None or df.empty:
            return None
        lab_tests = {}
        # Try common column names (CDASH metadata style)
        code_col = None
        name_col = None
        unit_col = None
        lo_col = None
        hi_col = None
        for c in df.columns:
            cu = (str(c) or "").upper()
            if cu in ("LBTESTCD", "TESTCD", "TEST CODE", "CODE"):
                code_col = c
            if cu in ("LBTEST", "TEST", "NAME", "TEST NAME"):
                name_col = c
            if cu in ("LBORRESU", "UNIT", "UNITS"):
                unit_col = c
            if cu in ("LBORNRLO", "NRLO", "NORMAL LOW", "LOW"):
                lo_col = c
            if cu in ("LBORNRHI", "NRHI", "NORMAL HIGH", "HIGH"):
                hi_col = c
        if not code_col and not name_col:
            return None
        for _, row in df.iterrows():
            code = row.get(code_col) if code_col is not None else None
            name = row.get(name_col) if name_col is not None else None
            if code is None or (isinstance(code, float) and (code != code)):  # NaN
                code = str(name)[:8].upper().replace(" ", "") if name else None
            if not code:
                continue
            code = str(code).strip().upper()[:16]
            _name = (str(name).strip() if name and isinstance(name, str) else "") or (str(name) if name else "")
            if not _name:
                _name = "Default Safety Lab Test"
            else:
                _name = _name[:64]
            unit = str(row.get(unit_col, "") or "").strip() if unit_col is not None else ""
            try:
                lo = float(row.get(lo_col, 0))
            except (TypeError, ValueError):
                lo = 0.0
            try:
                hi = float(row.get(hi_col, 1))
            except (TypeError, ValueError):
                hi = 1.0
            if hi <= lo:
                hi = lo + 1.0
            lab_tests[code] = {
                "name": _name,
                "normal_low": lo,
                "normal_high": hi,
                "unit": unit or "Unknown",
            }
        return lab_tests if lab_tests else None

    def _get_lab_tests_for_ta(self) -> Dict[str, Dict]:
        """Get lab tests: from Nonedc_forms_meta_data when LB is non-EDC, else by therapeutic area."""
        if "LB" in self._non_edc_datasets_from_sources():
            from_clob = self._get_lab_tests_from_non_edc_metadata()
            if from_clob:
                return from_clob
        if self.ta == 'Oncology':
            return {
                'HGB': {'name': 'Hemoglobin', 'normal_low': 12.0, 'normal_high': 16.0, 'unit': 'g/dL'},
                'WBC': {'name': 'White Blood Cells', 'normal_low': 4.0, 'normal_high': 11.0, 'unit': '10^9/L'},
                'PLT': {'name': 'Platelets', 'normal_low': 150, 'normal_high': 400, 'unit': '10^9/L'},
                'CREAT': {'name': 'Creatinine', 'normal_low': 0.6, 'normal_high': 1.2, 'unit': 'mg/dL'},
                'ALT': {'name': 'ALT', 'normal_low': 7, 'normal_high': 56, 'unit': 'U/L'},
                'AST': {'name': 'AST', 'normal_low': 10, 'normal_high': 40, 'unit': 'U/L'},
                'BILI': {'name': 'Bilirubin', 'normal_low': 0.1, 'normal_high': 1.2, 'unit': 'mg/dL'},
            }
        elif self.ta == 'Cardiology':
            return {
                'CHOL': {'name': 'Total Cholesterol', 'normal_low': 125, 'normal_high': 200, 'unit': 'mg/dL'},
                'LDL': {'name': 'LDL Cholesterol', 'normal_low': 0, 'normal_high': 100, 'unit': 'mg/dL'},
                'HDL': {'name': 'HDL Cholesterol', 'normal_low': 40, 'normal_high': 60, 'unit': 'mg/dL'},
                'TRIG': {'name': 'Triglycerides', 'normal_low': 0, 'normal_high': 150, 'unit': 'mg/dL'},
                'BNP': {'name': 'BNP', 'normal_low': 0, 'normal_high': 100, 'unit': 'pg/mL'},
                'TROPI': {'name': 'Troponin I', 'normal_low': 0, 'normal_high': 0.04, 'unit': 'ng/mL'},
            }
        elif self.ta == 'Infectious Diseases':
            return {
                'WBC': {'name': 'White Blood Cells', 'normal_low': 4.0, 'normal_high': 11.0, 'unit': '10^9/L'},
                'CRP': {'name': 'C-Reactive Protein', 'normal_low': 0, 'normal_high': 10, 'unit': 'mg/L'},
                'ESR': {'name': 'ESR', 'normal_low': 0, 'normal_high': 20, 'unit': 'mm/hr'},
                'CREAT': {'name': 'Creatinine', 'normal_low': 0.6, 'normal_high': 1.2, 'unit': 'mg/dL'},
                'ALT': {'name': 'ALT', 'normal_low': 7, 'normal_high': 56, 'unit': 'U/L'},
                'VLOAD': {'name': 'Viral Load', 'normal_low': 0, 'normal_high': 20, 'unit': 'copies/mL'},
            }
        else:
            return {
                'WBC': {'name': 'White Blood Cells', 'normal_low': 4.0, 'normal_high': 11.0, 'unit': '10^9/L'},
                'CREAT': {'name': 'Creatinine', 'normal_low': 0.6, 'normal_high': 1.2, 'unit': 'mg/dL'},
                'ALT': {'name': 'ALT', 'normal_low': 7, 'normal_high': 56, 'unit': 'U/L'},
                'AST': {'name': 'AST', 'normal_low': 10, 'normal_high': 40, 'unit': 'U/L'},
            }


# Import domain generators, data utils, and validation from modules
# These methods are defined in separate files for better organization
from . import domain_generators
from . import data_utils  
from . import validation

# Attach methods to the class dynamically
for name in dir(domain_generators):
    if name.startswith('_generate_'):
        setattr(ClinicalDataGenerator, name, getattr(domain_generators, name))

for name in dir(data_utils):
    if name.startswith('_get_'):
        setattr(ClinicalDataGenerator, name, getattr(data_utils, name))

ClinicalDataGenerator._validate_data_quality = validation._validate_data_quality

# Add helper method for metadata (attach to class)
def get_dataset_collection_source(self, dataset: str) -> str:
    """Get collection source for a dataset (EDC or NON_EDC)."""
    non_edc_datasets = self._non_edc_datasets_from_sources()
    if dataset in non_edc_datasets:
        return "NON_EDC"
    return "EDC"

ClinicalDataGenerator.get_dataset_collection_source = get_dataset_collection_source
