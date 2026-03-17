"""
GENERIC COMPREHENSIVE DISCREPANCY INJECTOR - ALL 12 CATEGORIES
Works with ANY domains, ANY columns - NO hardcoding!

Implements:
1. Completeness | 2. Range Checks | 3. Consistency | 4. Duplicates
5. Visit Windows | 6. Protocol Deviations | 7a. SAE | 7b. Medication
7c. Lab | 7d. IRT | 7e. ECG | 7f. Coding

Enhanced with column-specific discrepancy rules for better realism.
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import List, Optional
import random

try:
    from .taxonomy import get_message
except ImportError:
    def get_message(check_id: str, **kwargs) -> str:
        return str(check_id)

try:
    from .rules import _parse_iso, _realistic_date_format_drift
except ImportError:
    _parse_iso = _realistic_date_format_drift = None

try:
    from .column_specific import ColumnSpecificDiscrepancies
    COLUMN_SPECIFIC_AVAILABLE = True
except ImportError:
    COLUMN_SPECIFIC_AVAILABLE = False

try:
    from .tracker import DiscrepancyTracker
    TRACKER_AVAILABLE = True
except ImportError:
    TRACKER_AVAILABLE = False

class DiscrepancyInjector:
    """Comprehensive discrepancy injector for any SDTM/ALS domains and columns."""

    def __init__(self, seed=42, track_discrepancies=True):
        np.random.seed(seed)
        random.seed(seed)
        self.log = []
        self.stats = {
            'completeness': 0, 'range_checks': 0, 'consistency': 0, 'duplicates': 0,
            'visit_windows': 0, 'protocol_deviations': 0, 'sae_reconciliation': 0,
            'medication_reconciliation': 0, 'edc_lab_reconciliation': 0,
            'edc_irt_reconciliation': 0, 'edc_ecg_reconciliation': 0, 'medical_coding': 0
        }
        # Initialize tracker if available
        self.track_discrepancies = track_discrepancies and TRACKER_AVAILABLE
        if self.track_discrepancies:
            self.tracker = DiscrepancyTracker()
        else:
            self.tracker = None
        # Per-row injection log for accurate Error Summary (one entry per change)
        self.injection_log = []
    
    def detect_column_types(self, df):
        """Auto-detect column semantic types from data (dynamic for any template/SDTM/ALS)."""
        column_info = {}
        n = len(df)
        if n == 0:
            return column_info

        for col in df.columns:
            col_lower = col.lower().strip()
            info = {'name': col, 'type': 'unknown', 'role': []}
            non_null = df[col].dropna()
            n_non_null = len(non_null)
            null_pct = (n - n_non_null) / n * 100 if n else 0
            info['null_pct'] = null_pct
            info['is_mandatory'] = null_pct < 5

            # Subject ID: broad match for template/ALS (patient, subject, participant, id, usubjid, etc.) and high cardinality
            subject_like = any(kw in col_lower for kw in [
                'subj', 'usubjid', 'subject', 'patient', 'participant', 'ptid', 'pt_id', 'subject_id', 'patient_id'
            ]) or col_lower in ('id', 'subject', 'patient', 'participant')
            if subject_like and n_non_null > 0:
                uniq_ratio = non_null.nunique() / n_non_null
                if uniq_ratio > 0.3:  # relaxed so event domains with multiple rows per subject still get subject_id
                    info['type'], info['role'] = 'identifier', ['subject_id']

            # Gender
            if any(kw in col_lower for kw in ['sex', 'gender', 'gndr']):
                info['type'], info['role'] = 'categorical', ['gender']

            # Dates: by name hint and/or by parsing values (dynamic for any template)
            looks_like_date = any(kw in col_lower for kw in ['date', 'dt', 'day', 'time', '_d', 'when', 'collected'])
            if looks_like_date or info['type'] == 'unknown':
                try:
                    sample = non_null.head(20)
                    if len(sample) > 0:
                        parsed = pd.to_datetime(sample, errors='coerce')
                        if parsed.notna().sum() / len(sample) >= 0.8:
                            info['type'] = 'date'
                            if any(kw in col_lower for kw in ['start', 'onset', 'begin', 'stdt']):
                                info['role'].append('start_date')
                            elif any(kw in col_lower for kw in ['end', 'stop', 'endt', 'resolution']):
                                info['role'].append('end_date')
                            elif any(kw in col_lower for kw in ['consent', 'icf', 'enroll']):
                                info['role'].append('consent_date')
                            elif any(kw in col_lower for kw in ['birth', 'dob']):
                                info['role'].append('birth_date')
                            elif any(kw in col_lower for kw in ['death', 'deceased']):
                                info['role'].append('death_date')
                            elif any(kw in col_lower for kw in ['visit']):
                                info['role'].append('visit_date')
                            elif any(kw in col_lower for kw in ['random']):
                                info['role'].append('randomization_date')
                            elif not info['role']:
                                info['role'].append('visit_date')  # generic date
                except Exception:
                    pass

            # Numeric (from dtype or from values)
            if pd.api.types.is_numeric_dtype(df[col]):
                info['type'] = 'numeric'
                if any(kw in col_lower for kw in ['result', 'value', 'measurement', 'score', 'numeric']):
                    info['role'].append('measurement')
                elif any(kw in col_lower for kw in ['dose', 'amount']):
                    info['role'].append('dose')
                elif not info['role']:
                    info['role'].append('measurement')

            # Test / param / vital / lab
            if any(kw in col_lower for kw in ['test', 'param', 'vital', 'lab', 'assessment']):
                if info['type'] == 'unknown':
                    info['type'] = 'categorical'
                info['role'].append('test_name')

            # Status
            if any(kw in col_lower for kw in ['status', 'flag', 'ongoing', 'complete']):
                info['type'], info['role'] = 'categorical', ['status']

            # Terms / text
            if any(kw in col_lower for kw in ['term', 'name', 'description', 'text', 'verbatim', 'comment', 'response']):
                if info['type'] == 'unknown':
                    info['type'] = 'text'
                info['role'].append('term')
                if any(kw in col_lower for kw in ['ae', 'event', 'adverse']):
                    info['role'].append('ae_term')
                elif any(kw in col_lower for kw in ['cm', 'med', 'drug', 'conmed']):
                    info['role'].append('medication_term')
                elif any(kw in col_lower for kw in ['sae', 'serious']):
                    info['role'].append('sae_term')

            # Visit
            if any(kw in col_lower for kw in ['visit', 'epoch', 'phase', 'period']):
                info['role'].append('visit')

            # Medical codes, outcome, treatment, units
            if any(kw in col_lower for kw in ['code', 'dict', 'meddra', 'who', 'loinc']):
                info['role'].append('medical_code')
            if any(kw in col_lower for kw in ['outcome', 'resolution']) and 'result' not in col_lower:
                info['role'].append('outcome')
            if any(kw in col_lower for kw in ['causal', 'relation', 'related']):
                info['role'].append('causality')
            if any(kw in col_lower for kw in ['arm', 'treatment', 'trt', 'group']):
                info['role'].append('treatment')
            if any(kw in col_lower for kw in ['unit', 'uom']):
                info['role'].append('unit')

            # Fallback type from dtype (so we always have type for numeric/object)
            if info['type'] == 'unknown':
                if pd.api.types.is_numeric_dtype(df[col]):
                    info['type'] = 'numeric'
                    if 'measurement' not in info['role']:
                        info['role'].append('measurement')
                elif n_non_null > 0 and df[col].dtype == object:
                    # try once more as date
                    try:
                        parsed = pd.to_datetime(non_null.head(5), errors='coerce')
                        if parsed.notna().all():
                            info['type'] = 'date'
                            if not info['role']:
                                info['role'].append('visit_date')
                    except Exception:
                        info['type'] = 'text'

            column_info[col] = info
        return column_info
    
    def classify_domain_type(self, df, domain_name, column_info):
        """Classify domain type"""
        subj_cols = [c for c, info in column_info.items() if 'subject_id' in info['role']]
        if not subj_cols:
            return 'unknown'
        
        uniqueness = df[subj_cols[0]].nunique() / len(df)
        
        if uniqueness > 0.95:
            return 'demographics'
        elif uniqueness < 0.5:
            if any('sae_term' in info['role'] for info in column_info.values()):
                return 'sae'
            elif any('test_name' in info['role'] for info in column_info.values()):
                return 'lab_results'
            elif any('visit' in info['role'] for info in column_info.values()):
                return 'visit_based'
            return 'event_based'
        
        return 'related'
    
    def _find_paired_column(self, col_name, all_columns, pair_type):
        """Find paired column (START → END)"""
        col_lower = col_name.lower()
        
        if pair_type == 'end':
            for start_kw, end_kw in [('start', 'end'), ('stdt', 'endt'), ('begin', 'stop'), ('onset', 'resolution')]:
                if start_kw in col_lower:
                    potential_end = col_lower.replace(start_kw, end_kw)
                    for col in all_columns:
                        if col.lower() == potential_end:
                            return col
        return None
    
    # ========================================================================
    # INJECTION METHODS
    # ========================================================================
    
    def _get_subject_ids_from_indices(self, df: pd.DataFrame, indices: np.ndarray) -> List[str]:
        """Extract subject IDs from DataFrame indices. Uses SDTM names first, then ALS/template-style names."""
        # SDTM + common ALS/template column names (case-insensitive match)
        subject_cols = [
            'USUBJID', 'SUBJID', 'subject_id', 'SubjectID', 'subject', 'Subject',
            'patient_id', 'Patient ID', 'patient id', 'PatientID', 'participant_id', 'Participant ID',
            'PTID', 'ID', 'id'
        ]
        # Find first column that exists in df (exact or case-insensitive)
        found_col = None
        for c in subject_cols:
            for df_col in df.columns:
                if df_col.strip().lower() == c.strip().lower():
                    found_col = df_col
                    break
            if found_col is not None:
                break
        # Fallback: first column with high cardinality and name hint (id, subject, patient)
        if found_col is None and len(df.columns) > 0:
            for col in df.columns:
                cl = col.lower()
                if any(kw in cl for kw in ['id', 'subject', 'patient', 'participant', 'usubjid', 'subjid']):
                    if len(df) > 0 and df[col].nunique() / max(1, len(df)) > 0.2:
                        found_col = col
                        break
        if found_col is None:
            return []
        subject_ids = []
        for idx in indices:
            try:
                subject_ids.append(str(df.loc[idx, found_col]))
            except Exception:
                subject_ids.append('')
        return subject_ids

    def _log_injection(self, domain: str, column: str, subject_ids: List[str], row_indices,
                       category: str, check: str, message: str, old_values, new_value) -> None:
        """Record each injected discrepancy for accurate Error Summary log."""
        try:
            idx_list = list(row_indices) if hasattr(row_indices, '__iter__') and not isinstance(row_indices, str) else [row_indices]
            old_list = old_values if isinstance(old_values, (list, np.ndarray)) else [old_values] * len(idx_list)
            for i, (rid, old_val) in enumerate(zip(idx_list, old_list)):
                sid = subject_ids[i] if i < len(subject_ids) else ''
                self.injection_log.append({
                    'domain': domain, 'column': column, 'subject_id': sid, 'row_id': rid,
                    'category': category, 'subcategory': '', 'check': check, 'message': message,
                    'old_value': pd.NA if pd.isna(old_val) else old_val, 'new_value': new_value, 'severity': 'Error'
                })
        except Exception:
            pass

    def inject_completeness_discrepancies(self, domains, domain_metadata, pct=5):
        count = 0
        for domain_name, df in domains.items():
            metadata = domain_metadata[domain_name]
            column_info = metadata['column_info']
            
            # Missing mandatory fields
            for col, info in column_info.items():
                if info['is_mandatory'] and len(df) > 0:
                    n = max(1, int(len(df) * pct / 100))
                    idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                    old_vals = [df.loc[i, col] for i in idx]
                    domains[domain_name].loc[idx, col] = np.nan
                    count += n
                    self.log.append({'category': 'completeness', 'check': 'COMP-01', 'domain': domain_name, 'column': col, 'count': n})
                    subject_ids = self._get_subject_ids_from_indices(df, idx)
                    self._log_injection(domain_name, col, subject_ids, idx, 'completeness', 'COMP-01', get_message('COMP-01', field=col), old_vals, np.nan)
                    if self.tracker:
                        self.tracker.track_discrepancy(domain_name, col, 'missing', subject_ids, list(idx))
            
            # Partial records
            for col, info in column_info.items():
                if 'start_date' in info['role']:
                    end_col = self._find_paired_column(col, df.columns, 'end')
                    if end_col:
                        eligible = df[df[col].notna()].index
                        if len(eligible) > 0:
                            n = max(1, int(len(eligible) * 10 / 100))
                            idx = np.random.choice(eligible, min(n, len(eligible)), replace=False)
                            old_vals = [df.loc[i, end_col] for i in idx]
                            domains[domain_name].loc[idx, end_col] = np.nan
                            count += n
                            self.log.append({'category': 'completeness', 'check': 'COMP-04', 'domain': domain_name, 'count': n})
                            subject_ids = self._get_subject_ids_from_indices(df, idx)
                            self._log_injection(domain_name, end_col, subject_ids, idx, 'completeness', 'COMP-04', get_message('COMP-04', domain=domain_name), old_vals, np.nan)
                            if self.tracker:
                                self.tracker.track_discrepancy(domain_name, end_col, 'missing', subject_ids, list(idx))
        
        self.stats['completeness'] += count
        return domains
    
    def inject_range_violations(self, domains, domain_metadata, pct=10):
        count = 0
        for domain_name, df in domains.items():
            column_info = domain_metadata[domain_name]['column_info']
            
            # Numeric outliers
            for col, info in column_info.items():
                if info['type'] == 'numeric':
                    data = pd.to_numeric(df[col], errors='coerce').dropna()
                    if len(data) >= 5:
                        p5, p95, std = np.percentile(data, 5), np.percentile(data, 95), data.std()
                        eligible = df[df[col].notna()].index
                        if len(eligible) > 0:
                            n = max(1, int(len(eligible) * pct / 100))
                            idx = np.random.choice(eligible, min(n, len(eligible)), replace=False)
                            old_vals = [df.loc[i, col] for i in idx]
                            new_vals = [p95 + 2 * std if np.random.random() > 0.5 else max(p5 - 2 * std, -999) for _ in idx]
                            for i, (rid, nv) in enumerate(zip(idx, new_vals)):
                                domains[domain_name].loc[rid, col] = nv
                            count += n
                            check_id = 'RNG-03' if domain_name == 'VS' else 'RNG-01'
                            self.log.append({'category': 'range_outlier', 'check': check_id, 'domain': domain_name, 'column': col, 'count': n})
                            subject_ids = self._get_subject_ids_from_indices(df, idx)
                            for j, rid in enumerate(idx):
                                sid = subject_ids[j] if j < len(subject_ids) else ''
                                msg = get_message(check_id, test=col, value=new_vals[j])
                                self._log_injection(domain_name, col, [sid], [rid], 'range_outlier', check_id, msg, [old_vals[j]], new_vals[j])
                            if self.tracker:
                                self.tracker.track_discrepancy(domain_name, col, 'outlier', subject_ids, list(idx))
            
            # Invalid date formats (realistic: partial dates, wrong delimiter, off-by-one day only)
            for col, info in column_info.items():
                if info['type'] == 'date':
                    eligible = [i for i in df[df[col].notna()].index if _parse_iso and _parse_iso(df.loc[i, col]) is not None]
                    if len(eligible) > 0 and _realistic_date_format_drift:
                        n = max(1, int(len(eligible) * 5 / 100))
                        idx = np.random.choice(eligible, min(n, len(eligible)), replace=False)
                        old_vals = [df.loc[i, col] for i in idx]
                        new_vals = []
                        for i in idx:
                            dt = _parse_iso(df.loc[i, col])
                            new = _realistic_date_format_drift(dt, 'SDTM_clean') if dt else df.loc[i, col]
                            new_vals.append(new)
                            domains[domain_name].loc[i, col] = new
                        count += n
                        self.log.append({'category': 'format_type', 'check': 'FMT-01', 'domain': domain_name, 'count': n})
                        subject_ids = self._get_subject_ids_from_indices(df, idx)
                        for j, rid in enumerate(idx):
                            sid = subject_ids[j] if j < len(subject_ids) else ''
                            msg = get_message('FMT-01', field=col, value=new_vals[j] if j < len(new_vals) else '')
                            self._log_injection(domain_name, col, [sid], [rid], 'format_type', 'FMT-01', msg, [old_vals[j]], new_vals[j] if j < len(new_vals) else '')
                        if self.tracker:
                            self.tracker.track_discrepancy(domain_name, col, 'FMT-01', subject_ids, list(idx))
        
        self.stats['range_checks'] += count
        return domains
    
    def inject_consistency_violations(self, domains, domain_metadata, pct=5):
        count = 0
        demo_domain = next((d for d, m in domain_metadata.items() if m['domain_type'] == 'demographics'), None)
        
        if demo_domain and demo_domain in domains:
            demo_df = domains[demo_domain]
            demo_info = domain_metadata[demo_domain]['column_info']
            
            # Sex vs pregnancy
            gender_cols = [c for c, info in demo_info.items() if 'gender' in info['role']]
            if gender_cols:
                demo_subj = [c for c, info in demo_info.items() if 'subject_id' in info['role']][0]
                males = demo_df[demo_df[gender_cols[0]].astype(str).str.upper().isin(['M', 'MALE', '1'])][demo_subj].tolist()
                
                for domain_name, df in domains.items():
                    if domain_name == demo_domain:
                        continue
                    term_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'ae_term' in info['role']]
                    subj_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'subject_id' in info['role']]
                    
                    if term_cols and subj_cols:
                        male_events = df[df[subj_cols[0]].isin(males)]
                        if len(male_events) > 0:
                            n = max(1, int(len(male_events) * pct / 100))
                            idx = np.random.choice(male_events.index, min(n, len(male_events)), replace=False)
                            for i in idx:
                                domains[domain_name].loc[i, term_cols[0]] = np.random.choice(['Pregnancy', 'Morning sickness'])
                            count += n
                            self.log.append({'category': 'consistency', 'check': 'CON-01', 'domain': domain_name, 'count': n})
                            
                            # Track discrepancy
                            if self.tracker:
                                subject_ids = self._get_subject_ids_from_indices(df, idx)
                                self.tracker.track_discrepancy(
                                    domain_name, term_cols[0], 'CON-01',
                                    subject_ids, list(idx)
                                )
            
            # Date chronology
            consent_cols = [c for c, info in demo_info.items() if 'consent_date' in info['role']]
            if consent_cols:
                demo_subj = [c for c, info in demo_info.items() if 'subject_id' in info['role']][0]
                for domain_name, df in domains.items():
                    if domain_name == demo_domain:
                        continue
                    start_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'start_date' in info['role']]
                    event_subj = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'subject_id' in info['role']]
                    
                    if start_cols and event_subj:
                        try:
                            merged = df.merge(demo_df[[demo_subj, consent_cols[0]]], left_on=event_subj[0], right_on=demo_subj, how='left')
                            both = merged[merged[start_cols[0]].notna() & merged[consent_cols[0]].notna()]
                            if len(both) > 0:
                                n = max(1, int(len(both) * pct / 100))
                                idx = np.random.choice(both.index, min(n, len(both)), replace=False)
                                for i in idx:
                                    date = pd.to_datetime(merged.loc[i, consent_cols[0]], errors='coerce')
                                    if pd.notna(date):
                                        domains[domain_name].loc[i, start_cols[0]] = (date - timedelta(days=np.random.randint(1, 30))).strftime('%Y-%m-%d')
                                count += n
                                self.log.append({'category': 'date_chronology', 'check': 'CHR-01', 'domain': domain_name, 'count': n})
                                
                                # Track discrepancy
                                if self.tracker:
                                    subject_ids = self._get_subject_ids_from_indices(df, idx)
                                    self.tracker.track_discrepancy(
                                        domain_name, start_cols[0], 'before_consent',
                                        subject_ids, list(idx)
                                    )
                        except:
                            pass
        
        self.stats['consistency'] += count
        return domains
    
    def inject_duplicates(self, domains, domain_metadata, pct=3):
        count = 0
        for domain_name, df in domains.items():
            if len(df) > 0:
                n = max(1, int(len(df) * pct / 100))
                idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                
                # Track before adding duplicates
                if self.tracker:
                    subject_ids = self._get_subject_ids_from_indices(df, idx)
                    # Mark all columns as having duplicate discrepancy
                    for col in df.columns:
                        if col not in ['USUBJID', 'SUBJID', 'subject_id', 'SubjectID']:
                            self.tracker.track_discrepancy(
                                domain_name, col, 'duplicate',
                                subject_ids, list(idx)
                            )
                
                domains[domain_name] = pd.concat([domains[domain_name], df.loc[idx].copy()], ignore_index=True)
                count += n
                self.log.append({'category': 'duplicates', 'check': 'DUP-01', 'domain': domain_name, 'count': n})
        self.stats['duplicates'] += count
        return domains
    
    def inject_visit_window_violations(self, domains, domain_metadata, pct=5):
        count = 0
        for domain_name, df in domains.items():
            visit_dates = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'visit_date' in info['role']]
            if visit_dates:
                eligible = df[df[visit_dates[0]].notna()].index
                if len(eligible) > 0:
                    n = max(1, int(len(eligible) * pct / 100))
                    idx = np.random.choice(eligible, min(n, len(eligible)), replace=False)
                    for i in idx:
                        try:
                            date = pd.to_datetime(domains[domain_name].loc[i, visit_dates[0]], errors='coerce')
                            if pd.notna(date):
                                domains[domain_name].loc[i, visit_dates[0]] = (date + timedelta(days=np.random.choice([30, -30]))).strftime('%Y-%m-%d')
                        except:
                            pass
                    count += n
                    self.log.append({'category': 'visit_window', 'check': 'VIS-01', 'domain': domain_name, 'count': n})
                    
                    # Track discrepancy
                    if self.tracker:
                        subject_ids = self._get_subject_ids_from_indices(df, idx)
                        self.tracker.track_discrepancy(
                            domain_name, visit_dates[0], 'outside_window',
                            subject_ids, list(idx)
                        )
        self.stats['visit_windows'] += count
        return domains
    
    def inject_protocol_deviations(self, domains, domain_metadata, pct=5):
        count = 0
        for domain_name, df in domains.items():
            med_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'medication_term' in info['role']]
            if med_cols:
                n = max(1, int(len(df) * pct / 100))
                idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                for i in idx:
                    domains[domain_name].loc[i, med_cols[0]] = np.random.choice(['Aspirin', 'Warfarin', 'Prohibited Drug X'])
                count += n
                self.log.append({'category': 'consistency', 'check': 'CON-05', 'domain': domain_name, 'count': n})
                
                # Track discrepancy
                if self.tracker:
                    subject_ids = self._get_subject_ids_from_indices(df, idx)
                    self.tracker.track_discrepancy(
                        domain_name, med_cols[0], 'prohibited',
                        subject_ids, list(idx)
                    )
        self.stats['protocol_deviations'] += count
        return domains
    
    def inject_sae_reconciliation_issues(self, domains, domain_metadata, pct=3):
        count = 0
        for domain_name, df in domains.items():
            if domain_metadata[domain_name]['domain_type'] == 'sae':
                outcome_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'outcome' in info['role']]
                if outcome_cols:
                    n = max(1, int(len(df) * pct / 100))
                    idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                    domains[domain_name].loc[idx, outcome_cols[0]] = np.nan
                    count += n
                    self.log.append({'category': 'consistency', 'check': 'CON-03', 'domain': domain_name, 'count': n})
                    
                    # Track discrepancy
                    if self.tracker:
                        subject_ids = self._get_subject_ids_from_indices(df, idx)
                        self.tracker.track_discrepancy(
                            domain_name, outcome_cols[0], 'missing',
                            subject_ids, list(idx)
                        )
        self.stats['sae_reconciliation'] += count
        return domains
    
    def inject_medication_reconciliation_issues(self, domains, domain_metadata, pct=4):
        count = 0
        for domain_name, df in domains.items():
            med_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'medication_term' in info['role']]
            start_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'start_date' in info['role']]
            if med_cols and start_cols:
                n = max(1, int(len(df) * pct / 100))
                idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                for i in idx:
                    try:
                        date = pd.to_datetime(domains[domain_name].loc[i, start_cols[0]], errors='coerce')
                        if pd.notna(date):
                            domains[domain_name].loc[i, start_cols[0]] = (date - timedelta(days=60)).strftime('%Y-%m-%d')
                    except:
                        pass
                count += n
                self.log.append({'category': 'consistency', 'check': 'CON-04', 'domain': domain_name, 'count': n})
                
                # Track discrepancy
                if self.tracker:
                    subject_ids = self._get_subject_ids_from_indices(df, idx)
                    self.tracker.track_discrepancy(
                        domain_name, start_cols[0], 'outside_period',
                        subject_ids, list(idx)
                    )
        self.stats['medication_reconciliation'] += count
        return domains
    
    def inject_edc_lab_reconciliation_issues(self, domains, domain_metadata, pct=4):
        count = 0
        for domain_name, df in domains.items():
            if domain_metadata[domain_name]['domain_type'] == 'lab_results':
                unit_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'unit' in info['role']]
                if unit_cols:
                    n = max(1, int(len(df) * pct / 100))
                    idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                    for i in idx:
                        current = str(domains[domain_name].loc[i, unit_cols[0]])
                        domains[domain_name].loc[i, unit_cols[0]] = current.replace('mg', 'g') if 'mg' in current else current
                    count += n
                    self.log.append({'category': 'edc_lab_reconciliation', 'check': 'unit_mismatch', 'domain': domain_name, 'count': n})
                    
                    # Track discrepancy
                    if self.tracker:
                        subject_ids = self._get_subject_ids_from_indices(df, idx)
                        self.tracker.track_discrepancy(
                            domain_name, unit_cols[0], 'unit_mismatch',
                            subject_ids, list(idx)
                        )
        self.stats['edc_lab_reconciliation'] += count
        return domains
    
    def inject_edc_irt_reconciliation_issues(self, domains, domain_metadata, pct=2):
        count = 0
        for domain_name, df in domains.items():
            trt_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'treatment' in info['role']]
            if trt_cols:
                n = max(1, int(len(df) * pct / 100))
                idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                for i in idx:
                    domains[domain_name].loc[i, trt_cols[0]] = str(domains[domain_name].loc[i, trt_cols[0]]) + "_MISMATCH"
                count += n
                self.log.append({'category': 'reconciliation', 'check': 'REC-02', 'domain': domain_name, 'count': n})
                
                # Track discrepancy
                if self.tracker:
                    subject_ids = self._get_subject_ids_from_indices(df, idx)
                    self.tracker.track_discrepancy(
                        domain_name, trt_cols[0], 'invalid',
                        subject_ids, list(idx)
                    )
        self.stats['edc_irt_reconciliation'] += count
        return domains
    
    def inject_edc_ecg_reconciliation_issues(self, domains, domain_metadata, pct=4):
        count = 0
        for domain_name, df in domains.items():
            has_assessment = any('assessment' in c.lower() or 'ecg' in c.lower() for c in df.columns)
            if has_assessment:
                date_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if info['type'] == 'date']
                if date_cols:
                    n = max(1, int(len(df) * pct / 100))
                    idx = np.random.choice(df.index, min(n, len(df)), replace=False)
                    for i in idx:
                        try:
                            date = pd.to_datetime(domains[domain_name].loc[i, date_cols[0]], errors='coerce')
                            if pd.notna(date):
                                domains[domain_name].loc[i, date_cols[0]] = (date + timedelta(days=np.random.randint(-3, 3))).strftime('%Y-%m-%d')
                        except:
                            pass
                    count += n
                    self.log.append({'category': 'edc_ecg_reconciliation', 'check': 'vendor_date_mismatch', 'domain': domain_name, 'count': n})
                    
                    # Track discrepancy
                    if self.tracker:
                        subject_ids = self._get_subject_ids_from_indices(df, idx)
                        self.tracker.track_discrepancy(
                            domain_name, date_cols[0], 'vendor_mismatch',
                            subject_ids, list(idx)
                        )
        self.stats['edc_ecg_reconciliation'] += count
        return domains
    
    def inject_coding_issues(self, domains, domain_metadata, pct=5):
        count = 0
        for domain_name, df in domains.items():
            code_cols = [c for c, info in domain_metadata[domain_name]['column_info'].items() if 'medical_code' in info['role']]
            for col in code_cols:
                eligible = df[df[col].notna()].index
                if len(eligible) > 0:
                    n = max(1, int(len(eligible) * pct / 100))
                    idx = np.random.choice(eligible, min(n, len(eligible)), replace=False)
                    domains[domain_name].loc[idx, col] = np.nan
                    count += n
                    self.log.append({'category': 'coding', 'check': 'COD-01', 'domain': domain_name, 'count': n})
                    
                    # Track discrepancy
                    if self.tracker:
                        subject_ids = self._get_subject_ids_from_indices(df, idx)
                        self.tracker.track_discrepancy(
                            domain_name, col, 'missing',
                            subject_ids, list(idx)
                        )
        self.stats['medical_coding'] += count
        return domains
    
    # ========================================================================
    # MAIN EXECUTION
    # ========================================================================
    
    def _get_config_percentage(self, config, category, subcategory, check, default=5):
        """Extract percentage from config for a specific check"""
        if not config:
            return default
        
        try:
            cat_config = config.get(category, {})
            if not cat_config or not cat_config.get('enabled', False):
                return 0
            
            subcat_config = cat_config.get('subcategories', {}).get(subcategory, {})
            if not subcat_config or not subcat_config.get('enabled', False):
                return 0
            
            check_config = subcat_config.get('checks', {}).get(check, {})
            if not check_config or not check_config.get('enabled', False):
                return 0
            
            return float(check_config.get('percentage', default))
        except:
            return default
    
    def inject_all_discrepancies(self, domains, config=None):
        print("🔍 Analyzing domains...")
        domain_metadata = {}
        
        # Initialize tracker with subject IDs from all domains (SDTM + ALS/template column names)
        if self.tracker:
            for domain_name, df in domains.items():
                subject_col = None
                for c in ['USUBJID', 'SUBJID', 'subject_id', 'SubjectID', 'Patient ID', 'Subject ID', 'Participant ID', 'ID', 'id']:
                    for df_col in df.columns:
                        if df_col.strip().lower() == c.strip().lower():
                            subject_col = df_col
                            break
                    if subject_col is not None:
                        break
                if subject_col is None:
                    for col in df.columns:
                        if any(kw in col.lower() for kw in ['id', 'subject', 'patient', 'participant']) and df[col].nunique() / max(1, len(df)) > 0.2:
                            subject_col = col
                            break
                if subject_col is not None:
                    unique_subjects = df[subject_col].dropna().unique()
                    self.tracker.dataset_subjects[domain_name].update([str(s) for s in unique_subjects])
        
        for domain_name, df in domains.items():
            column_info = self.detect_column_types(df)
            domain_type = self.classify_domain_type(df, domain_name, column_info)
            domain_metadata[domain_name] = {
                'column_info': column_info,
                'domain_type': domain_type,
                'row_count': len(df),
                'column_count': len(df.columns)
            }
            print(f"  {domain_name}: {domain_type} ({len(df)} rows)")
        
        print("\n💉 Injecting column-specific discrepancies first...")
        # Apply column-specific discrepancies for better realism
        if COLUMN_SPECIFIC_AVAILABLE:
            for domain_name, df in domains.items():
                if domain_name in ['DM', 'AE', 'VS', 'LB', 'CM', 'MH', 'DS', 'EG']:
                    try:
                        print(f"  Applying column-specific rules to {domain_name}...")
                        df_before = df.copy()
                        domains[domain_name] = ColumnSpecificDiscrepancies.inject_column_discrepancies(
                            df.copy(), domain_name, config
                        )
                        
                        # Track column-specific discrepancies
                        if self.tracker:
                            df_after = domains[domain_name]
                            for col in df.columns:
                                if col in df_after.columns:
                                    # Find rows where value changed from non-null to null (missing)
                                    changed_mask = df_before[col].notna() & df_after[col].isna()
                                    if changed_mask.any():
                                        changed_idx = df_before[changed_mask].index
                                        subject_ids = self._get_subject_ids_from_indices(df_before, changed_idx)
                                        if subject_ids:
                                            self.tracker.track_discrepancy(
                                                domain_name, col, 'missing',
                                                subject_ids, list(changed_idx)
                                            )
                                    
                                    # Check for other changes (outliers, invalid formats, etc.)
                                    if df_before[col].dtype in ['int64', 'float64']:
                                        numeric_changed = (
                                            df_before[col].notna() & df_after[col].notna() &
                                            (df_before[col] != df_after[col])
                                        )
                                        if numeric_changed.any():
                                            changed_idx = df_before[numeric_changed].index
                                            subject_ids = self._get_subject_ids_from_indices(df_before, changed_idx)
                                            if subject_ids:
                                                self.tracker.track_discrepancy(
                                                    domain_name, col, 'outlier',
                                                    subject_ids, list(changed_idx)
                                                )
                                    # Check for string changes (invalid formats, typos, etc.)
                                    elif df_before[col].dtype == 'object':
                                        string_changed = (
                                            df_before[col].notna() & df_after[col].notna() &
                                            (df_before[col].astype(str) != df_after[col].astype(str))
                                        )
                                        if string_changed.any():
                                            changed_idx = df_before[string_changed].index
                                            subject_ids = self._get_subject_ids_from_indices(df_before, changed_idx)
                                            if subject_ids:
                                                self.tracker.track_discrepancy(
                                                    domain_name, col, 'invalid_format',
                                                    subject_ids, list(changed_idx)
                                                )
                    except Exception as e:
                        print(f"  ⚠️  Error applying column-specific discrepancies to {domain_name}: {e}")
                        print(f"     Continuing with generic discrepancies...")
                        import traceback
                        traceback.print_exc()
        
        print("\n💉 Injecting generic pattern-based discrepancies...")
        try:
            # Extract percentages from config (use defaults if config is None or empty)
            # If config exists but all percentages are 0, we'll still use defaults to ensure discrepancies are injected
            use_defaults = not config or (isinstance(config, dict) and len(config) == 0)
            
            if use_defaults:
                print("  ℹ️  No config provided, using default percentages")
                completeness_pct = 5
                range_pct = 10
                consistency_pct = 5
                duplicates_pct = 3
                visit_pct = 5
                protocol_pct = 5
                sae_pct = 3
                med_pct = 4
                lab_pct = 4
                irt_pct = 2
                ecg_pct = 4
                coding_pct = 5
            else:
                # Try to extract from config, fallback to defaults
                completeness_pct = self._get_config_percentage(config, 'completeness', 'missing_mandatory', 'all_mandatory', default=5)
                range_pct = self._get_config_percentage(config, 'range_checks', 'outliers', 'numeric_outliers', default=10)
                consistency_pct = self._get_config_percentage(config, 'consistency', 'cross_dataset', 'sex_pregnancy', default=5)
                duplicates_pct = self._get_config_percentage(config, 'duplicates', 'exact_duplicates', 'full_row_duplicate', default=3)
                visit_pct = self._get_config_percentage(config, 'visit_windows', 'window_violations', 'outside_window', default=5)
                protocol_pct = self._get_config_percentage(config, 'protocol_deviations', 'prohibited_items', 'prohibited_med', default=5)
                sae_pct = self._get_config_percentage(config, 'sae_reconciliation', 'missing_data', 'missing_outcome', default=3)
                med_pct = self._get_config_percentage(config, 'medication_reconciliation', 'date_issues', 'start_before_enrollment', default=4)
                lab_pct = self._get_config_percentage(config, 'edc_lab_reconciliation', 'unit_mismatches', 'unit_mismatch', default=4)
                irt_pct = self._get_config_percentage(config, 'edc_irt_reconciliation', 'treatment_mismatches', 'treatment_mismatch', default=2)
                ecg_pct = self._get_config_percentage(config, 'edc_ecg_reconciliation', 'date_mismatches', 'date_mismatch', default=4)
                coding_pct = self._get_config_percentage(config, 'medical_coding', 'uncoded_terms', 'uncoded_term', default=5)
                
                # If all percentages are 0, use defaults instead
                total_pct = completeness_pct + range_pct + consistency_pct + duplicates_pct + visit_pct + protocol_pct + sae_pct + med_pct + lab_pct + irt_pct + ecg_pct + coding_pct
                if total_pct == 0:
                    print("  ℹ️  All config percentages are 0, using default percentages")
                    completeness_pct = 5
                    range_pct = 10
                    consistency_pct = 5
                    duplicates_pct = 3
                    visit_pct = 5
                    protocol_pct = 5
                    sae_pct = 3
                    med_pct = 4
                    lab_pct = 4
                    irt_pct = 2
                    ecg_pct = 4
                    coding_pct = 5
            
            print(f"  → Completeness discrepancies ({completeness_pct}%)...")
            domains = self.inject_completeness_discrepancies(domains, domain_metadata, pct=completeness_pct)
            
            print(f"  → Range violations ({range_pct}%)...")
            domains = self.inject_range_violations(domains, domain_metadata, pct=range_pct)
            
            print(f"  → Consistency violations ({consistency_pct}%)...")
            domains = self.inject_consistency_violations(domains, domain_metadata, pct=consistency_pct)
            
            print(f"  → Duplicates ({duplicates_pct}%)...")
            domains = self.inject_duplicates(domains, domain_metadata, pct=duplicates_pct)
            
            print(f"  → Visit window violations ({visit_pct}%)...")
            domains = self.inject_visit_window_violations(domains, domain_metadata, pct=visit_pct)
            
            print(f"  → Protocol deviations ({protocol_pct}%)...")
            domains = self.inject_protocol_deviations(domains, domain_metadata, pct=protocol_pct)
            
            print(f"  → SAE reconciliation issues ({sae_pct}%)...")
            domains = self.inject_sae_reconciliation_issues(domains, domain_metadata, pct=sae_pct)
            
            print(f"  → Medication reconciliation issues ({med_pct}%)...")
            domains = self.inject_medication_reconciliation_issues(domains, domain_metadata, pct=med_pct)
            
            print(f"  → EDC lab reconciliation issues ({lab_pct}%)...")
            domains = self.inject_edc_lab_reconciliation_issues(domains, domain_metadata, pct=lab_pct)
            
            print(f"  → EDC IRT reconciliation issues ({irt_pct}%)...")
            domains = self.inject_edc_irt_reconciliation_issues(domains, domain_metadata, pct=irt_pct)
            
            print(f"  → EDC ECG reconciliation issues ({ecg_pct}%)...")
            domains = self.inject_edc_ecg_reconciliation_issues(domains, domain_metadata, pct=ecg_pct)
            
            print(f"  → Coding issues ({coding_pct}%)...")
            domains = self.inject_coding_issues(domains, domain_metadata, pct=coding_pct)
            
            total_so_far = sum(self.stats.values())
            if total_so_far == 0:
                print("  → Fallback: generic missing from template (dynamic metadata)...")
                domains = self.inject_generic_missing_from_template(domains, domain_metadata)
            
            print("✅ All discrepancy types injected")
        except Exception as e:
            print(f"⚠️  Error during generic discrepancy injection: {e}")
            import traceback
            traceback.print_exc()
            # Continue with what we have
            total_so_far = sum(self.stats.values())
            if total_so_far == 0:
                try:
                    print("  → Fallback: generic missing from template...")
                    domains = self.inject_generic_missing_from_template(domains, domain_metadata)
                except Exception as e2:
                    print(f"  Fallback injection failed: {e2}")
        
        return domains
    
    def inject_generic_missing_from_template(self, domains, domain_metadata, pct=5):
        """Inject missing values in random non-key columns so template/ALS data always gets some discrepancies."""
        count = 0
        for domain_name, df in domains.items():
            if len(df) == 0:
                continue
            meta = domain_metadata.get(domain_name, {})
            column_info = meta.get('column_info', {})
            # Prefer columns that are not subject_id; otherwise any column with non-null values
            candidate_cols = []
            for col in df.columns:
                info = column_info.get(col, {})
                if 'subject_id' in info.get('role', []):
                    continue
                non_null = df[col].notna().sum()
                if non_null >= 3:
                    candidate_cols.append(col)
            if not candidate_cols:
                for col in df.columns:
                    if df[col].notna().sum() >= 3:
                        candidate_cols.append(col)
            for col in candidate_cols[:3]:  # up to 3 columns per domain
                eligible = df[df[col].notna()].index.tolist()
                if len(eligible) < 1:
                    continue
                n = max(1, min(int(len(eligible) * pct / 100), len(eligible)))
                idx = np.random.choice(eligible, size=n, replace=False)
                old_vals = [df.loc[i, col] for i in idx]
                domains[domain_name].loc[idx, col] = np.nan
                count += n
                self.stats['completeness'] += n
                self.log.append({'category': 'completeness', 'check': 'COMP-01', 'domain': domain_name, 'column': col, 'count': n})
                subject_ids = self._get_subject_ids_from_indices(df, idx)
                for j, rid in enumerate(idx):
                    sid = subject_ids[j] if j < len(subject_ids) else ''
                    self._log_injection(domain_name, col, [sid], [rid], 'completeness', 'COMP-01', f'Missing value (template fallback)', [old_vals[j]], np.nan)
                if self.tracker:
                    self.tracker.track_discrepancy(domain_name, col, 'missing', subject_ids, list(idx))
        if count > 0:
            print(f"  Injected {count} missing values (template-based fallback)")
        return domains
    
    def get_report(self):
        total = sum(self.stats.values())
        report = {
            'timestamp': datetime.now().isoformat(),
            'total_discrepancies': total,
            'by_category': self.stats,
            'detailed_log': self.log,
            'summary': {cat: {'count': count, 'percentage': round(count / total * 100, 2) if total > 0 else 0}
                       for cat, count in self.stats.items()}
        }
        # Per-row injection log for accurate Error Summary (created when each discrepancy is added)
        report['injection_log'] = self.injection_log
        if self.tracker:
            report['detailed_tracking'] = self.tracker.generate_report()
            report['discrepancy_table'] = self.tracker.generate_detailed_table().to_dict('records')
        return report