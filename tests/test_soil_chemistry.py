import pytest

from agents.soil_chemistry import (CO2_PER_C, lime_requirement_t_ha, nutrient_balance,
                                   ph_trajectory, soc_change_summary, soc_stock_t_ha, soc_trajectory)


def test_nutrient_balance_statuses():
    assert nutrient_balance(100, 40, 120).status == "surplus"      # +20
    assert nutrient_balance(60, 0, 120).status == "deficit"        # -60
    assert nutrient_balance(100, 20, 122).status == "balanced"     # -2 within tolerance
    assert nutrient_balance(100, 40, 120).balance_kg_ha == 20


def test_nutrient_balance_rejects_negative():
    with pytest.raises(ValueError):
        nutrient_balance(-1, 0, 10)


def test_lime_requirement():
    assert lime_requirement_t_ha(5.5, 6.5, buffer_t_per_ph_unit=4.0) == 4.0
    assert lime_requirement_t_ha(5.5, 6.5, 4.0, lime_cce_percent=80) == 5.0
    assert lime_requirement_t_ha(6.8, 6.5) == 0.0
    with pytest.raises(ValueError):
        lime_requirement_t_ha(15, 6.5)


def test_ph_trajectory_acidifies_without_lime_and_recovers_with_it():
    no_lime = ph_trajectory(6.0, 5)
    assert no_lime[0] == 6.0 and no_lime[-1] < 6.0 and len(no_lime) == 6
    limed = ph_trajectory(6.0, 5, annual_lime_t_ha=1.0)   # +0.25 - 0.05 per year
    assert limed[-1] > 6.9
    assert max(ph_trajectory(7.0, 20, annual_lime_t_ha=5)) <= 7.5


def test_soc_stock():
    # 2% SOC, BD 1.3, 30 cm -> 0.02*1.3*30*100 = 78 t C/ha
    assert soc_stock_t_ha(2.0, 1.3, 30) == 78.0


def test_soc_trajectory_steady_state_and_direction():
    t = soc_trajectory(40.0, 600, annual_carbon_input_t_ha=4.0)   # steady state 0.15*4/0.02 = 30
    assert abs(t[-1] - 30.0) < 0.05
    rising = soc_trajectory(20.0, 10, 4.0)
    assert all(b > a for a, b in zip(rising, rising[1:]))


def test_soc_change_summary_co2e():
    s = soc_change_summary([30.0, 31.0, 32.0])
    assert s["annual_t_c_ha_yr"] == 1.0
    assert s["annual_t_co2e_ha_yr"] == round(CO2_PER_C, 3)


def test_alkaline_soil_is_not_snapped_to_the_liming_cap():
    assert ph_trajectory(8.4, 3) == [8.4, 8.35, 8.3, 8.25]
