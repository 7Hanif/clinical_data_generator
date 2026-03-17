"""
Domain-specific data generation functions.
These functions are attached to ClinicalDataGenerator class dynamically.
"""

import random
import pandas as pd
from datetime import datetime, timedelta
from typing import Optional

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
            num_aes = plan['value']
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
            # N rows per subject - use BASEDT or random date/visit
            for _ in range(plan['value']):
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
            # N rows per subject - sample N tests, use BASEDT or random date/visit
            visit = self._pick_visit(subjid) if visits else None
            n_tests = min(plan['value'], len(all_test_codes))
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
            num_meds = plan['value']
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

