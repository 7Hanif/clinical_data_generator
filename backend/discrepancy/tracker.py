"""
Discrepancy Tracker and Reporter
Tracks which discrepancies are added to which variables and generates detailed reports.
"""

import pandas as pd
import numpy as np
from typing import Dict, List, Any, Optional, Set
from datetime import datetime
from collections import defaultdict

class DiscrepancyTracker:
    """
    Tracks discrepancies as they're injected and generates detailed reports.
    """
    
    def __init__(self):
        self.tracking = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
        # Structure: {dataset: {variable: {discrepancy_type: [list of subject_ids]}}}
        self.record_tracking = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
        # Structure: {dataset: {variable: {discrepancy_type: set of (subject_id, record_index)}}}
        self.total_subjects = set()
        self.dataset_subjects = defaultdict(set)  # {dataset: set of subject_ids}
    
    def track_discrepancy(self, dataset: str, variable: str, discrepancy_type: str, 
                         subject_ids: List[str], record_indices: Optional[List[int]] = None):
        """
        Track a discrepancy that was injected.
        
        Args:
            dataset: Dataset name (DM, AE, VS, etc.)
            variable: Column/variable name
            discrepancy_type: Type of discrepancy (missing, outlier, invalid_format, etc.)
            subject_ids: List of subject IDs affected
            record_indices: Optional list of record indices (for multi-record datasets)
        """
        if not subject_ids:
            return
        
        # Track subjects
        for subj_id in subject_ids:
            self.total_subjects.add(subj_id)
            self.dataset_subjects[dataset].add(subj_id)
            self.tracking[dataset][variable][discrepancy_type].append(subj_id)
        
        # Track records if indices provided
        if record_indices:
            for i, subj_id in enumerate(subject_ids):
                if i < len(record_indices):
                    self.record_tracking[dataset][variable][discrepancy_type].add(
                        (subj_id, record_indices[i])
                    )
    
    def get_subject_id_from_df(self, df: pd.DataFrame, idx: int) -> Optional[str]:
        """Extract subject ID from a DataFrame row."""
        subject_cols = ['USUBJID', 'SUBJID', 'subject_id', 'SubjectID']
        for col in subject_cols:
            if col in df.columns:
                return str(df.loc[idx, col])
        return None
    
    def generate_report(self) -> Dict[str, Any]:
        """
        Generate comprehensive discrepancy report.
        
        Returns:
            Dictionary with detailed statistics
        """
        report = {
            'timestamp': datetime.now().isoformat(),
            'summary': {
                'total_subjects': len(self.total_subjects),
                'datasets_analyzed': list(self.tracking.keys()),
                'total_discrepancy_types': set()
            },
            'by_dataset': {},
            'by_variable': {},
            'by_discrepancy_type': {},
            'subject_level_summary': {}
        }
        
        # Collect all discrepancy types
        all_types = set()
        for dataset_data in self.tracking.values():
            for var_data in dataset_data.values():
                all_types.update(var_data.keys())
        report['summary']['total_discrepancy_types'] = len(all_types)
        
        # Build dataset-level report
        for dataset, var_data in self.tracking.items():
            dataset_subjects_with_disc = set()
            dataset_report = {
                'dataset': dataset,
                'total_subjects': len(self.dataset_subjects[dataset]),
                'subjects_with_discrepancies': 0,
                'subjects_without_discrepancies': 0,
                'variables': {}
            }
            
            for variable, disc_data in var_data.items():
                var_report = {
                    'variable': variable,
                    'discrepancy_types': {}
                }
                
                var_subjects_with_disc = set()
                
                for disc_type, subject_list in disc_data.items():
                    unique_subjects = set(subject_list)
                    var_subjects_with_disc.update(unique_subjects)
                    dataset_subjects_with_disc.update(unique_subjects)
                    
                    var_report['discrepancy_types'][disc_type] = {
                        'type': disc_type,
                        'affected_subjects': len(unique_subjects),
                        'affected_records': len(self.record_tracking[dataset][variable][disc_type]),
                        'subject_list': sorted(list(unique_subjects))[:10]  # First 10 for preview
                    }
                
                var_report['subjects_with_discrepancies'] = len(var_subjects_with_disc)
                var_report['subjects_without_discrepancies'] = (
                    len(self.dataset_subjects[dataset]) - len(var_subjects_with_disc)
                )
                
                dataset_report['variables'][variable] = var_report
            
            dataset_report['subjects_with_discrepancies'] = len(dataset_subjects_with_disc)
            dataset_report['subjects_without_discrepancies'] = (
                len(self.dataset_subjects[dataset]) - len(dataset_subjects_with_disc)
            )
            
            report['by_dataset'][dataset] = dataset_report
        
        # Build variable-level summary (across all datasets)
        var_summary = defaultdict(lambda: {
            'variable': None,
            'datasets': set(),
            'discrepancy_types': defaultdict(int),
            'total_affected_subjects': set()
        })
        
        for dataset, var_data in self.tracking.items():
            for variable, disc_data in var_data.items():
                var_summary[variable]['variable'] = variable
                var_summary[variable]['datasets'].add(dataset)
                for disc_type, subject_list in disc_data.items():
                    var_summary[variable]['discrepancy_types'][disc_type] += len(set(subject_list))
                    var_summary[variable]['total_affected_subjects'].update(subject_list)
        
        for var, data in var_summary.items():
            report['by_variable'][var] = {
                'variable': var,
                'datasets': list(data['datasets']),
                'discrepancy_types': dict(data['discrepancy_types']),
                'total_affected_subjects': len(data['total_affected_subjects'])
            }
        
        # Build discrepancy type summary
        disc_type_summary = defaultdict(lambda: {
            'type': None,
            'datasets': set(),
            'variables': set(),
            'affected_subjects': set()
        })
        
        for dataset, var_data in self.tracking.items():
            for variable, disc_data in var_data.items():
                for disc_type, subject_list in disc_data.items():
                    disc_type_summary[disc_type]['type'] = disc_type
                    disc_type_summary[disc_type]['datasets'].add(dataset)
                    disc_type_summary[disc_type]['variables'].add(variable)
                    disc_type_summary[disc_type]['affected_subjects'].update(subject_list)
        
        for disc_type, data in disc_type_summary.items():
            report['by_discrepancy_type'][disc_type] = {
                'type': disc_type,
                'datasets': list(data['datasets']),
                'variables': list(data['variables']),
                'affected_subjects': len(data['affected_subjects'])
            }
        
        # Subject-level summary
        subject_summary = defaultdict(lambda: {
            'subject_id': None,
            'datasets_affected': set(),
            'total_discrepancies': 0,
            'by_dataset': defaultdict(int)
        })
        
        for dataset, var_data in self.tracking.items():
            for variable, disc_data in var_data.items():
                for disc_type, subject_list in disc_data.items():
                    for subj_id in set(subject_list):
                        subject_summary[subj_id]['subject_id'] = subj_id
                        subject_summary[subj_id]['datasets_affected'].add(dataset)
                        subject_summary[subj_id]['total_discrepancies'] += 1
                        subject_summary[subj_id]['by_dataset'][dataset] += 1
        
        # Convert to list and limit for report
        subject_list = []
        for subj_id, data in list(subject_summary.items())[:50]:  # Top 50 subjects
            subject_list.append({
                'subject_id': subj_id,
                'datasets_affected': list(data['datasets_affected']),
                'total_discrepancies': data['total_discrepancies'],
                'by_dataset': dict(data['by_dataset'])
            })
        
        report['subject_level_summary'] = {
            'total_subjects': len(subject_summary),
            'subjects_with_discrepancies': len([s for s in subject_summary.values() if s['total_discrepancies'] > 0]),
            'subjects_without_discrepancies': len([s for s in subject_summary.values() if s['total_discrepancies'] == 0]),
            'sample_subjects': subject_list
        }
        
        return report
    
    def generate_detailed_table(self) -> pd.DataFrame:
        """
        Generate a detailed table showing all discrepancies.
        
        Returns:
            DataFrame with columns: Dataset, Variable, DiscrepancyType, AffectedSubjects, AffectedRecords
        """
        rows = []
        
        for dataset, var_data in self.tracking.items():
            for variable, disc_data in var_data.items():
                for disc_type, subject_list in disc_data.items():
                    unique_subjects = set(subject_list)
                    record_count = len(self.record_tracking[dataset][variable][disc_type])
                    
                    rows.append({
                        'Dataset': dataset,
                        'Variable': variable,
                        'DiscrepancyType': disc_type,
                        'AffectedSubjects': len(unique_subjects),
                        'AffectedRecords': record_count if record_count > 0 else len(unique_subjects),
                        'TotalSubjectsInDataset': len(self.dataset_subjects[dataset]),
                        'SubjectsWithoutDiscrepancy': len(self.dataset_subjects[dataset]) - len(unique_subjects),
                        'PercentageAffected': round(len(unique_subjects) / len(self.dataset_subjects[dataset]) * 100, 2) if len(self.dataset_subjects[dataset]) > 0 else 0
                    })
        
        return pd.DataFrame(rows)
