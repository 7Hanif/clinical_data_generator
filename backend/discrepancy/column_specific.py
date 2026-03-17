"""
Column-Specific Discrepancy Rules
Defines realistic discrepancy patterns for each SDTM column
"""

import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from typing import Optional
import random
import re

class ColumnSpecificDiscrepancies:
    """
    Column-specific discrepancy rules for SDTM datasets.
    Provides realistic, domain-appropriate discrepancies for each column.
    """
    
    # Column-specific discrepancy rules by dataset
    COLUMN_RULES = {
        'DM': {
            'BRTHDTC': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'invalid_format': {'pct': 2, 'type': 'range_checks', 'values': ['99/99/9999', '1900-01-01', 'INVALID']},
                'future_date': {'pct': 1, 'type': 'consistency', 'max_age': 120},
            },
            'AGE': {
                'missing': {'pct': 2, 'type': 'completeness'},
                'outlier': {'pct': 3, 'type': 'range_checks', 'min': 18, 'max': 100},
                'mismatch_dob': {'pct': 2, 'type': 'consistency'},
            },
            'SEX': {
                'missing': {'pct': 1, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['UNKNOWN', 'OTHER', 'X']},
            },
            'RACE': {
                'missing': {'pct': 4, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['UNKNOWN', 'NOT SPECIFIED']},
            },
            'ETHNIC': {
                'missing': {'pct': 5, 'type': 'completeness'},
            },
            'RFSTDTC': {
                'missing': {'pct': 1, 'type': 'completeness'},
                'invalid_format': {'pct': 1, 'type': 'range_checks', 'values': ['2024-13-45', 'INVALID']},
            },
            'RFENDTC': {
                'missing': {'pct': 8, 'type': 'completeness'},  # Ongoing subjects
                'before_start': {'pct': 1, 'type': 'consistency'},
            },
        },
        
        'AE': {
            'AETERM': {
                'missing': {'pct': 2, 'type': 'completeness'},
                'typo': {'pct': 3, 'type': 'medical_coding', 'patterns': [
                    lambda x: x.replace('Headache', 'Headach') if 'Headache' in x else x,
                    lambda x: x.replace('Nausea', 'Nausia') if 'Nausea' in x else x,
                    lambda x: x + ' (typo)' if random.random() < 0.1 else x,
                ]},
            },
            'AESTDTC': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'invalid_format': {'pct': 2, 'type': 'range_checks', 'values': ['99/99/9999', 'INVALID']},
                'before_consent': {'pct': 2, 'type': 'consistency'},
                'future_date': {'pct': 1, 'type': 'consistency'},
            },
            'AEENDTC': {
                'missing': {'pct': 15, 'type': 'completeness'},  # Ongoing AEs
                'before_start': {'pct': 2, 'type': 'consistency'},
                'invalid_format': {'pct': 1, 'type': 'range_checks'},
            },
            'AESEV': {
                'missing': {'pct': 4, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['UNKNOWN', 'MILD/MODERATE']},
            },
            'AESER': {
                'missing': {'pct': 5, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['Y/N', 'UNKNOWN']},
            },
            'AEREL': {
                'missing': {'pct': 6, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['POSSIBLY', 'UNKNOWN']},
            },
            'AEOUT': {
                'missing': {'pct': 12, 'type': 'completeness'},  # Ongoing AEs
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['RECOVERED/NOT RECOVERED']},
            },
        },
        
        'VS': {
            'VSDTC': {
                'missing': {'pct': 2, 'type': 'completeness'},
                'invalid_format': {'pct': 1, 'type': 'range_checks'},
                'outside_window': {'pct': 5, 'type': 'visit_windows', 'days_offset': [-30, 30]},
            },
            'TEMP': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'outlier': {'pct': 4, 'type': 'range_checks', 'min': 30.0, 'max': 42.0},
                'unit_confusion': {'pct': 1, 'type': 'edc_lab_reconciliation', 'multiplier': 1.8},  # F vs C
            },
            'PULSE': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'outlier': {'pct': 5, 'type': 'range_checks', 'min': 30, 'max': 200},
            },
            'SYSBP': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'outlier': {'pct': 4, 'type': 'range_checks', 'min': 60, 'max': 250},
                'swapped_diastolic': {'pct': 1, 'type': 'consistency'},  # SYSBP = DIABP value
            },
            'DIABP': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'outlier': {'pct': 4, 'type': 'range_checks', 'min': 40, 'max': 150},
                'swapped_systolic': {'pct': 1, 'type': 'consistency'},  # DIABP = SYSBP value
            },
            'RESP': {
                'missing': {'pct': 4, 'type': 'completeness'},
                'outlier': {'pct': 3, 'type': 'range_checks', 'min': 8, 'max': 40},
            },
            'WEIGHT': {
                'missing': {'pct': 4, 'type': 'completeness'},
                'outlier': {'pct': 3, 'type': 'range_checks', 'min': 30, 'max': 200},
                'unit_confusion': {'pct': 1, 'type': 'edc_lab_reconciliation', 'multiplier': 2.2},  # kg vs lbs
            },
            'HEIGHT': {
                'missing': {'pct': 5, 'type': 'completeness'},
                'outlier': {'pct': 2, 'type': 'range_checks', 'min': 100, 'max': 250},
                'unit_confusion': {'pct': 1, 'type': 'edc_lab_reconciliation', 'multiplier': 2.54},  # cm vs inches
            },
            'SPO2': {
                'missing': {'pct': 4, 'type': 'completeness'},
                'outlier': {'pct': 3, 'type': 'range_checks', 'min': 70, 'max': 100},
            },
        },
        
        'LB': {
            'LBDTC': {
                'missing': {'pct': 2, 'type': 'completeness'},
                'invalid_format': {'pct': 1, 'type': 'range_checks'},
                'outside_window': {'pct': 4, 'type': 'visit_windows', 'days_offset': [-7, 7]},
            },
            'LBTESTCD': {
                'missing': {'pct': 1, 'type': 'completeness'},
                'typo': {'pct': 1, 'type': 'medical_coding', 'patterns': [
                    lambda x: x.replace('HGB', 'HBG') if 'HGB' in x else x,
                    lambda x: x.replace('WBC', 'WCB') if 'WBC' in x else x,
                ]},
            },
            'LBTEST': {
                'missing': {'pct': 2, 'type': 'completeness'},
            },
            'LBRESULT': {
                'missing': {'pct': 5, 'type': 'completeness'},  # Missing results
                'outlier': {'pct': 8, 'type': 'range_checks'},  # Outside normal range
                'decimal_error': {'pct': 2, 'type': 'edc_lab_reconciliation', 'multiplier': 10},  # Decimal point error
            },
            'LBUNIT': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'unit_mismatch': {'pct': 4, 'type': 'edc_lab_reconciliation', 'swaps': {
                    'mg/dL': 'g/dL',
                    'g/dL': 'mg/dL',
                    'mmol/L': 'mg/dL',
                    'IU/L': 'U/L',
                }},
            },
            'LBORNRLO': {
                'missing': {'pct': 6, 'type': 'completeness'},
            },
            'LBORNRHI': {
                'missing': {'pct': 6, 'type': 'completeness'},
            },
        },
        
        'CM': {
            'CMTRT': {
                'missing': {'pct': 2, 'type': 'completeness'},
                'typo': {'pct': 2, 'type': 'medical_coding', 'patterns': [
                    lambda x: x.replace('Aspirin', 'Asprin') if 'Aspirin' in x else x,
                    lambda x: x.replace('Metformin', 'Metformine') if 'Metformin' in x else x,
                ]},
                'prohibited': {'pct': 3, 'type': 'protocol_deviations', 'values': [
                    'Warfarin', 'Aspirin (prohibited)', 'St. John\'s Wort', 'Ginkgo Biloba'
                ]},
            },
            'CMSTDTC': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'invalid_format': {'pct': 1, 'type': 'range_checks'},
                'outside_period': {'pct': 4, 'type': 'medication_reconciliation', 'days_before': 60},
            },
            'CMENDTC': {
                'missing': {'pct': 20, 'type': 'completeness'},  # Ongoing medications
                'before_start': {'pct': 2, 'type': 'consistency'},
            },
            'CMDOSE': {
                'missing': {'pct': 5, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['TBD', 'AS DIRECTED', 'VARIES']},
                'unit_missing': {'pct': 2, 'type': 'completeness'},  # Number without unit
            },
            'CMROUTE': {
                'missing': {'pct': 6, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['UNKNOWN', 'OTHER']},
            },
            'CMFREQ': {
                'missing': {'pct': 7, 'type': 'completeness'},
                'invalid': {'pct': 1, 'type': 'range_checks', 'values': ['AS NEEDED', 'PRN']},
            },
        },
        
        'MH': {
            'MHTERM': {
                'missing': {'pct': 2, 'type': 'completeness'},
                'typo': {'pct': 2, 'type': 'medical_coding'},
            },
            'MHSTDTC': {
                'missing': {'pct': 8, 'type': 'completeness'},  # Often unknown
                'future_date': {'pct': 1, 'type': 'consistency'},
            },
            'MHENDTC': {
                'missing': {'pct': 15, 'type': 'completeness'},  # Often ongoing
            },
        },
        
        'DS': {
            'DSTERM': {
                'missing': {'pct': 1, 'type': 'completeness'},
            },
            'DSSTDTC': {
                'missing': {'pct': 2, 'type': 'completeness'},
                'invalid_format': {'pct': 1, 'type': 'range_checks'},
            },
            'DSDECOD': {
                'missing': {'pct': 3, 'type': 'completeness'},
            },
        },
        
        'EG': {
            'EGDTC': {
                'missing': {'pct': 3, 'type': 'completeness'},
                'vendor_mismatch': {'pct': 4, 'type': 'edc_ecg_reconciliation', 'days_offset': [-3, 3]},
            },
            'EGTESTCD': {
                'missing': {'pct': 1, 'type': 'completeness'},
            },
            'EGRESULT': {
                'missing': {'pct': 5, 'type': 'completeness'},
                'outlier': {'pct': 3, 'type': 'range_checks'},
            },
        },
    }
    
    @staticmethod
    def get_column_rules(dataset: str, column: str) -> dict:
        """Get discrepancy rules for a specific column."""
        return ColumnSpecificDiscrepancies.COLUMN_RULES.get(dataset, {}).get(column, {})
    
    @staticmethod
    def apply_column_discrepancy(df: pd.DataFrame, dataset: str, column: str, 
                                 discrepancy_type: str, *, pct: float, **kwargs) -> pd.DataFrame:
        """
        Apply a specific discrepancy type to a column.
        
        Args:
            df: DataFrame to modify
            dataset: Dataset name (DM, AE, VS, etc.)
            column: Column name
            discrepancy_type: Type of discrepancy (missing, outlier, invalid_format, etc.)
            pct: Percentage of records to affect
            **kwargs: Additional parameters for the discrepancy type
        
        Returns:
            Modified DataFrame
        """
        if column not in df.columns:
            return df
        
        eligible = df[df[column].notna()].index if discrepancy_type != 'missing' else df.index
        if len(eligible) == 0:
            return df
        
        n = max(1, int(len(eligible) * pct / 100))
        idx = np.random.choice(eligible, min(n, len(eligible)), replace=False)
        
        if discrepancy_type == 'missing':
            df.loc[idx, column] = np.nan
            
        elif discrepancy_type == 'invalid_format':
            invalid_values = kwargs.get('values', ['INVALID', '99/99/9999', 'UNKNOWN'])
            df.loc[idx, column] = np.random.choice(invalid_values, len(idx))
            
        elif discrepancy_type == 'outlier':
            min_val = kwargs.get('min', None)
            max_val = kwargs.get('max', None)
            for i in idx:
                if min_val is not None and max_val is not None:
                    # Generate extreme outlier
                    if np.random.random() < 0.5:
                        df.loc[i, column] = min_val - abs(np.random.uniform(10, 50))
                    else:
                        df.loc[i, column] = max_val + abs(np.random.uniform(10, 50))
                        
        elif discrepancy_type == 'invalid':
            invalid_values = kwargs.get('values', ['UNKNOWN', 'INVALID', 'OTHER'])
            for i in idx:
                df.loc[i, column] = random.choice(invalid_values)
            
        elif discrepancy_type == 'typo':
            patterns = kwargs.get('patterns', [])
            for i in idx:
                current_val = str(df.loc[i, column])
                if patterns:
                    pattern = np.random.choice(patterns)
                    df.loc[i, column] = pattern(current_val)
                    
        elif discrepancy_type == 'unit_confusion':
            multiplier = kwargs.get('multiplier', 1.0)
            for i in idx:
                try:
                    val = float(df.loc[i, column])
                    df.loc[i, column] = val * multiplier
                except:
                    pass
                    
        elif discrepancy_type == 'unit_mismatch':
            swaps = kwargs.get('swaps', {})
            for i in idx:
                current = str(df.loc[i, column])
                for old_unit, new_unit in swaps.items():
                    if old_unit in current:
                        df.loc[i, column] = current.replace(old_unit, new_unit)
                        break
                        
        elif discrepancy_type == 'prohibited':
            prohibited_values = kwargs.get('values', [])
            if prohibited_values:
                for i in idx:
                    df.loc[i, column] = random.choice(prohibited_values)
                
        elif discrepancy_type == 'before_start':
            # Find start date column
            start_col = None
            if dataset == 'AE':
                start_col = 'AESTDTC'
            elif dataset == 'CM':
                start_col = 'CMSTDTC'
            elif dataset == 'MH':
                start_col = 'MHSTDTC'
                
            if start_col and start_col in df.columns:
                for i in idx:
                    try:
                        end_date = pd.to_datetime(df.loc[i, column], errors='coerce')
                        start_date = pd.to_datetime(df.loc[i, start_col], errors='coerce')
                        if pd.notna(end_date) and pd.notna(start_date):
                            # Make end date before start date
                            df.loc[i, column] = (start_date - timedelta(days=np.random.randint(1, 30))).strftime('%Y-%m-%d')
                    except:
                        pass
                        
        elif discrepancy_type == 'outside_period':
            days_before = kwargs.get('days_before', 30)
            for i in idx:
                try:
                    date = pd.to_datetime(df.loc[i, column], errors='coerce')
                    if pd.notna(date):
                        df.loc[i, column] = (date - timedelta(days=days_before)).strftime('%Y-%m-%d')
                except:
                    pass
                    
        elif discrepancy_type == 'outside_window':
            days_offset = kwargs.get('days_offset', [-7, 7])
            for i in idx:
                try:
                    date = pd.to_datetime(df.loc[i, column], errors='coerce')
                    if pd.notna(date):
                        offset = np.random.randint(days_offset[0], days_offset[1])
                        df.loc[i, column] = (date + timedelta(days=offset)).strftime('%Y-%m-%d')
                except:
                    pass
                    
        elif discrepancy_type == 'vendor_mismatch':
            days_offset = kwargs.get('days_offset', [-3, 3])
            for i in idx:
                try:
                    date = pd.to_datetime(df.loc[i, column], errors='coerce')
                    if pd.notna(date):
                        offset = np.random.randint(days_offset[0], days_offset[1])
                        df.loc[i, column] = (date + timedelta(days=offset)).strftime('%Y-%m-%d')
                except:
                    pass
                    
        elif discrepancy_type == 'swapped_diastolic':
            if 'DIABP' in df.columns:
                for i in idx:
                    df.loc[i, column] = df.loc[i, 'DIABP']
                    
        elif discrepancy_type == 'swapped_systolic':
            if 'SYSBP' in df.columns:
                for i in idx:
                    df.loc[i, column] = df.loc[i, 'SYSBP']
                    
        elif discrepancy_type == 'decimal_error':
            multiplier = kwargs.get('multiplier', 10)
            for i in idx:
                try:
                    val = float(df.loc[i, column])
                    df.loc[i, column] = val * multiplier
                except:
                    pass
                    
        elif discrepancy_type == 'mismatch_dob':
            if 'BRTHDTC' in df.columns:
                for i in idx:
                    try:
                        dob = pd.to_datetime(df.loc[i, 'BRTHDTC'], errors='coerce')
                        if pd.notna(dob):
                            # Calculate age from DOB
                            age_calc = (datetime.now() - dob).days / 365.25
                            # Set AGE to something different
                            df.loc[i, column] = int(age_calc) + np.random.randint(-5, 5)
                    except:
                        pass
                        
        elif discrepancy_type == 'before_consent':
            # This would need reference to DM dataset - handled at domain level
            pass
            
        elif discrepancy_type == 'future_date':
            for i in idx:
                try:
                    date = pd.to_datetime(df.loc[i, column], errors='coerce')
                    if pd.notna(date):
                        # Set to future date
                        future = datetime.now() + timedelta(days=np.random.randint(1, 365))
                        df.loc[i, column] = future.strftime('%Y-%m-%d')
                except:
                    pass
        
        return df
    
    @staticmethod
    def _get_config_percentage(config: dict, category: str, subcategory: str, check: str) -> Optional[float]:
        """
        Extract percentage from nested config structure.
        Config structure: {category_id: {subcategories: {subcategory_id: {checks: {check_id: {percentage: X}}}}}}
        """
        if not config:
            return None
        
        try:
            cat_config = config.get(category, {})
            if not cat_config or not cat_config.get('enabled', False):
                return None
            
            subcats = cat_config.get('subcategories', {})
            subcat_config = subcats.get(subcategory, {})
            if not subcat_config or not subcat_config.get('enabled', False):
                return None
            
            checks = subcat_config.get('checks', {})
            check_config = checks.get(check, {})
            if not check_config or not check_config.get('enabled', False):
                return None
            
            return check_config.get('percentage', None)
        except:
            return None
    
    @staticmethod
    def inject_column_discrepancies(df: pd.DataFrame, dataset: str, config: dict = None) -> pd.DataFrame:
        """
        Inject column-specific discrepancies into a dataset.
        
        Args:
            df: DataFrame to modify
            dataset: Dataset name (DM, AE, VS, LB, CM, etc.)
            config: Discrepancy configuration dict (nested structure from frontend)
        
        Returns:
            Modified DataFrame with discrepancies injected
        """
        if df is None or df.empty:
            return df
            
        if dataset not in ColumnSpecificDiscrepancies.COLUMN_RULES:
            return df
        
        column_rules = ColumnSpecificDiscrepancies.COLUMN_RULES[dataset]
        
        # Map discrepancy types to taxonomy categories/subcategories/checks
        type_to_taxonomy = {
            'missing': ('completeness', 'missing_mandatory', 'all_mandatory'),
            'invalid_format': ('range_checks', 'invalid_dates', 'date_formats'),
            'outlier': ('range_checks', 'lab_values', 'lab_outliers'),
            'invalid': ('range_checks', 'type_mismatches', 'non_numeric'),
            'typo': ('medical_coding', 'coding_quality', 'uncoded_terms'),
            'unit_confusion': ('edc_lab_reconciliation', 'lab_data_quality', 'lab_units'),
            'unit_mismatch': ('edc_lab_reconciliation', 'lab_data_quality', 'lab_units'),
            'prohibited': ('protocol_deviations', 'prohibited_items', 'prohibited_meds'),
            'before_start': ('consistency', 'temporal_logic', 'ae_consent'),
            'outside_period': ('medication_reconciliation', 'cm_data_quality', 'cm_dates'),
            'outside_window': ('visit_windows', 'timing_violations', 'window_violations'),
            'vendor_mismatch': ('edc_ecg_reconciliation', 'vendor_data_quality', 'vendor_dates'),
            'swapped_diastolic': ('consistency', 'demographic_logic', 'sex_pregnancy'),
            'swapped_systolic': ('consistency', 'demographic_logic', 'sex_pregnancy'),
            'decimal_error': ('edc_lab_reconciliation', 'lab_data_quality', 'lab_missing'),
            'mismatch_dob': ('consistency', 'demographic_logic', 'sex_pregnancy'),
            'before_consent': ('consistency', 'temporal_logic', 'ae_consent'),
            'future_date': ('consistency', 'temporal_logic', 'ae_consent'),
        }
        
        for column, rules in column_rules.items():
            if column not in df.columns:
                continue
                
            for discrepancy_type, rule_config in rules.items():
                try:
                    # Get percentage from config or use default
                    pct = rule_config.get('pct', 0)
                    
                    # Skip if percentage is 0 or negative
                    if pct <= 0:
                        continue
                    
                    if config:
                        # Try to get from config using taxonomy mapping
                        taxonomy_map = type_to_taxonomy.get(discrepancy_type)
                        if taxonomy_map:
                            category, subcategory, check = taxonomy_map
                            config_pct = ColumnSpecificDiscrepancies._get_config_percentage(
                                config, category, subcategory, check
                            )
                            if config_pct is not None:
                                pct = config_pct
                    
                    # Skip if config overrides to 0
                    if pct <= 0:
                        continue
                    
                    # Create kwargs without 'pct' and 'type' to avoid conflict
                    kwargs = {k: v for k, v in rule_config.items() if k not in ['pct', 'type']}
                    
                    # Defensive check: explicitly remove 'pct' from kwargs if it somehow got in
                    kwargs.pop('pct', None)
                    kwargs.pop('type', None)
                    
                    # Apply the discrepancy
                    df = ColumnSpecificDiscrepancies.apply_column_discrepancy(
                        df, dataset, column, discrepancy_type, pct=pct, **kwargs
                    )
                except Exception as e:
                    # Log error but continue with other discrepancies
                    print(f"    ⚠️  Error applying {discrepancy_type} to {dataset}.{column}: {e}")
                    continue
        
        return df
