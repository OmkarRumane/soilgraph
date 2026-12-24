import pytest

from agents.carbon_eligibility import (ILLUSTRATIVE_METHODOLOGY, PlanPractice, Status, evaluate)

EVIDENCE = {"baseline soil samples", "land tenure proof", "management records"}


def cover(area=100.0, rate=1.0):
    return PlanPractice("Cover cropping", area, rate, "doc.pdf, p.3")


def test_eligible_plan_and_deductions():
    r = evaluate([cover(100, 1.0)], project_years=10, evidence_provided=EVIDENCE)
    # gross 100; deductions 20% + 5% -> net 75/yr; total 750
    assert r.status == Status.ELIGIBLE
    assert r.gross_tco2e_per_year == 100.0 and r.net_tco2e_per_year == 75.0
    assert r.total_net_credits == 750.0
    assert all(c.passed for c in r.checks)


def test_missing_evidence_needs_review_not_rejected():
    r = evaluate([cover()], 10, {"land tenure proof"})
    assert r.status == Status.NEEDS_REVIEW
    assert r.missing_evidence == ["baseline soil samples", "management records"]


def test_short_project_not_eligible():
    r = evaluate([cover()], 3, EVIDENCE)
    assert r.status == Status.NOT_ELIGIBLE
    assert not next(c for c in r.checks if c.rule == "min_project_years").passed


def test_ineligible_practice_excluded():
    r = evaluate([PlanPractice("Deep ploughing", 100, 2.0)], 10, EVIDENCE)
    assert r.status == Status.NOT_ELIGIBLE and r.excluded_practices == ["Deep ploughing"]
    assert r.gross_tco2e_per_year == 0.0


def test_below_net_threshold_not_eligible():
    r = evaluate([cover(100, 0.5)], 10, EVIDENCE)   # net 37.5 < 50
    assert r.status == Status.NOT_ELIGIBLE


def test_negative_rate_never_creates_credits():
    r = evaluate([cover(100, -3.0)], 10, EVIDENCE)
    assert r.gross_tco2e_per_year == 0.0


def test_stacked_practices_do_not_double_count_area():
    r = evaluate([cover(8, 1.0), PlanPractice("No-till", 8, 1.0)], 10, EVIDENCE)
    assert not next(c for c in r.checks if c.rule == "min_area_ha").passed   # 8 ha < 10


def test_report_flags_illustrative_methodology():
    assert "ILLUSTRATIVE" in evaluate([cover()], 10, EVIDENCE).methodology


def test_invalid_input_rejected():
    with pytest.raises(ValueError):
        evaluate([cover(-1)], 10, EVIDENCE)
    with pytest.raises(ValueError):
        evaluate([cover()], -1, EVIDENCE)
