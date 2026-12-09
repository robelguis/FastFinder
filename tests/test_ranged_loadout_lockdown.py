from app.engine.generator import PF2eGenerator, _is_ranged_weapon_entry
from app.engine.concept_builder import ConceptToSheetBuilder


def test_reach_and_melee_weapons_are_not_ranged():
    assert not _is_ranged_weapon_entry("+1 Longspear")
    assert not _is_ranged_weapon_entry("+1 Glaive")
    assert not _is_ranged_weapon_entry("+1 Sickle")
    assert _is_ranged_weapon_entry("+1 Shortbow")
    assert _is_ranged_weapon_entry("Sling")


def test_dwarf_leaf_druid_with_shield_and_dedication_has_ranged_weapon():
    gen = PF2eGenerator()
    builder = ConceptToSheetBuilder(gen)
    prompt = (
        "I am a strong blooded Dwarf Druid of the order of the leaf "
        "with a Burr Shield and leather armor and order explorer animal order "
        "with a summoner dedication"
    )
    res = builder.build_lowest_level_sheet(prompt)
    sheet = res.get("sheet", res) if isinstance(res, dict) else res
    equip = sheet.get("equipment", {}) if isinstance(sheet, dict) else getattr(sheet, "equipment", None)
    strikes = (equip.get("strikes", []) if isinstance(equip, dict) else getattr(equip, "strikes", [])) or []
    names = [s.get("name", str(s)) if isinstance(s, dict) else getattr(s, "name", str(s)) for s in strikes]
    assert any(_is_ranged_weapon_entry(s) for s in strikes), (
        f"Expected at least one ranged weapon in strikes, got: {names}"
    )
