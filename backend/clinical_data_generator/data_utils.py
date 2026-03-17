"""
Data utility functions for fetching terms and values.
These functions are attached to ClinicalDataGenerator class dynamically.
Uses ChatGPT when available for realistic clinical trial data; falls back to Ollama then static lists.
"""

import json
from typing import List, Dict, Any, Optional

def _get_ae_terms(self) -> List[str]:
    """Get realistic AE terms using ChatGPT (preferred) or Ollama or fallback."""
    indication = self.protocol.get('indication', 'cancer')
    ta = self.protocol.get('therapeutic_area', '')
    if getattr(self, 'use_chatgpt', False) and hasattr(self, '_use_chatgpt'):
        prompt = f"""You are a clinical trials data expert. Generate a list of 20 common adverse events for {indication} patients ({ta}) receiving treatment. Make them realistic for this indication. Return ONLY valid JSON: {{"terms": ["Nausea", "Fatigue", ...]}}"""
        result = self._use_chatgpt(prompt, max_tokens=800)
        if result:
            try:
                text = result.replace('```json', '').replace('```', '').strip()
                data = json.loads(text)
                if isinstance(data, dict) and data.get('terms'):
                    terms = [t.strip() for t in data['terms'] if t and str(t).strip()]
                    if len(terms) >= 8:
                        return terms[:20]
            except Exception:
                pass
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
    """Get common medications using ChatGPT (preferred) or Ollama or fallback."""
    indication = self.protocol.get('indication', 'general')
    ta = self.protocol.get('therapeutic_area', '')
    if getattr(self, 'use_chatgpt', False) and hasattr(self, '_use_chatgpt'):
        prompt = f"""You are a clinical trials data expert. Generate 15 common concomitant medications for {indication} patients ({ta}). Realistic for this indication. Return ONLY valid JSON: {{"medications": ["Aspirin", "Metformin", ...]}}"""
        result = self._use_chatgpt(prompt, max_tokens=600)
        if result:
            try:
                text = result.replace('```json', '').replace('```', '').strip()
                data = json.loads(text)
                if isinstance(data, dict) and data.get('medications'):
                    meds = [m.strip() for m in data['medications'] if m and str(m).strip()]
                    if len(meds) >= 8:
                        return meds[:15]
            except Exception:
                pass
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
    """Get medical history terms using ChatGPT (preferred) or Ollama or fallback."""
    indication = self.protocol.get('indication', '')
    if getattr(self, 'use_chatgpt', False) and hasattr(self, '_use_chatgpt'):
        prompt = f"""You are a clinical trials data expert. Generate 15 common medical history conditions relevant to {indication or 'general'} patients. Return ONLY valid JSON: {{"conditions": ["Hypertension", "Type 2 Diabetes", ...]}}"""
        result = self._use_chatgpt(prompt, max_tokens=600)
        if result:
            try:
                text = result.replace('```json', '').replace('```', '').strip()
                data = json.loads(text)
                if isinstance(data, dict) and data.get('conditions'):
                    terms = [t.strip() for t in data['conditions'] if t and str(t).strip()]
                    if len(terms) >= 8:
                        return terms[:15]
            except Exception:
                pass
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

def _get_lab_tests_for_ta(self) -> Dict[str, Dict]:
    """Get lab tests based on therapeutic area. When ChatGPT is available and protocol has LB assessments (e.g. HIV test, TB test), merge protocol-aligned tests so LB includes those by name."""
    if self.ta == 'Oncology':
        base = {
            'HGB': {'name': 'Hemoglobin', 'normal_low': 12.0, 'normal_high': 16.0, 'unit': 'g/dL'},
            'WBC': {'name': 'White Blood Cells', 'normal_low': 4.0, 'normal_high': 11.0, 'unit': '10^9/L'},
            'PLT': {'name': 'Platelets', 'normal_low': 150, 'normal_high': 400, 'unit': '10^9/L'},
            'CREAT': {'name': 'Creatinine', 'normal_low': 0.6, 'normal_high': 1.2, 'unit': 'mg/dL'},
            'ALT': {'name': 'ALT', 'normal_low': 7, 'normal_high': 56, 'unit': 'U/L'},
            'AST': {'name': 'AST', 'normal_low': 10, 'normal_high': 40, 'unit': 'U/L'},
            'BILI': {'name': 'Bilirubin', 'normal_low': 0.1, 'normal_high': 1.2, 'unit': 'mg/dL'},
        }
    elif self.ta == 'Cardiology':
        base = {
            'CHOL': {'name': 'Total Cholesterol', 'normal_low': 125, 'normal_high': 200, 'unit': 'mg/dL'},
            'LDL': {'name': 'LDL Cholesterol', 'normal_low': 0, 'normal_high': 100, 'unit': 'mg/dL'},
            'HDL': {'name': 'HDL Cholesterol', 'normal_low': 40, 'normal_high': 60, 'unit': 'mg/dL'},
            'TRIG': {'name': 'Triglycerides', 'normal_low': 0, 'normal_high': 150, 'unit': 'mg/dL'},
            'BNP': {'name': 'BNP', 'normal_low': 0, 'normal_high': 100, 'unit': 'pg/mL'},
            'TROPI': {'name': 'Troponin I', 'normal_low': 0, 'normal_high': 0.04, 'unit': 'ng/mL'},
        }
    elif self.ta == 'Infectious Diseases':
        base = {
            'WBC': {'name': 'White Blood Cells', 'normal_low': 4.0, 'normal_high': 11.0, 'unit': '10^9/L'},
            'CRP': {'name': 'C-Reactive Protein', 'normal_low': 0, 'normal_high': 10, 'unit': 'mg/L'},
            'ESR': {'name': 'ESR', 'normal_low': 0, 'normal_high': 20, 'unit': 'mm/hr'},
            'CREAT': {'name': 'Creatinine', 'normal_low': 0.6, 'normal_high': 1.2, 'unit': 'mg/dL'},
            'ALT': {'name': 'ALT', 'normal_low': 7, 'normal_high': 56, 'unit': 'U/L'},
            'VLOAD': {'name': 'Viral Load', 'normal_low': 0, 'normal_high': 20, 'unit': 'copies/mL'},
        }
    else:
        base = {
            'WBC': {'name': 'White Blood Cells', 'normal_low': 4.0, 'normal_high': 11.0, 'unit': '10^9/L'},
            'CREAT': {'name': 'Creatinine', 'normal_low': 0.6, 'normal_high': 1.2, 'unit': 'mg/dL'},
            'ALT': {'name': 'ALT', 'normal_low': 7, 'normal_high': 56, 'unit': 'U/L'},
            'AST': {'name': 'AST', 'normal_low': 10, 'normal_high': 40, 'unit': 'U/L'},
        }
    # Merge protocol-aligned lab tests: ChatGPT when available, else keyword-based so values match protocol (e.g. HIV test -> HIV results)
    # When generating one protocol assessment at a time (_current_protocol_dataset_name), use only that name so this dataset gets only matching tests (e.g. HIV test -> only HIV variables/values)
    if hasattr(self, '_get_protocol_dataset_names_for_domain'):
        current_only = getattr(self, '_current_protocol_dataset_name', None)
        protocol_lb_names = [current_only] if current_only else self._get_protocol_dataset_names_for_domain('LB')
        if protocol_lb_names:
            if getattr(self, 'use_chatgpt', False) and hasattr(self, '_get_chatgpt_lab_tests_from_protocol'):
                extra = self._get_chatgpt_lab_tests_from_protocol(protocol_lb_names)
                if extra:
                    base = {**base, **extra}
            else:
                # No ChatGPT: add tests by protocol name keywords so data reflects protocol (e.g. "HIV test" -> HIV results)
                protocol_keyword_tests = {
                    'hiv': {'HIVAB': {'name': 'HIV Antibody', 'normal_low': 0, 'normal_high': 1, 'unit': 'qual'}, 'HIVVL': {'name': 'HIV Viral Load', 'normal_low': 0, 'normal_high': 50, 'unit': 'copies/mL'}},
                    'hepatitis': {'HBSAG': {'name': 'Hepatitis B Surface Antigen', 'normal_low': 0, 'normal_high': 1, 'unit': 'qual'}, 'HCVAB': {'name': 'Hepatitis C Antibody', 'normal_low': 0, 'normal_high': 1, 'unit': 'qual'}},
                    'tb': {'IGRA': {'name': 'TB IGRA', 'normal_low': 0, 'normal_high': 0.35, 'unit': 'IU/mL'}, 'TSPT': {'name': 'Tuberculin Skin Test', 'normal_low': 0, 'normal_high': 10, 'unit': 'mm'}},
                    'serolog': {'HIVAB': {'name': 'HIV Antibody', 'normal_low': 0, 'normal_high': 1, 'unit': 'qual'}, 'HBSAG': {'name': 'HBsAg', 'normal_low': 0, 'normal_high': 1, 'unit': 'qual'}},
                }
                for proto_name in protocol_lb_names:
                    pl = (proto_name or '').replace('-', ' ').replace('_', ' ').lower()
                    matched = False
                    for kw, tests in protocol_keyword_tests.items():
                        if kw in pl:
                            if current_only:
                                base = dict(tests)  # this assessment only (e.g. HIV test -> only HIV variables/values)
                            else:
                                base = {**base, **tests}
                            matched = True
                            break
                    if not matched and 'viral' in pl and 'load' in pl:
                        if current_only:
                            base = dict(protocol_keyword_tests['hiv'])
                        else:
                            base = {**base, **protocol_keyword_tests['hiv']}
    return base