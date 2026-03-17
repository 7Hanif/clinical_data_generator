"""
ALS SubjectState: per-subject state for consistent generation (demographics, visits, conditions, meds, exposure, AEs).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional


@dataclass
class SubjectState:
    """State for one subject: ids, demographics, visit dates, conditions, meds, exposure, ae_events.
    age and birth_date are kept consistent: birth_date = reference_date - age years."""
    subject_id: str
    site_id: str
    age: int
    birth_date: datetime  # derived from age so age and birth_date are consistent
    sex: str
    race: str
    ethnic: str
    baseline_date: datetime
    enrollment_date: datetime
    end_of_study_date: datetime
    visit_dates: Dict[str, datetime]  # visit_name -> date
    conditions: List[Dict[str, Any]] = field(default_factory=list)
    meds: List[Dict[str, Any]] = field(default_factory=list)
    exposure: List[Dict[str, Any]] = field(default_factory=list)
    ae_events: List[Dict[str, Any]] = field(default_factory=list)
    disposition: Optional[str] = None
    # Latent (for variance)
    risk: float = 0.5
    severity: float = 0.5
    compliance: float = 0.9


def create_subject_states(
    num_subjects: int,
    visit_schedule: List[Dict[str, Any]],
    study_start: Optional[datetime] = None,
    seed: Optional[int] = None,
) -> List[SubjectState]:
    """Create SubjectState for each subject. visit_schedule: list of {name, day, window}."""
    if seed is not None:
        random.seed(seed)
    study_start = study_start or datetime(2024, 1, 1)
    states = []
    for i in range(1, num_subjects + 1):
        subj_id = f"SUBJ-{i:04d}"
        site_id = f"SITE{random.randint(1, 20):02d}"
        enroll_offset = random.randint(0, 90)
        enrollment_date = study_start + timedelta(days=enroll_offset)
        baseline_offset = random.randint(-14, 0)
        baseline_date = enrollment_date + timedelta(days=baseline_offset)
        last_day = max((v.get("day") or 0 for v in visit_schedule), default=365)
        end_of_study_date = baseline_date + timedelta(days=last_day + 30)
        visit_dates = {}
        for v in visit_schedule:
            day = v.get("day") or 0
            window = v.get("window") or 3
            if isinstance(window, (int, float)):
                jitter = random.randint(-int(window), int(window))
            else:
                jitter = 0
            visit_dates[v.get("name") or str(day)] = baseline_date + timedelta(days=day + jitter)
        # Age first, then birth_date so they are always consistent (no "birth last year, age 70")
        age_years = random.randint(18, 75)
        birth_date = baseline_date - timedelta(days=age_years * 365 + random.randint(0, 364))
        states.append(SubjectState(
            subject_id=subj_id,
            site_id=site_id,
            age=age_years,
            birth_date=birth_date,
            sex=random.choice(["M", "F"]),
            race=random.choice(["WHITE", "BLACK OR AFRICAN AMERICAN", "ASIAN", "OTHER"]),
            ethnic=random.choice(["HISPANIC OR LATINO", "NOT HISPANIC OR LATINO"]),
            baseline_date=baseline_date,
            enrollment_date=enrollment_date,
            end_of_study_date=end_of_study_date,
            visit_dates=visit_dates,
            risk=random.random(),
            severity=random.random(),
            compliance=0.7 + 0.3 * random.random(),
        ))
    return states
