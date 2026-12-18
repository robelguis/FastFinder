import pytest
from app.engine.generator import PF2eGenerator

VOHRRUS_FEATS = [
    "Fascinating Performance",
    "Reactive Shield",
    "Archfiend Dedication",
    "Reactive Strike",
    "Reflexive Shield",
    "Shield from Arrows",
    "Untrained Improvisation",
    "Ride",
    "Arcane Sense",
    "Kreighton's Cognitive Crossover",
    "Group Coercion",
    "Lead Climber",
    "Wall Jump",
]

FORBIDDEN_STRIKE_TOKENS = (
    "automaton armament",
    "claw (automaton",
    "pincer (automaton",
    "pincer",
)


def _extract_strike_blobs(sheet) -> list[str]:
    data = (
        sheet.model_dump()
        if hasattr(sheet, "model_dump")
        else (sheet.dict() if hasattr(sheet, "dict") else vars(sheet))
    )
    strikes = (data.get("equipment") or {}).get("strikes") or []
    blobs = []
    for s in strikes:
        if isinstance(s, dict):
            name = str(s.get("name") or "")
            traits = " ".join(str(t) for t in (s.get("traits") or []))
        else:
            name = str(getattr(s, "name", "") or "")
            traits = " ".join(str(t) for t in (getattr(s, "traits", None) or []))
        blobs.append(f"{name} {traits}".lower())
    return blobs


@pytest.mark.parametrize("level", [1, 5, 10])
def test_goloma_guardian_never_emits_automaton_or_pincer_strikes(level: int):
    gen = PF2eGenerator()
    sheet = gen.generate(
        level=level,
        ancestry_name="Goloma",
        heritage_name="Farsight Goloma",
        class_name="Guardian",
        background_name="Sun Dancer",
        deity_name="Ashukharma",
        archetype_name="Archfiend",
        char_name="Vohrrus Fate-Weaver",
        requested_feats=VOHRRUS_FEATS,
    )

    strike_blobs = _extract_strike_blobs(sheet)
    leaked = [
        blob
        for blob in strike_blobs
        if any(tok in blob for tok in FORBIDDEN_STRIKE_TOKENS)
    ]
    assert not leaked, f"Unexpected Automaton/Pincer strike leak at level {level}: {leaked}"
