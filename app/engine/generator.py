from __future__ import annotations

import copy
import json
import os
import random
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from google import genai
from google.genai import types

from app.engine.archetypes import (
    ARCHETYPE_RULES,
    ARCHETYPES_CATALOG,
    OSTILLI_GRAFT_ITEM,
    format_ritualist_selection,
    get_dedication_granted_action_spec,
    get_dedication_granted_skill_feats,
    pick_archetype,
    resolve_dedication_skill_training,
    resolve_dynamic_archetype,
)
from app.engine.companions import resolve_companion
from app.engine.constructs_undead import resolve_construct_companion, resolve_undead_companion
from app.engine.deities import get_deity, get_deity_domains, get_domain_info, select_deity
from app.engine.eidolons import resolve_eidolon
from app.engine.equipment import (
    get_fundamental_rune_tiers,
    resolve_equipment,
    sync_ammo_to_weapons,
)
from app.engine.familiars import resolve_familiar
from app.engine.feat_prereqs import (
    build_feat_prereq_index,
    calculate_feat_weight,
    check_feat_prerequisites,
    extract_gate_elements,
    is_kineticist_feat_allowed,
)
from app.engine.focus import resolve_focus_spells
from app.engine.heritages import ANCESTRY_HERITAGES, resolve_heritage
from app.engine.models import (
    AttributeModifiers,
    CharacterSheet,
    Defenses,
    DeitySummary,
    FeatSummary,
    FocusSpellData,
    Item as EqItem,
    PartnerCreatureData,
    Proficiency,
    SkillEntry,
    SpellSummary,
    Strike,
    SubclassSummary,
)
from app.engine.names import generate_golarion_name
from app.engine.plants_familiars_summons import resolve_plant_companion, resolve_specific_familiar
from app.engine.progression import (
    apply_remaster_level_boosts,
    get_class_saving_throws,
    get_weapon_prof_bonus_delta,
    get_weapon_spec_bonus,
)
from app.engine.skills import resolve_character_skills
from app.engine.spells import resolve_spellcasting
from app.engine.strikes import (
    compute_kineticist_blasts,
    compute_strike,
    dedupe_and_recompute_strikes,
)
from app.engine.subclasses import BARBARIAN_ANIMAL_CHOICES, resolve_subclass
from app.engine.validator import recompute_proficiency_bonus, sanitize_and_validate_sheet

# ---------------------------------------------------------------------------
# Constants & Rule Tables
# ---------------------------------------------------------------------------

LVL1_CLASS_FEAT_CLASSES: Set[str] = {
    "alchemist", "barbarian", "champion", "commander", "exemplar", "fighter",
    "guardian", "gunslinger", "inventor", "investigator", "kineticist",
    "magus", "monk", "necromancer", "ranger", "rogue", "runesmith", "swashbuckler", "thaumaturge",
}

CASTER_CLASSES: Set[str] = {
    "animist", "bard", "cleric", "druid", "magus", "necromancer",
    "oracle", "psychic", "sorcerer", "summoner", "witch", "wizard",
}

DATA_DIR: Path = Path(__file__).resolve().parent.parent.parent / "data"

ATTRIBUTES: List[str] = ["str", "dex", "con", "int", "wis", "cha"]

ATTR_NAME_TO_SHORT: Dict[str, str] = {
    "str": "str", "strength": "str",
    "dex": "dex", "dexterity": "dex",
    "con": "con", "constitution": "con",
    "int": "int", "intelligence": "int",
    "wis": "wis", "wisdom": "wis",
    "cha": "cha", "charisma": "cha",
}

ATTR_FULL_TO_SHORT: Tuple[Tuple[str, str], ...] = (
    ("strength", "str"),
    ("dexterity", "dex"),
    ("constitution", "con"),
    ("intelligence", "int"),
    ("wisdom", "wis"),
    ("charisma", "cha"),
)

RANK_MAP: Dict[int, Tuple[int, str]] = {
    1: (2, "T"),
    2: (4, "E"),
    3: (6, "M"),
    4: (8, "L"),
}

RANK_WORD_SPECS: Dict[str, Tuple[int, str]] = {
    "trained": (2, "T"),
    "expert": (4, "E"),
    "master": (6, "M"),
    "legendary": (8, "L"),
}

ANCESTRY_BG_MAP: Dict[str, List[str]] = {
    "dwarf": ["dwarf", "dwarven"],
    "elf": ["elf", "elven"],
    "gnome": ["gnome", "gnomish"],
    "goblin": ["goblin"],
    "halfling": ["halfling"],
    "human": ["human"],
    "orc": ["orc", "orcish"],
    "kobold": ["kobold"],
    "leshy": ["leshy"],
    "kashrishi": ["kashrishi"],
    "catfolk": ["catfolk", "amurrun"],
    "lizardfolk": ["lizardfolk", "iruxi"],
    "ratfolk": ["ratfolk", "ysoki"],
    "tengu": ["tengu"],
    "anadi": ["anadi"],
    "automaton": ["automaton"],
    "conrasu": ["conrasu"],
    "fetchling": ["fetchling"],
    "fleshwarp": ["fleshwarp"],
    "goloma": ["goloma"],
    "grippli": ["grippli"],
    "poppet": ["poppet"],
    "shisk": ["shisk"],
    "shoony": ["shoony"],
    "skeleton": ["skeleton"],
    "strix": ["strix"],
    "vanara": ["vanara"],
    "vishkanya": ["vishkanya"],
    "nagaji": ["nagaji"],
}

GENERAL_FEATS_LVL3: List[Dict[str, str]] = [
    {"id": "fleet", "name": "Fleet", "description": "Your Speed increases by 5 feet."},
    {"id": "toughness", "name": "Toughness", "description": "Your maximum HP increases by your level. The DC of recovery checks is 9 + dying value."},
    {"id": "diehard", "name": "Diehard", "description": "You die from the dying condition at dying 5, rather than dying 4."},
    {"id": "fast-recovery", "name": "Fast Recovery", "description": "You regain twice as many HP from resting and gain a +2 bonus against poison/disease."},
    {"id": "prescient-planner", "name": "Prescient Planner", "description": "You can pull standard equipment you predicted you'd need directly from your backpack."},
    {"id": "ancestral-paragon", "name": "Ancestral Paragon", "description": "You gain a 1st-level ancestry feat."},
    {"id": "untrained-improvisation", "name": "Untrained Improvisation", "description": "You add your level to untrained skill checks instead of 0."},
]

CLASS_FEATURES_LVL1: Dict[str, Dict[str, str]] = {
    "rogue": {
        "name": "Sneak Attack",
        "description": "When your Strike hits an off-guard target and deals damage, you deal an extra {sneak_dice} precision damage.",
    },
    "swashbuckler": {
        "name": "Panache & Finisher",
        "description": "When you have panache, your Strikes deal +{panache_flat} precision damage. Using a Finisher ends panache and deals +{finisher_dice} precision damage.",
    },
    "investigator": {
        "name": "Devise a Stratagem",
        "description": "You assess a foe's defenses. Once per round (1 action or free action against your lead), roll a d20 and use it for your next Strike against that creature with your Intelligence modifier to attack.",
    },
    "thaumaturge": {
        "name": "Exploit Vulnerability",
        "description": "You identify a mortal weakness in your target, dealing mortal weakness or personal antithesis bonus damage.",
    },
}

CLASS_FEATURES_LVL3: Dict[str, Dict[str, str]] = {
    "fighter": {"name": "Bravery", "description": "Your proficiency rank in Will saves increases to expert. When you roll a success on a Will save against a fear effect, you get a critical success instead."},
    "rogue": {"name": "Deny Advantage", "description": "You aren't off-guard to hidden, undetected, or flanking creatures of your level or lower."},
    "barbarian": {"name": "Deny Advantage", "description": "You aren't off-guard to hidden, undetected, or flanking creatures of your level or lower."},
    "champion": {"name": "Divine Smite", "description": "Your champion reaction deals persistent damage equal to your Charisma modifier."},
    "ranger": {"name": "Iron Will", "description": "Your proficiency rank for Will saves increases to expert."},
    "monk": {"name": "Incredible Movement", "description": "You gain a +10-foot status bonus to your Speed whenever you're not wearing armor."},
}

CLASS_FEATURES_LVL5: Dict[str, Dict[str, str]] = {
    "fighter": {"name": "Fighter Weapon Mastery", "description": "Your proficiency rank increases to Master in simple and martial weapons of your chosen group (+6). Critical hits apply the critical specialization effect."},
    "barbarian": {"name": "Brutal Bulwark", "description": "Your proficiency rank for Fortitude saves increases to Master. Your melee strikes deal extra specialization damage."},
    "rogue": {"name": "Weapon Tricks", "description": "Your proficiency rank for simple weapons and martial finesse weapons increases to Expert (+4). You deal sneak attack with critical specialization."},
    "champion": {"name": "Weapon Expertise", "description": "Your proficiency rank increases to Expert in simple and martial weapons (+4). You inflict critical specialization effects on foes affected by your cause."},
    "ranger": {"name": "Ranger Weapon Expertise", "description": "Your proficiency rank for simple and martial weapons increases to Expert (+4). Critical hits trigger the weapon's critical specialization effect."},
    "monk": {"name": "Expert Strikes", "description": "Your proficiency rank for unarmed attacks increases to Expert (+4). You gain critical specialization effects with unarmed strikes."},
    "wizard": {"name": "Reflex Expertise", "description": "Your proficiency rank for Reflex saves increases to Expert (+4)."},
    "cleric": {"name": "Alertness", "description": "Your proficiency rank for Perception increases to Expert (+4)."},
    "druid": {"name": "Alertness", "description": "Your proficiency rank for Perception increases to Expert (+4)."},
    "sorcerer": {"name": "Alertness", "description": "Your proficiency rank for Perception increases to Expert (+4)."},
    "witch": {"name": "Reflex Expertise", "description": "Your proficiency rank for Reflex saves increases to Expert (+4)."},
    "bard": {"name": "Lightning Reflexes", "description": "Your proficiency rank for Reflex saves increases to Expert (+4)."},
    "thaumaturge": {"name": "Second Implement", "description": "You gain a second implement and its initiate benefit. While holding either implement, you can use its benefits."},
}

ARCHETYPE_GRANTED_FEATURES: Dict[str, FeatSummary] = {
    "Rogue Dedication": FeatSummary(
        id="feat-archetype-surprise-attack",
        name="Surprise Attack",
        category="Archetype Feature",
        action_cost=None,
        traits=["archetype", "rogue"],
        description="You act or spring into combat before your foes are ready. On the first round of combat, if you roll Deception or Stealth for initiative, any creatures that haven't acted yet are off-guard to you.",
    ),
    "Ranger Dedication": FeatSummary(
        id="feat-archetype-hunt-prey",
        name="Hunt Prey",
        category="Archetype Feature",
        action_cost=1,
        traits=["archetype", "concentrate", "ranger"],
        description="Designate a creature you can see or track as your prey. You gain a +2 circumstance bonus to Perception checks to Seek or Sense Motive against it, and a +2 circumstance bonus to Survival checks to Track it. You also ignore the second range increment penalty on ranged attacks against your prey.",
    ),
    "Investigator Dedication": FeatSummary(
        id="feat-archetype-devise-a-stratagem",
        name="Devise a Stratagem",
        category="Archetype Feature",
        action_cost=1,
        traits=["archetype", "concentrate", "fortune", "investigator"],
        description="Roll a d20. You must use that result for the attack roll of your next Strike this round against the designated creature, substituting your Intelligence modifier for your Strength or Dexterity modifier on the attack roll.",
    ),
}

ARCHER_DEDICATION: Dict[str, Any] = {
    "feat": "Archer Dedication",
    "level": 2,
    "prerequisites": ["Trained in Martial Weapons"],
    "weapons": ["Shortbow", "Longbow", "Composite Shortbow", "Composite Longbow"],
    "benefit": (
        "You become trained in all simple and martial ranged weapons. "
        "Whenever you gain a class feature that grants you expert or greater "
        "proficiency in a given weapon, you also gain that proficiency in "
        "bows and your choice of a 3rd designated ranged weapon."
    ),
}

CURATED_ANCESTRY_FEATS_LVL5: Dict[str, Dict[str, str]] = {
    "dwarf": {"name": "Dwarven Reinforcement", "description": "You can strengthen mundane materials, increasing their Hardness and HP, and gain a +1 bonus to Crafting checks."},
    "elf": {"name": "Agile Escort", "description": "Your Speed increases by 5 feet, and you can Step twice when taking an action to escort an ally."},
    "human": {"name": "Sense Allies", "description": "You instinctively know the location of allies within 30 feet, ignoring concealment against them."},
    "goblin": {"name": "Kneecap", "description": "When you hit an off-guard foe with a Strike, the target takes a -10-foot circumstance penalty to its Speeds."},
    "gnome": {"name": "Animal Elocutionist", "description": "You can speak to all animals using Speak with Animals as an innate primal spell."},
    "halfling": {"name": "Halfling Ingenuity", "description": "You can attempt any skill check that requires trained proficiency even if you are untrained."},
    "orc": {"name": "Ferocious Charge", "description": "Stride up to twice your Speed and make a Strike with a +1 circumstance bonus to the attack roll."},
    "leshy": {"name": "Solar Nourishment", "description": "You can draw all your nourishment from sunlight and water, gaining resistance to negative effects."},
    "anadi": {"name": "Hybrid Shape", "description": "You can assume a hybrid form combining humanoid stance with spider climbing and fangs."},
    "automaton": {"name": "Reinforced Chassis", "description": "Your internal plating hardens, granting you resistance to physical damage."},
    "kobold": {"name": "Kobold Breath", "description": "You channel dragon blood to exhale an elemental blast in a 15-foot cone for 3d4 damage."},
}

ALL_SKILL_NAMES: List[str] = [
    "Acrobatics", "Athletics", "Deception", "Diplomacy", "Intimidation",
    "Medicine", "Nature", "Occultism", "Performance", "Religion",
    "Society", "Stealth", "Survival", "Thievery",
]

TERRAIN_TYPES: List[str] = [
    "Aquatic", "Arctic", "Desert", "Forest",
    "Mountain", "Plains", "Sky", "Swamp", "Underground",
]

COMMON_LANG_POOL: List[str] = [
    "Common", "Dwarven", "Elven", "Gnomish", "Goblin", "Halfling",
    "Orcish", "Draconic", "Sylvan", "Undercommon", "Jotun", "Necril",
    "Aklo", "Celestial", "Abyssal", "Infernal", "Shadowtongue", "Iruxi",
]

BACKGROUND_CUSTOM_ACTIONS: Dict[str, Dict[str, Any]] = {
    "hunt the razer's pawn": {
        "name": "Hunt the Razer's Pawn",
        "action_cost": 1,
        "traits": ["Concentrate", "Exploration", "Secret"],
        "description": "You study the demeanor, iconography, or residual essence of a creature to determine if it is an agent or pawn of Treerazer. Attempt a Religion check against the creature's Deception DC. On a success, you learn whether the creature is allied with, dominated by, or in the service of Treerazer or his cult.",
    },
    "stellar misfortune": {
        "name": "Stellar Misfortune",
        "action_cost": 1,
        "traits": ["Concentrate", "Occult", "Prediction"],
        "description": "You call upon the indifferent cold of the stars to curse an enemy's next step, imposing misdirection or misfortune on their rolls. Attempt an Occultism check or spell attack against the target.",
    },
}

WING_NATURAL_ANCESTRIES: Set[str] = {"strix", "sprite", "awakened animal"}
WING_NATURAL_HERITAGES: Set[str] = {"dragonblood", "beastkin", "tiefling", "aasimar", "nephilim", "sylph"}

_LORE_BLOCKLIST_WORDS: Set[str] = {
    "a", "an", "the", "and", "or", "for", "of", "in", "to", "with", "from",
    "your", "my", "our", "their", "this", "that", "any", "each", "either", "both",
    "gain", "gained", "gains", "grant", "grants", "granted", "also", "feat",
    "general", "skill", "subcategory", "trained", "additional", "lore",
}

_DRUID_ORDER_KEYWORDS: Dict[str, List[str]] = {
    "animal order": ["animal", "companion", "beast"],
    "flame order": ["flame", "fire", "wildfire"],
    "leaf order": ["leaf", "leshy", "plant", "seedpod"],
    "stone order": ["stone", "earth", "crushing ground"],
    "storm order": ["storm", "lightning", "tempest", "wind"],
    "wave order": ["wave", "water", "ocean", "tide", "surf"],
    "wild order": ["wild", "wild shape", "morph", "polymorph"],
}

_INHERENT_ANCESTRY_NATURAL_STRIKES: Dict[str, List[Dict[str, Any]]] = {
    "minotaur": [
        {
            "name": "Horns",
            "damage_dice": "1d8",
            "damage_type": "Piercing",
            "traits": ["Unarmed"],
            "agile": False,
            "finesse": False,
        }
    ],
}

_COGNITIVE_CROSSOVER_SKILLS: List[str] = [
    "Arcana", "Crafting", "Lore", "Medicine", "Nature", "Occultism", "Religion", "Society",
]

_RANGED_KEYWORDS: Tuple[str, ...] = (
    "bow", "crossbow", "sling", "blowgun", "dart", "javelin", "chakram",
    "boomerang", "shuriken", "starknife", "atlatl", "air repeater", "pistol", "musket", "arquebus",
)

# ---------------------------------------------------------------------------
# Compiled Regular Expressions
# ---------------------------------------------------------------------------

_RE_HTML_TAG = re.compile(r"<[^>]+>")
_RE_TEMPLATE = re.compile(r"@Template\[(?:type:)?([a-zA-Z]+)\|distance:(\d+)[^\]]*\](?:\{([^}]+)\})?")
_RE_UUID_LABELED = re.compile(r"@UUID\[[^\]]+\]\{([^}]+)\}")
_RE_UUID_BARE = re.compile(r"@UUID\[(?:.*?\.)?([^\]\.]+?)\]")
_RE_COMPENDIUM_LABELED = re.compile(r"@Compendium\[[^\]]+\]\{([^}]+)\}")
_RE_COMPENDIUM_BARE = re.compile(r"@Compendium\[[^\]]+\]")
_RE_CHECK_LABELED = re.compile(r"@Check\[[^\]]+\]\{([^}]+)\}")
_RE_CHECK_TYPE = re.compile(r"@Check\[[^\]]*type:([a-zA-Z]+)[^\]]*\]")
_RE_DAMAGE_LABELED = re.compile(r"@Damage\[[^\]]+\]\{([^}]+)\}")
_RE_DAMAGE_BARE = re.compile(r"@Damage\[([^\]]+)\]")
_RE_AT_LABELED = re.compile(r"@[A-Za-z]+\[[^\]]+\]\{([^}]+)\}")
_RE_AT_BARE = re.compile(r"@[A-Za-z]+\[[^\]]+\]")
_RE_EMPTY_BRACKETS = re.compile(r"\[\s*\]")
_RE_ROLL_INLINE_LABELED = re.compile(r"\[\[/r\s+[^\]{]+\{([^}]+)\}\]\]")
_RE_ROLL_LABELED = re.compile(r"/r\s+[^\s{]+(?:\s+#[^{]+)?\{([^}]+)\}")
_RE_ROLL_DICE = re.compile(r"/r\s+([0-9d+\-]+)")
_RE_CEIL_LEVEL = re.compile(r"\(ceil\(@actor\.level/2\)\)d(\d+)(?:\[[^\]]*\])?")
_RE_OPTIONS_TAG = re.compile(r"\[[^\]]*options:[^\]]*\]")
_RE_ACT_TAG = re.compile(r"/act\s+([a-zA-Z\-]+)(?:\s+skill=([a-zA-Z]+))?")
_RE_DICE_TYPE = re.compile(r"(\d+d\d+(?:\+\d+)?)\[([a-zA-Z]+)\]")
_RE_PAREN_BRACE = re.compile(r"\(([A-Za-z]+)\)\s*\{[^}\n]+\}?")
_RE_TRAILING_BRACE = re.compile(r"\s*\{[A-Za-z][^}\n]*$", flags=re.MULTILINE)
_RE_RUNE_PREFIX = re.compile(r"^\+\d+\s+(?:(?:Greater|Major)\s+)?(?:Striking\s+)?", flags=re.I)
_RE_GAIN_UNARMED = re.compile(
    r"you gain (?:an? |the )([a-z0-9\s\-']+?) unarmed attack[^.]*?deals\s+(\d+d\d+)\s+([a-z]+)\s+damage([^.]*?)\.",
    re.I,
)
_RE_GRANTED_SKILL_FEAT = re.compile(r"\bgains?\s+the\s+([A-Z][A-Za-z0-9\'\-\s]+?)\s+skill\s+feat\b")
_RE_TERNARY = re.compile(
    r"ternary\s*\(\s*([^(),]+(?:\([^()]*\))?)\s*,\s*([^(),]+)\s*,\s*([^()]+)\s*\)",
    re.IGNORECASE,
)

# Module-level lazy cache for equipment weapon definitions.
_EQUIPMENT_WEAPON_LOOKUP: Optional[Dict[str, Dict[str, Any]]] = None


# ---------------------------------------------------------------------------
# General & Text-Cleaning Helpers
# ---------------------------------------------------------------------------

def is_background_compatible_with_ancestry(bg_data: dict, ancestry_name: str) -> bool:
    """Return True if a background has no ancestry restriction that conflicts with ancestry_name."""
    anc_lower = ancestry_name.lower()
    bg_name = bg_data.get("name", "").lower()
    bg_lore = bg_data.get("trained_lore", "").lower()
    name_words = {w.strip("(),.-") for w in bg_name.split()}

    bg_restricted_ancestry: Optional[str] = None
    for target_anc, aliases in ANCESTRY_BG_MAP.items():
        if any(f"{alias} lore" in bg_lore or alias in name_words for alias in aliases):
            bg_restricted_ancestry = target_anc
            break

    if not bg_restricted_ancestry:
        return True

    return any(
        alias in anc_lower
        for alias in ANCESTRY_BG_MAP.get(bg_restricted_ancestry, [bg_restricted_ancestry])
    )


def get_sneak_attack_dice(level: int, is_archetype: bool = False) -> str:
    """Return Sneak Attack precision damage dice for the given character level and source."""
    if is_archetype:
        return "2d6" if level >= 6 else "1d6"
    return "3d6" if level >= 11 else ("2d6" if level >= 5 else "1d6")


def is_animal_partner(partner: Any) -> bool:
    """Return True if a partner entry represents an animal companion or mount."""
    ct = (getattr(partner, "creature_type", "") or "").lower()
    st = (getattr(partner, "sub_type", "") or "").lower()
    nm = (getattr(partner, "name", "") or "").lower()
    return (
        "animal" in ct
        or "mount" in ct
        or "animal companion" in st
        or nm.startswith("companion (")
        or nm == "faithful steed"
    )


def strip_foundry_tags(val: str) -> str:
    """Strip Foundry VTT @UUID and @Compendium markup while keeping display labels."""
    if not isinstance(val, str):
        return val
    cleaned = _RE_UUID_LABELED.sub(r"\1", val)
    cleaned = _RE_UUID_BARE.sub("", cleaned)
    cleaned = _RE_COMPENDIUM_LABELED.sub(r"\1", cleaned)
    cleaned = _RE_COMPENDIUM_BARE.sub("", cleaned)
    return cleaned.strip()


def safe_action_cost(val: Any) -> Optional[int]:
    """Normalize action cost representations (int, string, reaction/free text) to an int or None."""
    if val is None:
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        m = re.search(r"\d+", val)
        if m:
            return int(m.group())
        if any(w in val.lower() for w in ("reaction", "free")):
            return 0
    return None


def _resolve_ternary_expr(expr: str, level: int = 20) -> str:
    """Evaluate Foundry/PF2e ternary expressions referencing level against level."""
    def _eval_cmp(cmp_str: str) -> bool:
        m = re.match(
            r"^\s*(gte|gt|lte|lt|eq)\s*\(\s*(?:your\s+level|@actor\.level|level)\s*,\s*(-?\d+)\s*\)\s*$",
            cmp_str.strip(),
            re.IGNORECASE,
        )
        if not m:
            return False
        op, rhs = m.group(1).lower(), int(m.group(2))
        if op == "gte":
            return level >= rhs
        if op == "gt":
            return level > rhs
        if op == "lte":
            return level <= rhs
        if op == "lt":
            return level < rhs
        return level == rhs

    prev: Optional[str] = None
    cur = expr
    while cur != prev:
        prev = cur

        def _sub_t(match: re.Match) -> str:
            cond = match.group(1).strip()
            t_val = match.group(2).strip()
            f_val = match.group(3).strip()
            return t_val if _eval_cmp(cond) else f_val

        cur = _RE_TERNARY.sub(_sub_t, cur)
    return cur


def clean_pf2e_text(text: str, level: int = 20) -> str:
    """Sanitize HTML, Foundry tags, roll formulas, and stray braces from PF2e descriptions."""
    if not text:
        return ""
    text = _resolve_ternary_expr(text, level=level)
    text = _RE_HTML_TAG.sub("", text)
    text = _RE_TEMPLATE.sub(lambda m: m.group(3) if m.group(3) else f"{m.group(2)}-foot {m.group(1)}", text)
    text = _RE_UUID_LABELED.sub(r"\1", text)
    text = _RE_UUID_BARE.sub(r"\1", text)
    text = _RE_CHECK_LABELED.sub(r"\1", text)
    text = _RE_CHECK_TYPE.sub(r"\1 check", text)
    text = _RE_DAMAGE_LABELED.sub(r"\1", text)
    text = _RE_DAMAGE_BARE.sub(r"\1", text)
    text = _RE_AT_LABELED.sub(r"\1", text)
    text = _RE_AT_BARE.sub("", text)
    text = _RE_EMPTY_BRACKETS.sub("", text)
    text = _RE_ROLL_INLINE_LABELED.sub(r"\1", text)
    text = _RE_ROLL_LABELED.sub(r"\1", text)
    text = _RE_ROLL_DICE.sub(r"\1", text)
    text = _RE_CEIL_LEVEL.sub(r"1d\1 per 2 levels", text)
    text = text.replace("@actor.level", "your level")
    text = _RE_OPTIONS_TAG.sub("", text)
    text = _RE_ACT_TAG.sub(
        lambda m: f"{m.group(1).replace('-', ' ').title()}" + (f" ({m.group(2).title()})" if m.group(2) else ""),
        text,
    )
    text = _RE_DICE_TYPE.sub(r"\1 \2", text)
    text = _RE_PAREN_BRACE.sub(r"(\1)", text)
    text = _RE_TRAILING_BRACE.sub("", text)
    text = text.replace("[[", "").replace("]]", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)

    # Clean nested-paren formulas, @actor tokens, and leftover brace/math wrappers.
    text = re.sub(r"\((?:[^()\n]|\([^()\n]*\))*\)(?:\s*\[[^\]\n]+\])?\s*\{([^}\n]+)\}", r"\1", text)
    text = re.sub(r"\b(?:your level|@actor(?:\.[A-Za-z0-9_]+)+)(?:\s*\[[^\]\n]+\])?\s*\{([^}\n]+)\}", r"\1", text)
    text = re.sub(r"(\([A-Za-z][A-Za-z0-9_\s\-]*\))(?:\s+[a-zA-Z0-9_\-]+=[a-zA-Z0-9_\-]+)*\s*\{([^}\n]+)\}", r"\1", text)
    text = re.sub(r"@actor(?:\.system)?\.abilities\.([a-z]{3})\.mod", lambda m: f"your {m.group(1).upper()} modifier", text)
    text = re.sub(r"@actor\.[A-Za-z0-9_.]+", "your level", text)
    text = re.sub(r"\{([^}\n]+)\}", r"\1", text)
    text = re.sub(r"\$([^$\n]+)\$", r"\1", text)
    text = re.sub(r"(\d+d\d+(?:\s*[+-]\s*\d+)?)\s*\|", r"\1", text)
    return text.strip()


def load_data(filename: str) -> Any:
    """Load and parse a JSON file from DATA_DIR."""
    path = DATA_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Missing {filename}.")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _parse_int_bonus(val: Any, default: int = 0) -> int:
    """Parse an integer modifier or bonus string safely."""
    try:
        return int(str(val).replace("+", "").strip())
    except (ValueError, TypeError):
        return default


def _bump_strike_bonus(val: Any, delta: int) -> Any:
    """Add delta to a numeric or string strike bonus if parseable."""
    try:
        clean_val = str(val).replace("+", "").strip()
        return str(int(clean_val) + int(delta))
    except (ValueError, TypeError):
        return val


def _normalize_bonus_str(val: Any) -> str:
    """Normalize attack or MAP bonus strings to explicit +/- signed form."""
    if val is None:
        return "+0"
    s = re.sub(r"\s+", "", str(val).strip())
    s = re.sub(r"^\++", "+", s)
    s = re.sub(r"^\+-", "-", s)
    try:
        n = int(s)
        return f"{n:+d}"
    except ValueError:
        if not s.startswith(("+", "-")):
            return f"+{s}"
        return s


# ---------------------------------------------------------------------------
# Equipment, Strikes & Partner Helpers
# ---------------------------------------------------------------------------

def _get_equipment_weapon_lookup() -> Dict[str, Dict[str, Any]]:
    """Lazily load and cache weapon definitions from data/equipment.json."""
    global _EQUIPMENT_WEAPON_LOOKUP
    if _EQUIPMENT_WEAPON_LOOKUP is not None:
        return _EQUIPMENT_WEAPON_LOOKUP

    lookup: Dict[str, Dict[str, Any]] = {}
    eq_file = Path(__file__).resolve().parents[2] / "data" / "equipment.json"
    if eq_file.exists():
        try:
            raw_items = json.loads(eq_file.read_text(encoding="utf-8"))
            if isinstance(raw_items, list):
                for item in raw_items:
                    if not isinstance(item, dict):
                        continue
                    itype = str(item.get("type") or "").lower()
                    cat = str(item.get("category") or "").lower()
                    if itype == "weapon" or cat in ("simple", "martial", "advanced", "unarmed"):
                        nm = str(item.get("name") or "").strip()
                        if nm and nm.lower() not in lookup:
                            lookup[nm.lower()] = item
        except Exception:
            pass

    _EQUIPMENT_WEAPON_LOOKUP = lookup
    return _EQUIPMENT_WEAPON_LOOKUP


def _is_natural_strike(strike_obj: Any) -> bool:
    """Return True if a strike represents an unarmed or natural attack."""
    name_low = str(
        getattr(strike_obj, "name", None)
        or (strike_obj.get("name") if isinstance(strike_obj, dict) else "")
        or ""
    ).lower()
    raw_traits = (
        getattr(strike_obj, "traits", None)
        or (strike_obj.get("traits") if isinstance(strike_obj, dict) else [])
        or []
    )
    traits_low = " ".join(str(t).lower() for t in raw_traits)
    natural_markers = (
        "unarmed", "natural", "claw", "jaws", "fang", "horn", "talon",
        "beak", "pincer", "tail", "wing", "rage strike", "elemental blast",
    )
    return any(m in name_low or m in traits_low for m in natural_markers)


def _is_ranged_weapon_entry(strike_or_name: Any) -> bool:
    """Return True if a strike name or strike object denotes a ranged weapon."""
    if isinstance(strike_or_name, str):
        raw_name = strike_or_name
        traits: List[Any] = []
    else:
        raw_name = str(
            getattr(strike_or_name, "name", None)
            or (strike_or_name.get("name") if isinstance(strike_or_name, dict) else "")
            or ""
        )
        traits = list(
            getattr(strike_or_name, "traits", None)
            or (strike_or_name.get("traits") if isinstance(strike_or_name, dict) else [])
            or []
        )

    clean_low = _RE_RUNE_PREFIX.sub("", raw_name).strip().lower()
    if not clean_low:
        return False
    if any(str(t).lower().startswith(("ranged", "volley", "reload")) for t in traits):
        return True
    if any(k in clean_low for k in _RANGED_KEYWORDS):
        return True

    eq_item = _get_equipment_weapon_lookup().get(clean_low)
    if isinstance(eq_item, dict):
        rng = eq_item.get("range")
        if (isinstance(rng, (int, float)) and rng > 0) or (
            isinstance(rng, str) and rng.strip() and rng.strip() not in ("—", "-", "0")
        ):
            return True
        eq_traits = [str(t).lower() for t in (eq_item.get("traits") or [])]
        if any(t.startswith(("ranged", "volley", "reload")) for t in eq_traits):
            return True
    return False


def _build_weapon_strike_entry(
    weapon_name: str,
    level: int,
    mods: dict,
    cls_name: str,
    strike_cls: Any,
) -> Any:
    """Build a computed strike object or dict for a named equipment weapon."""
    clean_name = weapon_name.strip().title()
    w_info = _get_equipment_weapon_lookup().get(clean_name.lower()) or {}
    dmg_obj = w_info.get("damage") if isinstance(w_info.get("damage"), dict) else {}
    raw_num = dmg_obj.get("dice")
    try:
        base_num = int(raw_num) if raw_num is not None and str(raw_num).strip() != "" else 1
    except (ValueError, TypeError):
        base_num = 1

    raw_die = str(dmg_obj.get("die") or "").strip().lower()
    if not raw_die:
        raw_die = "d6"
    elif not raw_die.startswith("d"):
        raw_die = f"d{raw_die}"

    die_part = f"{max(1, base_num)}{raw_die}"
    dmg_type = str(dmg_obj.get("damageType") or dmg_obj.get("type") or "Slashing").title()
    w_traits = [str(t).title() for t in (w_info.get("traits") or []) if t]
    if not w_traits:
        w_traits = ["Martial"] if str(w_info.get("category") or "").lower() == "martial" else ["Simple"]

    strike_obj = compute_strike(
        name=clean_name,
        base_dice=die_part,
        damage_type=dmg_type,
        traits=w_traits,
        level=level,
        class_name=cls_name,
        attrs=mods,
        is_unarmed=False,
        weapon_entry=w_info,
    )
    payload = strike_obj.model_dump()
    return strike_cls.model_validate(payload) if hasattr(strike_cls, "model_validate") else payload


def _dedupe_strikes(strikes: list) -> list:
    """Deduplicate strikes by normalized base name and normalize bonus strings."""
    deduped: list = []
    seen_idx: Dict[str, int] = {}
    for st in strikes or []:
        raw_name = str(
            getattr(st, "name", None)
            or (st.get("name") if isinstance(st, dict) else "")
            or ""
        ).strip()
        base_key = _RE_RUNE_PREFIX.sub("", raw_name).strip().lower()
        if not base_key:
            deduped.append(st)
            continue

        for attr in ("attack_bonus", "map_second", "map_third"):
            if isinstance(st, dict) and attr in st:
                st[attr] = _normalize_bonus_str(st[attr])
            elif hasattr(st, attr):
                setattr(st, attr, _normalize_bonus_str(getattr(st, attr)))

        if base_key not in seen_idx:
            seen_idx[base_key] = len(deduped)
            deduped.append(st)
        else:
            prev = deduped[seen_idx[base_key]]
            prev_name = str(
                getattr(prev, "name", None)
                or (prev.get("name") if isinstance(prev, dict) else "")
                or ""
            )
            if len(raw_name) >= len(prev_name):
                deduped[seen_idx[base_key]] = st
    return deduped


def _apply_extra_weapon_stats(
    equipment_loadout: Any,
    class_name: str,
    level: int,
    mods: Optional[dict] = None,
) -> None:
    """Recompute strikes on an equipment loadout using current character attributes and level."""
    if not equipment_loadout or not getattr(equipment_loadout, "strikes", None) or mods is None:
        return
    equipment_loadout.strikes = dedupe_and_recompute_strikes(
        equipment_loadout.strikes,
        level=level,
        class_name=class_name,
        attrs=mods,
        weapon_lookup=_get_equipment_weapon_lookup(),
    )


def _build_archer_bow_strike(
    level: int,
    dex_mod: int,
    class_name: str = "Fighter",
    str_mod: int = 0,
) -> Strike:
    """Build a bow strike for characters taking the Archer archetype."""
    chosen_bow = random.choice(["Shortbow", "Longbow", "Composite Shortbow", "Composite Longbow"])
    is_long = "longbow" in chosen_bow.lower()
    is_comp = "composite" in chosen_bow.lower()
    range_ft = 100 if is_long else 60
    traits = ["Deadly d10", f"Range {range_ft} ft"]
    if is_comp:
        traits.append("Propulsive")
    return compute_strike(
        name=chosen_bow,
        base_dice="1d8" if is_long else "1d6",
        damage_type="Piercing",
        traits=traits,
        level=level,
        class_name=class_name,
        attrs={"str": str_mod, "dex": dex_mod},
        is_unarmed=False,
        is_ranged=True,
    )


def _inject_kineticist_blasts(equipment_loadout: Any, level: int, mods: dict) -> None:
    """Prepend computed Elemental Blast strikes for Kineticists."""
    blasts = compute_kineticist_blasts(level, mods)
    equipment_loadout.strikes = [
        s for s in equipment_loadout.strikes if not s.name.startswith("Elemental Blast")
    ]
    equipment_loadout.strikes = blasts + list(equipment_loadout.strikes)


def sync_feat_partners(
    existing_partners: list,
    chosen_feats: list,
    archetype_name: Optional[str],
    class_name: str,
    level: int,
    master_ac: int,
    master_fort: int,
    master_ref: int,
    master_will: int,
    master_perception: int,
    master_hp: int = 20,
    concept_text: Optional[str] = None,
    ancestry_name: str = "",
    heritage_name: str = "",
    background_name: str = "",
    subclass_name: str = "",
) -> list:
    """Synchronize companions, eidolons, constructs, undead, and familiars implied by feats/archetypes."""
    partners: List[PartnerCreatureData] = list(existing_partners)
    feat_names = [f.name.lower() for f in chosen_feats]
    all_feat_str = " ".join(feat_names)
    arch_str = (archetype_name or "").lower()
    cls_lower = class_name.lower()
    existing_names = {(p.name or "").lower() for p in partners}

    def _append_unique(partner: Optional[PartnerCreatureData]) -> None:
        if partner and (partner.name or "").lower() not in existing_names:
            partners.append(partner)
            existing_names.add((partner.name or "").lower())

    # 0. Summoner Dedication Eidolon
    if level >= 2 and "summoner" in arch_str and cls_lower != "summoner":
        if not any("eidolon" in (p.creature_type or "").lower() for p in partners):
            _append_unique(resolve_eidolon(master_hp=master_hp, level=level, eidolon_type=""))

    # 1. Undead Companion / Undead Master / Necromancer
    if any(k in arch_str for k in ("undead master", "necromancer")) or "undead companion" in all_feat_str:
        if not any("undead" in (p.creature_type or "").lower() for p in partners):
            _append_unique(resolve_undead_companion(level=level))

    # 2. Construct Companion / Clockwork Reanimator / Inventor Dedication
    if (
        any(k in arch_str for k in ("clockwork reanimator", "inventor"))
        or any(k in all_feat_str for k in ("construct companion", "prototype companion"))
    ):
        if not any("construct" in (p.creature_type or "").lower() for p in partners):
            _append_unique(resolve_construct_companion(master_int_mod=2, level=level))

    # 3. Plant Companion
    if "plant companion" in all_feat_str:
        if not any("plant" in (p.creature_type or "").lower() for p in partners):
            _append_unique(resolve_plant_companion(level=level))

    # 4. Animal Companion / Mounts / Faithful Steed / Beastmaster / Cavalier / Bonded Animal
    animal_triggers = ("animal companion", "mature animal companion", "mount")
    steed_triggers = ("faithful steed", "knight's steed")
    animal_arch_triggers = ("beastmaster", "cavalier", "mammoth lord")
    is_kineticist = cls_lower == "kineticist"
    has_steed_feat = any(st in all_feat_str for st in steed_triggers) or cls_lower == "champion"
    has_bonded_animal = "bonded animal" in feat_names
    is_druid_animal_order = (
        (cls_lower == "druid" or (level >= 2 and "druid" in arch_str))
        and (
            "selected druidic order: animal" in all_feat_str
            or "order explorer (animal" in all_feat_str
            or "chosen order: animal" in " ".join(
                (getattr(f, "description", "") or "").lower() for f in (chosen_feats or [])
            )
        )
    )
    has_animal_arch = level >= 2 and any(ar in arch_str for ar in animal_arch_triggers)
    has_primary_animal_source = (
        any(tr in all_feat_str for tr in animal_triggers)
        or any(st in all_feat_str for st in steed_triggers)
        or cls_lower == "ranger"
        or is_druid_animal_order
        or has_animal_arch
    )

    has_construct_partner = any("construct" in (p.creature_type or "").lower() for p in partners)
    if (not is_kineticist or is_druid_animal_order or has_animal_arch) and not has_construct_partner and (
        has_primary_animal_source or has_bonded_animal
    ):
        if not any(is_animal_partner(p) for p in partners):
            comp = resolve_companion(
                class_name="Champion" if has_steed_feat else class_name,
                feats=chosen_feats,
                archetype=archetype_name if (archetype_name and level >= 2) else None,
                level=level,
                force_qualify=is_druid_animal_order or has_bonded_animal,
                concept_text=concept_text,
                ancestry_name=ancestry_name,
                heritage_name=heritage_name,
                background_name=background_name,
                subclass_name=subclass_name,
            )
            if comp:
                if has_steed_feat:
                    comp.name = "Faithful Steed"
                    comp.creature_type = "Animal Companion"
                elif has_bonded_animal and not has_primary_animal_source:
                    comp.sub_type = "Bonded Animal (Player Choice)"
                _append_unique(comp)

        if (
            has_primary_animal_source
            and has_bonded_animal
            and not any("bonded animal" in (p.sub_type or "").lower() for p in partners)
        ):
            bonded_opt = resolve_companion(
                class_name=class_name,
                feats=chosen_feats,
                archetype=None,
                level=level,
                force_qualify=True,
                concept_text=None,
                ancestry_name=ancestry_name,
                heritage_name=heritage_name,
                background_name=background_name,
                subclass_name=subclass_name,
            )
            if bonded_opt:
                bonded_opt.sub_type = "Bonded Animal (Player Choice)"
                _append_unique(bonded_opt)

    # 5. Familiars & Pets
    has_marine_ally = "marine ally" in feat_names
    sub_l = (subclass_name or "").lower()
    is_druid_leaf = (
        (cls_lower == "druid" or (level >= 2 and "druid" in arch_str))
        and (
            "selected druidic order: leaf" in all_feat_str
            or "leaf order" in feat_names
            or "leaf order" in sub_l
        )
    )
    is_leaf_leshy = ("leshy familiar" in all_feat_str) or is_druid_leaf
    has_witch_dedication = level >= 2 and "witch" in arch_str
    has_familiar_arch = (level >= 2 and any(k in arch_str for k in ("familiar master", "witch"))) or is_druid_leaf

    def _has_real_familiar_feat(fname: str) -> bool:
        fl = (fname or "").strip().lower()
        if not fl or "spell familiarity" in fl or "weapon familiarity" in fl:
            return False
        if fl == "familiar" or fl.endswith(" familiar") or " familiar (" in fl:
            return True
        return fl in {
            "marine ally", "leshy familiar", "elemental familiar",
            "shadow familiar", "spirit guide", "glyph familiar", "call wizardly tools",
        }

    has_elemental_familiar = any("elemental familiar" in fn for fn in feat_names)
    has_familiar_feat = any(_has_real_familiar_feat(fn) for fn in feat_names)
    has_friend_of_the_sea = "friend of the sea" in feat_names or "friend of the sea" in all_feat_str
    concept_wants_pet = bool(re.search(r"\bpet\b", (concept_text or "").lower()))
    has_pet_feat = ("pet" in feat_names) or has_friend_of_the_sea or concept_wants_pet
    is_animal_partner_class = cls_lower == "ranger" or (cls_lower == "druid" and any("animal" in f for f in feat_names))

    if (
        cls_lower != "witch"
        and (not is_animal_partner_class or has_familiar_arch or has_marine_ally or is_leaf_leshy)
        and not any("familiar" in (p.creature_type or "").lower() for p in partners)
    ):
        if is_kineticist and not (
            has_marine_ally or is_leaf_leshy or has_familiar_arch
            or (level >= 2 and any(k in arch_str for k in ("beastmaster", "clockwork reanimator")))
        ):
            if has_elemental_familiar:
                _append_unique(
                    resolve_familiar(
                        master_ac=master_ac,
                        master_fort=master_fort,
                        master_ref=master_ref,
                        master_will=master_will,
                        master_perception=master_perception,
                        class_name=class_name,
                        level=level,
                        aquatic_only=False,
                        is_pet=False,
                        forced_species="elemental",
                        description_text=concept_text,
                    )
                )
        elif has_marine_ally or is_leaf_leshy or has_witch_dedication or has_familiar_feat or has_familiar_arch:
            forced_sp = "leshy" if is_leaf_leshy else ("elemental" if has_elemental_familiar else None)
            _append_unique(
                resolve_familiar(
                    master_ac=master_ac,
                    master_fort=master_fort,
                    master_ref=master_ref,
                    master_will=master_will,
                    master_perception=master_perception,
                    class_name=class_name,
                    level=level,
                    aquatic_only=has_marine_ally,
                    is_pet=False,
                    forced_species=forced_sp,
                    description_text=concept_text,
                    archetype_name=archetype_name,
                    ancestry_name=ancestry_name,
                    heritage_name=heritage_name,
                )
            )
        elif has_pet_feat and not partners:
            _append_unique(
                resolve_familiar(
                    master_ac=master_ac,
                    master_fort=master_fort,
                    master_ref=master_ref,
                    master_will=master_will,
                    master_perception=3 + level,
                    class_name=class_name,
                    level=level,
                    aquatic_only=has_friend_of_the_sea,
                    is_pet=True,
                    description_text=concept_text,
                    ancestry_name=ancestry_name,
                    heritage_name=heritage_name,
                )
            )

    return partners


def scale_existing_companion(
    companion_data: dict,
    old_level: int,
    target_level: int,
    master_hp: int,
) -> dict:
    """Scale an existing companion, eidolon, or familiar dict from old_level to target_level."""
    comp = dict(companion_data)
    level_delta = target_level - old_level
    if level_delta <= 0:
        return comp

    creature_type = (comp.get("creature_type") or "").lower()
    c_stage = (comp.get("stage") or "").lower()
    if "eidolon" in creature_type:
        comp["hp"] = master_hp
    elif any(k in creature_type or k in c_stage for k in ("familiar", "pet")):
        comp["hp"] = 5 * target_level
    else:
        existing_name = comp.get("name", "")
        species_hint = (comp.get("creature_type") or existing_name or "bear").strip()
        is_mature = target_level >= 4 or "mature" in c_stage or "specialized" in c_stage
        feats_hint = ["Mature Animal Companion"] if is_mature else []
        rebuilt = resolve_companion(
            class_name="Ranger",
            feats=feats_hint,
            archetype=None,
            level=target_level,
            concept_text=species_hint,
        )
        if rebuilt is not None:
            rebuilt_dict = rebuilt.model_dump()
            if existing_name:
                rebuilt_dict["name"] = existing_name
            return rebuilt_dict

        comp["hp"] = comp.get("hp", 20) + (level_delta * 8)

    stage_bump = 2 if (old_level < 4 and target_level >= 4 and "eidolon" not in creature_type) else 0
    total_stat_boost = level_delta + stage_bump
    comp["ac"] = _parse_int_bonus(comp.get("ac", 16), 16) + total_stat_boost
    comp["fortitude"] = _parse_int_bonus(comp.get("fortitude", 5), 5) + total_stat_boost
    comp["reflex"] = _parse_int_bonus(comp.get("reflex", 5), 5) + total_stat_boost
    comp["will"] = _parse_int_bonus(comp.get("will", 5), 5) + total_stat_boost
    comp["perception"] = _parse_int_bonus(comp.get("perception", 4), 4) + total_stat_boost

    updated_strikes = []
    for strike in comp.get("strikes", []):
        s = dict(strike)
        raw_atk = s.get("attack_bonus", 5)
        new_atk = _parse_int_bonus(raw_atk, 5) + total_stat_boost
        s["attack_bonus"] = f"{new_atk:+d}" if isinstance(raw_atk, str) else new_atk
        for m_key, m_def in (("map_second", 0), ("map_third", -5)):
            if m_key in s:
                raw_m = s.get(m_key, m_def)
                new_m = _parse_int_bonus(raw_m, m_def) + total_stat_boost
                s[m_key] = f"{new_m:+d}" if isinstance(raw_m, str) else new_m
        updated_strikes.append(s)
    comp["strikes"] = updated_strikes

    if target_level >= 4 and "Young" in comp.get("stage", ""):
        comp["stage"] = comp["stage"].replace("Young", "Mature")

    return comp


def _attach_named_artillery_strike(
    chosen_feats: List[FeatSummary],
    equipment_loadout: Any,
    level: int,
    mods: dict,
) -> None:
    """Attach a siege artillery strike if the character took the Named Artillery feat."""
    if not equipment_loadout or not hasattr(equipment_loadout, "strikes") or not chosen_feats:
        return
    art_feat = next((f for f in chosen_feats if "named artillery" in (f.name or "").lower()), None)
    if not art_feat:
        return
    if any(
        "siege" in " ".join(st.traits or []).lower() or "artillery" in (st.name or "").lower()
        for st in equipment_loadout.strikes
    ):
        return

    weapon_label = "Named Artillery"
    if "(" in art_feat.name and ")" in art_feat.name:
        weapon_label = art_feat.name.split("(", 1)[1].rstrip(")").strip()

    prof = 4 if level >= 5 else 2
    stat_mod = max(mods.get("dex", 0), mods.get("int", 0))
    atk = level + prof + stat_mod + 1
    dice_count = 4 if level >= 15 else (3 if level >= 9 else (2 if level >= 4 else 1))
    dmg_die = "d10" if any(k in weapon_label.lower() for k in ("bombard", "cannon", "trebuchet")) else "d8"
    dmg_type = (
        "Fire / Bludgeoning"
        if any(k in weapon_label.lower() for k in ("bombard", "cannon", "dragon"))
        else "Piercing / Bludgeoning"
    )
    equipment_loadout.strikes.append(
        Strike(
            name=f"{weapon_label} (Artillery)",
            attack_bonus=str(atk),
            map_second=str(atk - 5),
            map_third=str(atk - 10),
            damage_dice=f"{dice_count}{dmg_die}+{max(0, mods.get('int', 0))}",
            damage_type=dmg_type,
            traits=["Siege", "Artillery", "Range 120 ft", "+1 Named Bonus"],
        )
    )


# ---------------------------------------------------------------------------
# Lore, Feat Selection & Subchoice Helpers
# ---------------------------------------------------------------------------

def _clean_lore_candidate(raw: str) -> str:
    """Extract a clean '<Topic> Lore' name from a candidate string without glue words."""
    if not raw or not isinstance(raw, str):
        return ""
    words = re.findall(r"[A-Za-z][A-Za-z'\-]*", raw)
    if not words:
        return ""
    lore_indices = [i for i, w in enumerate(words) if w.lower() == "lore"]
    if not lore_indices:
        return ""
    last_lore = lore_indices[-1]
    topic_tokens: List[str] = []
    for w in reversed(words[:last_lore]):
        if w.lower() in _LORE_BLOCKLIST_WORDS:
            break
        topic_tokens.append(w.capitalize())
        if len(topic_tokens) == 3:
            break
    if not topic_tokens:
        return ""
    topic_tokens.reverse()
    return " ".join(topic_tokens) + " Lore"


def extract_lores_from_feat(feat_name: str, feat_desc: str = "") -> List[str]:
    """Extract Lore skill names granted by a feat name or description."""
    found: List[str] = []
    seen: Set[str] = set()
    blocked_lores = {
        "lore", "chosen lore", "additional lore", "your lore",
        "any lore", "that lore", "specific lore",
    }

    def _add(raw: str) -> None:
        cand = _clean_lore_candidate(raw)
        if not cand:
            return
        key = cand.lower()
        if key not in seen and key not in blocked_lores and not key.startswith("chosen "):
            seen.add(key)
            found.append(cand)

    for pm in re.findall(r"\(([^)]+)\)", feat_name or ""):
        if "lore" in pm.lower():
            _add(pm)

    blob = f"{feat_name or ''}\n{feat_desc or ''}"
    for m in re.finditer(r"\b(?:[A-Za-z][A-Za-z'\-]*\s+){1,4}Lore\b", blob):
        _add(m.group(0))

    return found


def apply_feat_granted_lores(
    all_skills: list,
    chosen_feats: list,
    level: int,
    int_mod: int,
) -> None:
    """Ensure any Lore skill referenced as granted by a feat is present and at least Trained."""
    if not isinstance(all_skills, list) or not chosen_feats:
        return

    t_bonus = level + 2 + int_mod
    existing_by_low: Dict[str, Any] = {}
    for sk in all_skills:
        sk_name = ((getattr(sk, "name", None) if not isinstance(sk, dict) else sk.get("name", "")) or "").strip()
        if sk_name:
            existing_by_low[sk_name.lower()] = sk

    for feat in chosen_feats:
        f_name = (getattr(feat, "name", None) if not isinstance(feat, dict) else feat.get("name", "")) or ""
        f_desc = (getattr(feat, "description", None) if not isinstance(feat, dict) else feat.get("description", "")) or ""
        if not re.search(
            r"\b(gain|grants?|additional)\b.*\blore\b|\blore\b.*\b(trained|lore feat)\b",
            f"{f_name} {f_desc}",
            re.IGNORECASE | re.DOTALL,
        ):
            continue

        extra_lores = extract_lores_from_feat(f_name, f_desc)
        if f_name.strip().lower() == "sarangay lore" and "Sarangay Lore" not in extra_lores:
            extra_lores.append("Sarangay Lore")

        for lore_name in extra_lores:
            l_low = lore_name.lower()
            sk = existing_by_low.get(l_low)
            if sk is not None:
                cur_rank = (
                    (getattr(sk, "rank_letter", None) if not isinstance(sk, dict) else sk.get("rank_letter", "U"))
                    or "U"
                ).upper()
                if cur_rank == "U":
                    if isinstance(sk, dict):
                        sk["rank_letter"] = "T"
                        sk["rank"] = 2
                        sk["modifier"] = max(int(sk.get("modifier", 0)), t_bonus)
                    else:
                        sk.rank_letter = "T"
                        if hasattr(sk, "rank"):
                            sk.rank = 2
                        sk.modifier = max(int(getattr(sk, "modifier", 0)), t_bonus)
            else:
                sample = all_skills[0] if all_skills else None
                if isinstance(sample, dict):
                    new_sk_dict: Dict[str, Any] = {
                        "name": lore_name,
                        "attribute": "INT",
                        "rank_letter": "T",
                        "rank": 2,
                        "modifier": t_bonus,
                        "is_lore": True,
                    }
                    all_skills.append(new_sk_dict)
                    existing_by_low[l_low] = new_sk_dict
                else:
                    try:
                        new_sk_obj = SkillEntry(
                            name=lore_name,
                            attribute="INT",
                            rank=2,
                            rank_letter="T",
                            modifier=t_bonus,
                        )
                        all_skills.append(new_sk_obj)
                        existing_by_low[l_low] = new_sk_obj
                    except Exception:
                        pass


def resolve_feat_subchoices(
    feat_name: str,
    existing_feat_names: set,
    active_deity_name: Optional[str] = None,
) -> str:
    """Resolve parenthetical subchoices for feats with dynamic or pool-based options."""
    fn_lower = feat_name.lower()
    if "(" in feat_name:
        return feat_name

    if "energized spark" in fn_lower:
        spark_types = [
            "Air (Slashing)", "Cold", "Earth (Bludgeoning)", "Electricity",
            "Fire", "Metal (Slashing)", "Sonic", "Vitality", "Void",
            "Water (Bludgeoning)", "Wood (Piercing)",
        ]
        taken_sparks = {
            fn.split("(", 1)[1].rstrip(")").strip().lower()
            for fn in existing_feat_names
            if "energized spark" in fn.lower() and "(" in fn and ")" in fn
        }
        avail_sparks = [t for t in spark_types if t.lower() not in taken_sparks]
        return f"{feat_name} ({random.choice(avail_sparks or spark_types)})"

    if "sanctified soul" in fn_lower:
        if any("sanctified soul" in (fn or "").lower() for fn in existing_feat_names):
            return ""
        return f"{feat_name} (Holy)"

    if "wilderness spotter" in fn_lower:
        taken = {
            fn.split("(")[-1].replace(")", "").strip().title()
            for fn in existing_feat_names
            if "wilderness spotter" in fn.lower() and "(" in fn
        }
        available = [t for t in TERRAIN_TYPES if t not in taken]
        chosen = random.choice(available or TERRAIN_TYPES)
        return f"{feat_name} ({chosen})"

    if "splinter faith" in fn_lower:
        deity_pool = get_deity_domains(active_deity_name, include_alternate=True) if active_deity_name else []
        fallback_pool = ["Protection", "Zeal", "Sun", "Might", "Moon", "Nature", "Healing", "Truth", "Family", "Travel"]
        domain_pool = (
            deity_pool
            if len(deity_pool) >= 4
            else (deity_pool + [d for d in fallback_pool if d not in deity_pool])
        )
        return f"{feat_name} ({', '.join(random.sample(domain_pool, min(4, len(domain_pool))))})"

    norm_fn = fn_lower.replace("’", "'")
    if any(k in norm_fn for k in ("deity's domain", "deitys domain", "domain initiate")):
        deity_pool = get_deity_domains(active_deity_name, include_alternate=True) if active_deity_name else []
        fallback_pool = ["Zeal", "Protection", "Sun", "Might", "Moon", "Nature", "Healing", "Truth", "Family", "Travel"]
        domain_pool = deity_pool or fallback_pool
        taken_domains = {
            fn.split("(")[-1].replace(")", "").strip().title()
            for fn in existing_feat_names
            if "domain" in fn.lower() and "(" in fn
        }
        avail_domains = [d for d in domain_pool if d not in taken_domains]
        return f"{feat_name} ({random.choice(avail_domains or domain_pool)})"

    if "terrain stalker" in fn_lower:
        terrains = ["Rubble", "Snow", "Underbrush"]
        taken_t = {
            fn.split("(", 1)[1].rstrip(")").strip().title()
            for fn in existing_feat_names
            if "terrain stalker" in fn.lower() and "(" in fn
        }
        avail_t = [t for t in terrains if t not in taken_t]
        return f"{feat_name} ({random.choice(avail_t or terrains)})"

    if "additional lore" in fn_lower:
        lore_pool = [
            "Academia Lore", "Architecture Lore", "Art Lore", "Barrow Lore",
            "Circus Lore", "Engineering Lore", "Forest Lore", "Fortune-Telling Lore",
            "Guild Lore", "Heraldry Lore", "Hunting Lore", "Labor Lore",
            "Legal Lore", "Midwifery Lore", "Mining Lore", "Ocean Lore",
            "Politics Lore", "Sailing Lore", "Scouting Lore", "Settlement Lore",
            "Theatre Lore", "Underworld Lore", "Warfare Lore",
        ]
        taken_lores = {
            fn.split("(", 1)[1].rstrip(")").strip().lower()
            for fn in existing_feat_names
            if "additional lore" in fn.lower() and "(" in fn and ")" in fn
        }
        available_lores = [l for l in lore_pool if l.lower() not in taken_lores]
        return f"{feat_name} ({random.choice(available_lores or lore_pool)})"

    if "arcane tattoos" in fn_lower:
        tattoo_schools = [
            "Abjuration — Shield",
            "Conjuration — Tangle Vine",
            "Enchantment — Daze",
            "Evocation — Electric Arc",
            "Illusion — Figment",
            "Necromancy — Void Warp",
            "Transmutation — Sigil",
        ]
        return f"{feat_name} ({random.choice(tattoo_schools)})"

    if "named artillery" in fn_lower:
        artillery_names = [
            '"Thunderclap" Bombard',
            '"Old Ironsides" Ballista',
            '"Dragons Breath" Catapult',
            '"Skybreaker" Trebuchet',
            '"Iron Sovereign" Cannon',
            '"Stormcaller" Springald',
        ]
        return f"{feat_name} ({random.choice(artillery_names)})"

    return feat_name


def can_take_additional_lore(existing_feat_names: set, cls_name: str, archetype_name: str = "") -> bool:
    """Enforce PF2e Additional Lore acquisition limits for Bards/Bard archetypes vs. other classes."""
    is_bard = (cls_name or "").strip().lower() == "bard"
    has_bard_ded = "bard" in (archetype_name or "").lower() or any(
        "bard dedication" in fn.lower() for fn in existing_feat_names
    )
    current_count = sum(1 for fn in existing_feat_names if "additional lore" in fn.lower())
    return current_count < (23 if (is_bard or has_bard_ded) else 2)


def _is_dedication_feat(feat: object) -> bool:
    """Return True if a feat object or dict represents a Dedication feat."""
    name = (getattr(feat, "name", "") or "").strip().lower()
    if "dedication" in name:
        return True
    traits = [str(t).strip().lower() for t in (getattr(feat, "traits", []) or [])]
    return "dedication" in traits


def _archetype_key_from_dedication_name(feat_name: str) -> str:
    """Extract normalized archetype key from a Dedication feat name."""
    low = (feat_name or "").strip().lower()
    if "dedication" in low:
        low = low.split("dedication", 1)[0].strip()
    return " ".join(low.split())


def _feat_matches_archetype(feat: object, arch_key: str) -> bool:
    """Return True if a non-dedication feat belongs to the specified archetype key."""
    if not arch_key or _is_dedication_feat(feat):
        return False
    name = (getattr(feat, "name", "") or "").strip().lower()
    category = (getattr(feat, "category", "") or "").strip().lower()
    traits = [str(t).strip().lower() for t in (getattr(feat, "traits", []) or [])]
    is_arch = ("archetype" in category) or ("archetype" in traits)
    if not is_arch:
        return False
    return arch_key in name or arch_key in category or any(arch_key in t for t in traits)


def can_take_dedication(feat_name: str, existing_feats: list, existing_feat_names: set) -> bool:
    """Check whether taking a Dedication feat satisfies PF2e multi-dedication rules."""
    fn_low = (feat_name or "").strip().lower()
    if "dedication" not in fn_low:
        return True
    if any(fn_low == (existing or "").strip().lower() for existing in existing_feat_names):
        return False
    dedications = [f for f in existing_feats if _is_dedication_feat(f)]
    if not dedications:
        return True
    last_ded = dedications[-1]
    last_arch_key = _archetype_key_from_dedication_name(getattr(last_ded, "name", "") or "")
    qualifying_feats = [f for f in existing_feats if _feat_matches_archetype(f, last_arch_key)]
    return len(qualifying_feats) >= 2


def enrich_feat_description(feat_name: str, raw_desc: str) -> str:
    """Append domain, lore, terrain, tattoo, or artillery details to a cleaned feat description."""
    desc = raw_desc or ""
    has_parens = "(" in feat_name and ")" in feat_name
    if has_parens and any(k in feat_name.lower() for k in ("domain", "deity")):
        sub_val = feat_name.split("(", 1)[1].rsplit(")", 1)[0].strip()
        if sub_val and sub_val.lower() not in desc.lower():
            d_info = get_domain_info(sub_val)
            sp_name = (
                (d_info.get("domain_spell") or {}).get("name")
                if isinstance(d_info.get("domain_spell"), dict)
                else None
            )
            extra = f" Chosen Domain: {sub_val}" + (f" (Domain Spell: {sp_name})." if sp_name else ".")
            desc = f"{desc}{extra}" if desc else extra.strip()

    cleaned = clean_pf2e_text(desc)
    if has_parens:
        subchoice = feat_name.split("(", 1)[1].rstrip(")")
        fn_low = feat_name.lower()
        if "additional lore" in fn_low:
            return (
                f"Chosen Lore: {subchoice}. "
                f"(Scales automatically: Trained at 1st, Expert at 3rd, Master at 7th, Legendary at 15th).\n\n{cleaned}"
            )
        if "spotter" in fn_low or "stalker" in fn_low:
            return f"Selected Environment: {subchoice}.\n\n{cleaned}"
        if "arcane tattoos" in fn_low:
            return f"Chosen Thassilonian School & Innate Arcane Cantrip: {subchoice}.\n\n{cleaned}"
        if "named artillery" in fn_low:
            return f"Named Siege Weapon: {subchoice}.\n\n{cleaned}"
    return cleaned


def _weapon_prof_feat_boost(
    feat_name: str,
    class_name: str,
    owned_names: set,
    char_level: int,
) -> float:
    """Compute a selection weight boost for weapon familiarity/proficiency feats."""
    fl = (feat_name or "").strip().lower()
    if not fl:
        return 0.0
    cls_l = (class_name or "").strip().lower()
    owned_l = {str(n).strip().lower() for n in (owned_names or set())}
    is_monk_wep_feat = fl in {"monastic weaponry", "monastic archer stance"} or "monastic weapon" in fl
    is_wep_prof_feat = (
        is_monk_wep_feat
        or "weapon proficiency" in fl
        or "weapon familiarity" in fl
        or "ancestral weaponry" in fl
    )
    if not is_wep_prof_feat:
        return 0.0

    level_scale = 1.0 + max(0, int(char_level or 1) - 1) * 0.25
    boost = 3.5 * level_scale
    if cls_l == "monk" and is_monk_wep_feat:
        boost += 4.5 * level_scale
    if any("weapon familiarity" in o or "monastic weaponry" in o or "weapon proficiency" in o for o in owned_l):
        boost *= 0.65
    return boost


def pick_weighted_feat(
    candidates: list,
    class_name: str,
    owned_names: set,
    skill_ranks: dict,
    mods: dict,
    char_level: int,
    subclass_name: str = "",
    archetype_name: str = "",
) -> Optional[dict]:
    """Filter candidate feats by prerequisites and select one using weighted randomness."""
    valid = [
        f
        for f in candidates
        if f["name"] not in owned_names
        and check_feat_prerequisites(
            f,
            skill_ranks,
            owned_names,
            mods,
            char_level,
            subclass_name=subclass_name,
            archetype_name=archetype_name,
        )
    ]
    if not valid:
        return None

    weights = [
        max(
            0.1,
            calculate_feat_weight(f, class_name, owned_names, skill_ranks)
            + _weapon_prof_feat_boost(f.get("name", ""), class_name, owned_names, char_level),
        )
        for f in valid
    ]
    if sum(weights) <= 0:
        return random.choice(valid)
    return random.choices(valid, weights=weights, k=1)[0]


def extract_bg_feat(bg_desc: str, feats_list: list) -> str:
    """Extract a background-granted skill or general feat name from background text."""
    if not bg_desc:
        return ""
    feat_lookup = {
        f["name"].lower(): f["name"]
        for f in feats_list
        if isinstance(f, dict)
        and f.get("name")
        and int(f.get("level") or 1) <= 1
        and f.get("category") in ("skill", "general")
    }
    m_uuid = re.search(r"@UUID\[[^\]]*feats-srd\.Item\.([^|\]]+)", bg_desc)
    if not m_uuid:
        m_item = re.search(r"@UUID\[[^\]]*Item\.([^|\]]+)", bg_desc)
        if m_item and not re.search(
            r"equipment-srd|pathfinder-monster-core|spells-srd|actionspf2e|effects-srd",
            m_item.group(0),
            re.IGNORECASE,
        ):
            m_uuid = m_item
    if m_uuid:
        c_name = m_uuid.group(1).strip()
        if c_name.lower() in feat_lookup:
            return feat_lookup[c_name.lower()]

    m_choice = re.search(
        r"either\s+([A-Za-z\s'’\-]+?)\s+or\s+([A-Za-z\s'’\-]+?)\s+(?:skill|general)?\s*feat",
        bg_desc,
        re.IGNORECASE,
    )
    if m_choice:
        valid = [
            feat_lookup[opt.strip().lower()]
            for opt in (m_choice.group(1), m_choice.group(2))
            if opt.strip().lower() in feat_lookup
        ]
        if valid:
            return random.choice(valid)

    m_gain = re.search(r"gain the\s+([A-Za-z\s'’\-]+?)\s+(?:skill|general)?\s*feat", bg_desc, re.IGNORECASE)
    if m_gain:
        cand = m_gain.group(1).strip()
        if cand.lower() in feat_lookup:
            return feat_lookup[cand.lower()]

    desc_l = bg_desc.lower()
    for f_low, f_real in feat_lookup.items():
        if len(f_low) > 4 and f" {f_low} " in f" {desc_l} ":
            idx = desc_l.find(f_low)
            if "feat" in desc_l[idx : idx + 50]:
                return f_real
    return ""


def character_has_natural_wings(
    ancestry_name: str,
    heritage_name: str,
    feats: List[FeatSummary],
) -> bool:
    """Return True if the character already has natural wings or a fly speed from ancestry/feats."""
    anc_l = (ancestry_name or "").lower().strip()
    her_l = (heritage_name or "").lower().strip()
    if anc_l in WING_NATURAL_ANCESTRIES or any(h in her_l for h in WING_NATURAL_HERITAGES):
        return True
    feat_text = " ".join(f"{f.name.lower()} {f.description.lower()}" for f in feats)
    return "wing" in feat_text or "fly speed" in feat_text


def apply_wing_graft_investment(
    ancestry_name: str,
    heritage_name: str,
    chosen_feats: List[FeatSummary],
    equipment_loadout: Any,
) -> None:
    """Add a Wing Graft entry to equipment and feats when natural wings are absent."""
    if character_has_natural_wings(ancestry_name, heritage_name, chosen_feats):
        return

    if not any(f.name == "Wing Graft Investment" for f in chosen_feats):
        chosen_feats.append(
            FeatSummary(
                id="graft-wing-beast-graft",
                name="Wing Graft Investment",
                category="Graft Modification",
                action_cost=None,
                traits=["Invested", "Magical", "Transmutation"],
                description=(
                    f"{WING_GRAFT_ITEM['name']} ({WING_GRAFT_ITEM['price']}): "
                    f"{WING_GRAFT_ITEM['description']} (Occupies 1 Investiture slot)."
                ),
            )
        )

    for attr in ("items", "worn"):
        container = getattr(equipment_loadout, attr, None)
        if isinstance(container, list):
            if not any("Wing Graft" in (i if isinstance(i, str) else i.get("name", "")) for i in container):
                container.append(WING_GRAFT_ITEM["name"])
            break


def apply_ostilli_host_graft(
    chosen_feats: List[FeatSummary],
    equipment_loadout: Any,
    level: int,
) -> None:
    """Inject or update Ostilli Symbiote graft feats and gear scaled to level."""
    spit_dice = 1 + max(0, (level - 2) // 4)
    spit_desc = (
        f"Frequency: once per round. Your ostilli fires a magical dart up to 30 feet "
        f"dealing {spit_dice}d6 piercing damage (basic Reflex save against the higher of your Class DC or Spell DC)."
    )

    feat_map = {f.name.lower(): f for f in chosen_feats}
    if "ostilli symbiote graft" not in feat_map:
        chosen_feats.append(
            FeatSummary(
                id="graft-ostilli-symbiote",
                name="Ostilli Symbiote Graft",
                category="Graft Modification",
                action_cost=None,
                traits=["Graft", "Magical", "Symbiote"],
                description=f"{OSTILLI_GRAFT_ITEM['name']}: {OSTILLI_GRAFT_ITEM['description']}",
            )
        )

    if hasattr(equipment_loadout, "gear") and isinstance(equipment_loadout.gear, list):
        if not any("Ostilli Symbiote" in g for g in equipment_loadout.gear):
            equipment_loadout.gear.append(f"{OSTILLI_GRAFT_ITEM['name']} (Tiny Symbiote Graft)")

    if "repel ambient magic" not in feat_map:
        chosen_feats.append(
            FeatSummary(
                id="ostilli-repel-ambient-magic",
                name="Repel Ambient Magic",
                category="Archetype Action (Ostilli Host)",
                action_cost="1",
                traits=["archetype", "concentrate"],
                description=(
                    "Your ostilli expels stored magic to shield you, granting a +1 circumstance bonus to AC "
                    "and saving throws against the next spell, focus spell, or magical attack targeting you "
                    "until your next turn (+2 at 12th level)."
                ),
            )
        )

    if "spit ambient magic" not in feat_map:
        chosen_feats.append(
            FeatSummary(
                id="ostilli-spit-ambient-magic",
                name="Spit Ambient Magic",
                category="Archetype Action (Ostilli Host)",
                action_cost="1",
                traits=["archetype", "concentrate", "magical"],
                description=spit_desc,
            )
        )
    else:
        feat_map["spit ambient magic"].description = spit_desc


def apply_background_starting_package(
    bg_desc: str,
    equipment_loadout: Any,
    collected_partners: List[PartnerCreatureData],
    level: int,
    mods: dict,
) -> None:
    """Apply weapons, armor, gear, and starting mounts referenced in background text."""
    if not bg_desc or not equipment_loadout:
        return

    item_matches = re.findall(r"@UUID\[[^\]]*\.Item\.([^|\]]+)", bg_desc)
    actor_matches = re.findall(r"@UUID\[[^\]]*\.Actor\.([^|\]]+)", bg_desc)

    for m in re.finditer(r"\bshoddy\s+([A-Z][A-Za-z\s\-]+?)(?:\s+armor|[.,;)]|$)", bg_desc):
        cand = f"Shoddy {m.group(1).strip()}"
        if cand not in item_matches:
            item_matches.append(cand)

    weapons_list = equipment_loadout.weapons if isinstance(getattr(equipment_loadout, "weapons", None), list) else []
    gear_list = equipment_loadout.gear if isinstance(getattr(equipment_loadout, "gear", None), list) else []
    strikes_list = equipment_loadout.strikes if isinstance(getattr(equipment_loadout, "strikes", None), list) else []

    weapon_specs = {
        "longsword": ("1d8", "Slashing", ["Versatile P"]),
        "lance": ("1d8", "Piercing", ["Deadly d8", "Jousting"]),
    }
    armor_names = {
        "half plate", "breastplate", "chain mail", "splint mail",
        "plate", "scale mail", "hide", "studded leather", "leather",
    }

    for raw_item in item_matches:
        clean_item = re.sub(r"\s+", " ", raw_item.replace("’", "'")).strip()
        low_item = clean_item.lower()
        base_item = re.sub(r"^shoddy\s+", "", low_item).strip()
        is_shoddy = "shoddy" in low_item or f"shoddy {base_item}" in bg_desc.lower()
        display_name = (
            f"{clean_item.title()} (Shoddy -2 item penalty)"
            if (is_shoddy and "shoddy" not in low_item)
            else clean_item.title()
        )
        if is_shoddy and "(Shoddy" not in display_name:
            display_name = f"{display_name} (-2 item penalty)"

        if base_item in armor_names:
            cur_armor = getattr(equipment_loadout, "armor", None)
            cur_armor_name = (
                getattr(cur_armor, "name", None)
                or (cur_armor.get("name") if isinstance(cur_armor, dict) else None)
                or (str(cur_armor) if cur_armor else "")
            )
            if base_item not in cur_armor_name.lower():
                new_armor_label = f"{display_name} [over {cur_armor_name}]" if cur_armor_name else display_name
                if isinstance(cur_armor, EqItem):
                    equipment_loadout.armor = cur_armor.model_copy(update={"name": new_armor_label})
                else:
                    equipment_loadout.armor = EqItem(name=new_armor_label)
            if display_name not in gear_list:
                gear_list.append(display_name)
        elif base_item in weapon_specs:
            dice_str, dmg_type, w_traits = weapon_specs[base_item]
            existing_w_names = {
                (getattr(w, "name", None) or (w.get("name") if isinstance(w, dict) else str(w))).lower()
                for w in weapons_list
            }
            if display_name.lower() not in existing_w_names:
                weapons_list.append(EqItem(name=display_name))
            if not any(base_item in (st.name or "").lower() for st in strikes_list):
                atk_val = 2 + level + mods.get("str", 0) + (-2 if is_shoddy else 0)
                str_mod = mods.get("str", 0)
                dmg_dice = (
                    f"{dice_str}+{str_mod}"
                    if str_mod > 0
                    else (f"{dice_str}{str_mod}" if str_mod < 0 else dice_str)
                )
                st_traits = list(w_traits) + (["Shoddy"] if is_shoddy else [])
                strikes_list.append(
                    Strike(
                        name=display_name,
                        attack_bonus=f"+{atk_val}" if atk_val >= 0 else str(atk_val),
                        damage=f"{dmg_dice} {dmg_type}",
                        damage_dice=dmg_dice,
                        damage_type=dmg_type,
                        traits=st_traits,
                        map_second=f"+{atk_val - 5}" if (atk_val - 5) >= 0 else str(atk_val - 5),
                        map_third=f"+{atk_val - 10}" if (atk_val - 10) >= 0 else str(atk_val - 10),
                    )
                )
        else:
            if display_name not in gear_list:
                gear_list.append(display_name)

    equipment_loadout.weapons = weapons_list
    equipment_loadout.gear = gear_list
    equipment_loadout.strikes = strikes_list

    for mount_kw in ("riding horse", "pony", "warhorse", "riding dog", "camel"):
        if mount_kw in bg_desc.lower() and not any(mount_kw in a.lower() for a in actor_matches):
            actor_matches.append(mount_kw.title())

    for raw_actor in actor_matches:
        actor_name = re.sub(r"\s+", " ", raw_actor.replace("’", "'")).strip().title()
        if not any(actor_name.lower() in (p.name or "").lower() for p in collected_partners):
            mount_hp = 8 + (6 * level)
            collected_partners.append(
                PartnerCreatureData(
                    name=actor_name,
                    creature_type="Mount",
                    sub_type="Animal",
                    stage="Starting Mount",
                    size="Large",
                    speed="40 ft",
                    ac=12 + level,
                    hp=mount_hp,
                    fortitude=f"+{3 + level}",
                    reflex=f"+{3 + level}",
                    will=f"+{2 + level}",
                    perception=f"+{3 + level}",
                    strikes=[],
                    primary_ability="Mount for overland travel and movement when commanded.",
                    secondary_ability="Carries rider and gear according to Encumbrance rules.",
                    languages=[],
                    traits=["Animal", "Mount"],
                    senses="Low-Light Vision, Scent (imprecise, 30 feet)",
                    attributes={"STR": "+3", "DEX": "+1", "CON": "+2", "INT": "-4", "WIS": "+1", "CHA": "-2"},
                    skills={"Athletics": f"+{3 + level}"},
                )
            )


def _resolve_order_explorer_feats(
    chosen_feats: list,
    all_feats_catalog: list,
    primary_subclass: Optional[str],
    level: int,
) -> None:
    """Resolve Order Explorer feat entries by picking an alternate Druid order and 1st-level feat."""
    if not chosen_feats:
        return

    explorer_entries = [
        f
        for f in chosen_feats
        if str(getattr(f, "name", None) or (f.get("name") if isinstance(f, dict) else "") or "")
        .strip()
        .lower()
        .startswith("order explorer")
    ]
    if not explorer_entries:
        return

    order_names: List[str] = []
    try:
        from app.engine.subclasses import SUBCLASS_OPTIONS

        druid_opts = (SUBCLASS_OPTIONS.get("druid") or {}).get("options") or []
        for opt in druid_opts:
            oname = str((opt.get("name") if isinstance(opt, dict) else getattr(opt, "name", "")) or "").strip()
            if oname and oname.lower() not in {x.lower() for x in order_names}:
                order_names.append(oname)
    except Exception:
        pass

    if not order_names:
        order_names = [
            "Animal Order", "Flame Order", "Leaf Order",
            "Stone Order", "Storm Order", "Wave Order", "Wild Order",
        ]

    used_orders: Set[str] = set()
    if primary_subclass:
        used_orders.add(str(primary_subclass).strip().lower())

    existing_feat_names = {
        str(getattr(f, "name", None) or (f.get("name") if isinstance(f, dict) else "") or "").strip().lower()
        for f in chosen_feats
    }

    lvl1_druid_feats = []
    for item in (all_feats_catalog or []):
        iname = str((item.get("name") if isinstance(item, dict) else getattr(item, "name", "")) or "").strip()
        if not iname or iname.lower() in existing_feat_names:
            continue
        cat_val = str((item.get("category") if isinstance(item, dict) else getattr(item, "category", "")) or "").lower()
        traits_val = [
            str(t).lower()
            for t in ((item.get("traits") if isinstance(item, dict) else getattr(item, "traits", [])) or [])
        ]
        lvl_val = item.get("level") if isinstance(item, dict) else getattr(item, "level", None)
        t_lvl_val = item.get("target_level") if isinstance(item, dict) else getattr(item, "target_level", None)
        eff_lvl = lvl_val if lvl_val is not None else t_lvl_val
        if ("druid" in cat_val or "druid" in traits_val) and eff_lvl in (1, None):
            lvl1_druid_feats.append(item)

    additions: List[FeatSummary] = []
    for exp_feat in explorer_entries:
        candidates = [o for o in order_names if o.lower() not in used_orders]
        if not candidates:
            break
        chosen_order = candidates[0]
        used_orders.add(chosen_order.lower())

        cur_name = str(
            getattr(exp_feat, "name", None)
            or (exp_feat.get("name") if isinstance(exp_feat, dict) else "Order Explorer")
            or ""
        ).strip()
        if chosen_order.lower() not in cur_name.lower() and not isinstance(exp_feat, dict):
            try:
                exp_feat.name = f"Order Explorer ({chosen_order})"
                cur_desc = str(getattr(exp_feat, "description", "") or "")
                note = f"Chosen Order: {chosen_order}."
                if note.lower() not in cur_desc.lower():
                    exp_feat.description = f"{note} {cur_desc}".strip()
            except Exception:
                pass

        order_low = chosen_order.lower()
        keywords = [order_low, order_low.replace(" order", "").strip()] + _DRUID_ORDER_KEYWORDS.get(order_low, [])

        def _score_feat(feat_item: Any) -> int:
            fname = str((feat_item.get("name") if isinstance(feat_item, dict) else getattr(feat_item, "name", "")) or "").lower()
            fdesc = str((feat_item.get("description") if isinstance(feat_item, dict) else getattr(feat_item, "description", "")) or "").lower()
            ftraits = " ".join(
                str(t).lower()
                for t in ((feat_item.get("traits") if isinstance(feat_item, dict) else getattr(feat_item, "traits", [])) or [])
            )
            score = 0
            for kw in keywords:
                if kw and kw in fname:
                    score += 5
                if kw and kw in ftraits:
                    score += 3
                if kw and kw in fdesc:
                    score += 1
            return score

        ranked = sorted(
            [
                it
                for it in lvl1_druid_feats
                if str((it.get("name") if isinstance(it, dict) else getattr(it, "name", "")) or "").strip().lower()
                not in existing_feat_names
            ],
            key=_score_feat,
            reverse=True,
        )
        if ranked:
            picked = ranked[0]
            p_id = picked.get("id") if isinstance(picked, dict) else getattr(picked, "id", f"order-exp-{len(additions)+1}")
            p_name = picked.get("name") if isinstance(picked, dict) else getattr(picked, "name", "")
            p_cost = picked.get("action_cost") if isinstance(picked, dict) else getattr(picked, "action_cost", None)
            p_traits = list((picked.get("traits") if isinstance(picked, dict) else getattr(picked, "traits", [])) or ["druid"])
            p_desc = clean_pf2e_text(
                (picked.get("description") if isinstance(picked, dict) else getattr(picked, "description", "")) or ""
            )
            additions.append(
                FeatSummary(
                    id=p_id,
                    name=p_name,
                    category="Class (Level 1)",
                    action_cost=safe_action_cost(p_cost),
                    traits=p_traits,
                    description=p_desc,
                )
            )
            existing_feat_names.add(str(p_name).strip().lower())

    chosen_feats.extend(additions)


def _append_feat_granted_skill_feats(
    chosen_feats: list,
    all_feats_catalog: list,
    level: int,
) -> None:
    """Append skill feats explicitly granted in feat descriptions when not already present."""
    if not chosen_feats:
        return

    existing_low = {
        str(getattr(f, "name", None) or (f.get("name") if isinstance(f, dict) else "") or "").strip().lower()
        for f in chosen_feats
    }
    catalog_by_low: Dict[str, Any] = {}
    for item in (all_feats_catalog or []):
        iname = str((item.get("name") if isinstance(item, dict) else getattr(item, "name", "")) or "").strip()
        if iname and iname.lower() not in catalog_by_low:
            catalog_by_low[iname.lower()] = item

    additions: List[FeatSummary] = []
    for f in list(chosen_feats):
        desc = str(getattr(f, "description", None) or (f.get("description") if isinstance(f, dict) else "") or "")
        for m in _RE_GRANTED_SKILL_FEAT.finditer(desc):
            granted_name = re.sub(r"\s+", " ", m.group(1).strip())
            g_low = granted_name.lower()
            if not g_low or g_low in existing_low or any(a.name.lower() == g_low for a in additions):
                continue

            cat = catalog_by_low.get(g_low)
            if cat is not None:
                c_id = cat.get("id") if isinstance(cat, dict) else getattr(cat, "id", f"granted-sf-{g_low}")
                c_name = cat.get("name") if isinstance(cat, dict) else getattr(cat, "name", granted_name)
                c_cost = cat.get("action_cost") if isinstance(cat, dict) else getattr(cat, "action_cost", None)
                c_traits = list((cat.get("traits") if isinstance(cat, dict) else getattr(cat, "traits", [])) or ["skill"])
                c_desc = clean_pf2e_text(
                    (cat.get("description") if isinstance(cat, dict) else getattr(cat, "description", "")) or ""
                )
            else:
                c_id = f"granted-sf-{g_low}"
                c_name = granted_name
                c_cost = None
                c_traits = ["skill"]
                c_desc = f"Granted skill feat: {granted_name}."

            additions.append(
                FeatSummary(
                    id=c_id,
                    name=c_name,
                    category=f"Skill (Level {level})",
                    action_cost=safe_action_cost(c_cost),
                    traits=c_traits,
                    description=c_desc,
                )
            )

    chosen_feats.extend(additions)


def _extract_natural_strikes_from_build(
    anc: Any,
    heritage_name: Optional[str],
    chosen_feats: Optional[list],
    level: int,
    mods: dict,
    cls_name: str,
    strike_cls: Any,
) -> list:
    """Build unarmed/natural strikes granted by ancestry tables or feat text."""
    anc_name = (anc.get("name") if isinstance(anc, dict) else getattr(anc, "name", "") or "").strip()
    anc_low = anc_name.lower()
    her_low = (heritage_name or "").strip().lower()

    candidates: List[Dict[str, Any]] = []
    for key, entries in _INHERENT_ANCESTRY_NATURAL_STRIKES.items():
        if key in anc_low or (her_low and key in her_low):
            for ent in entries:
                candidates.append(dict(ent))

    texts_to_scan: List[str] = []
    if isinstance(anc, dict) and anc.get("description"):
        texts_to_scan.append(str(anc["description"]))
    for f in (chosen_feats or []):
        desc = getattr(f, "description", None) or (f.get("description") if isinstance(f, dict) else "") or ""
        if "unarmed attack" in desc.lower():
            texts_to_scan.append(desc)

    for text in texts_to_scan:
        for m in _RE_GAIN_UNARMED.finditer(text):
            raw_atk_name = re.sub(r"\s+", " ", m.group(1).strip()).title()
            dice_str = m.group(2).strip().lower()
            dmg_type = m.group(3).strip().title()
            tail_low = (m.group(4) or "").lower()
            traits = ["Unarmed"]
            for tr in ("agile", "finesse", "shove", "grapple", "trip", "reach", "nonlethal", "sweep", "backswing"):
                if tr in tail_low and tr.title() not in traits:
                    traits.append(tr.title())
            candidates.append(
                {
                    "name": raw_atk_name,
                    "damage_dice": dice_str,
                    "damage_type": dmg_type,
                    "traits": traits,
                }
            )

    built = []
    for cand in candidates:
        strike_obj = compute_strike(
            name=cand["name"],
            base_dice=cand["damage_dice"],
            damage_type=cand["damage_type"],
            traits=cand["traits"],
            level=level,
            class_name=cls_name,
            attrs=mods,
            is_unarmed=True,
        )
        payload = strike_obj.model_dump()
        built.append(strike_cls.model_validate(payload) if hasattr(strike_cls, "model_validate") else payload)
    return built


def _annotate_cognitive_crossover_feats(feats_list: list, skills_list: list) -> None:
    """Attach selected Cognitive Crossover skill choices to matching feat entries."""
    if not feats_list:
        return

    trained_or_better: List[str] = []
    for s in (skills_list or []):
        s_name = str(s.get("name") if isinstance(s, dict) else getattr(s, "name", "") or "").strip()
        s_rank = int(s.get("rank") if isinstance(s, dict) else getattr(s, "rank", 0) or 0)
        if s_name and s_rank >= 2:
            trained_or_better.append(s_name)

    picked: List[str] = []
    for cand in _COGNITIVE_CROSSOVER_SKILLS:
        matched = next(
            (t for t in trained_or_better if t.lower() == cand.lower() or cand.lower() in t.lower()),
            None,
        )
        if matched and matched not in picked:
            picked.append(matched)
        if len(picked) == 2:
            break

    for cand in _COGNITIVE_CROSSOVER_SKILLS:
        if len(picked) >= 2:
            break
        if cand not in picked:
            picked.append(cand)

    chosen_label = f"Chosen Skills: {picked[0]}, {picked[1]}"
    for f in feats_list:
        fname = str(f.get("name") if isinstance(f, dict) else getattr(f, "name", "") or "")
        if "cognitive crossover" in fname.lower():
            if isinstance(f, dict):
                desc = str(f.get("description") or "")
                if "chosen skills:" not in desc.lower():
                    f["description"] = f"{desc} [{chosen_label}]".strip()
                f["chosen_skills"] = picked
            else:
                desc = str(getattr(f, "description", "") or "")
                if "chosen skills:" not in desc.lower():
                    try:
                        setattr(f, "description", f"{desc} [{chosen_label}]".strip())
                        setattr(f, "chosen_skills", picked)
                    except Exception:
                        pass


def enforce_weapon_loadout(
    equipment_loadout: Any,
    deity_summary: Optional[DeitySummary],
    level: int,
    mods: dict,
    cls_name: str,
    strict_only_weapon: bool = False,
    ancestry_name: Optional[str] = None,
    feats: Optional[list] = None,
    concept_text: Optional[str] = None,
) -> None:
    """Enforce weapon slots, deity favored weapon, ranged backup, and ancestry weapons."""
    if not equipment_loadout or not hasattr(equipment_loadout, "strikes"):
        return

    existing_strikes = list(equipment_loadout.strikes or [])
    strike_cls = type(existing_strikes[0]) if existing_strikes else Strike

    def _is_bespoke_strike(st: Any) -> bool:
        return bool(st.get("bespoke") if isinstance(st, dict) else getattr(st, "bespoke", False))

    bespoke_strikes = [s for s in existing_strikes if _is_bespoke_strike(s)]
    natural_strikes = [s for s in existing_strikes if not _is_bespoke_strike(s) and _is_natural_strike(s)]
    non_natural_strikes = [s for s in existing_strikes if not _is_bespoke_strike(s) and not _is_natural_strike(s)]

    cls_low_guard = (cls_name or "").strip().lower()
    if not strict_only_weapon:
        favored_name = (getattr(deity_summary, "favored_weapon", None) or "").strip()
        unarmed_favored = {"fist", "fists", "claw", "claws", "jaws", "bite", "horn", "horns", "unarmed"}

        if favored_name and favored_name.lower() not in unarmed_favored:
            fav_low = favored_name.lower()
            fav_strike = _build_weapon_strike_entry(favored_name, level, mods, cls_name, strike_cls)
            non_natural_strikes = [
                s
                for s in non_natural_strikes
                if fav_low not in str(getattr(s, "name", None) or (s.get("name") if isinstance(s, dict) else "") or "").lower()
            ]
            non_natural_strikes.insert(0, fav_strike)
        elif favored_name and favored_name.lower() in unarmed_favored:
            favored_name = ""

        has_non_ranged_favored = bool(favored_name and not _is_ranged_weapon_entry(favored_name))

        if has_non_ranged_favored:
            existing_ranged = [s for s in non_natural_strikes[1:] if _is_ranged_weapon_entry(s)]
            if not existing_ranged:
                ranged_strike = None
                chosen_r_cand = "Longbow"
                for r_cand in ("Longbow", "Shortbow", "Composite Shortbow", "Crossbow"):
                    try:
                        ranged_strike = _build_weapon_strike_entry(r_cand, level, mods, cls_name, strike_cls)
                        chosen_r_cand = r_cand
                        break
                    except Exception:
                        continue
                if ranged_strike is not None:
                    if len(non_natural_strikes) >= 2:
                        non_natural_strikes[1] = ranged_strike
                    else:
                        non_natural_strikes.append(ranged_strike)
                    if hasattr(equipment_loadout, "weapons") and isinstance(equipment_loadout.weapons, list):
                        r_name = (
                            getattr(ranged_strike, "name", None)
                            or (ranged_strike.get("name") if isinstance(ranged_strike, dict) else chosen_r_cand)
                        )
                        if r_name and not any(str(r_name).lower() in str(w).lower() for w in equipment_loadout.weapons):
                            equipment_loadout.weapons.append(r_name)

        if cls_low_guard == "monk":
            backup_candidates = ["Shortbow", "Dagger", "Spear", "Mace", "Staff", "Sling"]
        else:
            backup_candidates = (
                ["Shortbow", "Longbow", "Dagger", "Shortsword", "Spear", "Greataxe"]
                if has_non_ranged_favored
                else ["Dagger", "Shortsword", "Spear", "Shortbow", "Mace", "Greataxe"]
            )
        for cand in backup_candidates:
            if len(non_natural_strikes) >= 2:
                break
            cand_low = cand.lower()
            if any(
                cand_low in str(getattr(s, "name", None) or (s.get("name") if isinstance(s, dict) else "") or "").lower()
                for s in non_natural_strikes
            ):
                continue
            non_natural_strikes.append(_build_weapon_strike_entry(cand, level, mods, cls_name, strike_cls))

    if not strict_only_weapon and non_natural_strikes:
        if not any(_is_ranged_weapon_entry(s) for s in non_natural_strikes):
            ranged_strike = None
            for r_cand in ("Shortbow", "Longbow", "Composite Shortbow", "Crossbow"):
                try:
                    ranged_strike = _build_weapon_strike_entry(r_cand, level, mods, cls_name, strike_cls)
                    if ranged_strike is not None:
                        break
                except Exception:
                    continue
            if ranged_strike is not None:
                if len(non_natural_strikes) >= 2:
                    non_natural_strikes[1] = ranged_strike
                else:
                    non_natural_strikes.append(ranged_strike)

    capped_non_natural = non_natural_strikes[:2]
    ancestral_weapon_name: Optional[str] = None
    if not strict_only_weapon and (ancestry_name or "").strip().lower() == "dwarf":
        feat_str = " ".join(
            (getattr(f, "name", None) or (f.get("name") if isinstance(f, dict) else str(f)) or "").lower()
            for f in (feats or [])
        )
        theme_blob = f"{cls_name or ''} {concept_text or ''} {feat_str}".lower()
        uses_firearm_theme = any(
            tok in theme_blob
            for tok in (
                "gunslinger", "firearm", "pistol", "clan pistol", "rifle",
                "arquebus", "blunderbuss", "musket", "black powder", "munitions",
                "way of the", "slinger",
            )
        )
        ancestral_weapon_name = "Clan Pistol" if uses_firearm_theme else "Clan Dagger"

    final_regular_strikes = list(capped_non_natural)
    if ancestral_weapon_name:
        anc_low = ancestral_weapon_name.lower()
        already_present = any(
            anc_low
            in _RE_RUNE_PREFIX.sub(
                "",
                str(getattr(s, "name", None) or (s.get("name") if isinstance(s, dict) else "") or ""),
            )
            .strip()
            .lower()
            for s in final_regular_strikes
        )
        if not already_present:
            try:
                anc_strike = _build_weapon_strike_entry(ancestral_weapon_name, level, mods, cls_name, strike_cls)
                if anc_strike is not None:
                    final_regular_strikes.append(anc_strike)
            except Exception:
                pass

    equipment_loadout.strikes = _dedupe_strikes(bespoke_strikes + final_regular_strikes + natural_strikes)

    if hasattr(equipment_loadout, "weapons") and isinstance(equipment_loadout.weapons, list):
        synced_weapons: List[EqItem] = []
        seen_w: Set[str] = set()
        for s in final_regular_strikes:
            raw_n = str(getattr(s, "name", None) or (s.get("name") if isinstance(s, dict) else "") or "").strip()
            clean_n = _RE_RUNE_PREFIX.sub("", raw_n).strip()
            if clean_n and clean_n.lower() not in seen_w:
                seen_w.add(clean_n.lower())
                synced_weapons.append(EqItem(name=clean_n))
        if ancestral_weapon_name and ancestral_weapon_name.lower() not in seen_w:
            seen_w.add(ancestral_weapon_name.lower())
            synced_weapons.append(EqItem(name=ancestral_weapon_name))
        equipment_loadout.weapons = synced_weapons


def _build_deity_summary(
    deity_raw: Optional[Dict[str, Any]],
    feats: List[FeatSummary],
) -> Optional[DeitySummary]:
    """Construct a DeitySummary model from raw deity data and chosen domain feats."""
    if not deity_raw:
        return None
    chosen_doms: List[str] = []
    domain_spell_names: List[str] = []
    for f in (feats or []):
        fname = getattr(f, "name", "") or ""
        low = fname.lower()
        if (
            any(
                k in low
                for k in (
                    "domain initiate", "deity's domain", "deitys domain",
                    "splinter faith", "domain acumen", "domain fluency", "advanced domain",
                )
            )
            and "(" in fname
            and ")" in fname
        ):
            inside = fname.split("(", 1)[1].rsplit(")", 1)[0]
            for part in inside.split(","):
                d_clean = part.strip().title()
                if d_clean and d_clean not in chosen_doms:
                    chosen_doms.append(d_clean)
                    info = get_domain_info(d_clean)
                    sp_obj = info.get("domain_spell") if isinstance(info.get("domain_spell"), dict) else None
                    if sp_obj and sp_obj.get("name") and sp_obj["name"] not in domain_spell_names:
                        domain_spell_names.append(str(sp_obj["name"]))

    return DeitySummary(
        name=str(deity_raw.get("name") or ""),
        category=str(deity_raw.get("category") or ""),
        attributes=list(deity_raw.get("attributes") or []),
        sanctification=dict(deity_raw.get("sanctification") or {}),
        domains=dict(deity_raw.get("domains") or {"primary": [], "alternate": []}),
        font=list(deity_raw.get("font") or []),
        favored_weapon=deity_raw.get("favored_weapon"),
        skill=deity_raw.get("skill"),
        chosen_domains=chosen_doms,
        domain_spells=domain_spell_names,
    )


def _resolve_character_senses(
    ancestry_data: Optional[Dict[str, Any]],
    heritage_name: Optional[str],
    feats: Optional[List[Any]],
) -> List[str]:
    """Resolve character senses from ancestry, heritage, and selected feats."""
    senses: List[str] = []

    def _add(label: str) -> None:
        if label and not any(s.lower() == label.lower() for s in senses):
            senses.append(label)

    anc_vision = str((ancestry_data or {}).get("vision") or (ancestry_data or {}).get("senses") or "").lower()
    anc_name = str((ancestry_data or {}).get("name") or "").lower()
    anc_desc = str((ancestry_data or {}).get("description") or "").lower()
    her_low = str(heritage_name or "").lower()

    if "azarketi" in anc_name and "tactile" in her_low:
        _add("Imprecise Wavesense (30 ft) in Water")

    low_light_ancestries = (
        "minotaur", "elf", "gnome", "goblin", "leshy", "catfolk", "kitsune",
        "ratfolk", "tengu", "azarketi", "changeling", "aiuvarin", "dromaar",
        "ardande", "talos", "sylph", "undine", "ifrit", "oread", "suli", "nephilim",
        "dragonblood", "beastkin",
    )
    darkvision_ancestries = (
        "dwarf", "orc", "kobold", "hobgoblin", "fetchling", "android",
        "automaton", "skeleton", "wayang", "duskwalker", "tiefling", "aasimar",
    )

    if "greater darkvision" in anc_vision or "greater darkvision" in her_low:
        _add("Greater Darkvision")
    elif "darkvision" in anc_vision or "darkvision" in her_low or any(a in anc_name for a in darkvision_ancestries):
        _add("Darkvision")
    elif (
        "low-light" in anc_vision
        or "low-light" in her_low
        or "low-light vision" in anc_desc
        or any(a in anc_name for a in low_light_ancestries)
        or any(h in her_low for h in low_light_ancestries)
    ):
        _add("Low-Light Vision")

    feat_entries: List[Tuple[str, str]] = []
    for f in (feats or []):
        if isinstance(f, dict):
            feat_entries.append((str(f.get("name") or ""), str(f.get("description") or "")))
        else:
            feat_entries.append((str(getattr(f, "name", "") or ""), str(getattr(f, "description", "") or "")))

    twilight_count = sum(1 for n, _ in feat_entries if "twilight dweller" in n.lower())
    if twilight_count >= 2:
        _add("Darkvision")
    elif twilight_count == 1:
        if any("low-light vision" in s.lower() for s in senses) and not any("darkvision" in s.lower() for s in senses):
            _add("Darkvision")
        else:
            _add("Low-Light Vision")

    for fname, fdesc in feat_entries:
        blob = f"{fname} {fdesc}".lower()
        if "greater darkvision" in blob:
            _add("Greater Darkvision")
        elif "darkvision" in blob and (
            "gain darkvision" in blob or "you have darkvision" in blob or "darkvision" in fname.lower()
        ):
            _add("Darkvision")
        elif "low-light vision" in blob and (
            "gain low-light" in blob or "you have low-light" in blob or "low-light" in fname.lower()
        ):
            _add("Low-Light Vision")
        if "keen nose" in fname.lower() or ("scent" in blob and ("imprecise" in blob or "30 feet" in blob or "30-foot" in blob)):
            _add("Scent (imprecise) 30 feet")
        if "echolocation" in blob:
            _add("Echolocation (imprecise) 30 feet")
        if "tremorsense" in blob:
            _add("Tremorsense (imprecise) 30 feet")

    if "labyrinth" in her_low and "minotaur" in anc_name:
        _add("Low-Light Vision")

    return senses


def _sync_deity_focus_spells(sheet: CharacterSheet) -> CharacterSheet:
    """Populate domain focus spells and focus pool metadata from chosen deity domains."""
    deity_obj = getattr(sheet, "deity", None)
    if not deity_obj:
        return sheet
    chosen_doms = list(getattr(deity_obj, "chosen_domains", None) or [])
    if not chosen_doms:
        return sheet

    level = int(getattr(sheet, "level", 1) or 1)
    curr_rank = max(1, (level + 1) // 2)
    wis_mod = int(getattr(getattr(sheet, "attributes", None), "wis", 0) or 0)
    cha_mod = int(getattr(getattr(sheet, "attributes", None), "cha", 0) or 0)
    int_mod = int(getattr(getattr(sheet, "attributes", None), "int", 0) or 0)
    cls_low = str(getattr(sheet, "char_class", "") or "").lower()

    if "cleric" in cls_low or "druid" in cls_low:
        attr_code, attr_mod = "WIS", wis_mod
    elif any(k in cls_low for k in ("champion", "bard", "oracle", "sorcerer")):
        attr_code, attr_mod = "CHA", cha_mod
    else:
        attr_code, attr_mod = "INT", int_mod

    prof_bonus = (4 if level >= 7 else 2) + level
    spell_dc = 10 + prof_bonus + attr_mod
    spell_attack = prof_bonus + attr_mod

    existing_fs = getattr(sheet, "focus_spells", None)
    spell_list = list(getattr(existing_fs, "spells", None) or [])
    known_names = {str(getattr(s, "name", "") or "").lower() for s in spell_list}

    for dom in chosen_doms:
        info = get_domain_info(dom)
        for key in ("domain_spell", "advanced_domain_spell"):
            sp_info = info.get(key) if isinstance(info, dict) else None
            if isinstance(sp_info, dict) and sp_info.get("name"):
                sp_name = str(sp_info["name"]).strip()
                if sp_name.lower() in known_names:
                    continue
                known_names.add(sp_name.lower())
                spell_list.append(
                    SpellSummary(
                        name=sp_name,
                        rank=max(curr_rank, int(sp_info.get("rank") or 1)),
                        actions=str(sp_info.get("casting_time") or "1 action"),
                        traits=["Domain", "Focus", "Divine"],
                        description=str(
                            sp_info.get("description")
                            or f"Granted by the {dom} domain ({getattr(deity_obj, 'name', '')})."
                        ),
                    )
                )

    if spell_list:
        pool = min(3, max(1, len(spell_list)))
        sheet.focus_spells = FocusSpellData(
            focus_points=max(pool, int(getattr(existing_fs, "focus_points", 0) or 0)),
            max_focus_points=max(pool, int(getattr(existing_fs, "max_focus_points", 0) or 0)),
            tradition=getattr(existing_fs, "tradition", None) or "Divine",
            casting_attribute=getattr(existing_fs, "casting_attribute", None) or attr_code,
            spell_dc=int(getattr(existing_fs, "spell_dc", 0) or 0) or spell_dc,
            spell_attack=int(getattr(existing_fs, "spell_attack", 0) or 0) or spell_attack,
            spells=spell_list,
        )
    return sheet


def _ancestry_feat_traits(ancestry_name: str, heritage_name: str = "") -> Set[str]:
    """Return applicable ancestry and heritage/versatile traits for feat filtering."""
    traits: Set[str] = set()
    if ancestry_name:
        traits.add(str(ancestry_name).strip().lower())
    h_low = str(heritage_name or "").strip().lower()
    if not h_low:
        return traits

    hybrid_map = {
        "aiuvarin": "elf",
        "half-elf": "elf",
        "dromaar": "orc",
        "half-orc": "orc",
        "undine": "undine",
        "sylph": "sylph",
        "ifrit": "ifrit",
        "oread": "oread",
        "suli": "suli",
        "talos": "talos",
        "ardande": "ardande",
        "changeling": "changeling",
        "nephilim": "nephilim",
        "tiefling": "nephilim",
        "aasimar": "nephilim",
        "dragonblood": "dragonblood",
        "beastkin": "beastkin",
        "duskwalker": "duskwalker",
        "aphorite": "aphorite",
        "ganzi": "ganzi",
        "reflection": "reflection",
    }
    for key, trait in hybrid_map.items():
        if key in h_low:
            traits.add(trait)
    return traits


# ---------------------------------------------------------------------------
# PF2e Character Generator
# ---------------------------------------------------------------------------

class PF2eGenerator:
    """Pathfinder 2e Remastered character sheet generator and level-scaler."""

    def __init__(self) -> None:
        """Load catalog datasets, build prerequisite indices, and precompute background feat flags."""
        self.ancestries: Dict[str, Dict[str, Any]] = {
            a["name"].lower(): a for a in load_data("ancestries.json")
        }
        self.classes: Dict[str, Dict[str, Any]] = {
            c["name"].lower(): c for c in load_data("classes.json")
        }
        self.backgrounds: Dict[str, Dict[str, Any]] = {
            b["name"].lower(): b for b in load_data("backgrounds.json")
        }
        raw_feats = load_data("feats.json")
        self.feats: List[Dict[str, Any]] = [
            f
            for f in raw_feats
            if f.get("name")
            and f.get("traits")
            and len(f.get("traits", [])) > 0
            and f.get("name") not in ["Speedrun Strats"]
        ]
        for ft_item in self.feats:
            if isinstance(ft_item, dict) and ft_item.get("target_level") is None:
                ft_item["target_level"] = int(ft_item.get("level") or 1)

        build_feat_prereq_index(self.feats)
        self._bg_names_with_feat: Set[str] = {
            b["name"].lower()
            for b in self.backgrounds.values()
            if extract_bg_feat(b.get("description", ""), self.feats)
            or any(k in b.get("description", "").lower() for k in BACKGROUND_CUSTOM_ACTIONS)
        }

    def generate_character_from_concept(self, concept_text: str) -> dict:
        """Parse a natural-language concept and build the lowest-level legal PF2e Remastered sheet."""
        from app.engine.concept_builder import ConceptToSheetBuilder

        return ConceptToSheetBuilder(self).build_lowest_level_sheet(concept_text)

    def generate_epic_backstory(self, char_data: dict) -> dict:
        """Generate a customized three-chapter character backstory via the Google Gemini API."""
        try:
            client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))

            name = char_data.get("name") or "The Hero"
            ancestry = char_data.get("ancestry") or "Human"
            heritage = char_data.get("heritage", "")
            cls = char_data.get("character_class") or "Adventurer"
            lvl = int(char_data.get("level") or 1)
            bg = char_data.get("background") or "Unknown"
            archetype = char_data.get("archetype", "None")

            feats = [f.get("name") for f in char_data.get("feats", []) if isinstance(f, dict)]
            skills = [
                s.get("name")
                for s in char_data.get("all_skills", [])
                if isinstance(s, dict) and s.get("rank", 0) >= 2
            ]
            equipment = char_data.get("equipment", {})
            strikes = equipment.get("strikes", []) if isinstance(equipment, dict) else []
            weapons = [w.get("name") for w in strikes if isinstance(w, dict)]
            companion = char_data.get("companion")
            companion_info = (
                f"{companion.get('name')} ({companion.get('creature_type')})"
                if companion and isinstance(companion, dict)
                else "None"
            )

            if lvl <= 2:
                tier_guidance = (
                    f"This character is Level {lvl} (a novice/fresh adventurer). Keep the stakes grounded, personal, and early-career: "
                    "focus on their roots, training/background, first major turning point, and initial step into adventuring—NOT decades of "
                    "world-shaking exploits, mastery, or high-level feats. Do not invent higher-level feats or magical runes not listed below."
                )
            elif lvl <= 6:
                tier_guidance = (
                    f"This character is Level {lvl} (an emerging adventurer). Keep the tone focused on early regional jobs, hard-won lessons, "
                    "and growing competence rather than legend-tier deeds."
                )
            elif lvl <= 12:
                tier_guidance = (
                    f"This character is Level {lvl} (a seasoned adventurer). Reflect established regional experience, tested resolve, "
                    "and real scars/triumphs without overstating mythic godlike scale."
                )
            else:
                tier_guidance = (
                    f"This character is Level {lvl} (a high-level/paragon hero). Match the grand, high-stakes scope of their experience "
                    "while staying grounded in the actual sheet details below."
                )

            prompt = f"""
            You are a master fantasy novelist and Pathfinder 2e lore master. Write a deeply immersive, rich, 
            and evocative three-chapter backstory for the following character sheet. Avoid formulaic templates, 
            cliché boilerplate openings, or robotic summaries. Weave their mechanical traits organically into the narrative.
            LEVEL & SCOPE RULE: {tier_guidance}

            CHARACTER DATA:
- Name: {name}
- Ancestry & Heritage: {ancestry} ({heritage})
- Background: {bg}
- Class & Level: Level {lvl} {cls}
- Archetype: {archetype}
- Key Trained Skills: {', '.join(skills) if skills else 'General frontier skills'}
- Notable Feats & Abilities: {', '.join(feats[:5]) if feats else 'Standard training'}
- Signature Weapons / Gear: {', '.join(weapons) if weapons else 'Standard gear'}
- Animal Companion / Familiar / Partner: {companion_info}

            FORMAT REQUIREMENT:
            Return the response strictly as a JSON list of objects with "chapter" and "narrative" keys matching this structure:
            [
                {{"chapter": "Chapter I: [Evocative Title]", "narrative": "[Prose text...]"}},
                {{"chapter": "Chapter II: [Evocative Title]", "narrative": "[Prose text...]"}},
                {{"chapter": "Chapter III: [Evocative Title]", "narrative": "[Prose text...]"}}
            ]
            """

            response = None
            last_error: Optional[Exception] = None
            for model_name in ("gemini-3.8-flash-lite", "gemini-3.5-flash-lite"):
                for _ in range(2):
                    try:
                        response = client.models.generate_content(
                            model=model_name,
                            contents=prompt,
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json",
                                temperature=0.85,
                            ),
                        )
                        if response and response.text:
                            break
                    except Exception as e:
                        last_error = e
                        time.sleep(1)
                if response and response.text:
                    break

            if not response or not response.text:
                raise RuntimeError(f"All models busy or failed. Last error: {last_error}")

            raw_text = response.text.strip()
            if raw_text.startswith("```json"):
                raw_text = raw_text[7:]
            if raw_text.endswith("```"):
                raw_text = raw_text[:-3]

            return {"chapters": json.loads(raw_text.strip())}

        except Exception as e:
            print(f"CRITICAL LLM Backstory Generation Error: {e}")
            return {
                "chapters": [
                    {
                        "chapter": "Generation Error",
                        "narrative": f"Could not generate backstory due to server error: {e}",
                    }
                ]
            }

    def _calc_prof(self, rank_val: int, level: int, attr_mod: int) -> Proficiency:
        """Compute a Proficiency model for a given rank tier, character level, and attribute modifier."""
        prof_bonus, letter = RANK_MAP.get(rank_val, (2, "T"))
        return Proficiency(rank=prof_bonus, rank_letter=letter, modifier=prof_bonus + level + attr_mod)

    def _enforce_granted_feat_skill_prereqs(
        self,
        feats_list: list,
        skills_list: list,
        level: int,
        attrs: dict,
        *,
        include_all_feats: bool = False,
        allow_generic_rk: bool = True,
        fallback_lore_name: str = "Scribing Lore",
    ) -> None:
        """Ensure skills required by granted feats meet their minimum proficiency rank."""
        if not isinstance(skills_list, list) or not feats_list:
            return

        cat_by_name = {
            f["name"].strip().lower(): f
            for f in (self.feats or [])
            if isinstance(f, dict) and f.get("name")
        }
        rk_skills = ("arcana", "crafting", "lore", "medicine", "nature", "occultism", "religion", "society")
        generic_tokens = ("at least", "a skill", "any skill", "one skill", "two skill", "three skill", "recall knowledge")

        for fobj in feats_list:
            fname = (fobj.get("name", "") if isinstance(fobj, dict) else getattr(fobj, "name", "") or "").strip()
            fcat = (fobj.get("category", "") if isinstance(fobj, dict) else getattr(fobj, "category", "") or "").strip()
            if not fname:
                continue
            base_low = fname.split("(", 1)[0].strip().lower()
            is_bg_or_special = (
                "background" in fcat.lower()
                or base_low in {"natural medicine", "seasoned", "pilgrim's token"}
            )
            if not include_all_feats and not is_bg_or_special:
                continue

            cat_feat = cat_by_name.get(fname.lower()) or cat_by_name.get(base_low)
            prereqs = list((cat_feat or {}).get("prerequisites") or [])
            if base_low == "natural medicine" and "trained in Nature" not in prereqs:
                prereqs.append("trained in Nature")

            for prereq in prereqs:
                p_low = str(prereq).lower()
                if not allow_generic_rk and any(tok in p_low for tok in generic_tokens):
                    continue
                for rank_word, (req_rank, req_letter) in RANK_WORD_SPECS.items():
                    marker = f"{rank_word} in "
                    if marker not in p_low:
                        continue
                    tail = p_low.split(marker, 1)[1]
                    options = [
                        part.removeprefix("or ").strip().rstrip(".")
                        for chunk in tail.split(",")
                        for part in chunk.split(" or ")
                        if part.removeprefix("or ").strip().rstrip(".")
                    ]
                    if not options:
                        break

                    opt_set = {o.lower() for o in options}
                    already_met = any(
                        ((sk.get("name", "") if isinstance(sk, dict) else getattr(sk, "name", "") or "").strip().lower() in opt_set)
                        and int((sk.get("rank") if isinstance(sk, dict) else getattr(sk, "rank", 0)) or 0) >= req_rank
                        for sk in skills_list
                    )
                    if already_met:
                        break

                    target_sk = options[-1].strip().lower()
                    if "at least one skill" in target_sk:
                        break

                    if allow_generic_rk and ("recall knowledge" in target_sk or "a skill with" in target_sk):
                        has_rk = any(
                            any(rk in ((s.get("name", "") if isinstance(s, dict) else getattr(s, "name", "") or "").lower()) for rk in rk_skills)
                            and int((s.get("rank") if isinstance(s, dict) else getattr(s, "rank", 0)) or 0) >= req_rank
                            for s in skills_list
                        )
                        if not has_rk:
                            for s in skills_list:
                                s_name = (s.get("name", "") if isinstance(s, dict) else getattr(s, "name", "") or "").lower()
                                if any(rk in s_name for rk in rk_skills):
                                    cur_r = int((s.get("rank") if isinstance(s, dict) else getattr(s, "rank", 0)) or 0)
                                    if cur_r < req_rank:
                                        delta = req_rank - cur_r
                                        if isinstance(s, dict):
                                            s["rank"] = req_rank
                                            s["rank_letter"] = req_letter
                                            s["modifier"] = int(s.get("modifier") or 0) + delta
                                        else:
                                            s.rank = req_rank
                                            s.rank_letter = req_letter
                                            s.modifier = int(getattr(s, "modifier", 0) or 0) + delta
                                    break
                        break

                    sub_targets = [
                        part.strip()
                        for part in re.split(r"\s+and\s+|,\s*", target_sk)
                        if part.strip()
                    ]
                    for sub_t in sub_targets:
                        matched = False
                        for sk in skills_list:
                            sk_low = (sk.get("name", "") if isinstance(sk, dict) else getattr(sk, "name", "") or "").strip().lower()
                            if sk_low == sub_t or (sub_t == "lore" and "lore" in sk_low):
                                matched = True
                                cur_r = int((sk.get("rank") if isinstance(sk, dict) else getattr(sk, "rank", 0)) or 0)
                                if cur_r < req_rank:
                                    delta = (req_rank + level) if cur_r == 0 else (req_rank - cur_r)
                                    if isinstance(sk, dict):
                                        sk["rank"] = req_rank
                                        sk["rank_letter"] = req_letter
                                        sk["modifier"] = int(sk.get("modifier") or 0) + delta
                                    else:
                                        sk.rank = req_rank
                                        sk.rank_letter = req_letter
                                        sk.modifier = int(getattr(sk, "modifier", 0) or 0) + delta

                        if not matched and "lore" in sub_t:
                            lore_label = fallback_lore_name if sub_t == "lore" else sub_t.title()
                            attr_code = "INT"
                            attr_mod = int((attrs or {}).get("int", 0) or 0)
                            sample = skills_list[0] if skills_list else None
                            if isinstance(sample, dict):
                                skills_list.append(
                                    {
                                        "name": lore_label,
                                        "attribute": attr_code,
                                        "rank": req_rank,
                                        "rank_letter": req_letter,
                                        "modifier": level + req_rank + attr_mod,
                                    }
                                )
                            else:
                                skills_list.append(
                                    SkillEntry(
                                        name=lore_label,
                                        attribute=attr_code,
                                        rank=req_rank,
                                        rank_letter=req_letter,
                                        modifier=level + req_rank + attr_mod,
                                    )
                                )
                    break

    def _grant_natural_ambition_class_feat(
        self,
        *,
        cls_name: str,
        subclass_name: str = "",
        arch_name: str = "",
        gate_elements: set,
        chosen_feats: List[FeatSummary],
        existing_feat_names: Set[str],
        skill_ranks: Optional[Dict[str, int]] = None,
        mods: dict,
        at_lvl: int = 1,
        languages: Optional[Set[str]] = None,
    ) -> Optional[FeatSummary]:
        """Grant a legal 1st-level class feat when Natural Ambition is selected."""
        cls_lower = cls_name.lower()
        is_construct_inv = cls_lower == "inventor" and (
            "construct" in subclass_name.lower() or "clockwork reanimator" in arch_name.lower()
        )
        s_ranks = skill_ranks or {}
        existing_low = {n.lower() for n in existing_feat_names}
        pool = [
            f
            for f in self.feats
            if f.get("category") == "class"
            and f.get("level") == 1
            and cls_lower in [t.lower() for t in f.get("traits", [])]
            and (cls_lower != "kineticist" or is_kineticist_feat_allowed(f, gate_elements))
            and ("sepulchral sublimation" not in f.get("name", "").lower() or cls_lower == "necromancer")
            and (
                cls_lower != "inventor"
                or is_construct_inv
                or not any(
                    k in f.get("name", "").lower()
                    for k in (
                        "prototype companion", "construct companion", "advanced construct",
                        "incredible construct", "paragon construct",
                    )
                )
            )
            and f["name"].lower() not in existing_low
            and check_feat_prerequisites(
                f,
                s_ranks,
                existing_feat_names,
                mods,
                at_lvl,
                subclass_name=subclass_name,
                archetype_name=arch_name,
                languages=languages,
            )
        ]
        if not pool:
            return None

        cf = (
            pick_weighted_feat(
                pool,
                cls_name,
                existing_feat_names,
                s_ranks,
                mods,
                at_lvl,
                subclass_name=subclass_name,
                archetype_name=arch_name,
            )
            or random.choice(pool)
        )
        feat_obj = FeatSummary(
            id=cf["id"],
            name=cf["name"],
            category="Class (Natural Ambition)",
            action_cost=safe_action_cost(cf.get("action_cost")),
            traits=cf.get("traits", [cls_lower]),
            description=clean_pf2e_text(cf.get("description", "")),
        )
        chosen_feats.append(feat_obj)
        existing_feat_names.add(cf["name"])
        return feat_obj

    def _grant_tier3_feats(
        self,
        *,
        lvl: int,
        anc_name: str,
        cls_name: str,
        subclass_name: str = "",
        chosen_feats: List[FeatSummary],
        existing_feat_names: Set[str],
        archetype_data: Optional[dict],
        gate_elements: set,
        mods: dict,
        total_hp: int,
        bonus_speed: int,
        skill_ranks: Optional[Dict[str, int]] = None,
        languages: Optional[Set[str]] = None,
    ) -> Tuple[int, int]:
        """Grant general, archetype, class, ancestry, and skill feats for levels 10 through 20."""
        cls_lower = cls_name.lower()
        anc_lower = anc_name.lower()
        arch_name = archetype_data.get("name", "") if archetype_data else ""
        s_ranks = skill_ranks or {}

        if lvl in (11, 15, 19):
            gen_pool = [
                f
                for f in self.feats
                if f.get("category") == "general"
                and f.get("level", 1) <= lvl
                and f["name"] not in existing_feat_names
                and can_take_dedication(f["name"], chosen_feats, existing_feat_names)
                and check_feat_prerequisites(
                    f,
                    s_ranks,
                    existing_feat_names,
                    mods,
                    lvl,
                    subclass_name=subclass_name,
                    archetype_name=arch_name,
                    languages=languages,
                )
            ]
            if gen_pool:
                gf = random.choice(gen_pool)
                gf_name = resolve_feat_subchoices(gf["name"], existing_feat_names)
                if gf["name"].lower() == "toughness":
                    total_hp += lvl
                elif gf["name"].lower() == "fleet":
                    bonus_speed += 5
                chosen_feats.append(
                    FeatSummary(
                        id=gf["id"],
                        name=gf_name,
                        category=f"General (Level {lvl})",
                        action_cost=safe_action_cost(gf.get("action_cost")),
                        traits=gf.get("traits", ["general"]),
                        description=enrich_feat_description(gf_name, gf.get("description", "")),
                    )
                )
                existing_feat_names.add(gf_name)
                if gf["name"].lower() == "ancestral paragon":
                    ap_anc_pool = [
                        f
                        for f in self.feats
                        if f.get("category") == "ancestry"
                        and f.get("level") == 1
                        and anc_lower in [t.lower() for t in f.get("traits", [])]
                        and f["name"] not in existing_feat_names
                        and check_feat_prerequisites(
                            f,
                            s_ranks,
                            existing_feat_names,
                            mods,
                            lvl,
                            subclass_name=subclass_name,
                            archetype_name=arch_name,
                            languages=languages,
                        )
                    ]
                    if ap_anc_pool:
                        ap_f = random.choice(ap_anc_pool)
                        chosen_feats.append(
                            FeatSummary(
                                id=ap_f["id"],
                                name=ap_f["name"],
                                category="Ancestry (Ancestral Paragon)",
                                action_cost=safe_action_cost(ap_f.get("action_cost")),
                                traits=ap_f.get("traits", [anc_lower]),
                                description=clean_pf2e_text(ap_f.get("description", "")),
                            )
                        )
                        existing_feat_names.add(ap_f["name"])
                        if "natural ambition" in ap_f["name"].lower():
                            self._grant_natural_ambition_class_feat(
                                cls_name=cls_name,
                                subclass_name=subclass_name,
                                arch_name=arch_name,
                                gate_elements=gate_elements,
                                chosen_feats=chosen_feats,
                                existing_feat_names=existing_feat_names,
                                skill_ranks=s_ranks,
                                mods=mods,
                                at_lvl=lvl,
                                languages=languages,
                            )

        if lvl in (10, 12, 14, 16, 18, 20):
            arch_key = f"level_{lvl}_feats"
            ded_obj = (archetype_data.get("level_2_dedication") or {}) if archetype_data else {}
            ded_name = ded_obj.get("name")
            has_arch_ded = not ded_name or ded_name in existing_feat_names
            raw_arch_candidates = []
            if archetype_data and has_arch_ded:
                raw_arch_candidates = list(archetype_data.get(arch_key) or archetype_data.get("level_10_feats") or [])
                if not raw_arch_candidates and arch_name:
                    arch_trait = arch_name.replace(" Dedication", "").strip().lower()
                    raw_arch_candidates = [
                        f
                        for f in self.feats
                        if arch_trait in [t.lower() for t in f.get("traits", [])]
                        and "dedication" not in f.get("name", "").lower()
                        and f.get("level", 1) <= lvl
                    ]
            arch_pool = [
                f
                for f in raw_arch_candidates
                if f.get("level", lvl) <= lvl
                and f["name"] not in existing_feat_names
                and can_take_dedication(f["name"], chosen_feats, existing_feat_names)
                and check_feat_prerequisites(
                    f,
                    s_ranks,
                    existing_feat_names,
                    mods,
                    lvl,
                    subclass_name=subclass_name,
                    archetype_name=arch_name,
                    languages=languages,
                )
            ]
            if arch_pool and random.random() < 0.6:
                af = (
                    pick_weighted_feat(
                        arch_pool,
                        cls_name,
                        existing_feat_names,
                        s_ranks,
                        mods,
                        lvl,
                        subclass_name=subclass_name,
                        archetype_name=arch_name,
                    )
                    or random.choice(arch_pool)
                )
                af_name = resolve_feat_subchoices(af["name"], existing_feat_names)
                chosen_feats.append(
                    FeatSummary(
                        id=af["id"],
                        name=af_name,
                        category=f"Archetype ({archetype_data['name']}, Level {lvl})",
                        action_cost=safe_action_cost(af.get("action_cost")),
                        traits=af.get("traits", ["archetype"]),
                        description=enrich_feat_description(af_name, af.get("description", "")),
                    )
                )
                existing_feat_names.add(af_name)
            else:
                is_construct_inv = cls_lower == "inventor" and (
                    "construct" in subclass_name.lower() or "clockwork reanimator" in arch_name.lower()
                )
                cls_pool = [
                    f
                    for f in self.feats
                    if f.get("category") == "class"
                    and f.get("level", 1) <= lvl
                    and cls_lower in [t.lower() for t in f.get("traits", [])]
                    and (cls_lower != "kineticist" or is_kineticist_feat_allowed(f, gate_elements))
                    and ("sepulchral sublimation" not in f.get("name", "").lower() or cls_lower == "necromancer")
                    and (
                        cls_lower != "inventor"
                        or is_construct_inv
                        or not any(
                            k in f.get("name", "").lower()
                            for k in (
                                "prototype companion", "construct companion", "advanced construct",
                                "incredible construct", "paragon construct",
                            )
                        )
                    )
                    and f["name"] not in existing_feat_names
                    and check_feat_prerequisites(
                        f,
                        s_ranks,
                        existing_feat_names,
                        mods,
                        lvl,
                        subclass_name=subclass_name,
                        archetype_name=arch_name,
                        languages=languages,
                    )
                ]
                preferred_cls = [f for f in cls_pool if f.get("level") in (lvl - 2, lvl)] or cls_pool
                if preferred_cls:
                    cf = (
                        pick_weighted_feat(
                            preferred_cls,
                            cls_name,
                            existing_feat_names,
                            s_ranks,
                            mods,
                            lvl,
                            subclass_name=subclass_name,
                            archetype_name=arch_name,
                        )
                        or random.choice(preferred_cls)
                    )
                    chosen_feats.append(
                        FeatSummary(
                            id=cf["id"],
                            name=cf["name"],
                            category=f"Class (Level {lvl})",
                            action_cost=safe_action_cost(cf.get("action_cost")),
                            traits=cf.get("traits", [cls_lower]),
                            description=clean_pf2e_text(cf.get("description", "")),
                        )
                    )
                    existing_feat_names.add(cf["name"])

        if lvl in (13, 17):
            anc_pool = [
                f
                for f in self.feats
                if f.get("category") == "ancestry"
                and f.get("level", 1) <= lvl
                and anc_lower in [t.lower() for t in f.get("traits", [])]
                and f["name"] not in existing_feat_names
                and can_take_dedication(f["name"], chosen_feats, existing_feat_names)
                and check_feat_prerequisites(
                    f,
                    s_ranks,
                    existing_feat_names,
                    mods,
                    lvl,
                    subclass_name=subclass_name,
                    archetype_name=arch_name,
                    languages=languages,
                )
            ]
            if anc_pool:
                af13 = random.choice(anc_pool)
                chosen_feats.append(
                    FeatSummary(
                        id=af13["id"],
                        name=af13["name"],
                        category=f"Ancestry (Level {lvl})",
                        action_cost=safe_action_cost(af13.get("action_cost")),
                        traits=af13.get("traits", [anc_lower]),
                        description=clean_pf2e_text(af13.get("description", "")),
                    )
                )
                existing_feat_names.add(af13["name"])
                if "natural ambition" in af13["name"].lower():
                    self._grant_natural_ambition_class_feat(
                        cls_name=cls_name,
                        subclass_name=subclass_name,
                        arch_name=arch_name,
                        gate_elements=gate_elements,
                        chosen_feats=chosen_feats,
                        existing_feat_names=existing_feat_names,
                        skill_ranks=s_ranks,
                        mods=mods,
                        at_lvl=lvl,
                        languages=languages,
                    )

        if lvl in (10, 12, 14, 16, 18, 20) or (lvl in (11, 13, 15, 17, 19) and cls_lower in ("rogue", "investigator")):
            existing_base_low = {n.split("(", 1)[0].strip().lower() for n in existing_feat_names}
            sk_pool = [
                f
                for f in self.feats
                if f.get("category") == "skill"
                and f.get("name", "").lower() != "cushion landing"
                and "archetype" not in [t.lower() for t in f.get("traits", [])]
                and f.get("level", 1) <= lvl
                and f["name"] not in existing_feat_names
                and (f["name"].lower() == "additional lore" or f["name"].lower() not in existing_base_low)
                and ("additional lore" not in f["name"].lower() or can_take_additional_lore(existing_feat_names, cls_name, arch_name))
                and check_feat_prerequisites(
                    f,
                    s_ranks,
                    existing_feat_names,
                    mods,
                    lvl,
                    subclass_name=subclass_name,
                    archetype_name=arch_name,
                    languages=languages,
                )
            ]
            if sk_pool:
                sf = (
                    pick_weighted_feat(
                        sk_pool,
                        cls_name,
                        existing_feat_names,
                        s_ranks,
                        mods,
                        lvl,
                        subclass_name=subclass_name,
                        archetype_name=arch_name,
                    )
                    or random.choice(sk_pool)
                )
                sf_name = resolve_feat_subchoices(sf["name"], existing_feat_names)
                chosen_feats.append(
                    FeatSummary(
                        id=sf["id"],
                        name=sf_name,
                        category=f"Skill (Level {lvl})",
                        action_cost=safe_action_cost(sf.get("action_cost")),
                        traits=sf.get("traits", ["skill"]),
                        description=enrich_feat_description(sf_name, sf.get("description", "")),
                    )
                )
                existing_feat_names.add(sf_name)

        return total_hp, bonus_speed

    def _finalize_sheet(
        self,
        *,
        name: str,
        level: int,
        anc: dict,
        ancestry_description: str,
        heritage_name: str,
        background_name: str,
        background_description: str,
        cls: dict,
        subclass_data: Optional[dict],
        subclass_obj: Optional[SubclassSummary],
        archetype_name: Optional[str],
        archetype_description: Optional[str],
        size: str,
        speed: int,
        mods: dict,
        calculated_ac: int,
        shield_bonus: int,
        total_hp: int,
        fort_prof: Proficiency,
        ref_prof: Proficiency,
        will_prof: Proficiency,
        perception_prof: Proficiency,
        all_skills: list,
        equipment_loadout: Any,
        chosen_feats: List[FeatSummary],
        traits: List[str],
        existing_partners: Optional[List[PartnerCreatureData]] = None,
        existing_languages: Optional[List[str]] = None,
        old_int: int = 0,
        concept_text: Optional[str] = None,
        deity_name: Optional[str] = None,
        domain_name: Optional[str] = None,
        strict_only_weapon: bool = False,
        companion_species: Optional[str] = None,
    ) -> CharacterSheet:
        """Assemble, synchronize, validate, and return a complete CharacterSheet."""
        cls_name_lower = cls["name"].lower()
        sub_name = (
            subclass_data.get("name")
            if isinstance(subclass_data, dict)
            else (subclass_obj.name if subclass_obj else None)
        )
        arch_str = (archetype_name or "").lower()
        sub_combined = f"{sub_name or ''} {getattr(subclass_obj, 'name', '') or ''}".lower()

        collected_partners: List[PartnerCreatureData] = list(existing_partners) if existing_partners else []
        anc_label = anc["name"] if isinstance(anc, dict) else str(anc or "")

        if cls_name_lower == "summoner" and not any("eidolon" in (p.creature_type or "").lower() for p in collected_partners):
            eidolon_partner = resolve_eidolon(master_hp=total_hp, level=level, eidolon_type=sub_name or "")
            if eidolon_partner:
                collected_partners.append(eidolon_partner)

        if (cls_name_lower == "inventor" and "construct" in sub_combined) or "inventor" in arch_str:
            if not any("construct" in (p.creature_type or "").lower() for p in collected_partners):
                collected_partners.append(resolve_construct_companion(master_int_mod=mods["int"], level=level))

        if cls_name_lower == "druid" and "animal" in sub_combined and not any(is_animal_partner(p) for p in collected_partners):
            comp = resolve_companion(
                class_name=cls["name"],
                feats=chosen_feats or [],
                archetype=None,
                level=level,
                force_qualify=True,
                concept_text=concept_text,
                ancestry_name=anc_label,
                heritage_name=heritage_name or "",
                background_name="",
                subclass_name=sub_name or "",
            )
            if comp:
                collected_partners.append(comp)

        if cls_name_lower == "ranger" and not any(is_animal_partner(p) for p in collected_partners):
            comp = resolve_companion(
                class_name=cls["name"],
                feats=chosen_feats or [],
                archetype=None,
                level=level,
                force_qualify=True,
                concept_text=concept_text,
                ancestry_name=anc_label,
                heritage_name=heritage_name or "",
                background_name="",
                subclass_name=sub_name or "",
            )
            if comp:
                collected_partners.append(comp)

        if cls_name_lower == "champion" and level >= 1 and not any(is_animal_partner(p) for p in collected_partners):
            comp = resolve_companion(
                class_name="Champion",
                feats=chosen_feats or [],
                archetype=None,
                level=level,
                force_qualify=True,
            )
            if comp:
                comp.name = "Faithful Steed"
                comp.creature_type = "Animal Companion"
                collected_partners.append(comp)

        if cls_name_lower == "witch" and not any("familiar" in (p.creature_type or "").lower() for p in collected_partners):
            fam_fn = resolve_specific_familiar if (level >= 4 and random.random() < 0.5) else resolve_familiar
            fam_kwargs: Dict[str, Any] = {
                "master_ac": calculated_ac,
                "master_fort": fort_prof.modifier,
                "master_ref": ref_prof.modifier,
                "master_will": will_prof.modifier,
                "master_perception": perception_prof.modifier,
                "level": level,
            }
            if fam_fn is resolve_familiar:
                fam_kwargs["class_name"] = cls["name"]
                fam_kwargs["description_text"] = concept_text
            collected_partners.append(fam_fn(**fam_kwargs))

        collected_partners = sync_feat_partners(
            existing_partners=collected_partners,
            chosen_feats=chosen_feats,
            archetype_name=archetype_name,
            class_name=cls["name"],
            level=level,
            master_ac=calculated_ac,
            master_fort=fort_prof.modifier,
            master_ref=ref_prof.modifier,
            master_will=will_prof.modifier,
            master_perception=perception_prof.modifier,
            master_hp=total_hp,
            concept_text=concept_text,
            ancestry_name=anc_label,
            heritage_name=heritage_name or "",
            background_name=background_name or "",
            subclass_name=sub_name or "",
        )

        spellcasting_data = resolve_spellcasting(
            class_name=cls["name"],
            attribute_mods=mods,
            level=level,
            subclass_name=sub_name,
            feats=chosen_feats,
            concept_text=concept_text,
        )

        focus_data = resolve_focus_spells(
            class_name=cls["name"],
            feats=chosen_feats,
            attribute_mods=mods,
            subclass_name=sub_name,
            level=level,
        )

        if existing_languages is None:
            assigned_langs: List[str] = []
            assigned_lower: Set[str] = set()

            def add_language(lang_name: str) -> None:
                clean_name = (lang_name or "").strip().title()
                if not clean_name:
                    return
                if clean_name.lower() in assigned_lower:
                    fallback_choices = [l for l in COMMON_LANG_POOL if l.lower() not in assigned_lower]
                    if fallback_choices:
                        chosen = random.choice(fallback_choices)
                        assigned_langs.append(chosen)
                        assigned_lower.add(chosen.lower())
                else:
                    assigned_langs.append(clean_name)
                    assigned_lower.add(clean_name.lower())

            raw_anc_langs = anc.get("languages", ["Common"])
            if isinstance(raw_anc_langs, list):
                for lang in raw_anc_langs:
                    add_language(lang)
            else:
                add_language("Common")
            if "common" not in assigned_lower:
                add_language("Common")
            int_gain = max(0, mods.get("int", 0))
        else:
            assigned_langs = list(existing_languages)
            assigned_lower = {l.lower() for l in assigned_langs}
            int_gain = max(0, mods.get("int", 0) - old_int)

        for _ in range(int_gain):
            avail_pool = [l for l in COMMON_LANG_POOL if l.lower() not in assigned_lower]
            if avail_pool:
                chosen_bonus = random.choice(avail_pool)
                assigned_langs.append(chosen_bonus)
                assigned_lower.add(chosen_bonus.lower())

        if (
            cls_name_lower == "druid"
            or "druid" in arch_str
            or any("druid dedication" in f.name.lower() for f in chosen_feats)
        ):
            if "wildsong" not in assigned_lower:
                assigned_langs.append("Wildsong")
                assigned_lower.add("wildsong")

        if any("multilingual" in f.name.lower() for f in chosen_feats):
            for _ in range(2):
                ml_pool = [l for l in COMMON_LANG_POOL if l.lower() not in assigned_lower]
                if not ml_pool:
                    break
                picked_lang = random.choice(ml_pool)
                assigned_langs.append(picked_lang)
                assigned_lower.add(picked_lang.lower())

        if (
            "ostilli host" in arch_str
            or any("ostilli host" in f.name.lower() or "ostilli symbiote" in f.name.lower() for f in chosen_feats)
        ):
            apply_ostilli_host_graft(chosen_feats, equipment_loadout, level)

        for f in chosen_feats:
            f_low = f.name.lower()
            if f_low == "sneak attack":
                cur_dice = get_sneak_attack_dice(level, is_archetype=False)
                f.description = (
                    f"When your Strike hits an off-guard target and deals damage, "
                    f"you deal an extra {cur_dice} precision damage."
                )
            elif f_low == "sneak attacker":
                cur_dice = get_sneak_attack_dice(level, is_archetype=True)
                f.description = (
                    f"You gain the Sneak Attack class feature, dealing an extra "
                    f"{cur_dice} precision damage to off-guard targets."
                )

        # Deduplicate feats while preserving order.
        seen_feats: Set[str] = set()
        deduped_feats: List[FeatSummary] = []
        for f in (chosen_feats or []):
            fn = (f.name or "").strip().lower()
            if fn and fn not in seen_feats:
                seen_feats.add(fn)
                deduped_feats.append(f)
        chosen_feats = deduped_feats

        # Recompute proficiency modifiers across all skills in a single pass.
        has_untrained_improv = any(
            "untrained improvisation" in (getattr(f, "name", "") or "").lower()
            for f in chosen_feats
        )
        attr_map = {"STR": "str", "DEX": "dex", "CON": "con", "INT": "int", "WIS": "wis", "CHA": "cha"}
        for sk in (all_skills or []):
            if isinstance(sk, dict):
                r_let = str(sk.get("rank_letter") or "U").upper()
                a_key = attr_map.get(str(sk.get("attribute") or "INT").upper(), "int")
                sk["modifier"] = recompute_proficiency_bonus(
                    level, r_let, int(mods.get(a_key, 0)), int(sk.get("item_bonus") or 0), has_untrained_improv
                )
            else:
                r_let = str(getattr(sk, "rank_letter", "U") or "U").upper()
                a_key = attr_map.get(str(getattr(sk, "attribute", "INT") or "INT").upper(), "int")
                sk.modifier = recompute_proficiency_bonus(
                    level, r_let, int(mods.get(a_key, 0)), 0, has_untrained_improv
                )

        sub_lower = (sub_name or "").strip().lower()
        earned_sub_features: List[Dict[str, Any]] = []
        if cls_name_lower == "investigator" and "interrogation" in sub_lower:
            earned_sub_features.append(
                {
                    "id": "feat-class-feature-pointed-question",
                    "name": "Pointed Question",
                    "level": 1,
                    "category": "Class Feature",
                    "action_cost": 1,
                    "traits": ["concentrate", "investigator", "linguistic", "mental"],
                    "description": (
                        "1 Action. You press a suspect with a sharp, targeted question. "
                        "Attempt a Diplomacy or Intimidation check against the target's Will DC "
                        "(adding your Pursue a Lead investigation bonus if the target relates to an active investigation). "
                        "On a success, they answer truthfully or reveal a useful clue; on a critical success, "
                        "they reveal additional details and cannot lie about the answer."
                    ),
                }
            )

        existing_feat_names_lower = {(getattr(f, "name", "") or "").strip().lower() for f in chosen_feats}
        for ef in earned_sub_features:
            if ef["name"].lower() not in existing_feat_names_lower:
                chosen_feats.append(FeatSummary(**ef))
                existing_feat_names_lower.add(ef["name"].lower())

        fin_cls_name = cls.get("name") if isinstance(cls, dict) else getattr(cls, "name", None)
        fin_anc_name = anc.get("name") if isinstance(anc, dict) else getattr(anc, "name", None)
        fin_deity_raw = select_deity(
            deity_name=deity_name,
            class_name=fin_cls_name,
            background_name=background_name,
            ancestry_name=fin_anc_name,
            subclass_name=sub_name,
            domain_name=domain_name,
            concept_text=concept_text,
        )
        active_deity_title = fin_deity_raw.get("name") if isinstance(fin_deity_raw, dict) else None

        all_feat_names_final = {getattr(f, "name", str(f)) for f in chosen_feats}
        for f_obj in chosen_feats:
            orig_n = getattr(f_obj, "name", None)
            if isinstance(orig_n, str) and "(" not in orig_n:
                updated_n = resolve_feat_subchoices(orig_n, all_feat_names_final, active_deity_title)
                if updated_n != orig_n:
                    f_obj.name = updated_n
                    all_feat_names_final.add(updated_n)
                    if hasattr(f_obj, "description"):
                        f_obj.description = enrich_feat_description(updated_n, getattr(f_obj, "description", "") or "")

        hold_mark_map = {
            "burning sun": ("Burning Sun", "Diplomacy", "Arcane"),
            "death's head": ("Death's Head", "Survival", "Primal"),
            "deaths head": ("Death's Head", "Survival", "Primal"),
            "defiled corpse": ("Defiled Corpse", "Religion", "Divine"),
            "empty hand": ("Empty Hand", "Intimidation", "Occult"),
        }
        concept_low = (concept_text or "").lower()
        for f_item in (chosen_feats or []):
            f_name_low = str(getattr(f_item, "name", "") or "").lower()
            f_desc_cur = str(getattr(f_item, "description", "") or "")
            if "hold mark" in f_name_low or "hold mark" in f_desc_cur.lower():
                combined_low = f"{f_name_low} {f_desc_cur.lower()} {concept_low}"
                matched = None
                for key, val in hold_mark_map.items():
                    if key in combined_low:
                        matched = val
                        break
                if not matched:
                    matched = (
                        ("Defiled Corpse", "Religion", "Divine")
                        if (str(fin_cls_name or cls.get("name", "")).lower() == "necromancer" or "undead" in combined_low)
                        else ("Burning Sun", "Diplomacy", "Arcane")
                    )
                emblem_label, sk_label, trad_label = matched
                bonus_note = (
                    f"Hold Mark ({emblem_label}): Trained in {sk_label}; "
                    f"+1 status bonus to saving throws against {trad_label} spells."
                )
                if bonus_note not in f_desc_cur:
                    f_item.description = f"{f_desc_cur} {bonus_note}".strip()

        deity_summary = _build_deity_summary(fin_deity_raw, chosen_feats)
        if deity_summary and domain_name and domain_name.strip().lower() not in ("", "any", "any domain", "none"):
            clean_dom = domain_name.strip().title()
            if clean_dom not in deity_summary.chosen_domains:
                deity_summary.chosen_domains.insert(0, clean_dom)
            dom_info = get_domain_info(clean_dom)
            sp_obj = dom_info.get("domain_spell") if isinstance(dom_info, dict) else None
            if isinstance(sp_obj, dict) and sp_obj.get("name"):
                if sp_obj["name"] not in deity_summary.domain_spells:
                    deity_summary.domain_spells.insert(0, sp_obj["name"])

        _resolve_order_explorer_feats(
            chosen_feats,
            getattr(self, "feats", []),
            sub_name or (subclass_obj.name if subclass_obj else None),
            level,
        )
        _append_feat_granted_skill_feats(chosen_feats, getattr(self, "feats", []), level)

        if equipment_loadout is not None and hasattr(equipment_loadout, "strikes"):
            strike_cls = type(equipment_loadout.strikes[0]) if equipment_loadout.strikes else Strike
            nat_built = _extract_natural_strikes_from_build(
                anc,
                heritage_name,
                chosen_feats,
                level,
                mods,
                fin_cls_name or cls.get("name", ""),
                strike_cls,
            )
            if nat_built:
                equipment_loadout.strikes = list(equipment_loadout.strikes or []) + nat_built

            enforce_weapon_loadout(
                equipment_loadout,
                deity_summary,
                level,
                mods,
                cls["name"],
                strict_only_weapon=strict_only_weapon,
                ancestry_name=fin_anc_name,
                feats=chosen_feats,
                concept_text=concept_text,
            )
            _annotate_cognitive_crossover_feats(chosen_feats, all_skills or [])

            if any(
                "clan pistol"
                in str(getattr(w, "name", None) or (w.get("name") if isinstance(w, dict) else w) or "").lower()
                for w in (getattr(equipment_loadout, "weapons", None) or [])
            ):
                try:
                    sync_ammo_to_weapons(equipment_loadout)
                except Exception:
                    pass

        apply_background_starting_package(
            bg_desc=background_description or "",
            equipment_loadout=equipment_loadout,
            collected_partners=collected_partners,
            level=level,
            mods=mods,
        )

        sneak_dice_val: Optional[str] = None
        if any("sneak attack" in f.name.lower() or "sneak attacker" in f.name.lower() for f in chosen_feats):
            is_arch_sneak = (
                any("sneak attacker" in f.name.lower() for f in chosen_feats) and cls_name_lower != "rogue"
            )
            sneak_dice_val = get_sneak_attack_dice(level, is_archetype=is_arch_sneak)

        if equipment_loadout is not None and hasattr(equipment_loadout, "strikes"):
            if any("haft striker stance" in f.name.lower() for f in chosen_feats):
                haft_weapons = (
                    "glaive", "halberd", "guisarme", "lance", "longspear",
                    "ranseur", "fauchard", "bardiche", "bec de corbin",
                    "maul", "greatclub", "bo staff", "staff",
                )
                filtered_strikes = []
                replaced_sickle = False
                for st in (equipment_loadout.strikes or []):
                    st_name = (getattr(st, "name", None) if not isinstance(st, dict) else st.get("name", "")) or ""
                    if "sickle" in st_name.lower():
                        if not replaced_sickle:
                            primary_s = compute_strike(
                                name="Glaive",
                                base_dice="1d8",
                                damage_type="Slashing",
                                traits=["Deadly d8", "Forceful", "Reach"],
                                level=level,
                                class_name=cls["name"],
                                attrs=mods,
                                is_unarmed=False,
                            )
                            filtered_strikes.append(primary_s.model_dump() if isinstance(st, dict) else primary_s)
                            replaced_sickle = True
                    else:
                        filtered_strikes.append(st)

                existing_names_low = {
                    ((getattr(s, "name", None) if not isinstance(s, dict) else s.get("name", "")) or "").lower()
                    for s in filtered_strikes
                }
                haft_additions = []
                for st in filtered_strikes:
                    st_name = (getattr(st, "name", None) if not isinstance(st, dict) else st.get("name", "")) or ""
                    clean_base = _RE_RUNE_PREFIX.sub("", st_name).strip()
                    if "(haft strike)" not in clean_base.lower() and any(hw in clean_base.lower() for hw in haft_weapons):
                        haft_label = f"{clean_base} (Haft Strike)"
                        if not any(haft_label.lower() in en for en in existing_names_low):
                            haft_s = compute_strike(
                                name=haft_label,
                                base_dice="1d4",
                                damage_type="Bludgeoning",
                                traits=["Agile", "Finesse"],
                                level=level,
                                class_name=cls["name"],
                                attrs=mods,
                                is_unarmed=False,
                            )
                            haft_additions.append(haft_s.model_dump() if isinstance(st, dict) else haft_s)
                            existing_names_low.add(haft_label.lower())
                equipment_loadout.strikes = filtered_strikes + haft_additions

            equipment_loadout.strikes = dedupe_and_recompute_strikes(
                equipment_loadout.strikes,
                level=level,
                class_name=cls["name"],
                attrs=mods,
                weapon_lookup=_get_equipment_weapon_lookup(),
                sneak_attack_dice=sneak_dice_val,
            )

            # Surface Awakened Animal natural attack when applicable.
            if "awakened animal" in (anc.get("name") or "").lower():
                from app.engine.heritages import AWAKENED_ANIMAL_SPECIES

                her_cand = heritage_name or ""
                if not her_cand:
                    for cf in (chosen_feats or []):
                        cfn = str(getattr(cf, "name", "") or "")
                        if cfn.lower().startswith("awakened "):
                            her_cand = cfn[9:].strip()
                            break
                res_h = resolve_heritage(anc.get("name") or "Awakened Animal", her_cand or None) if her_cand else {}
                her_full = str(res_h.get("name") or her_cand or "")
                her_desc = str(res_h.get("description") or "")

                unarmed_spec = ""
                for sp in AWAKENED_ANIMAL_SPECIES:
                    lbl = f"{sp['species']} ({sp['heritage']})".lower()
                    if lbl in her_full.lower() or sp["species"].lower() in her_full.lower():
                        unarmed_spec = sp.get("unarmed", "")
                        break
                if not unarmed_spec:
                    m_nat = re.search(r"Natural Attack:\s*([^\n.]+)", her_desc, re.IGNORECASE)
                    if m_nat:
                        unarmed_spec = m_nat.group(1).strip()

                if unarmed_spec:
                    for alt in unarmed_spec.split(" or "):
                        alt_clean = alt.strip()
                        m_atk = re.match(r"^([A-Za-z ]+?)\s*\(([^)]+)\)$", alt_clean)
                        atk_name = m_atk.group(1).strip() if m_atk else alt_clean
                        inside = m_atk.group(2) if m_atk else ""
                        m_dice = re.search(r"(\d+d\d+)", inside)
                        base_dice = m_dice.group(1) if m_dice else "1d6"
                        dmg_type = "Piercing"
                        if re.search(r"\bS\b|slashing", inside, re.IGNORECASE):
                            dmg_type = "Slashing"
                        elif re.search(r"\bB\b|bludgeoning", inside, re.IGNORECASE):
                            dmg_type = "Bludgeoning"
                        atk_traits: List[str] = []
                        if "finesse" in inside.lower():
                            atk_traits.append("Finesse")
                        if "agile" in inside.lower():
                            atk_traits.append("Agile")
                        atk_traits.append("Unarmed")

                        existing_names = {
                            str(getattr(s, "name", None) or (s.get("name") if isinstance(s, dict) else "") or "")
                            .strip()
                            .lower()
                            for s in (equipment_loadout.strikes or [])
                        }
                        if atk_name.lower() not in existing_names:
                            nat_strike = compute_strike(
                                name=atk_name,
                                base_dice=base_dice,
                                damage_type=dmg_type,
                                traits=atk_traits,
                                level=level,
                                class_name=cls["name"],
                                attrs=mods,
                                is_unarmed=True,
                            )
                            equipment_loadout.strikes.append(nat_strike)

            if hasattr(equipment_loadout, "weapons") and isinstance(equipment_loadout.weapons, list):
                synced_weapons: List[EqItem] = []
                seen_w: Set[str] = set()
                for s in equipment_loadout.strikes:
                    if _is_natural_strike(s) or any(
                        b in (s.name or "").lower()
                        for b in ("alchemist's fire", "bottled lightning", "acid flask", "frost vial")
                    ):
                        continue
                    clean_n = _RE_RUNE_PREFIX.sub("", (s.name or "").strip()).strip()
                    if clean_n and clean_n.lower() not in seen_w:
                        seen_w.add(clean_n.lower())
                        synced_weapons.append(EqItem(name=clean_n))

                if level == 1 and equipment_loadout.strikes:
                    def _gen_is_rng(st_obj: Any) -> bool:
                        sn = str(getattr(st_obj, "name", "") or "").lower()
                        st_r = " ".join(str(t).lower() for t in (getattr(st_obj, "traits", None) or []))
                        return "range " in st_r or any(
                            k in sn
                            for k in ("bow", "crossbow", "sling", "pistol", "musket", "rifle", "blunderbuss", "blowgun", "dart")
                        )

                    nn = [st_i for st_i in equipment_loadout.strikes if not getattr(st_i, "is_unarmed", False)]
                    if nn and not _gen_is_rng(nn[0]) and not any(_gen_is_rng(x) for x in nn[1:]):
                        n0_name = str(getattr(nn[0], "name", "") or "").lower()
                        n0_dmg = str(getattr(nn[0], "damage_dice", "") or "")
                        heavy_first = (
                            any(
                                k in n0_name
                                for k in ("bastard sword", "greatsword", "greataxe", "maul", "halberd", "glaive", "guisarme")
                            )
                            or "1d10" in n0_dmg
                            or "1d12" in n0_dmg
                        )
                        r_spec = (
                            {
                                "name": "Sling",
                                "dice": "1d6",
                                "type": "Bludgeoning",
                                "traits": ["Propulsive", "Range 50 ft", "Reload 1"],
                            }
                            if heavy_first
                            else {
                                "name": "Shortbow",
                                "dice": "1d6",
                                "type": "Piercing",
                                "traits": ["Deadly d10", "Range 60 ft"],
                            }
                        )
                        r_strike = compute_strike(
                            name=r_spec["name"],
                            base_dice=r_spec["dice"],
                            damage_type=r_spec["type"],
                            traits=r_spec["traits"],
                            level=level,
                            class_name=cls["name"],
                            attrs=mods,
                            is_unarmed=False,
                            weapon_entry=r_spec,
                        )
                        if len(nn) >= 2:
                            equipment_loadout.strikes[equipment_loadout.strikes.index(nn[1])] = r_strike
                        else:
                            equipment_loadout.strikes.append(r_strike)

                        synced_weapons = []
                        seen_w2: Set[str] = set()
                        for s2 in equipment_loadout.strikes:
                            if _is_natural_strike(s2) or any(
                                b in (s2.name or "").lower()
                                for b in ("alchemist's fire", "bottled lightning", "acid flask", "frost vial")
                            ):
                                continue
                            cn2 = _RE_RUNE_PREFIX.sub("", (s2.name or "").strip()).strip()
                            if cn2 and cn2.lower() not in seen_w2:
                                seen_w2.add(cn2.lower())
                                synced_weapons.append(EqItem(name=cn2))

                equipment_loadout.weapons = synced_weapons
                if hasattr(equipment_loadout, "consumables"):
                    sync_ammo_to_weapons(
                        equipment_loadout.weapons,
                        equipment_loadout.strikes,
                        equipment_loadout.consumables,
                    )

        has_ghost_hunter = any(
            "ghost hunter"
            in str(getattr(f, "name", None) or (f.get("name") if isinstance(f, dict) else "") or "").lower()
            for f in (chosen_feats or [])
        )
        if has_ghost_hunter and equipment_loadout is not None:
            for st in (getattr(equipment_loadout, "strikes", None) or []):
                tr = list(getattr(st, "traits", None) or (st.get("traits") if isinstance(st, dict) else []) or [])
                tr_low = {str(x).lower() for x in tr}
                if "magical" in tr_low:
                    if "ghost touch" not in tr_low:
                        tr.append("ghost touch")
                else:
                    if "magical (vs. incorporeal)" not in tr_low:
                        tr.append("magical (vs. incorporeal)")
                if isinstance(st, dict):
                    st["traits"] = tr
                elif hasattr(st, "traits"):
                    st.traits = tr

        if companion_species and collected_partners:
            comp0 = collected_partners[0]
            if hasattr(comp0, "species"):
                comp0.species = companion_species
            if hasattr(comp0, "creature_type") and comp0.creature_type == "Animal Companion":
                comp0.creature_type = f"Animal Companion ({companion_species})"

        primary_companion = collected_partners[0] if collected_partners else None
        extra_partners = collected_partners[1:] if len(collected_partners) > 1 else []

        apply_feat_granted_lores(all_skills, chosen_feats, level, int(mods.get("int", 0)))

        raw_sheet = CharacterSheet(
            name=name,
            level=level,
            ancestry=anc["name"],
            ancestry_description=ancestry_description,
            heritage=heritage_name,
            background=background_name,
            background_description=background_description,
            character_class=cls["name"],
            subclass=subclass_obj,
            deity=deity_summary,
            archetype=archetype_name,
            archetype_description=archetype_description,
            size=size,
            speed=speed,
            attributes=AttributeModifiers(**mods),
            defenses=Defenses(
                ac=calculated_ac,
                shield_bonus=shield_bonus,
                hp=total_hp,
                fortitude=fort_prof,
                reflex=ref_prof,
                will=will_prof,
            ),
            perception=perception_prof,
            senses=_resolve_character_senses(anc, heritage_name, chosen_feats),
            all_skills=all_skills,
            equipment=equipment_loadout,
            spellcasting=spellcasting_data,
            focus_spells=focus_data,
            companion=primary_companion,
            additional_partners=extra_partners,
            feats=chosen_feats,
            languages=assigned_langs,
            traits=traits,
        )

        for idx, f in enumerate(raw_sheet.feats):
            if "ritualist" in (f.name or "").lower() and "chosen rituals" not in (f.description or "").lower():
                raw_sheet.feats[idx] = FeatSummary(
                    id=f.id,
                    name=f.name,
                    category=f.category,
                    action_cost=f.action_cost,
                    traits=f.traits,
                    description=(f.description or "").rstrip() + " " + format_ritualist_selection(level),
                )

        try:
            validated_dict = sanitize_and_validate_sheet(raw_sheet.model_dump())
            validated_dict.pop("validation_warnings", None)
            return CharacterSheet.model_validate(validated_dict)
        except Exception as exc:
            print(f"Pre-export validator warning (falling back to raw sheet): {exc}")
            return raw_sheet

    def _sync_feat_skill_prereqs(self, sheet: CharacterSheet) -> CharacterSheet:
        """Ensure skills required by granted feats meet required ranks on a finalized sheet."""
        attrs_obj = getattr(sheet, "attributes", None)
        attrs_dict = (
            attrs_obj.model_dump()
            if hasattr(attrs_obj, "model_dump")
            else (attrs_obj if isinstance(attrs_obj, dict) else {})
        )
        self._enforce_granted_feat_skill_prereqs(
            getattr(sheet, "feats", None) or [],
            getattr(sheet, "all_skills", None) or [],
            int(getattr(sheet, "level", 1) or 1),
            attrs_dict,
            include_all_feats=True,
            allow_generic_rk=False,
            fallback_lore_name="Lore",
        )
        return sheet

    def generate(
        self,
        ancestry_name: Optional[str] = None,
        class_name: Optional[str] = None,
        background_name: Optional[str] = None,
        archetype_name: Optional[str] = None,
        char_name: Optional[str] = None,
        level: int = 1,
        use_dedication: bool = False,
        heritage_name: Optional[str] = None,
        subclass_name: Optional[str] = None,
        concept_text: Optional[str] = None,
        requested_feats: Optional[List[str]] = None,
        deity_name: Optional[str] = None,
        domain_name: Optional[str] = None,
        build_spec: Optional[Any] = None,
    ) -> CharacterSheet:
        """Generate a PF2e Remastered character across Intent, Selection, and Derivation stages."""
        level = max(1, min(20, int(level)))

        # --- STAGE 1: INTENT ---
        preferred_attr = getattr(build_spec, "preferred_attribute", None) if build_spec else None
        req_weapons = list(getattr(build_spec, "requested_weapons", None) or []) if build_spec else []
        strict_only_weapon = bool(getattr(build_spec, "strict_only_weapon", False)) if build_spec else False
        wants_shield = getattr(build_spec, "wants_shield", None) if build_spec else None
        shield_kind = getattr(build_spec, "shield_kind", None) if build_spec else None
        requested_armor = getattr(build_spec, "requested_armor", None) if build_spec else None
        companion_species = getattr(build_spec, "companion_species", None) if build_spec else None
        req_skills_spec = dict(getattr(build_spec, "requested_skills", None) or {}) if build_spec else {}
        if not requested_feats and build_spec and getattr(build_spec, "requested_feats", None):
            requested_feats = list(build_spec.requested_feats)

        # --- STAGE 2: SELECTION ---
        if ancestry_name:
            ancestry_name = ancestry_name.replace("Sukri", "Surki").replace("sukri", "surki")
        anc = (
            self.ancestries[ancestry_name.lower()]
            if ancestry_name and ancestry_name.lower() in self.ancestries
            else random.choice(list(self.ancestries.values()))
        )
        cls = (
            self.classes[class_name.lower()]
            if class_name and class_name.lower() in self.classes
            else random.choice(list(self.classes.values()))
        )
        cls_name_lower = (cls["name"] if isinstance(cls, dict) else str(cls)).lower()

        if background_name and background_name.strip():
            matched_bg = next(
                (b for b in self.backgrounds.values() if b["name"].lower() == background_name.strip().lower()),
                None,
            )
            bg = matched_bg or random.choice(list(self.backgrounds.values()))
        else:
            char_anc_name = anc.get("name", "") if isinstance(anc, dict) else getattr(anc, "name", "")
            eligible_bgs = [
                b for b in self.backgrounds.values() if is_background_compatible_with_ancestry(b, char_anc_name)
            ]
            bgs_with_feat = [b for b in eligible_bgs if b["name"].lower() in self._bg_names_with_feat]
            pool_bg = bgs_with_feat or eligible_bgs or list(self.backgrounds.values())
            bg = random.choice(pool_bg)

        surki_heritages = {h["name"].lower(): h for h in ANCESTRY_HERITAGES.get("surki", [])}
        clean_her = str(heritage_name).strip() if heritage_name else ""
        if clean_her and clean_her.lower() not in ("none", ""):
            if clean_her.lower() in surki_heritages and anc["name"].lower() != "surki":
                heritage_data = resolve_heritage(anc["name"])
            elif clean_her.lower() in surki_heritages:
                heritage_data = dict(surki_heritages[clean_her.lower()])
            else:
                resolved_her = resolve_heritage(anc["name"], clean_her)
                if resolved_her and clean_her.lower() in resolved_her.get("name", "").lower():
                    heritage_data = dict(resolved_her)
                else:
                    heritage_data = {"name": clean_her, "description": resolved_her.get("description", "")}
        else:
            heritage_data = resolve_heritage(anc["name"])

        if subclass_name and str(subclass_name).strip() and str(subclass_name).strip().lower() not in ("none", ""):
            subclass_data: Optional[dict] = {"name": str(subclass_name).strip(), "title": "Subclass", "description": ""}
        else:
            subclass_data = resolve_subclass(cls["name"])
        sub_n_val = subclass_data.get("name", "") if isinstance(subclass_data, dict) else getattr(subclass_data, "name", "")

        try:
            fallback_name = generate_golarion_name(anc["name"])
        except Exception:
            fallback_name = f"Hero of {anc['name'].capitalize()}"
        resolved_name = char_name.strip() if char_name and char_name.strip() else fallback_name

        raw_arch = archetype_name.strip() if archetype_name and archetype_name.strip() else ""
        clean_arch_input = None if raw_arch.lower() in ("", "any", "any archetype", "none", "random") else raw_arch
        archetype_data = None
        if clean_arch_input:
            clean_arch_input = clean_arch_input.replace("-multiclass", "").replace("-", " ").strip()
            archetype_data = resolve_dynamic_archetype(clean_arch_input, self.feats)

        # 2a. Attributes
        mods = {attr: 0 for attr in ATTRIBUTES}
        key_options = (
            [ATTR_NAME_TO_SHORT[k.lower()] for k in cls.get("key_attributes", []) if k.lower() in ATTR_NAME_TO_SHORT]
            or (["int", "cha"] if cls_name_lower == "psychic" else [])
        )
        key_attr = random.choice(key_options) if key_options else "str"

        def _pick_attr(valid_targets: List[str]) -> str:
            if key_attr in valid_targets:
                return key_attr
            if preferred_attr and preferred_attr in valid_targets:
                return preferred_attr
            return random.choice(valid_targets)

        applied_anc_boosts: Set[str] = set()
        for boost_option in anc.get("boosts", []):
            valid_targets = [
                b.lower()
                for b in boost_option
                if b.lower() in ATTRIBUTES and b.lower() not in applied_anc_boosts
            ]
            if not valid_targets:
                valid_targets = [a for a in ATTRIBUTES if a not in applied_anc_boosts]
            chosen_target = _pick_attr(valid_targets)
            mods[chosen_target] += 1
            applied_anc_boosts.add(chosen_target)

        for flaw_option in anc.get("flaws", []):
            for fl in flaw_option:
                fl_low = fl.lower()
                if fl_low in mods and fl_low != key_attr:
                    mods[fl_low] -= 1

        bg_req_attr_min: Dict[str, int] = {}
        bg_desc_early = bg.get("description", "")
        bg_feat_early = extract_bg_feat(bg_desc_early, self.feats)
        if bg_feat_early:
            bg_f_pre = next((f for f in self.feats if f.get("name", "").lower() == bg_feat_early.lower()), None)
            if bg_f_pre:
                bg_p_pre = " ".join(str(p) for p in (bg_f_pre.get("prerequisites") or [])).lower()
                for ak, ab in ATTR_FULL_TO_SHORT:
                    m_req = re.search(rf"\b{ak}\s*\+(\d+)\b", bg_p_pre)
                    if m_req:
                        bg_req_attr_min[ab] = max(bg_req_attr_min.get(ab, 0), int(m_req.group(1)))

        applied_bg_boosts: Set[str] = set()
        for boost_option in bg.get("boosts", []):
            valid_targets = [
                b.lower()
                for b in boost_option
                if b.lower() in ATTRIBUTES and b.lower() not in applied_bg_boosts and mods[b.lower()] < 4
            ]
            if not valid_targets:
                valid_targets = [a for a in ATTRIBUTES if a not in applied_bg_boosts and mods[a] < 4]
            if valid_targets:
                prereq_targets = [a for a in valid_targets if a in bg_req_attr_min and mods[a] < bg_req_attr_min[a]]
                chosen_target = prereq_targets[0] if prereq_targets else _pick_attr(valid_targets)
                mods[chosen_target] += 1
                applied_bg_boosts.add(chosen_target)

        if mods[key_attr] < 4:
            mods[key_attr] += 1

        free_priority: List[str] = []
        arch_req_attrs: List[str] = []
        if bg_feat_early:
            bg_f_obj = next((f for f in self.feats if f.get("name", "").lower() == bg_feat_early.lower()), None)
            if bg_f_obj:
                bg_p_str = " ".join(str(p) for p in (bg_f_obj.get("prerequisites") or [])).lower()
                for ak, ab in ATTR_FULL_TO_SHORT:
                    if re.search(rf"\b{ak}\s*\+\d+\b", bg_p_str):
                        arch_req_attrs.append(ab)

        if archetype_data and archetype_data.get("level_2_dedication"):
            ded_obj = archetype_data["level_2_dedication"]
            cat_ded = next(
                (f for f in self.feats if f.get("name", "").lower() == ded_obj.get("name", "").lower()),
                ded_obj,
            )
            ded_str = " ".join(str(p) for p in (cat_ded.get("prerequisites") or [])).lower()
            for ak, ab in ATTR_FULL_TO_SHORT:
                if re.search(rf"\b{ak}\s*\+\d+\b", ded_str):
                    arch_req_attrs.append(ab)
            if "living monolith" in (archetype_data.get("name") or "").lower() and "int" not in arch_req_attrs:
                arch_req_attrs.append("int")

        for a in (
            [key_attr]
            + ([preferred_attr] if preferred_attr else [])
            + arch_req_attrs
            + ["con", "dex", "wis", "str", "cha", "int"]
            + ATTRIBUTES
        ):
            if a and a in mods and a not in free_priority:
                free_priority.append(a)

        free_boosts_applied: Set[str] = set()
        for attr in free_priority:
            if len(free_boosts_applied) < 4 and attr not in free_boosts_applied and mods[attr] < 4:
                mods[attr] += 1
                free_boosts_applied.add(attr)
        for a in ATTRIBUTES:
            mods[a] = min(4, mods[a])

        if not archetype_data and use_dedication and level >= 2:
            archetype_data = pick_archetype(cls["name"], {}, mods, self.feats)

        bridge_wizard_spellcasting = False
        if (
            archetype_data
            and archetype_data.get("level_2_dedication")
            and cls_name_lower not in CASTER_CLASSES
            and level >= 8
        ):
            ded_chk = archetype_data["level_2_dedication"]
            cat_chk = next(
                (f for f in self.feats if f.get("name", "").lower() == ded_chk.get("name", "").lower()),
                ded_chk,
            )
            prereq_blob = " ".join(str(p) for p in (cat_chk.get("prerequisites") or [])).lower()
            if "spellcasting class feature" in prereq_blob or "cast spells" in prereq_blob:
                bridge_wizard_spellcasting = True

        mods = apply_remaster_level_boosts(mods, key_attr, level, preferred_attr=preferred_attr or "")

        arch_n = clean_arch_input or (archetype_data["name"] if archetype_data else "")
        arch_n_val = archetype_data.get("name", "") if archetype_data else ""

        # 2b. Languages
        assigned_langs: List[str] = []
        assigned_lower: Set[str] = set()

        def _add_lang(lang_name: str) -> None:
            clean_l = (lang_name or "").strip().title()
            if clean_l and clean_l.lower() not in assigned_lower:
                assigned_langs.append(clean_l)
                assigned_lower.add(clean_l.lower())

        raw_anc_langs = anc.get("languages", ["Common"])
        if isinstance(raw_anc_langs, list):
            for lang in raw_anc_langs:
                _add_lang(lang)
        else:
            _add_lang("Common")
        _add_lang("Common")

        bonus_lang_slots = max(0, mods.get("int", 0))
        if "living monolith" in arch_n.lower():
            for req_lang in ("Ancient Osiriani", "Sphinx"):
                if req_lang.lower() not in assigned_lower and bonus_lang_slots > 0:
                    _add_lang(req_lang)
                    bonus_lang_slots -= 1
                elif req_lang.lower() not in assigned_lower:
                    _add_lang(req_lang)

        for _ in range(bonus_lang_slots):
            avail_pool = [l for l in COMMON_LANG_POOL if l.lower() not in assigned_lower]
            if avail_pool:
                _add_lang(random.choice(avail_pool))
        if cls_name_lower == "druid" or "druid" in arch_n.lower():
            _add_lang("Wildsong")
        assigned_langs_set = set(assigned_langs)

        # 2c. Progressive Feat Selection
        gate_elements = extract_gate_elements(sub_n_val) if cls_name_lower == "kineticist" else set()
        chosen_feats: List[FeatSummary] = []
        added_feat_names: Set[str] = set()
        is_non_versatile = "versatile" not in heritage_data.get("name", "").lower()

        pinned_req_feats = [
            matched
            for rf in (requested_feats or [])
            if str(rf).strip()
            for matched in [
                next(
                    (
                        f
                        for f in self.feats
                        if isinstance(f, dict) and str(f.get("name", "")).strip().lower() == str(rf).strip().lower()
                    ),
                    None,
                )
            ]
            if matched is not None
        ]
        remaining_pinned = list(pinned_req_feats)

        def _pop_pinned(category: str, max_lvl: int, *, traits_filter: Optional[str] = None) -> Optional[dict]:
            for i, pf in enumerate(remaining_pinned):
                pf_cat = str(pf.get("category") or "").lower()
                pf_lvl = int(pf.get("level") or 1)
                if pf_lvl > max_lvl:
                    continue
                if category == "class" and pf_cat != "class":
                    continue
                if category == "ancestry" and pf_cat != "ancestry":
                    continue
                if category == "skill" and pf_cat != "skill":
                    continue
                if category == "general" and pf_cat != "general":
                    continue
                if traits_filter and traits_filter not in [t.lower() for t in (pf.get("traits") or [])]:
                    continue
                if pf.get("name", "").lower() in added_feat_names:
                    continue
                return remaining_pinned.pop(i)
            return None

        if archetype_data:
            arch_slug = re.sub(r"[^a-z0-9]+", "-", (archetype_data.get("name") or archetype_name or "").lower()).strip("-")
            arch_rule = ARCHETYPE_RULES.get(arch_slug) or ARCHETYPE_RULES.get(arch_slug.replace("-dedication", ""))
            if arch_rule:
                seeded = (
                    dict(req_skills_spec)
                    if isinstance(req_skills_spec, dict)
                    else {s: 2 for s in (req_skills_spec or [])}
                )
                for req_sk, req_rk in (arch_rule.get("req_skills") or {}).items():
                    seeded[req_sk] = max(int(seeded.get(req_sk, 0)), int(req_rk or 2))
                req_skills_spec = seeded or req_skills_spec

        skill_state: Dict[str, Any] = {"skills": None, "lore": None}

        def _skill_ranks_at(up_to_lvl: int) -> Dict[str, int]:
            sks = resolve_character_skills(
                class_name=cls["name"],
                background_data=bg,
                attribute_mods=mods,
                level=up_to_lvl,
                feats=chosen_feats,
                planned_archetype=arch_n or None,
                existing_skills=skill_state["skills"],
                existing_lore=skill_state["lore"],
                subclass_name=sub_n_val,
                requested_skills=req_skills_spec,
            )
            skill_state["skills"] = sks
            if not skill_state["lore"]:
                bg_lore = next((s.name for s in sks if "lore" in s.name.lower()), None)
                if bg_lore:
                    skill_state["lore"] = bg_lore
            return {sk.name.title(): int(sk.rank or 0) for sk in sks}

        def _record_feat(feat_dict: dict, cat_label: str, *, enrich: bool = False, at_lvl: int = 1) -> None:
            owned_now = {cf.name for cf in chosen_feats}
            raw_n = feat_dict["name"]
            final_n = resolve_feat_subchoices(raw_n, owned_now) if enrich or "(" not in raw_n else raw_n
            raw_desc = feat_dict.get("description", "")
            desc = enrich_feat_description(final_n, raw_desc) if enrich else clean_pf2e_text(raw_desc)
            chosen_feats.append(
                FeatSummary(
                    id=feat_dict["id"],
                    name=final_n,
                    category=cat_label,
                    action_cost=safe_action_cost(feat_dict.get("action_cost")),
                    traits=feat_dict.get("traits", []),
                    description=desc,
                )
            )
            added_feat_names.add(final_n.lower())
            if "natural ambition" in final_n.lower():
                granted = self._grant_natural_ambition_class_feat(
                    cls_name=cls["name"],
                    subclass_name=sub_n_val,
                    arch_name=arch_n_val,
                    gate_elements=gate_elements,
                    chosen_feats=chosen_feats,
                    existing_feat_names={cf.name for cf in chosen_feats},
                    skill_ranks=_skill_ranks_at(at_lvl),
                    mods=mods,
                    at_lvl=at_lvl,
                    languages=assigned_langs_set,
                )
                if granted:
                    added_feat_names.add(granted.name.lower())

        def _is_valid_class_feat(f: dict) -> bool:
            f_low = f.get("name", "").lower()
            is_construct_inv = cls_name_lower == "inventor" and (
                "construct" in sub_n_val.lower() or "clockwork reanimator" in arch_n_val.lower()
            )
            return (
                f.get("category") == "class"
                and cls_name_lower in [t.lower() for t in f.get("traits", [])]
                and (cls_name_lower != "kineticist" or is_kineticist_feat_allowed(f, gate_elements))
                and ("sepulchral sublimation" not in f_low or cls_name_lower == "necromancer")
                and (
                    cls_lower != "inventor"
                    if False
                    else (
                        cls_name_lower != "inventor"
                        or is_construct_inv
                        or not any(
                            k in f_low
                            for k in (
                                "prototype companion", "construct companion", "advanced construct",
                                "incredible construct", "paragon construct",
                            )
                        )
                    )
                )
                and ("ascended dragonet heritage" not in f_low or is_non_versatile)
            )

        # Level 1: Background Feat or Action
        bg_desc = bg.get("description", "")
        bg_feat_name = extract_bg_feat(bg_desc, self.feats)
        if bg_feat_name and any(act_key in bg_feat_name.lower() for act_key in BACKGROUND_CUSTOM_ACTIONS):
            bg_feat_name = ""
        if bg_feat_name and bg_feat_name.lower() not in added_feat_names:
            matched_bg_def = next((f for f in self.feats if f["name"].lower() == bg_feat_name.lower()), None)
            if matched_bg_def:
                resolved_bg_name = resolve_feat_subchoices(matched_bg_def["name"], {cf.name for cf in chosen_feats})
                chosen_feats.append(
                    FeatSummary(
                        id=matched_bg_def["id"],
                        name=resolved_bg_name,
                        category="Background Feat",
                        action_cost=safe_action_cost(matched_bg_def.get("action_cost")),
                        traits=matched_bg_def.get("traits", ["general", "skill"]),
                        description=enrich_feat_description(resolved_bg_name, matched_bg_def.get("description", "")),
                    )
                )
                added_feat_names.add(resolved_bg_name.lower())

        for act_key, c_act in BACKGROUND_CUSTOM_ACTIONS.items():
            if act_key in bg_desc.lower() and c_act["name"].lower() not in added_feat_names:
                chosen_feats.append(
                    FeatSummary(
                        id=f"feat-bg-action-{act_key.replace(' ', '-')}",
                        name=c_act["name"],
                        category="Background Action",
                        action_cost=c_act.get("action_cost", 1),
                        traits=c_act.get("traits", ["Background", "Action"]),
                        description=c_act["description"],
                    )
                )
                added_feat_names.add(c_act["name"].lower())

        if not any("background" in cf.category.lower() for cf in chosen_feats):
            chosen_feats.append(
                FeatSummary(
                    id=f"feat-bg-action-{bg['name'].lower().replace(' ', '-')}",
                    name=bg["name"],
                    category="Background Action",
                    action_cost=None,
                    traits=["Background"],
                    description=clean_pf2e_text(bg_desc) or f"Special ability from the {bg['name']} background.",
                )
            )

        # Level 1: Ancestry Feat
        anc_l1 = anc["name"].lower()
        anc_traits_l1 = _ancestry_feat_traits(anc["name"], heritage_data.get("name", ""))
        skills_l1 = _skill_ranks_at(1)
        pinned_anc1 = _pop_pinned("ancestry", 1, traits_filter=anc_l1) or _pop_pinned("ancestry", 1)
        if pinned_anc1:
            _record_feat(pinned_anc1, "Ancestry (Level 1)")
        else:
            lvl1_anc_feats = [
                f
                for f in self.feats
                if f.get("category") == "ancestry"
                and f.get("level") == 1
                and bool(anc_traits_l1 & {t.lower() for t in f.get("traits", [])})
                and f["name"].lower() not in added_feat_names
                and check_feat_prerequisites(
                    f, skills_l1, {cf.name for cf in chosen_feats}, mods, 1,
                    subclass_name=sub_n_val, languages=assigned_langs_set,
                )
            ]
            if lvl1_anc_feats:
                _record_feat(random.choice(lvl1_anc_feats), "Ancestry (Level 1)")
            elif "awakened animal" in anc_l1:
                her_name_txt = heritage_data.get("name", "Awakened Animal")
                her_desc_txt = clean_pf2e_text(heritage_data.get("description", ""))
                chosen_feats.append(
                    FeatSummary(
                        id="feat-awakened-animal-species",
                        name=f"Awakened {her_name_txt}",
                        category="Ancestry (Level 1)",
                        action_cost=None,
                        traits=["awakened animal"],
                        description=her_desc_txt or "Your awakened animal nature grants keen instincts and a natural unarmed attack.",
                    )
                )
                added_feat_names.add(f"awakened {her_name_txt}".lower())
            else:
                lvl1_anc_feats = [
                    f
                    for f in self.feats
                    if f.get("category") == "ancestry"
                    and f.get("level") == 1
                    and f["name"].lower() not in added_feat_names
                    and check_feat_prerequisites(
                        f, skills_l1, {cf.name for cf in chosen_feats}, mods, 1,
                        subclass_name=sub_n_val, languages=assigned_langs_set,
                    )
                ]
                if lvl1_anc_feats:
                    _record_feat(random.choice(lvl1_anc_feats), "Ancestry (Level 1)")

        # Level 1: Heritage bonus feats
        her_low = heritage_data.get("name", "").lower()
        if "versatile human" in her_low:
            v_gen = [
                f
                for f in self.feats
                if f.get("category") == "general"
                and f.get("level") == 1
                and f["name"].lower() not in added_feat_names
                and check_feat_prerequisites(
                    f, skills_l1, {cf.name for cf in chosen_feats}, mods, 1,
                    subclass_name=sub_n_val, languages=assigned_langs_set,
                )
            ]
            if v_gen:
                _record_feat(random.choice(v_gen), "General (Versatile Heritage)", enrich=True)
        elif "ancient elf" in her_low:
            ae_deds = [
                f
                for f in self.feats
                if f.get("category") == "class"
                and "dedication" in f.get("name", "").lower()
                and "multiclass" in [t.lower() for t in (f.get("traits") or [])]
                and cls_name_lower not in f.get("name", "").lower()
                and f["name"].lower() not in added_feat_names
                and check_feat_prerequisites(
                    f, skills_l1, {cf.name for cf in chosen_feats}, mods, 1,
                    subclass_name=sub_n_val, languages=assigned_langs_set,
                )
            ]
            if ae_deds:
                _record_feat(random.choice(ae_deds), "Archetype (Ancient Elf)")

        # Level 1: Class Feat
        if cls_name_lower in LVL1_CLASS_FEAT_CLASSES:
            skills_l1 = _skill_ranks_at(1)
            pinned_cls1 = _pop_pinned("class", 1, traits_filter=cls_name_lower)
            if pinned_cls1 and check_feat_prerequisites(
                pinned_cls1, skills_l1, {cf.name for cf in chosen_feats}, mods, 1,
                subclass_name=sub_n_val, archetype_name=arch_n_val, languages=assigned_langs_set,
            ):
                _record_feat(pinned_cls1, "Class (Level 1)")
            else:
                def _wep_feat_ok(f_obj: dict) -> bool:
                    fn_low = (f_obj.get("name") or "").lower()
                    fd_low = (f_obj.get("description") or "").lower()
                    if "crossbow" in fn_low and not any("crossbow" in w.lower() for w in req_weapons):
                        return False
                    if ("bow" in fn_low or "shortbow" in fn_low or "longbow" in fn_low) and not any(
                        any(b in w.lower() for b in ("bow", "shortbow", "longbow")) for w in req_weapons
                    ):
                        return False
                    if "crossbow" in fd_low and ("wielding a crossbow" in fd_low or "with a crossbow" in fd_low) and not any(
                        "crossbow" in w.lower() for w in req_weapons
                    ):
                        return False
                    return True

                lvl1_feats = [
                    f
                    for f in self.feats
                    if f.get("level") == 1
                    and _is_valid_class_feat(f)
                    and _wep_feat_ok(f)
                    and check_feat_prerequisites(
                        f, skills_l1, {cf.name for cf in chosen_feats}, mods, 1,
                        subclass_name=sub_n_val, archetype_name=arch_n_val, languages=assigned_langs_set,
                    )
                ]
                if lvl1_feats:
                    f1 = pick_weighted_feat(
                        lvl1_feats, cls["name"], {f.name for f in chosen_feats}, skills_l1, mods, 1,
                        subclass_name=sub_n_val, archetype_name=arch_n_val,
                    )
                    if f1:
                        _record_feat(f1, "Class (Level 1)")

        # Ranger class features
        if cls_name_lower == "ranger":
            sub_low = (sub_n_val or "").strip().lower()
            if "hunt prey" not in added_feat_names:
                chosen_feats.append(
                    FeatSummary(
                        id="feat-ranger-hunt-prey",
                        name="Hunt Prey",
                        category="Class Feature (Ranger)",
                        action_cost=1,
                        traits=["concentrate", "ranger"],
                        description=(
                            "You designate a creature as your prey. You gain a +2 circumstance bonus to Perception "
                            "checks to Seek or Sense Motive against it and a +2 circumstance bonus to Survival checks "
                            "to Track it. You also ignore the second range increment penalty on ranged attacks against your prey."
                        ),
                    )
                )
                added_feat_names.add("hunt prey")

            if "flurry" in sub_low:
                edge_name = "Hunter's Edge: Flurry"
                edge_desc = (
                    "Your multiple attack penalty on subsequent attacks against your hunted prey is -4 "
                    "(-8 on your third and subsequent attacks), or -3 (-6) if the weapon is agile."
                )
            elif "precision" in sub_low:
                edge_name = "Hunter's Edge: Precision"
                edge_desc = "The first time you hit your hunted prey in a round, you deal an additional 1d8 precision damage."
            elif "outwit" in sub_low:
                edge_name = "Hunter's Edge: Outwit"
                edge_desc = (
                    "You gain a +2 circumstance bonus to Deception checks, Intimidation checks, and Stealth checks "
                    "against your prey, and a +2 circumstance bonus to AC against its attacks."
                )
            else:
                edge_name = "Hunter's Edge"
                edge_desc = "You gain your chosen Hunter's Edge benefit against your hunted prey."

            if edge_name.lower() not in added_feat_names:
                chosen_feats.append(
                    FeatSummary(
                        id="feat-ranger-hunters-edge",
                        name=edge_name,
                        category="Class Feature (Ranger)",
                        action_cost=0,
                        traits=["ranger"],
                        description=edge_desc,
                    )
                )
                added_feat_names.add(edge_name.lower())

        # Exemplar level 1 features & ikons
        if cls_name_lower == "exemplar":
            if "shield block" not in added_feat_names:
                sb_feat = next((f for f in self.feats if f.get("name", "").lower() == "shield block"), None)
                if sb_feat:
                    _record_feat(sb_feat, "Class Feature (Level 1)")
                else:
                    chosen_feats.append(
                        FeatSummary(
                            id="feat-shield-block",
                            name="Shield Block",
                            category="Class Feature (Level 1)",
                            action_cost=0,
                            traits=["general"],
                            description=(
                                "Trigger: While you have your shield raised, you would take physical damage from an attack. "
                                "You snap your shield in place to ward off a blow, reducing the damage by the shield's Hardness."
                            ),
                        )
                    )
                    added_feat_names.add("shield block")

            if "shift immanence" not in added_feat_names:
                chosen_feats.append(
                    FeatSummary(
                        id="feat-shift-immanence",
                        name="Divine Spark & Shift Immanence",
                        category="Class Feature (Level 1)",
                        action_cost=1,
                        traits=["concentrate", "divine", "exemplar"],
                        description=(
                            "Your divine spark empowers one of your three ikons at a time, granting its passive immanence effect. "
                            "Use Shift Immanence (1 Action) to move your spark to another ikon, or use an ikon's Transcendence "
                            "action to unleash its peak power and shift the spark."
                        ),
                    )
                )
                added_feat_names.add("shift immanence")

            for ik_id, ik_name, ik_cat, ik_desc in [
                (
                    "ikon-lvl1-weapon",
                    "Gleaming Blade (Weapon Ikon)",
                    "Ikon (Weapon)",
                    "Bound to your primary weapon: deals 2 spirit damage per weapon damage die while holding your divine spark; Transcendence (1 Action) lets you Strike an adjacent foe.",
                ),
                (
                    "ikon-lvl1-body",
                    "Scar of the Survivor (Body Ikon)",
                    "Ikon (Body)",
                    "Bound to your body: grants fast healing equal to half your level (minimum 1) when your spark leaves it; Transcendence (1 Action) grants temporary HP.",
                ),
                (
                    "ikon-lvl1-worn",
                    "Mirrored Aegis (Worn Ikon)",
                    "Ikon (Worn)",
                    "Bound to your worn gear/shield: reflects a ward of divine light; Transcendence (1 Action) deflects incoming harm or wards an ally.",
                ),
            ]:
                if ik_name.lower() not in added_feat_names:
                    chosen_feats.append(
                        FeatSummary(
                            id=ik_id,
                            name=ik_name,
                            category=ik_cat,
                            action_cost=0,
                            traits=["divine", "exemplar", "ikon"],
                            description=ik_desc,
                        )
                    )
                    added_feat_names.add(ik_name.lower())

        # Azarketi Hydration trait
        if (
            anc["name"].lower() == "azarketi"
            and "mistbreath" not in (heritage_name or "").lower()
            and "hydration" not in added_feat_names
        ):
            chosen_feats.append(
                FeatSummary(
                    id="feat-azarketi-hydration",
                    name="Hydration",
                    category="Ancestry Trait",
                    action_cost=0,
                    traits=["azarketi"],
                    description=(
                        "While you are an amphibious being equally as capable on land as in the water, "
                        "your body requires you to return to aquatic environments at least once in a 24-hour period. "
                        "You must submerge in water in order to rehydrate your water-acclimated skin."
                    ),
                )
            )
            added_feat_names.add("hydration")

        # Bard Muse feat
        if cls_name_lower == "bard" and sub_n_val:
            muse_feat_map = {
                "warrior": "Martial Performance",
                "enigma": "Bardic Lore",
                "maestro": "Lingering Composition",
                "polymath": "Versatile Performance",
            }
            muse_target = next((v for k, v in muse_feat_map.items() if k in sub_n_val.lower()), None)
            if muse_target and muse_target.lower() not in added_feat_names:
                muse_f = next((f for f in self.feats if f.get("name", "").lower() == muse_target.lower()), None)
                if muse_f:
                    _record_feat(muse_f, "Class Feature (Muse)")

        # Levels 2..9 Selection Loop
        for cur_lvl in range(2, min(level, 9) + 1):
            cur_skills = _skill_ranks_at(cur_lvl)
            owned_now = {f.name for f in chosen_feats}

            if cur_lvl == 3 and cls_name_lower in CLASS_FEATURES_LVL3:
                cf3 = CLASS_FEATURES_LVL3[cls_name_lower]
                chosen_feats.append(
                    FeatSummary(
                        id=f"class-feat-{cf3['name'].lower().replace(' ', '-')}",
                        name=cf3["name"],
                        category="Class Feature (Level 3)",
                        action_cost=None,
                        traits=[cls_name_lower],
                        description=clean_pf2e_text(cf3["description"]),
                    )
                )
            if cur_lvl == 5 and cls_name_lower in CLASS_FEATURES_LVL5:
                cf5 = CLASS_FEATURES_LVL5[cls_name_lower]
                chosen_feats.append(
                    FeatSummary(
                        id=f"class-feat-{cf5['name'].lower().replace(' ', '-')}",
                        name=cf5["name"],
                        category="Class Feature (Level 5)",
                        action_cost=None,
                        traits=[cls_name_lower],
                        description=clean_pf2e_text(cf5["description"]),
                    )
                )
            if cur_lvl == 7:
                if cls_name_lower == "thaumaturge":
                    for tid, tname, taction, tdesc in [
                        (
                            "class-feat-exploit-vulnerability",
                            "Exploit Vulnerability",
                            1,
                            "Attempt an Esoteric Lore check against a creature's standard DC to identify its highest weakness (Mortal Weakness) or create a custom weakness equal to 2 + half your level (Personal Antithesis).",
                        ),
                        (
                            "class-feat-implements-empowerment",
                            "Implement's Empowerment",
                            None,
                            "When you Strike with a one-handed weapon while holding an implement in your other hand (and no non-implement items), you deal 2 additional damage per weapon damage die.",
                        ),
                    ]:
                        if tname.lower() not in added_feat_names:
                            chosen_feats.append(
                                FeatSummary(
                                    id=tid, name=tname, category="Class Feature (Level 1)",
                                    action_cost=taction, traits=["thaumaturge"], description=tdesc,
                                )
                            )
                            added_feat_names.add(tname.lower())
                chosen_feats.append(
                    FeatSummary(
                        id="class-feat-weapon-specialization",
                        name="Weapon Specialization",
                        category="Class Feature (Level 7)",
                        action_cost=None,
                        traits=[cls_name_lower],
                        description=(
                            "You have learned how to inflict greater injuries with your favored weapons. "
                            "You deal 2 additional damage with weapons and unarmed attacks in which you are trained."
                        ),
                    )
                )
            if cur_lvl == 9 and cls_name_lower == "thaumaturge" and "intensify vulnerability" not in added_feat_names:
                chosen_feats.append(
                    FeatSummary(
                        id="class-feat-intensify-vulnerability",
                        name="Intensify Vulnerability",
                        category="Class Feature (Level 9)",
                        action_cost=1,
                        traits=["thaumaturge"],
                        description=(
                            "Activate the special intensify vulnerability benefit of one of your implements "
                            "against the target of your Exploit Vulnerability."
                        ),
                    )
                )
                added_feat_names.add("intensify vulnerability")

            if cur_lvl % 2 == 0:
                ded_obj = archetype_data.get("level_2_dedication") if archetype_data else None
                ded_name = ded_obj.get("name") if ded_obj else None
                cat_ded = (
                    next((f for f in self.feats if ded_name and f.get("name", "").lower() == ded_name.lower()), ded_obj)
                    if ded_obj
                    else None
                )
                took_arch_feat = False

                if bridge_wizard_spellcasting and cur_lvl in (2, 4, 6):
                    bridge_names = {2: "Wizard Dedication", 4: "Basic Wizard Spellcasting", 6: "Basic Arcana"}
                    b_target = bridge_names[cur_lvl]
                    b_feat = next((f for f in self.feats if f.get("name", "").lower() == b_target.lower()), None)
                    if (
                        b_feat
                        and b_target.lower() not in added_feat_names
                        and can_take_dedication(b_feat["name"], chosen_feats, owned_now)
                        and check_feat_prerequisites(
                            b_feat, cur_skills, owned_now, mods, cur_lvl,
                            subclass_name=sub_n_val, archetype_name="Wizard", languages=assigned_langs_set,
                        )
                    ):
                        _record_feat(b_feat, f"Archetype (Wizard, Level {cur_lvl})")
                        took_arch_feat = True

                ded_lvl = int((cat_ded or ded_obj or {}).get("level") or 2) if ded_obj else 2
                ded_not_taken = bool(ded_name and ded_name.lower() not in added_feat_names)
                if not took_arch_feat and cur_lvl >= ded_lvl and ded_obj and cat_ded and ded_not_taken:
                    if can_take_dedication(ded_obj.get("name", ""), chosen_feats, owned_now) and check_feat_prerequisites(
                        cat_ded, cur_skills, owned_now, mods, cur_lvl,
                        subclass_name=sub_n_val, archetype_name=arch_n_val,
