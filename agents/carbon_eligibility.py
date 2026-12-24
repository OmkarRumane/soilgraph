"""
agents/carbon_eligibility.py

Deterministic carbon-credit eligibility rule engine (design doc 3.3 / 6.2).
The Carbon Credit Eligibility agent calls evaluate(); the LLM never computes
credits or decides eligibility itself, it only explains the returned report.

A Methodology is plain configuration (practices, thresholds, buffer pool,
leakage, required evidence). The bundled ILLUSTRATIVE_METHODOLOGY is a
teaching/demo configuration, NOT a registry-certified methodology (e.g. it
is not Verra VM0042). Real registry parameters must be supplied by the user
from the methodology document.

Every evaluation returns a full audit trail (one Check per rule with the
inputs it used), supporting MRV-style traceability (design doc 6.3).
"""

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class Status(str, Enum):
    ELIGIBLE = "eligible"
    NEEDS_REVIEW = "needs_review"      # rules pass but evidence is missing
    NOT_ELIGIBLE = "not_eligible"


@dataclass(frozen=True)
class Methodology:
    name: str
    registry: str
    eligible_practices: frozenset[str]
    min_project_years: int
    min_area_ha: float
    min_net_tco2e_per_year: float          # project-level, after deductions
    buffer_pool_percent: float             # non-permanence deduction
    leakage_percent: float                 # leakage deduction
    required_evidence: frozenset[str]      # documents needed for verification
    illustrative: bool = False


ILLUSTRATIVE_METHODOLOGY = Methodology(
    name="Illustrative soil carbon methodology (demo only)",
    registry="none - not certified",
    eligible_practices=frozenset({"cover cropping", "no-till", "biochar application",
                                  "crop rotation", "compost application"}),
    min_project_years=5,
    min_area_ha=10.0,
    min_net_tco2e_per_year=50.0,
    buffer_pool_percent=20.0,
    leakage_percent=5.0,
    required_evidence=frozenset({"baseline soil samples", "land tenure proof",
                                 "management records"}),
    illustrative=True,
)


def load_methodology(path: str) -> Methodology:
    """Reads registry parameters from a JSON file whose keys match Methodology."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("eligible_practices", "required_evidence"):
        data[key] = frozenset(item.strip().lower() for item in data[key])
    return Methodology(**data)


@dataclass(frozen=True)
class PlanPractice:
    name: str
    area_ha: float
    annual_tco2e_per_ha: float             # expected sequestration, from tools/literature
    source_citation: str | None = None     # provenance of the rate


@dataclass(frozen=True)
class Check:
    rule: str
    passed: bool
    detail: str


@dataclass
class EligibilityReport:
    status: Status
    gross_tco2e_per_year: float
    net_tco2e_per_year: float
    total_net_credits: float               # net/year x project years
    eligible_practices: list[str] = field(default_factory=list)
    excluded_practices: list[str] = field(default_factory=list)
    missing_evidence: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    methodology: str = ""


def evaluate(
    practices: list[PlanPractice],
    project_years: int,
    evidence_provided: set[str],
    methodology: Methodology = ILLUSTRATIVE_METHODOLOGY,
) -> EligibilityReport:
    if project_years < 0:
        raise ValueError("project_years must be >= 0")
    for p in practices:
        if p.area_ha < 0:
            raise ValueError(f"area_ha must be >= 0 for {p.name}")

    checks: list[Check] = []
    eligible, excluded = [], []
    gross = 0.0
    for p in practices:
        key = p.name.strip().lower()
        if key in methodology.eligible_practices:
            eligible.append(p.name)
            gross += p.area_ha * max(p.annual_tco2e_per_ha, 0.0)   # no negative credits
        else:
            excluded.append(p.name)
    # Area counted once per distinct eligible practice area; use the largest
    # single-practice area as the project area to avoid double counting
    # stacked practices on the same land.
    area_total = max((p.area_ha for p in practices
                      if p.name.strip().lower() in methodology.eligible_practices), default=0.0)

    deduction = (methodology.buffer_pool_percent + methodology.leakage_percent) / 100.0
    net = round(gross * (1.0 - deduction), 3)
    total = round(net * project_years, 3)

    def add(rule: str, passed: bool, detail: str) -> None:
        checks.append(Check(rule, passed, detail))

    add("eligible_practice_present", bool(eligible),
        f"eligible: {eligible or 'none'}; excluded: {excluded or 'none'}")
    add("min_project_years", project_years >= methodology.min_project_years,
        f"{project_years} years vs required {methodology.min_project_years}")
    add("min_area_ha", area_total >= methodology.min_area_ha,
        f"{area_total} ha vs required {methodology.min_area_ha}")
    add("min_net_sequestration", net >= methodology.min_net_tco2e_per_year,
        f"net {net} tCO2e/yr (gross {round(gross, 3)} less "
        f"{methodology.buffer_pool_percent}% buffer and {methodology.leakage_percent}% leakage) "
        f"vs required {methodology.min_net_tco2e_per_year}")

    have = {e.strip().lower() for e in evidence_provided}
    missing = sorted(e for e in methodology.required_evidence if e not in have)
    add("required_evidence", not missing,
        "all present" if not missing else f"missing: {missing}")

    hard_fail = [c for c in checks if c.rule != "required_evidence" and not c.passed]
    if hard_fail:
        status = Status.NOT_ELIGIBLE
    elif missing:
        status = Status.NEEDS_REVIEW
    else:
        status = Status.ELIGIBLE

    return EligibilityReport(
        status=status,
        gross_tco2e_per_year=round(gross, 3),
        net_tco2e_per_year=net,
        total_net_credits=total,
        eligible_practices=eligible,
        excluded_practices=excluded,
        missing_evidence=missing,
        checks=checks,
        methodology=methodology.name + (" [ILLUSTRATIVE]" if methodology.illustrative else ""),
    )
