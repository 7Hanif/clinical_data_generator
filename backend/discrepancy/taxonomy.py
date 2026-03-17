"""
SDTM Discrepancy Taxonomy – Realistic check IDs and message templates.
Used for injection, error summary, and reporting. Messages match user-facing wording.
"""

# Flat list of all check IDs with message template (for formatting: {field}, {visit}, {domain}, {value}, etc.)
CHECK_MESSAGE_TEMPLATES = {
    # 1. Completeness
    "COMP-01": "Missing required field: {field}",
    "COMP-02": "Required visit missing: {visit}",
    "COMP-03": "Expected assessment missing at {visit}: {domain}",
    "COMP-04": "Partial date information for {domain}",
    "COMP-05": "Missing baseline assessment: {test}",
    "COMP-06": "Visit date missing for {visit}",
    # 2. Data format & type
    "FMT-01": "Invalid date: {field}={value}",
    "FMT-02": "Non-numeric value in numeric field: {field}={value}",
    "FMT-03": "Invalid or missing unit for {test}: {unit}",
    "FMT-04": "Invalid value for {field}: {value}",
    # 3. Range / outlier
    "RNG-01": "Lab result outside normal range: {test}={value}",
    "RNG-02": "Lab extreme outlier: {test}={value}",
    "RNG-03": "Vital sign out of range: {test}={value}",
    "RNG-04": "Improbable anthropometric value: {test}={value}",
    # 4. Date chronology
    "CHR-01": "Event date before consent: AE on {date}",
    "CHR-02": "Dosing before randomization: {date}",
    "CHR-03": "Assessment before screening: {domain} on {date}",
    "CHR-04": "End date precedes start date in {domain}",
    "CHR-05": "Visit outside subject participation window: {visit}",
    # 5. Cross-domain consistency
    "CON-01": "Sex/pregnancy inconsistency",
    "CON-02": "Death status inconsistent with disposition",
    "CON-03": "Seriousness mismatch for AE {aeseq}",
    "CON-04": "Conmed outside treatment period: {drug}",
    "CON-05": "Prohibited medication used: {drug}",
    "CON-06": "Subject identity conflict for {usubjid}",
    # 6. Duplicate record
    "DUP-01": "Duplicate record detected in {domain}",
    "DUP-02": "Duplicate key record in {domain}: {key}",
    # 7. Visit window
    "VIS-01": "Visit outside window: {visit}",
    "VIS-02": "Visit out of sequence for subject",
    "VIS-03": "Required assessment missing at {visit}: {assessment}",
    # 8. Reconciliation (EDC vs external)
    "REC-01": "Subject mismatch between sources: {sourceA} vs {sourceB}",
    "REC-02": "Visit alignment mismatch: {vendor_visit}",
    "REC-03": "Date/time mismatch between sources",
    "REC-04": "Missing vendor data for completed assessment",
    "REC-05": "Unexpected vendor data received",
    "REC-06": "Unit mismatch between sources for {test}",
    # 9. Coding quality
    "COD-01": "Uncoded term in {domain}: {term}",
    "COD-02": "Coding dictionary version inconsistency",
    "COD-03": "Auto-coded term requires review: {term}",
}


def get_message(check_id: str, **kwargs) -> str:
    """Format message for a check. Unknown check_id returns check_id as message."""
    template = CHECK_MESSAGE_TEMPLATES.get(check_id, str(check_id))
    try:
        return template.format(**kwargs)
    except KeyError:
        return template


# Full taxonomy for UI/config. Frontend expects category -> subcategories[] -> checks[].
# We use one subcategory "checks" per category so the UI shows subcategories and percentage toggles.
def _cat(id_, name, description, checks_list):
    return {
        "id": id_,
        "name": name,
        "description": description,
        "subcategories": [
            {"id": "checks", "name": "Checks", "checks": checks_list}
        ],
    }

COMPLETE_TAXONOMY = {
    "categories": [
        _cat("completeness", "1. Completeness discrepancies", "Missing or incomplete required data", [
            {"id": "COMP-01", "name": "Missing mandatory field", "condition": "any required variable for the record is null/blank", "message": "Missing required field: {field}", "default_pct": 5},
            {"id": "COMP-02", "name": "Missing expected visit", "condition": "a required visit (per schedule) has no SV record", "message": "Required visit missing: {visit}", "default_pct": 3},
            {"id": "COMP-03", "name": "Missing expected form/domain at a visit", "condition": "visit exists but expected domain/form record is missing", "message": "Expected assessment missing at {visit}: {domain}", "default_pct": 4},
            {"id": "COMP-04", "name": "Partial date", "condition": "start date present but end date required and missing (or vice versa)", "message": "Partial date information for {domain}", "default_pct": 8},
            {"id": "COMP-05", "name": "Missing baseline assessment", "condition": "baseline visit exists but baseline-required measurement missing", "message": "Missing baseline assessment: {test}", "default_pct": 4},
            {"id": "COMP-06", "name": "Missing visit date", "condition": "visit record exists but visit date is missing", "message": "Visit date missing for {visit}", "default_pct": 3},
        ]),
        _cat("format_type", "2. Data format & type discrepancies", "Invalid formats or types", [
            {"id": "FMT-01", "name": "Invalid date format", "condition": "any date fails ISO format or is impossible", "message": "Invalid date: {field}={value}", "default_pct": 5},
            {"id": "FMT-02", "name": "Non-numeric in numeric field", "condition": "numeric-expected field contains text", "message": "Non-numeric value in numeric field: {field}={value}", "default_pct": 4},
            {"id": "FMT-03", "name": "Invalid unit", "condition": "unit is missing or not in allowed unit set for that test", "message": "Invalid or missing unit for {test}: {unit}", "default_pct": 4},
            {"id": "FMT-04", "name": "Invalid categorical value", "condition": "value not in controlled terminology", "message": "Invalid value for {field}: {value}", "default_pct": 3},
        ]),
        _cat("range_outlier", "3. Range / outlier discrepancies", "Values outside reference or plausible range", [
            {"id": "RNG-01", "name": "Lab value outside reference range", "condition": "LBORRES outside provided normal range", "message": "Lab result outside normal range: {test}={value}", "default_pct": 8},
            {"id": "RNG-02", "name": "Lab extreme outlier", "condition": "lab value exceeds extreme threshold", "message": "Lab extreme outlier: {test}={value}", "default_pct": 3},
            {"id": "RNG-03", "name": "Vital sign outside threshold", "condition": "VS value outside configured clinical threshold", "message": "Vital sign out of range: {test}={value}", "default_pct": 6},
            {"id": "RNG-04", "name": "Weight/height improbable", "condition": "height/weight outside plausible human bounds", "message": "Improbable anthropometric value: {test}={value}", "default_pct": 2},
        ]),
        _cat("date_chronology", "4. Date chronology discrepancies", "Dates out of order or outside study window", [
            {"id": "CHR-01", "name": "Event before informed consent", "condition": "AE start date < consent date", "message": "Event date before consent: AE on {date}", "default_pct": 4},
            {"id": "CHR-02", "name": "Treatment before randomization", "condition": "first EX dose date < randomization date", "message": "Dosing before randomization: {date}", "default_pct": 2},
            {"id": "CHR-03", "name": "Assessment before screening", "condition": "assessment date < first study contact/screening date", "message": "Assessment before screening: {domain} on {date}", "default_pct": 3},
            {"id": "CHR-04", "name": "End date before start date", "condition": "end date < start date in any domain with start/end", "message": "End date precedes start date in {domain}", "default_pct": 4},
            {"id": "CHR-05", "name": "Visit date outside subject study period", "condition": "SV date outside consent to last participation", "message": "Visit outside subject participation window: {visit}", "default_pct": 4},
        ]),
        _cat("consistency", "5. Cross-domain consistency discrepancies", "Agreement between related data", [
            {"id": "CON-01", "name": "Sex vs pregnancy test inconsistency", "condition": "DM sex = Male AND pregnancy test performed/positive", "message": "Sex/pregnancy inconsistency", "default_pct": 2},
            {"id": "CON-02", "name": "Death vs disposition inconsistency", "condition": "death indicated but disposition not DEATH (or vice versa)", "message": "Death status inconsistent with disposition", "default_pct": 2},
            {"id": "CON-03", "name": "AE seriousness vs SAE flag mismatch", "condition": "AE marked serious in one system but not another", "message": "Seriousness mismatch for AE {aeseq}", "default_pct": 3},
            {"id": "CON-04", "name": "Conmed outside treatment window", "condition": "CM dates entirely outside EX treatment period", "message": "Conmed outside treatment period: {drug}", "default_pct": 4},
            {"id": "CON-05", "name": "Prohibited medication used", "condition": "CM medication in prohibited list during restricted period", "message": "Prohibited medication used: {drug}", "default_pct": 4},
            {"id": "CON-06", "name": "Duplicate subject identity conflict", "condition": "same USUBJID has conflicting DM key attributes", "message": "Subject identity conflict for {usubjid}", "default_pct": 1},
        ]),
        _cat("duplicates", "6. Duplicate record discrepancies", "Unintended duplicate records", [
            {"id": "DUP-01", "name": "Exact duplicate record", "condition": "all key fields identical within a domain record set", "message": "Duplicate record detected in {domain}", "default_pct": 3},
            {"id": "DUP-02", "name": "Duplicate key (domain-specific)", "condition": "duplicate by unique key (e.g. USUBJID+VISIT+TESTCD+DT)", "message": "Duplicate key record in {domain}: {key}", "default_pct": 2},
        ]),
        _cat("visit_window", "7. Visit window discrepancies", "Visits within protocol windows", [
            {"id": "VIS-01", "name": "Visit outside protocol window", "condition": "visit date not within allowed window around target day", "message": "Visit outside window: {visit}", "default_pct": 5},
            {"id": "VIS-02", "name": "Visit out of sequence", "condition": "visit number/date order violates expected sequence", "message": "Visit out of sequence for subject", "default_pct": 3},
            {"id": "VIS-03", "name": "Missing required assessment at visit", "condition": "visit occurs but required assessment missing", "message": "Required assessment missing at {visit}: {assessment}", "default_pct": 5},
        ]),
        _cat("reconciliation", "8. Reconciliation discrepancies (EDC vs external)", "EDC vs vendor/source alignment", [
            {"id": "REC-01", "name": "Subject ID mismatch", "condition": "subject exists in one source but not the other", "message": "Subject mismatch between sources: {sourceA} vs {sourceB}", "default_pct": 2},
            {"id": "REC-02", "name": "Visit mismatch", "condition": "vendor record visit cannot be mapped to EDC visit", "message": "Visit alignment mismatch: {vendor_visit}", "default_pct": 4},
            {"id": "REC-03", "name": "Date/time mismatch", "condition": "same expected record differs by > allowed tolerance", "message": "Date/time mismatch between sources", "default_pct": 4},
            {"id": "REC-04", "name": "Missing external result", "condition": "EDC shows assessment done but no vendor result received", "message": "Missing vendor data for completed assessment", "default_pct": 4},
            {"id": "REC-05", "name": "Unexpected external result", "condition": "vendor sends result when no corresponding expected assessment", "message": "Unexpected vendor data received", "default_pct": 3},
            {"id": "REC-06", "name": "Unit inconsistency", "condition": "same test has different units across sources", "message": "Unit mismatch between sources for {test}", "default_pct": 4},
        ]),
        _cat("coding", "9. Coding quality discrepancies", "Dictionary coding compliance", [
            {"id": "COD-01", "name": "Uncoded term", "condition": "AE/CM term present but no dictionary code assigned", "message": "Uncoded term in {domain}: {term}", "default_pct": 5},
            {"id": "COD-02", "name": "Dictionary version inconsistency", "condition": "multiple MedDRA/WHODrug versions used within study", "message": "Coding dictionary version inconsistency", "default_pct": 2},
            {"id": "COD-03", "name": "Auto-coded requires review", "condition": "term auto-coded but flagged for medical review", "message": "Auto-coded term requires review: {term}", "default_pct": 4},
        ]),
    ]
}

# Legacy: map old category names to new (for engine config targets)
CATEGORY_ALIASES = {
    "completeness": "completeness",
    "range_checks": "range_outlier",
    "consistency": "consistency",
    "date_chronology": "date_chronology",
    "duplicates": "duplicates",
    "visit_windows": "visit_window",
    "protocol_deviations": "consistency",  # CON-04, CON-05
    "sae_reconciliation": "consistency",
    "medication_reconciliation": "consistency",
    "edc_lab_reconciliation": "reconciliation",
    "edc_irt_reconciliation": "reconciliation",
    "edc_ecg_reconciliation": "reconciliation",
    "medical_coding": "coding",
    "format_type": "format_type",
    "range_outlier": "range_outlier",
    "visit_window": "visit_window",
    "reconciliation": "reconciliation",
    "coding": "coding",
}
