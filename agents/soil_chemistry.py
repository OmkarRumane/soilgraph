"""
agents/soil_chemistry.py

Deterministic soil-chemistry tool functions (design doc 3.3 / 6.2).
The Soil Chemistry Calculator agent only SELECTS which function to call and
interprets the result in prose; all arithmetic happens here, never in the LLM.

IMPORTANT: these are simplified, transparent estimation models intended for
planning-level guidance. Every model parameter is an explicit argument with a
documented default so a caller (or auditor) can see and override the
assumption. They are not substitutes for lab analysis or a registry-approved
quantification method.

All functions validate inputs and raise ValueError on impossible values.
"""

from dataclasses import dataclass

# Mass ratio of CO2 to C (44/12), used to express carbon as CO2-equivalent.
CO2_PER_C = 44.0 / 12.0


def _require(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(msg)


# --------------------------------------------------------------------------
# Nutrient balance
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class NutrientBalance:
    inputs_kg_ha: float
    removal_kg_ha: float
    balance_kg_ha: float     # inputs - removal (positive = surplus)
    status: str              # "deficit" | "balanced" | "surplus"


def nutrient_balance(
    applied_kg_ha: float,
    fixed_kg_ha: float,
    crop_removal_kg_ha: float,
    tolerance_kg_ha: float = 5.0,
) -> NutrientBalance:
    """Simple input-output budget for one nutrient on one field-year.

    inputs = fertiliser/manure applied + biologically fixed (e.g. legume
    cover crop N). removal = nutrient exported in harvested crop.
    Within +/- tolerance the budget is reported as balanced.
    """
    for name, v in (("applied", applied_kg_ha), ("fixed", fixed_kg_ha),
                    ("removal", crop_removal_kg_ha), ("tolerance", tolerance_kg_ha)):
        _require(v >= 0, f"{name} must be >= 0, got {v}")
    inputs = applied_kg_ha + fixed_kg_ha
    bal = inputs - crop_removal_kg_ha
    status = "balanced" if abs(bal) <= tolerance_kg_ha else ("surplus" if bal > 0 else "deficit")
    return NutrientBalance(round(inputs, 2), round(crop_removal_kg_ha, 2), round(bal, 2), status)


# --------------------------------------------------------------------------
# pH and lime requirement
# --------------------------------------------------------------------------

def lime_requirement_t_ha(
    current_ph: float,
    target_ph: float,
    buffer_t_per_ph_unit: float = 4.0,
    lime_cce_percent: float = 100.0,
) -> float:
    """Tonnes of agricultural lime per hectare to raise pH to target.

    buffer_t_per_ph_unit: tonnes of pure CaCO3 per ha needed to raise the
        plough layer by 1 pH unit. Depends on texture and organic matter
        (sandy ~2, loam ~4, clay/high-OM ~6+). DEFAULT IS AN ASSUMPTION.
    lime_cce_percent: calcium-carbonate equivalent of the lime product.
    """
    _require(0 < current_ph < 14 and 0 < target_ph < 14, "pH must be between 0 and 14")
    _require(buffer_t_per_ph_unit > 0, "buffer capacity must be > 0")
    _require(0 < lime_cce_percent <= 120, "lime CCE % must be in (0, 120]")
    if target_ph <= current_ph:
        return 0.0
    pure = (target_ph - current_ph) * buffer_t_per_ph_unit
    return round(pure / (lime_cce_percent / 100.0), 2)


def ph_trajectory(
    current_ph: float,
    years: int,
    annual_lime_t_ha: float = 0.0,
    buffer_t_per_ph_unit: float = 4.0,
    lime_cce_percent: float = 100.0,
    annual_acidification_ph: float = 0.05,
    max_ph: float = 7.5,
) -> list[float]:
    """Year-by-year pH (index 0 = current) under constant lime and acidification.

    Each year: pH += lime effect - background acidification (N fertiliser,
    leaching, crop removal). Liming cannot raise pH past max_ph.
    """
    _require(years >= 0, "years must be >= 0")
    _require(annual_lime_t_ha >= 0 and annual_acidification_ph >= 0, "inputs must be >= 0")
    _require(0 < current_ph < 14 and buffer_t_per_ph_unit > 0 and lime_cce_percent > 0,
             "invalid pH / buffer / CCE")
    lime_effect = (annual_lime_t_ha * lime_cce_percent / 100.0) / buffer_t_per_ph_unit
    ph, out = current_ph, [round(current_ph, 2)]
    for _ in range(years):
        ph = min(max(max_ph, ph), ph + lime_effect - annual_acidification_ph)
        out.append(round(ph, 2))
    return out


# --------------------------------------------------------------------------
# Soil organic carbon
# --------------------------------------------------------------------------

def soc_stock_t_ha(soc_percent: float, bulk_density_g_cm3: float, depth_cm: float = 30.0) -> float:
    """Soil organic carbon stock (t C/ha) = SOC% x bulk density x depth.

    t C/ha = (SOC% / 100) * BD (g/cm3) * depth (cm) * 100.
    """
    _require(0 <= soc_percent <= 60, "SOC % out of range")
    _require(0.3 <= bulk_density_g_cm3 <= 2.0, "bulk density out of plausible range")
    _require(depth_cm > 0, "depth must be > 0")
    return round(soc_percent / 100.0 * bulk_density_g_cm3 * depth_cm * 100.0, 2)


def soc_trajectory(
    initial_soc_t_ha: float,
    years: int,
    annual_carbon_input_t_ha: float,
    humification_fraction: float = 0.15,
    decay_rate: float = 0.02,
) -> list[float]:
    """First-order single-pool SOC model: C[t+1] = C[t] + h*I - k*C[t].

    annual_carbon_input_t_ha: carbon returned in residues, cover crops and
        amendments per year. humification_fraction (h): share of input
        stabilised as SOC. decay_rate (k): yearly fractional loss.
    Converges to the steady state h*I/k. DEFAULTS ARE ASSUMPTIONS.
    """
    _require(initial_soc_t_ha >= 0 and annual_carbon_input_t_ha >= 0, "inputs must be >= 0")
    _require(years >= 0, "years must be >= 0")
    _require(0 <= humification_fraction <= 1 and 0 < decay_rate < 1, "h in [0,1], k in (0,1)")
    c, out = initial_soc_t_ha, [round(initial_soc_t_ha, 3)]
    for _ in range(years):
        c = c + humification_fraction * annual_carbon_input_t_ha - decay_rate * c
        out.append(round(c, 3))
    return out


def soc_change_summary(trajectory: list[float]) -> dict[str, float]:
    """Total and per-year SOC change, plus the CO2-equivalent of the gain."""
    _require(len(trajectory) >= 2, "trajectory needs at least 2 points")
    years = len(trajectory) - 1
    delta = trajectory[-1] - trajectory[0]
    return {
        "delta_soc_t_c_ha": round(delta, 3),
        "annual_t_c_ha_yr": round(delta / years, 3),
        "annual_t_co2e_ha_yr": round(delta / years * CO2_PER_C, 3),
    }
