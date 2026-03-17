"""
Data validation functions.
These functions are attached to ClinicalDataGenerator class dynamically.
"""

import pandas as pd
from datetime import datetime
from typing import Optional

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
                    # Fix: swap if needed (common data entry error)
                    df.loc[idx, 'SYSBP'] = max(sysbp, diabp + 10)
                    df.loc[idx, 'DIABP'] = min(diabp, sysbp - 10)
    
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

