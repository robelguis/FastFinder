import re
import pytest

from app.engine.concept_builder import ConceptToSheetBuilder
from app.engine.foundry import export_to_foundry_actor
from app.engine.generator import PF2eGenerator
from app.engine.validator import audit_character_sheet


@pytest.fixture(scope="module")
def gen() -> PF2eGenerator:
    return PF2eGenerator()


def _max_allowed_mod_for_level(level: int) -> int:
    if level >= 20:
        return 6
    if level >= 10:
        return 5
    return 4


def _assert_sheet_clean(sheet_dict: dict, expected_level: int) -> None:
    assert int(sheet_dict["level"]) == expected_level
    cap = _max_allowed_mod_for_level(expected_level)
    for attr_name, val in sheet_dict["attributes"].items():
        assert val <= cap, f"Attribute {attr_name}={val} exceeds Level {expected_level} cap {cap}"

    for strike in sheet_dict.get("equipment", {}).get("strikes", []):
        strike_name = (strike.get("name") or "").lower()
        if expected_level < 2:
            assert "+1 " not in strike_name
        if expected_level < 10:
            assert "+2 " not in strike_name and "+3 " not in strike_name
        if expected_level < 4:
            assert "striking " not in strike_name

    for feat in sheet_dict.get("feats", []):
        cat = (feat.get("category") or "").lower()
        m = re.search(r"(?:target_level|level)\s*(\d+)", cat)
        if m:
            assert int(m.group(1)) <= expected_level, (
                f"Feat {feat.get('name')} ({feat.get('category')}) above Level {expected_level} survived step-down"
            )
        if expected_level < 2:
            assert "dedication" not in (feat.get("name") or "").lower(), (
                f"Dedication feat {feat.get('name')} survived step-down to Level {expected_level}"
            )

    audit = audit_character_sheet(sheet_dict)
    issues = getattr(audit, "issues", []) or []
    prereq_issues = [
        i for i in issues
        if (getattr(i, "category", None) or (i.get("category") if isinstance(i, dict) else None)) == "feat_prereqs"
    ]
    assert not prereq_issues, f"Unexpected feat_prereqs issues at Level {expected_level}: {prereq_issues}"


def test_level_up_and_step_down_prunes_high_level_artifacts(gen: PF2eGenerator):
    sheet_l1 = gen.generate(
        ancestry_name="Human",
        class_name="Fighter",
        background_name="Field Medic",
        level=1,
    )
    assert sheet_l1.level == 1

    sheet_l20 = gen.level_up(sheet_l1.model_dump(), 20, use_dedication=True)
    assert sheet_l20.level == 20

    # Step down 20 -> 2
    sheet_l2 = gen.level_up(sheet_l20.model_dump(), 2, use_dedication=False)
    _assert_sheet_clean(sheet_l2.model_dump(), 2)

    # Step down 2 -> 1 (dedications & +1 potency must also be pruned)
    sheet_back_to_1 = gen.level_up(sheet_l2.model_dump(), 1, use_dedication=False)
    _assert_sheet_clean(sheet_back_to_1.model_dump(), 1)

    # Verify Foundry export succeeds cleanly on the stepped-down sheet
    foundry_actor = export_to_foundry_actor(sheet_back_to_1)
    assert foundry_actor["system"]["details"]["level"]["value"] == 1


def test_multi_step_level_ladder_1_15_5_2(gen: PF2eGenerator):
    char = gen.generate(ancestry_name="Dwarf", class_name="Ranger", level=1).model_dump()
    for target in (15, 5, 2):
        up_or_down = gen.level_up(char, target, use_dedication=(target >= 2))
        char = up_or_down.model_dump()
        _assert_sheet_clean(char, target)


def test_concept_to_sheet_companion_and_gear_mapping(gen: PF2eGenerator, monkeypatch):
    builder = ConceptToSheetBuilder(gen)
    monkeypatch.setattr(builder, "_parse_with_gemini", lambda _text: {})

    payload = builder.build_lowest_level_sheet(
        "A rugged dwarf fighter with a warhammer, steel shield, and a badger companion"
    )
    assert payload.get("character_class", "").lower() == "fighter"
    assert payload.get("ancestry", "").lower() == "dwarf"
    assert int(payload.get("level") or 1) >= 2
    assert payload.get("companion") is not None, "Expected a companion on sheet when companion is requested"

    gear_blob = " ".join(
        [
            *[str(g) for g in (payload.get("equipment", {}).get("gear") or [])],
            *[str(s.get("name", "")) for s in (payload.get("equipment", {}).get("strikes") or [])],
        ]
    ).lower()
    assert "hammer" in gear_blob or "shield" in gear_blob


def test_concept_to_sheet_familiar_concept_has_familiar(gen: PF2eGenerator, monkeypatch):
    builder = ConceptToSheetBuilder(gen)
    monkeypatch.setattr(builder, "_parse_with_gemini", lambda _text: {})

    payload = builder.build_lowest_level_sheet(
        "A witch with a raven familiar who focuses on nature and medicine"
    )
    assert payload.get("character_class", "").lower() == "witch"
    assert payload.get("familiar") is not None or payload.get("companion") is not None


def test_concept_to_sheet_weapon_and_armor_mapping(gen: PF2eGenerator, monkeypatch):
    builder = ConceptToSheetBuilder(gen)
    monkeypatch.setattr(builder, "_parse_with_gemini", lambda _text: {})

    payload = builder.build_lowest_level_sheet(
        "A heavy armored champion with a greataxe and full plate"
    )
    assert payload.get("character_class", "").lower() == "champion"
    armor_text = str(payload.get("equipment", {}).get("armor") or "").lower()
    gear_blob = " ".join(
        [
            armor_text,
            *[str(g) for g in (payload.get("equipment", {}).get("gear") or [])],
            *[str(s.get("name", "")) for s in (payload.get("equipment", {}).get("strikes") or [])],
        ]
    ).lower()
    assert "greataxe" in gear_blob or "axe" in gear_blob or "plate" in gear_blob


def _all_sheet_partners(payload: dict) -> list[dict]:
    partners = []
    if isinstance(payload.get("companion"), dict):
        partners.append(payload["companion"])
    partners.extend(p for p in (payload.get("additional_partners") or []) if isinstance(p, dict))
    return partners


def test_concept_to_sheet_eidolon_and_construct_concepts(gen: PF2eGenerator, monkeypatch):
    builder = ConceptToSheetBuilder(gen)
    monkeypatch.setattr(builder, "_parse_with_gemini", lambda _text: {})

    eidolon_payload = builder.build_lowest_level_sheet(
        "A summoner bound to a fey eidolon"
    )
    assert eidolon_payload.get("character_class", "").lower() == "summoner"
    eidolon_partners = _all_sheet_partners(eidolon_payload)
    assert any("eidolon" in (p.get("creature_type") or "").lower() for p in eidolon_partners), (
        f"Expected an eidolon in companion/additional_partners, got: {eidolon_partners}"
    )

    construct_payload = builder.build_lowest_level_sheet(
        "An inventor with a clockwork construct companion"
    )
    assert construct_payload.get("character_class", "").lower() == "inventor"
    construct_partners = _all_sheet_partners(construct_payload)
    assert any("construct" in (p.get("creature_type") or "").lower() for p in construct_partners), (
        f"Expected a construct in companion/additional_partners, got: {construct_partners}"
    )


def test_catalog_provenance_metadata_present():
    import json
    from pathlib import Path

    valid_scopes = {"ORC_MECHANIC", "MIXED_SETTING_MECHANIC", "PAIZO_PRODUCT_IDENTITY"}
    data_dir = Path("data")
    checked = 0

    for fname in (
        "ancestries.json",
        "backgrounds.json",
        "classes.json",
        "equipment.json",
        "feats.json",
        "spells.json",
    ):
        items = json.loads((data_dir / fname).read_text(encoding="utf-8"))
        assert isinstance(items, list) and items
        for entry in items:
            prov = entry.get("provenance")
            assert isinstance(prov, dict), f"Missing provenance dict in {fname}: {entry.get('name')}"
            assert prov.get("license_scope") in valid_scopes
            checked += 1

    deities = json.loads((data_dir / "deities_domains.json").read_text(encoding="utf-8"))
    assert isinstance(deities, dict) and deities
    for section in deities.values():
        if isinstance(section, dict):
            for entry in section.values():
                if isinstance(entry, dict) and "provenance" in entry:
                    assert entry["provenance"].get("license_scope") in valid_scopes
                    checked += 1

    assert checked >= 13000


def test_rare_versatile_heritages_and_explicit_selection(gen: PF2eGenerator):
    from collections import Counter
    from app.engine.heritages import VERSATILE_HERITAGES

    versatile_names = {h["name"].lower() for h in VERSATILE_HERITAGES}

    explicit = gen.generate(ancestry_name="Bugbear", heritage_name="Nephilim", level=1).model_dump()
    assert (explicit.get("heritage") or "").lower() == "nephilim"

    rolled = Counter()
    for _ in range(150):
        sheet = gen.generate(ancestry_name="Bugbear", level=1).model_dump()
        rolled[(sheet.get("heritage") or "").lower()] += 1

    assert any(name in rolled for name in ("tangle-tooth bugbear", "vicious bugbear"))
    assert any(name in rolled for name in versatile_names), (
        f"Expected at least one rare versatile heritage across 150 rolls, got: {dict(rolled)}"
    )


def test_versatile_heritage_traits_and_senses(gen: PF2eGenerator):
    expected = {
        "Changeling": ("changeling", {"Low-Light Vision", "Darkvision"}),
        "Nephilim": ("nephilim", {"Low-Light Vision", "Darkvision"}),
        "Dragonblood": ("dragonblood", {"Low-Light Vision", "Darkvision"}),
        "Beastkin": ("beastkin", {"Low-Light Vision", "Darkvision"}),
        "Aiuvarin": ("elf", {"Low-Light Vision", "Darkvision"}),
        "Dromaar": ("orc", {"Low-Light Vision", "Darkvision"}),
    }
    for heritage, (expected_trait, valid_senses) in expected.items():
        sheet = gen.generate(ancestry_name="Bugbear", heritage_name=heritage, level=1).model_dump()
        traits = {t.lower() for t in (sheet.get("traits") or [])}
        senses = set(sheet.get("senses") or [])
        assert expected_trait in traits, f"{heritage} missing trait {expected_trait}: {traits}"
        assert senses & valid_senses, f"{heritage} missing expected vision sense: {senses}"


def test_foundry_export_prepared_spontaneous_and_focus_spells(gen: PF2eGenerator):
    from app.engine.foundry import export_to_foundry_actor

    prepared_sheet = gen.generate(ancestry_name="Human", class_name="Wizard", level=9)
    prepared_actor = export_to_foundry_actor(prepared_sheet)
    prep_entries = [
        it for it in prepared_actor["items"]
        if it["type"] == "spellcastingEntry" and it["system"]["prepared"]["value"] == "prepared"
    ]
    assert len(prep_entries) == 1
    prep_entry_id = prep_entries[0]["_id"]
    linked_spells = [
        it for it in prepared_actor["items"]
        if it["type"] == "spell" and it["system"].get("location", {}).get("value") == prep_entry_id
    ]
    assert linked_spells, "Expected linked spells for high-level Wizard"
    assert max(it["system"]["level"]["value"] for it in linked_spells) >= 4

    spont_sheet = gen.generate(ancestry_name="Elf", class_name="Sorcerer", archetype_name="none", level=5)
    spont_actor = export_to_foundry_actor(spont_sheet)
    spont_entries = [
        it for it in spont_actor["items"]
        if it["type"] == "spellcastingEntry" and it["system"]["prepared"]["value"] == "spontaneous"
    ]
    assert len(spont_entries) == 1

    focus_sheet = gen.generate(ancestry_name="Human", class_name="Champion", level=3)
    focus_actor = export_to_foundry_actor(focus_sheet)
    if focus_sheet.focus_spells and focus_sheet.focus_spells.spells:
        focus_entries = [
            it for it in focus_actor["items"]
            if it["type"] == "spellcastingEntry" and it["system"]["prepared"]["value"] == "focus"
        ]
        assert len(focus_entries) == 1
        focus_entry_id = focus_entries[0]["_id"]
        focus_items = [
            it for it in focus_actor["items"]
            if it["type"] == "spell" and it["system"].get("category", {}).get("value") == "focus"
        ]
        assert focus_items
        assert all(it["system"].get("location", {}).get("value") == focus_entry_id for it in focus_items)


def test_foundry_export_separates_innate_and_cross_tradition_dedication_spells(gen: PF2eGenerator):
    from app.engine.foundry import export_to_foundry_actor

    sheet = gen.generate(ancestry_name="Human", class_name="Cleric", level=4)
    assert sheet.spellcasting is not None
    sheet.spellcasting.rank_1_spells.append(
        type(sheet.spellcasting.rank_1_spells[0])(
            name="Illusory Object (Innate)",
            rank=1,
            actions="2 actions",
            traits=["Illusion", "Arcane"],
            description="Cast as an innate spell once per day.",
        )
    )
    sheet.spellcasting.cantrips.append(
        type(sheet.spellcasting.cantrips[0])(
            name="Ray of Frost (Wizard)",
            rank=0,
            actions="2 actions",
            traits=["Cantrip", "Arcane", "Cold"],
            description="Granted by Wizard Dedication.",
        )
    )

    actor = export_to_foundry_actor(sheet)
    innate_entries = [
        it for it in actor["items"]
        if it["type"] == "spellcastingEntry" and it["system"]["prepared"]["value"] == "innate"
    ]
    assert len(innate_entries) == 1
    innate_id = innate_entries[0]["_id"]
    innate_spells = [
        it for it in actor["items"]
        if it["type"] == "spell" and it["name"] == "Illusory Object (Innate)"
    ]
    assert len(innate_spells) == 1
    assert innate_spells[0]["system"]["location"]["value"] == innate_id

    ded_entries = [
        it for it in actor["items"]
        if it["type"] == "spellcastingEntry" and "Wizard Dedication" in it["name"]
    ]
    assert len(ded_entries) == 1
    ded_id = ded_entries[0]["_id"]
    ded_spells = [
        it for it in actor["items"]
        if it["type"] == "spell" and it["name"] == "Ray of Frost (Wizard)"
    ]
    assert len(ded_spells) == 1
    assert ded_spells[0]["system"]["location"]["value"] == ded_id


def test_general_dedication_actions_skills_and_ritualist(gen: PF2eGenerator):
    sheet = gen.generate(
        ancestry_name="Vanara",
        heritage_name="Canopy Vanara",
        class_name="Bard",
        subclass_name="Polymath",
        archetype_name="Thaumaturge",
        level=5,
    )
    by_name = {f.name: f for f in sheet.feats}
    assert "Glimpse Vulnerability" in by_name
    assert "Thaumaturge Dedication" in by_name
    assert "Trained Skill:" in (by_name["Thaumaturge Dedication"].description or "")
    for feat_name, feat_obj in by_name.items():
        if "ritualist" in feat_name.lower():
            assert "Chosen Rituals (Rank <=" in (feat_obj.description or "")
