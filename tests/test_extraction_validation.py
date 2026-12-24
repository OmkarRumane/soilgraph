"""Unit tests for triple validation (no LLM / DB required)."""
from graph.extraction_pipeline import ExtractedTriple, _grounded, _is_valid


def T(s, st, rel, o, ot, c=0.9):
    return ExtractedTriple(subject=s, subject_type=st, relation=rel, object=o, object_type=ot, confidence=c)


TEXT = "Cover cropping with legumes fixes nitrogen. Maize depletes nitrogen."


def test_valid_triple_accepted():
    assert _is_valid(T("Cover cropping", "Practice", "fixesNutrient", "Nitrogen", "Nutrient"), TEXT)


def test_wrong_endpoint_types_rejected():
    assert not _is_valid(T("Nitrogen", "Nutrient", "fixesNutrient", "Cover cropping", "Practice"), TEXT)


def test_organism_mistyped_as_crop_rejected():
    t = T("Soil organisms", "Crop", "depletes", "Nitrogen", "Nutrient")
    assert not _is_valid(t, "Soil organisms deplete nitrogen.")


def test_generic_name_rejected():
    assert not _is_valid(T("Monocultures", "Crop", "depletes", "Nutrient", "Nutrient"), "Monocultures deplete nutrient.")


def test_long_clause_rejected():
    long = "Interactions between the soil mineral matrix, plants and microbes"
    assert not _is_valid(T("Soil fertility", "SoilProperty", "affectedBy", long, "Practice"), long + " soil fertility")


def test_ungrounded_entity_rejected():
    assert not _is_valid(T("Biochar application", "Practice", "fixesNutrient", "Nitrogen", "Nutrient"), TEXT)


def test_self_loop_rejected():
    assert not _is_valid(T("Maize", "Crop", "precedesWell", "Maize", "Crop"), TEXT)


def test_non_action_practice_names_rejected():
    assert not _is_valid(T("Soil biodiversity", "Practice", "improves", "Soil structure", "SoilProperty"),
                         "Soil biodiversity improves soil structure.")
    assert not _is_valid(T("Nutrient storage in SOM", "Practice", "fixesNutrient", "Nitrogen", "Nutrient"),
                         "Nutrient storage in SOM fixes nitrogen.")


def test_action_practice_names_accepted():
    for name in ("Cover cropping", "No-till", "Biochar application", "Crop rotation", "Compost application"):
        assert _is_valid(T(name, "Practice", "fixesNutrient", "Nitrogen", "Nutrient"), f"{name} fixes nitrogen.")


def test_short_names_ground_as_whole_words():
    assert _grounded("pH", "Lime application raises pH.")
    assert _grounded("CEC", "Biochar improves CEC")
    assert not _grounded("pH", "Phosphorus is depleted")


def test_region_soil_and_evidence_relations_accepted():
    cases = [
        ("Deccan plateau", "Region", "hasClimate", "Semi-arid", "ClimateType"),
        ("Deccan plateau", "Region", "hasSoilType", "Vertisol", "SoilType"),
        ("Soil pH", "SoilProperty", "dependsOn", "Vertisol", "SoilType"),
        ("VM0042", "CarbonMethodology", "requiresEvidence", "Baseline soil samples", "DocumentType"),
    ]
    for s, st, rel, o, ot in cases:
        assert _is_valid(T(s, st, rel, o, ot), f"{s} {o}"), rel
