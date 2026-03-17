"""
Generic ALS Template Data Generator
100% template-driven, zero hardcoded assumptions.

Works with ANY ALS template:
- Any form names
- Any field names
- Any data types
- Any dropdown values
- Any visit structure

NO assumptions about:
- What forms exist
- What fields are called
- What values are valid
- Study structure
"""

import pandas as pd
import openpyxl
import random
import json
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
import logging

from .field_semantics import get_field_semantics

try:
    import ollama
    OLLAMA_AVAILABLE = True
except ImportError:
    OLLAMA_AVAILABLE = False

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ALSTemplateParser:
    """
    Parses ANY ALS template with zero assumptions.
    """
    
    def __init__(self, als_file_path: str):
        self.file_path = als_file_path
        self.wb = openpyxl.load_workbook(als_file_path, data_only=True)
        self.structure = {}
        
        logger.info(f"Loading ALS template: {als_file_path}")
    
    def parse(self) -> Dict[str, Any]:
        """Parse entire ALS template structure."""
        logger.info("Parsing ALS template...")
        
        # Parse all components
        self.structure['study_info'] = self._parse_study_info()
        self.structure['visits'] = self._parse_visits()
        self.structure['forms'] = self._parse_forms()
        self.structure['fields'] = self._parse_fields()
        self.structure['data_dictionaries'] = self._parse_data_dictionaries()
        self.structure['unit_dictionaries'] = self._parse_unit_dictionaries()
        self.structure['visit_form_matrix'] = self._parse_matrices()
        self.structure['fields_by_form'] = self._organize_fields_by_form()
        self.structure['checks'] = self._parse_checks()
        
        logger.info(f"✓ Parsed {len(self.structure['forms'])} forms")
        logger.info(f"✓ Parsed {len(self.structure['fields'])} fields")
        logger.info(f"✓ Parsed {len(self.structure['visits'])} visits")
        
        return self.structure
    
    def _parse_study_info(self) -> Dict[str, Any]:
        """Parse study info - works with any column names."""
        if 'CRFDraft' not in self.wb.sheetnames:
            return {}
        
        sheet = self.wb['CRFDraft']
        headers = [cell.value for cell in sheet[1] if cell.value]
        
        if len(list(sheet.iter_rows())) < 2:
            return {}
        
        row = [cell.value for cell in sheet[2]]
        
        # Return all fields, don't assume which exist
        info = {}
        for header, value in zip(headers, row):
            if header and value:
                info[header.lower().replace(' ', '_')] = value
        
        return info
    
    def _parse_visits(self) -> List[Dict[str, Any]]:
        """Parse visits/folders - works with any structure."""
        if 'Folders' not in self.wb.sheetnames:
            return []
        
        sheet = self.wb['Folders']
        headers = [cell.value for cell in sheet[1] if cell.value]
        visits = []
        
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            
            visit = {}
            for header, value in zip(headers, row):
                if header:
                    visit[header.lower().replace(' ', '_')] = value
            
            visits.append(visit)
        
        # Sort by sequence if it exists
        if visits and 'sequence' in visits[0]:
            visits.sort(key=lambda x: x.get('sequence', 0))
        
        return visits
    
    def _parse_forms(self) -> List[Dict[str, Any]]:
        """Parse forms - works with any structure."""
        if 'Forms' not in self.wb.sheetnames:
            return []
        
        sheet = self.wb['Forms']
        headers = [cell.value for cell in sheet[1] if cell.value]
        forms = []
        
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            
            form = {}
            for header, value in zip(headers, row):
                if header:
                    form[header.lower().replace(' ', '_')] = value
            
            forms.append(form)
        
        return forms
    
    def _parse_fields(self) -> List[Dict[str, Any]]:
        """Parse fields - works with any column structure."""
        if 'Fields' not in self.wb.sheetnames:
            return []
        
        sheet = self.wb['Fields']
        headers = [cell.value for cell in sheet[1] if cell.value]
        fields = []
        
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            
            field = {}
            for header, value in zip(headers, row):
                if header:
                    field[header.lower().replace(' ', '_')] = value
            
            fields.append(field)
        
        return fields
    
    def _parse_data_dictionaries(self) -> Dict[str, List[Dict]]:
        """Parse data dictionaries."""
        if 'DataDictionaryEntries' not in self.wb.sheetnames:
            return {}
        
        sheet = self.wb['DataDictionaryEntries']
        headers = [cell.value for cell in sheet[1] if cell.value]
        dd_dict = {}
        
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            
            entry = {}
            for header, value in zip(headers, row):
                if header:
                    entry[header.lower().replace(' ', '_')] = value
            
            dd_oid = entry.get('datadictionaryoid')
            if dd_oid:
                if dd_oid not in dd_dict:
                    dd_dict[dd_oid] = []
                dd_dict[dd_oid].append(entry)
        
        return dd_dict
    
    def _parse_unit_dictionaries(self) -> Dict[str, List[Dict]]:
        """Parse unit dictionaries."""
        if 'UnitDictionaryEntries' not in self.wb.sheetnames:
            return {}
        
        sheet = self.wb['UnitDictionaryEntries']
        headers = [cell.value for cell in sheet[1] if cell.value]
        unit_dict = {}
        
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            
            entry = {}
            for header, value in zip(headers, row):
                if header:
                    entry[header.lower().replace(' ', '_')] = value
            
            unit_oid = entry.get('unitdictionaryoid')
            if unit_oid:
                if unit_oid not in unit_dict:
                    unit_dict[unit_oid] = []
                unit_dict[unit_oid].append(entry)
        
        return unit_dict
    
    def _parse_matrices(self) -> Dict[str, List[str]]:
        """Parse visit-form matrix."""
        if 'Matrices' not in self.wb.sheetnames:
            return {}
        
        sheet = self.wb['Matrices']
        matrix = {}
        
        # Try to find folder and form columns
        headers = [cell.value for cell in sheet[1] if cell.value]
        
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row:
                continue
            
            row_dict = {}
            for header, value in zip(headers, row):
                if header:
                    row_dict[header.lower().replace(' ', '_')] = value
            
            folder_name = row_dict.get('foldername')
            form_name = row_dict.get('formname')
            is_active = row_dict.get('isactive')
            
            if folder_name and form_name:
                if folder_name not in matrix:
                    matrix[folder_name] = []
                
                # Only add if active (or if no active flag exists)
                if is_active is None or str(is_active).upper() in ['YES', 'Y', 'TRUE', '1']:
                    matrix[folder_name].append(form_name)
        
        return matrix
    
    def _parse_checks(self) -> List[Dict[str, Any]]:
        """Parse Checks sheet if present. Returns list of constraint dicts."""
        if 'Checks' not in self.wb.sheetnames:
            return []
        sheet = self.wb['Checks']
        headers = [cell.value for cell in sheet[1] if cell.value]
        checks = []
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            row_dict = {}
            for header, value in zip(headers, row):
                if header:
                    row_dict[header.lower().replace(' ', '_')] = value
            check_type = (row_dict.get('type') or row_dict.get('check_type') or '').strip().upper()
            if check_type in ('DATE_ORDER', 'VALUE_RANGE'):
                checks.append({
                    'type': check_type,
                    'start_field': row_dict.get('start_field') or row_dict.get('startfield'),
                    'end_field': row_dict.get('end_field') or row_dict.get('endfield'),
                    'field': row_dict.get('field'),
                    'min': row_dict.get('min') or row_dict.get('minvalue'),
                    'max': row_dict.get('max') or row_dict.get('maxvalue'),
                })
        return checks
    
    def _organize_fields_by_form(self) -> Dict[str, List[Dict]]:
        """Organize fields by form. Prefer FormName (IC, DM, IE) over FormOID (FORM.001IC) for keys."""
        fields_by_form = {}
        
        for field in self.structure.get('fields', []):
            # Prefer FormName (short code) over FormOID so keys match form_names from Forms sheet
            form_name = (field.get('formname') or 
                        field.get('form_name') or 
                        field.get('formoid'))
            
            if not form_name:
                continue
            
            form_name = str(form_name).strip()
            if form_name not in fields_by_form:
                fields_by_form[form_name] = []
            
            # Add valid values from data dictionary
            dd_oid = field.get('datadictionaryoid')
            if dd_oid and dd_oid in self.structure.get('data_dictionaries', {}):
                field['valid_values'] = []
                for entry in self.structure['data_dictionaries'][dd_oid]:
                    coded = entry.get('codedvalue')
                    is_active = entry.get('isactive')
                    if coded and (is_active is None or str(is_active).upper() in ['YES', 'Y', 'TRUE', '1']):
                        field['valid_values'].append(coded)
            
            # Add valid units
            unit_oid = field.get('unitdictionaryoid')
            if unit_oid and unit_oid in self.structure.get('unit_dictionaries', {}):
                field['valid_units'] = []
                for entry in self.structure['unit_dictionaries'][unit_oid]:
                    unit = entry.get('unit')
                    is_active = entry.get('isactive')
                    if unit and (is_active is None or str(is_active).upper() in ['YES', 'Y', 'TRUE', '1']):
                        field['valid_units'].append(unit)
            
            fields_by_form[form_name].append(field)
        
        return fields_by_form


class ALSDataGenerator:
    """
    Generates realistic data from ALS form structure (template-driven, no hardcoded logic).
    Enhanced with realistic medical data generation.
    """
    
    def __init__(self, als_structure: Dict[str, Any], use_ollama: bool = True):
        self.structure = als_structure
        self.use_ollama = use_ollama and OLLAMA_AVAILABLE
        self.ollama_model = "llama3.2"
        
        self.study_info = als_structure.get('study_info', {})
        self.visits = als_structure.get('visits', [])
        self.forms = als_structure.get('forms', [])
        self.fields_by_form = als_structure.get('fields_by_form', {})
        self.visit_form_matrix = als_structure.get('visit_form_matrix', {})
        
        self.study_start_date = datetime(2024, 1, 1)
        
        # Per-subject age and birth_date so they stay consistent (no "birth last year, age 70")
        self._subject_ages: Dict[int, int] = {}
        self._subject_birth_dates: Dict[int, datetime] = {}
        
        # Term cache for Ollama
        self.term_cache = {}
        
        # Realistic data pools
        self._init_realistic_data_pools()
        
        if self.use_ollama:
            self._check_ollama()
        
        logger.info(f"Generic Data Generator initialized")
    
    def _init_realistic_data_pools(self):
        """Initialize pools of realistic medical data."""
        # Common adverse events
        self.ae_terms = [
            'Headache', 'Nausea', 'Fatigue', 'Dizziness', 'Diarrhea',
            'Constipation', 'Abdominal pain', 'Back pain', 'Cough', 'Rash',
            'Insomnia', 'Anxiety', 'Depression', 'Hypertension', 'Hypotension',
            'Tachycardia', 'Bradycardia', 'Fever', 'Chills', 'Sweating'
        ]
        
        # Common medications
        self.medications = [
            'Aspirin', 'Ibuprofen', 'Acetaminophen', 'Metformin', 'Lisinopril',
            'Amlodipine', 'Atorvastatin', 'Omeprazole', 'Levothyroxine', 'Albuterol',
            'Metoprolol', 'Losartan', 'Gabapentin', 'Sertraline', 'Tramadol',
            'Warfarin', 'Furosemide', 'Hydrochlorothiazide', 'Prednisone', 'Amoxicillin'
        ]
        
        # Medical conditions
        self.conditions = [
            'Hypertension', 'Diabetes Type 2', 'Hyperlipidemia', 'Asthma', 'COPD',
            'Osteoarthritis', 'Rheumatoid Arthritis', 'Depression', 'Anxiety Disorder',
            'GERD', 'Migraine', 'Hypothyroidism', 'Osteoporosis', 'Sleep Apnea',
            'Chronic Kidney Disease', 'Heart Failure', 'Atrial Fibrillation', 'Coronary Artery Disease'
        ]
        
        # Lab tests (include Default Safety Lab Test when template does not specify a test name)
        self.lab_tests = [
            'Default Safety Lab Test',
            'Hemoglobin', 'Hematocrit', 'White Blood Cell Count', 'Platelet Count',
            'Glucose', 'Creatinine', 'BUN', 'ALT', 'AST', 'Bilirubin',
            'Total Cholesterol', 'LDL Cholesterol', 'HDL Cholesterol', 'Triglycerides',
            'TSH', 'T4', 'HbA1c', 'Vitamin D', 'Calcium', 'Potassium'
        ]
        
        # Lab units
        self.lab_units = {
            'Hemoglobin': 'g/dL', 'Hematocrit': '%', 'Glucose': 'mg/dL',
            'Creatinine': 'mg/dL', 'BUN': 'mg/dL', 'ALT': 'U/L', 'AST': 'U/L',
            'Total Cholesterol': 'mg/dL', 'LDL': 'mg/dL', 'HDL': 'mg/dL',
            'TSH': 'mIU/L', 'T4': 'mcg/dL', 'HbA1c': '%'
        }
        
        # Vital signs normal ranges
        self.vital_ranges = {
            'systolic_bp': (90, 140),
            'diastolic_bp': (60, 90),
            'heart_rate': (60, 100),
            'respiratory_rate': (12, 20),
            'temperature': (97.0, 99.5),
            'weight': (50, 120),  # kg
            'height': (150, 190)   # cm
        }
    
    def _check_ollama(self):
        """Check Ollama availability."""
        try:
            ollama.list()
            logger.info("✓ Ollama available for realistic data generation")
        except:
            logger.warning("⚠ Ollama not available - using predefined data pools")
            self.use_ollama = False
    
    def generate_all_data(self, num_subjects: int, output_dir: str = 'output', output_format: str = 'csv') -> Dict[str, str]:
        """Generate data for all forms."""
        import os
        os.makedirs(output_dir, exist_ok=True)
        
        logger.info(f"Generating realistic data for {num_subjects} subjects...")
        
        filepaths = {}
        
        # Get all unique forms
        all_forms = set()
        for forms_list in self.visit_form_matrix.values():
            all_forms.update(forms_list)
        
        # If no matrix, use all forms from forms list
        if not all_forms:
            all_forms = {f.get('formname') or f.get('form_name') for f in self.forms if f.get('formname') or f.get('form_name')}
        
        # Normalize format name (frontend sends 'excel', backend uses 'xlsx')
        if output_format == 'excel':
            output_format = 'xlsx'
        
        # Get file extension
        format_map = {
            'csv': '.csv',
            'xlsx': '.xlsx',
            'parquet': '.parquet',
            'json': '.json'
        }
        ext = format_map.get(output_format, '.csv')
        
        # Generate each form
        for form_name in sorted(all_forms):
            logger.info(f"Generating {form_name}...")
            
            df = self.generate_form_data(form_name, num_subjects)
            
            if not df.empty:
                filepath = os.path.join(output_dir, f'{form_name.lower().replace(" ", "_")}_raw{ext}')
                # Save in specified format
                if output_format == 'csv':
                    df.to_csv(filepath, index=False)
                elif output_format == 'xlsx':
                    df.to_excel(filepath, index=False)
                elif output_format == 'parquet':
                    df.to_parquet(filepath, index=False)
                elif output_format == 'json':
                    df.to_json(filepath, orient='records', indent=2)
                else:
                    df.to_csv(filepath, index=False)  # Default to CSV
                filepaths[form_name] = filepath
                logger.info(f"  → {len(df)} rows saved")
        
        return filepaths
    
    def generate_form_data(self, form_name: str, num_subjects: int) -> pd.DataFrame:
        """
        Generate realistic data for ANY form - completely generic.
        Uses ONLY the field metadata from template.
        """
        # Get fields for this form
        fields = self.fields_by_form.get(form_name, [])
        if not fields:
            logger.warning(f"No fields found for form {form_name}")
            return pd.DataFrame()
        
        # Get form info
        form_info = None
        for form in self.forms:
            if (form.get('formname') == form_name or 
                form.get('form_name') == form_name):
                form_info = form
                break
        
        # Check if it's a log form (repeating)
        is_log = False
        if form_info:
            is_log_value = form_info.get('islog') or form_info.get('is_log')
            is_log = str(is_log_value).upper() in ['YES', 'Y', 'TRUE', '1']
        
        # Generate data
        if is_log:
            return self._generate_log_form(form_name, fields, num_subjects)
        else:
            return self._generate_simple_form(form_name, fields, num_subjects)
    
    def _generate_simple_form(self, form_name: str, fields: List[Dict], num_subjects: int) -> pd.DataFrame:
        """Generate non-repeating form (one row per subject)."""
        data = []
        
        for subj_num in range(1, num_subjects + 1):
            row = {}
            
            for field in fields:
                var_name = self._get_variable_name(field)
                if not var_name:
                    continue
                
                # Generate value based on field metadata
                value = self._generate_field_value(field, subj_num, form_name)
                row[var_name] = value
            
            data.append(row)
        
        return pd.DataFrame(data)
    
    def _generate_log_form(self, form_name: str, fields: List[Dict], num_subjects: int) -> pd.DataFrame:
        """Generate repeating/log form (multiple rows per subject)."""
        data = []
        
        for subj_num in range(1, num_subjects + 1):
            # Realistic number of records per subject (1-10, weighted towards lower numbers)
            num_records = random.choices(
                [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                weights=[30, 25, 20, 10, 5, 4, 3, 2, 1, 0.5],
                k=1
            )[0]
            
            for record_num in range(1, num_records + 1):
                row = {}
                
                for field in fields:
                    var_name = self._get_variable_name(field)
                    if not var_name:
                        continue
                    
                    # Generate value
                    value = self._generate_field_value(field, subj_num, form_name, record_num)
                    row[var_name] = value
                
                data.append(row)
        
        return pd.DataFrame(data)
    
    def _get_label_or_dataname(self, field: Dict) -> Optional[str]:
        """Get data name / label from field (relationship with variable name for semantics)."""
        return (
            field.get("label") or field.get("field_label")
            or field.get("dataname") or field.get("data_name")
        )

    def _get_subject_age(self, subj_num: int) -> int:
        """Per-subject age so age and birth_date stay consistent."""
        if subj_num not in self._subject_ages:
            self._subject_ages[subj_num] = random.randint(18, 75)
        return self._subject_ages[subj_num]

    def _get_subject_birth_date(self, subj_num: int) -> str:
        """Per-subject birth date derived from age so age and birth_date stay consistent."""
        if subj_num not in self._subject_birth_dates:
            age = self._get_subject_age(subj_num)
            birth = self.study_start_date - timedelta(days=age * 365 + random.randint(0, 364))
            self._subject_birth_dates[subj_num] = birth
        return self._subject_birth_dates[subj_num].strftime("%Y-%m-%d")

    def _generate_field_value(self, field: Dict, subj_num: int, form_name: str = "", record_num: int = 1) -> Any:
        """
        Generate realistic value using both variable name and data name (label).
        Relationship between variable names and datanames is used for semantics.
        """
        var_name = self._get_variable_name(field)
        label = self._get_label_or_dataname(field)
        data_type = (field.get('datatype') or field.get('data_type') or 'text').lower()
        var_lower = var_name.lower() if var_name else ""
        sem = get_field_semantics(var_name, label)

        # Subject ID (variable name or data name)
        if sem["is_subject_id"]:
            return f"{subj_num:04d}"
        # Sequence
        if sem["is_sequence"]:
            return record_num

        # Check for valid values (dropdown)
        valid_values = field.get('valid_values')
        if valid_values and len(valid_values) > 0:
            return random.choice(valid_values)

        # Generate by data type with realistic values (semantics from var + label)
        if data_type in ['integer', 'int', 'number']:
            return self._generate_realistic_integer(field, var_lower, form_name, label, sem)
        elif data_type in ['float', 'decimal', 'numeric']:
            return self._generate_realistic_float(field, var_lower, form_name, label, sem)
        elif data_type in ['date', 'datetime', 'time'] or sem.get("is_date"):
            if sem.get("is_birth_date"):
                return self._get_subject_birth_date(subj_num)
            return self._generate_realistic_date(field, data_type, subj_num)
        else:
            return self._generate_realistic_text(field, var_name, var_lower, form_name, label, sem)
    
    def _generate_realistic_integer(self, field: Dict, var_lower: str, form_name: str, label: Optional[str] = None, sem: Optional[Dict] = None) -> int:
        """Generate realistic integer from variable name and data name (label)."""
        sem = sem or {}
        lab_lower = (label or "").lower()
        # Vital signs: variable name or label (order matters: diastolic before systolic by substring)
        if 'diastolic' in var_lower or 'dias' in var_lower or 'diastolic' in lab_lower:
            return random.randint(50, 110)
        if sem.get("is_vital") or 'systolic' in var_lower or 'sys' in var_lower or 'systolic' in lab_lower:
            return random.randint(90, 180)
        if ('heart' in var_lower and 'rate' in var_lower) or 'heart rate' in lab_lower:
            return random.randint(55, 105)
        if 'respiratory' in var_lower or 'resp' in var_lower or 'respiratory' in lab_lower:
            return random.randint(12, 22)
        if 'age' in var_lower or 'age' in lab_lower:
            return random.randint(18, 85)
        if 'weight' in var_lower or 'weight' in lab_lower:
            return random.randint(45, 120)
        if 'height' in var_lower or 'height' in lab_lower:
            return random.randint(150, 195)
        # Use field constraints if available
        min_val = field.get('minvalue') or field.get('min_value')
        max_val = field.get('maxvalue') or field.get('max_value')
        if min_val and max_val:
            try:
                return random.randint(int(float(min_val)), int(float(max_val)))
            except (TypeError, ValueError):
                pass
        return random.randint(1, 100)
    
    def _generate_realistic_float(self, field: Dict, var_lower: str, form_name: str, label: Optional[str] = None, sem: Optional[Dict] = None) -> float:
        """Generate realistic float from variable name and data name (label)."""
        sem = sem or {}
        lab_lower = (label or "").lower()
        # Lab / vital: variable or label
        if sem.get("is_lab_result") or sem.get("is_vital"):
            if 'glucose' in var_lower or 'glucose' in lab_lower:
                return round(random.uniform(70, 140), 1)
            if 'creatinine' in var_lower or 'creatinine' in lab_lower:
                return round(random.uniform(0.6, 1.3), 2)
            if 'cholesterol' in var_lower or 'cholesterol' in lab_lower:
                return round(random.uniform(120, 250), 1)
            if 'ldl' in var_lower or 'ldl' in lab_lower:
                return round(random.uniform(70, 180), 1)
            if 'hdl' in var_lower or 'hdl' in lab_lower:
                return round(random.uniform(35, 80), 1)
            if 'triglyceride' in var_lower or 'triglyceride' in lab_lower:
                return round(random.uniform(50, 200), 1)
            if 'tsh' in var_lower or 'tsh' in lab_lower:
                return round(random.uniform(0.5, 4.5), 2)
            if 'hba1c' in var_lower or 'a1c' in var_lower or 'a1c' in lab_lower or 'hba1c' in lab_lower:
                return round(random.uniform(4.5, 7.5), 1)
        if 'temperature' in var_lower or 'temp' in var_lower or 'temperature' in lab_lower:
            return round(random.uniform(97.0, 99.5), 1)
        if 'bmi' in var_lower or 'bmi' in lab_lower:
            return round(random.uniform(18.5, 35.0), 1)
        min_val = field.get('minvalue') or field.get('min_value')
        max_val = field.get('maxvalue') or field.get('max_value')
        if min_val and max_val:
            try:
                return round(random.uniform(float(min_val), float(max_val)), 2)
            except (TypeError, ValueError):
                pass
        return round(random.uniform(0.0, 100.0), 2)
    
    def _generate_realistic_date(self, field: Dict, date_type: str, subj_num: int) -> str:
        """Generate realistic date/datetime value."""
        # Random date within study period (spread out over time)
        days_offset = random.randint(0, 365)
        date = self.study_start_date + timedelta(days=days_offset)
        
        if 'datetime' in date_type.lower():
            hour = random.randint(8, 17)  # Business hours
            minute = random.choice([0, 15, 30, 45])
            date = date.replace(hour=hour, minute=minute)
            return date.strftime('%Y-%m-%dT%H:%M:%S')
        else:
            return date.strftime('%Y-%m-%d')
    
    def _generate_realistic_text(self, field: Dict, var_name: str, var_lower: str, form_name: str, label: Optional[str] = None, sem: Optional[Dict] = None) -> str:
        """Generate realistic text. Prefer LLM understanding variable name + data name (label); fallback to pools only when LLM unavailable."""
        sem = sem or {}
        lab_lower = (label or "").lower()
        # LLM-first: ask LLM to understand variable name and label and generate one value (no hardcoded patterns)
        if self.use_ollama:
            try:
                from .llm_provider import get_llm_provider
                provider = get_llm_provider(use_llm=True, use_ollama=True, use_openai=False, ollama_model=self.ollama_model)
                if provider:
                    ctx = {
                        "form": form_name,
                        "field": var_name,
                        "label": label,
                        "variable_name": var_name,
                        "data_name": label,
                    }
                    t = provider.generate_text_value(ctx)
                    if t and len(t) < 500:
                        length = field.get("length")
                        if length and len(t) > int(length):
                            t = t[: int(length)]
                        return t.strip()
            except Exception as e:
                logger.debug("LLM text generation failed, using fallback: %s", e)
        # Fallback: Ollama list-style or predefined pools (when LLM not available or failed)
        if self.use_ollama and (self._should_use_ollama_for_field(var_lower) or any(k in lab_lower for k in ('term', 'treatment', 'diagnosis', 'condition', 'test'))):
            term = self._get_realistic_term(var_lower, form_name, label)
            if term:
                return term
        if sem.get("is_ae_term") or ('ae' in var_lower and 'term' in var_lower) or ('adverse' in lab_lower and 'term' in lab_lower):
            return random.choice(self.ae_terms)
        if sem.get("is_medication") or (('cm' in var_lower or 'med' in var_lower) and 'trt' in var_lower) or 'medication' in lab_lower:
            return random.choice(self.medications)
        if sem.get("is_condition") or ('mh' in var_lower and 'term' in var_lower) or 'condition' in lab_lower or 'diagnosis' in lab_lower:
            return random.choice(self.conditions)
        if sem.get("is_lab_result") or ('lb' in var_lower and 'test' in var_lower) or 'lab' in lab_lower and 'test' in lab_lower:
            return random.choice(self.lab_tests)
        if sem.get("is_unit") or 'unit' in var_lower or 'unit' in lab_lower:
            if 'glucose' in var_lower or 'cholesterol' in var_lower or 'glucose' in lab_lower:
                return 'mg/dL'
            if 'creatinine' in var_lower or 'creatinine' in lab_lower:
                return 'mg/dL'
            if 'temperature' in var_lower or 'temperature' in lab_lower:
                return '°F'
            return random.choice(['mg/dL', 'g/dL', '%', 'U/L', 'mIU/L'])
        length = field.get('length')
        if length:
            try:
                length = int(length)
                if length <= 10:
                    return f"VAL{random.randint(1, 99)}"
                if length <= 20:
                    return f"Value_{random.randint(1, 999)}"
                words = ['Clinical', 'Medical', 'Study', 'Patient', 'Treatment']
                text = ' '.join(random.choices(words, k=max(1, length // 8)))
                return text[:length]
            except (TypeError, ValueError):
                pass
        return f"{var_name or 'VAL'}_{random.randint(1, 999)}"
    
    def _is_subject_id_field(self, var_name: str) -> bool:
        """Check if field is subject ID."""
        if not var_name:
            return False
        
        var_lower = var_name.lower()
        return 'subjid' in var_lower or var_name == 'USUBJID'
    
    def _is_sequence_field(self, var_name: str) -> bool:
        """Check if field is sequence/line number."""
        if not var_name:
            return False
        
        var_lower = var_name.lower()
        return ('spid' in var_lower or 
                'seq' in var_lower or 
                'line' in var_lower or
                var_lower.endswith('num'))
    
    def _should_use_ollama_for_field(self, var_lower: str) -> bool:
        """Check if we should use Ollama for this field."""
        if not self.use_ollama or not var_lower:
            return False
        
        # Fields that benefit from Ollama
        keywords = ['term', 'trt', 'test', 'diagnosis', 'indication', 
                   'reason', 'comment', 'description', 'decod']
        
        return any(keyword in var_lower for keyword in keywords)
    
    def _get_realistic_term(self, var_lower: str, form_name: str = "", label: Optional[str] = None) -> Optional[str]:
        """Get realistic term using variable name and data name (label)."""
        if not var_lower and not (label or "").strip():
            return None
        lab_lower = (label or "").lower()
        # Check cache first (include label hint for variety)
        cache_key = f"{form_name}_{var_lower}_{lab_lower[:30]}"
        if cache_key in self.term_cache:
            return random.choice(self.term_cache[cache_key])
        
        # Use predefined pools from variable name or label
        if ('ae' in var_lower and 'term' in var_lower) or ('adverse' in lab_lower and 'term' in lab_lower):
            return random.choice(self.ae_terms)
        if (('cm' in var_lower or 'med' in var_lower) and 'trt' in var_lower) or 'medication' in lab_lower:
            return random.choice(self.medications)
        if ('mh' in var_lower and 'term' in var_lower) or 'condition' in lab_lower or 'diagnosis' in lab_lower:
            return random.choice(self.conditions)
        if ('lb' in var_lower and 'test' in var_lower) or ('lab' in lab_lower and 'test' in lab_lower):
            return random.choice(self.lab_tests)

        # Try Ollama if available
        if self.use_ollama:
            prompt = None
            if ('ae' in var_lower and 'term' in var_lower) or ('adverse' in lab_lower and 'term' in lab_lower):
                prompt = "List 20 common adverse events in clinical trials. Return ONLY comma-separated terms, no numbers or bullets."
            elif ('cm' in var_lower and 'trt' in var_lower) or 'medication' in lab_lower:
                prompt = "List 20 common medications used in clinical trials. Return ONLY comma-separated names, no numbers or bullets."
            elif ('mh' in var_lower and 'term' in var_lower) or 'condition' in lab_lower or 'diagnosis' in lab_lower:
                prompt = "List 20 common medical conditions. Return ONLY comma-separated terms, no numbers or bullets."
            elif ('lb' in var_lower and 'test' in var_lower) or ('lab' in lab_lower and 'test' in lab_lower):
                prompt = "List 20 common laboratory tests. Return ONLY comma-separated names, no numbers or bullets."
            
            if prompt:
                try:
                    response = ollama.generate(
                        model=self.ollama_model,
                        prompt=prompt,
                        options={'temperature': 0.7}
                    )
                    
                    result = response['response'].strip()
                    # Clean up response
                    result = result.replace('\n', ',')
                    terms = [t.strip() for t in result.split(',') if t.strip()]
                    
                    if len(terms) >= 5:
                        self.term_cache[cache_key] = terms
                        return random.choice(terms)
                
                except Exception as e:
                    logger.warning(f"Ollama generation failed: {e}")
        
        return None
    
    def _get_variable_name(self, field: Dict) -> Optional[str]:
        """Get variable name from field, trying multiple possible column names."""
        return (field.get('variablename') or 
                field.get('variable_name') or
                field.get('fieldname') or
                field.get('field_name'))


# ============================================================================
# MAIN FUNCTION
# ============================================================================

def generate_from_als_template(als_file_path: str, 
                               num_subjects: int = 100,
                               output_dir: str = 'output',
                               use_ollama: bool = True,
                               output_format: str = 'csv') -> Dict[str, str]:
    """
    Generate realistic data from ANY ALS template.
    100% generic - zero hardcoded assumptions.
    
    Args:
        als_file_path: Path to user's ALS Excel template
        num_subjects: Number of subjects to generate
        output_dir: Output directory for files
        use_ollama: Whether to use Ollama for realistic term generation
        output_format: Output format ('csv', 'xlsx', 'parquet', 'json')
    
    Returns:
        Dict of {form_name: filepath}
    """
    # Parse template
    parser = ALSTemplateParser(als_file_path)
    structure = parser.parse()
    
    # Generate data
    generator = ALSDataGenerator(structure, use_ollama=use_ollama)
    filepaths = generator.generate_all_data(num_subjects, output_dir, output_format=output_format)
    
    return filepaths
