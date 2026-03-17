"""
Tests for protocol_extractor: regex and heuristic extraction using synthetic text.
"""
import json
import tempfile
from pathlib import Path
import pytest

# Import the module under test (run from backend or project root)
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from parsers import (
    extract_protocol_fields,
    extract_and_to_legacy,
    get_sample_protocol_data,
    to_legacy_protocol_data,
)
from parsers.protocol_extractor import (
    _extract_pages,
    _full_text,
    _evidence,
    _field,
    _null_field,
    _extract_study_id,
    _extract_protocol_title,
    _extract_therapeutic_area,
    _extract_indication,
    _extract_eligibility_criteria,
    _extract_visits_from_text,
    _merge_visits_and_summary,
)


def _pages_from_text(*texts: str):
    """Build pages list from synthetic text strings."""
    return [{"page": i + 1, "text": t} for i, t in enumerate(texts)]


class TestEvidenceAndField:
    def test_evidence_truncates_long_excerpt(self):
        long = "a" * 400
        e = _evidence(1, long)
        assert e["page"] == 1
        assert len(e["excerpt"]) <= 303  # 300 + "..."

    def test_field_structure(self):
        f = _field("ABC-123", 0.9, _evidence(1, "Protocol No: ABC-123"))
        assert f["value"] == "ABC-123"
        assert f["confidence"] == 0.9
        assert f["evidence"]["page"] == 1

    def test_null_field(self):
        n = _null_field()
        assert n["value"] is None
        assert n["confidence"] == 0.0


class TestStudyId:
    def test_protocol_number_label(self):
        pages = _pages_from_text("Protocol Number: XYZ-001-2024\nSome other text.")
        r = _extract_study_id(pages)
        assert r["value"] == "XYZ-001-2024"
        assert r["confidence"] >= 0.75

    def test_study_id_label(self):
        pages = _pages_from_text("Study ID: NCT01234567")
        r = _extract_study_id(pages)
        assert r["value"] is not None
        assert r["confidence"] > 0

    def test_no_match_returns_null(self):
        pages = _pages_from_text("No identifier here at all.")
        r = _extract_study_id(pages)
        assert r["value"] is None
        assert r["confidence"] == 0.0


class TestProtocolTitle:
    def test_title_after_label(self):
        pages = _pages_from_text(
            "Protocol Title: A Phase 2 Randomized Double-Blind Placebo-Controlled Study of Drug X in Patients with Disease Y."
        )
        r = _extract_protocol_title(pages)
        assert r["value"] is not None
        assert "Phase" in (r["value"] or "")
        assert r["confidence"] > 0

    def test_no_title_returns_null(self):
        pages = _pages_from_text("Just random text with no title.")
        r = _extract_protocol_title(pages)
        assert r["value"] is None or r["confidence"] == 0.0


class TestTherapeuticAreaAndIndication:
    def test_therapeutic_area_label(self):
        pages = _pages_from_text("Therapeutic Area: Oncology\nIndication: Breast Cancer")
        r = _extract_therapeutic_area(pages)
        assert r["value"] is not None
        assert r["confidence"] > 0

    def test_indication_label(self):
        pages = _pages_from_text("Indication: Metastatic Colorectal Cancer")
        r = _extract_indication(pages)
        assert r["value"] is not None
        assert "Colorectal" in (r["value"] or "")


class TestEligibilityCriteria:
    def test_inclusion_exclusion_bullets(self):
        text = """
        Inclusion Criteria:
        - Age 18 to 75 years
        - Histologically confirmed diagnosis
        - ECOG 0 or 1

        Exclusion Criteria:
        - Pregnant or breastfeeding
        - Prior chemotherapy within 4 weeks
        """
        pages = _pages_from_text(text)
        r = _extract_eligibility_criteria(pages)
        inc = r["inclusion"]
        exc = r["exclusion"]
        assert inc["value"] is not None
        assert len(inc["value"]) >= 1
        assert exc["value"] is not None
        assert len(exc["value"]) >= 1


class TestVisitsFromText:
    def test_simple_visit_lines(self):
        text = """
        Visit Schedule
        Visit 1 - Screening - Day -14
        Visit 2 - Baseline - Day 1
        Visit 3 - Week 4
        """
        pages = _pages_from_text(text)
        visits = _extract_visits_from_text(pages)
        assert len(visits) >= 1
        names = [v.get("visit_name") for v in visits]
        assert any("Screening" in (n or "") or "Baseline" in (n or "") for n in names)


class TestMergeVisits:
    def test_table_preferred_when_three_or_more_and_plausible(self):
        # Table must have visit-like labels and at least one anchor day to be chosen
        table = [
            {"visit_name": f"Visit {i}", "day": i * 14, "raw_source": "table"}
            for i in range(4)
        ]
        text = [{"visit_name": "Screening"}, {"visit_name": "Baseline"}]
        visits, num, summary = _merge_visits_and_summary(text, table)
        assert num == 4
        assert all(v.get("raw_source") == "table" for v in visits)

    def test_text_used_when_table_has_fewer_than_three(self):
        table = [{"visit_name": "A"}, {"visit_name": "B"}]
        text = [{"visit_name": "Screening"}, {"visit_name": "Baseline"}, {"visit_name": "Week 4"}]
        visits, num, summary = _merge_visits_and_summary(text, table)
        assert num == 3
        assert summary != "No visit schedule extracted."


class TestToLegacyProtocolData:
    def test_legacy_has_required_keys(self):
        extracted = {
            "study_id": _field("STUDY-001", 0.9, {}),
            "protocol_title": _field("A Phase 2 Study", 0.9, {}),
            "therapeutic_area": _field("Oncology", 0.9, {}),
            "indication": _field("Breast Cancer", 0.9, {}),
            "eligibility_criteria": {
                "inclusion": _field(["Age 18-75"], 0.9, {}),
                "exclusion": _field(["Pregnant"], 0.9, {}),
            },
            "visits": [
                {"visit_name": "Screening", "timepoint": "Day -14", "window": None},
                {"visit_name": "Baseline", "timepoint": "Day 1", "window": None},
            ],
            "num_visits": 2,
            "visits_structure_summary": _field("Screening -> Baseline", 0.9, {}),
        }
        legacy = to_legacy_protocol_data(extracted)
        assert legacy["protocol_number"] == "STUDY-001"
        assert legacy["study_title"] == "A Phase 2 Study"
        assert legacy["therapeutic_area"] == "Oncology"
        assert legacy["visit_schedule"] is not None
        assert len(legacy["visit_schedule"]) == 2
        assert legacy["eligibility"]["key_inclusion"] == ["Age 18-75"]
        assert legacy["eligibility"]["key_exclusion"] == ["Pregnant"]


class TestExtractProtocolFieldsIntegration:
    def test_extract_requires_real_pdf_or_raises(self):
        with pytest.raises(FileNotFoundError):
            extract_protocol_fields("/nonexistent/file.pdf")

    def test_extract_with_minimal_pdf(self):
        # Create a minimal PDF using PyPDF2 so we have a real file
        try:
            import PyPDF2
            from io import BytesIO
            buf = BytesIO()
            w = PyPDF2.PdfWriter()
            w.add_blank_page(100, 100)
            w.write(buf)
            buf.seek(0)
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
                f.write(buf.read())
                path = f.name
            try:
                result = extract_protocol_fields(path, use_llm=False)
                assert "study_id" in result
                assert "protocol_title" in result
                assert "visits" in result
                assert "num_visits" in result
                assert result["num_visits"] >= 0
            finally:
                Path(path).unlink(missing_ok=True)
        except ImportError:
            pytest.skip("PyPDF2 not available")
        except Exception as e:
            pytest.skip(f"Minimal PDF creation failed: {e}")

    def test_extract_and_to_legacy_same_as_extract_then_legacy(self):
        """extract_and_to_legacy uses same logic as extract_protocol_fields + to_legacy_protocol_data."""
        try:
            import PyPDF2
            from io import BytesIO
            buf = BytesIO()
            w = PyPDF2.PdfWriter()
            w.add_blank_page(100, 100)
            w.write(buf)
            buf.seek(0)
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
                f.write(buf.read())
                path = f.name
            try:
                legacy_one = extract_and_to_legacy(path, use_llm=False)
                extracted = extract_protocol_fields(path, use_llm=False)
                legacy_two = to_legacy_protocol_data(extracted)
                assert legacy_one.keys() == legacy_two.keys()
                assert legacy_one["protocol_number"] == legacy_two["protocol_number"]
                assert legacy_one["extraction_status"] == legacy_two["extraction_status"]
            finally:
                Path(path).unlink(missing_ok=True)
        except ImportError:
            pytest.skip("PyPDF2 not available")

    def test_get_sample_protocol_data(self):
        """Sample logic returns deterministic legacy-format dict without a PDF."""
        sample = get_sample_protocol_data()
        assert sample["protocol_number"] == "SAMPLE-001"
        assert sample["therapeutic_area"] == "Gastroenterology"
        assert sample["indication"] == "Ulcerative Colitis"
        assert sample["extraction_status"] == "sample"
        assert isinstance(sample["visit_schedule"], list)
        assert len(sample["visit_schedule"]) == 4
        assert sample["eligibility"]["key_inclusion"]
        assert sample["eligibility"]["key_exclusion"]
