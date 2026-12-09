import json
from pathlib import Path
import random
from typing import Dict, Any, List, Optional

# --- GRAFT MODIFICATIONS ---
WING_GRAFT_ITEM = {
    "name": "Wing Graft (Beast Graft)",
    "type": "equipment",
    "level": 2,
    "traits": ["Invested", "Magical", "Transmutation"],
    "price": "35 gp",
    "invested": True,
    "description": (
        "Surgically attached or magically fused beast wings grafted to your shoulders or back. "
        "Grants permanent physical wings required for the Winged Warrior dedication."
    ),
    "grants_wings": True,
}

OSTILLI_GRAFT_ITEM = {
    "name": "Ostilli Symbiote (Graft)",
    "type": "equipment",
    "level": 2,
    "traits": ["Graft", "Magical", "Symbiote"],
    "price": "0 gp",
    "invested": False,
    "description": (
        "Tiny amorphous plant-animal symbiote bonded to your body. Has no separate HP or Speed "
        "and cannot be targeted separately. Grants Repel Ambient Magic [1A] and Spit Ambient Magic [1A]."
    ),
}

# --- FEAT POOLS ---
CHAMPION_FEATS_POOL = [
    {
        "id": "ranged-reprisal",
        "name": "Basic Devotion: Ranged Reprisal",
        "action_cost": None,
        "traits": ["archetype", "champion"],
        "description": "You can use your champion reaction with a ranged weapon against foes up to 15 feet away. If the foe is within weapon reach, you can make a melee Strike instead."
    },
    {
        "id": "weight-of-guilt",
        "name": "Basic Devotion: Weight of Guilt",
        "action_cost": None,
        "traits": ["archetype", "champion"],
        "description": "Guilt burdens your foe. In addition to normal reaction effects, the triggering enemy becomes stupefied 1 until the end of its turn."
    },
    {
        "id": "shining-oath",
        "name": "Basic Devotion: Shining Oath",
        "action_cost": None,
        "traits": ["archetype", "champion"],
        "description": "You have sworn to put the undead to rest. Your champion reaction adds extra vitality damage against undead, and you gain resistance against void attacks."
    },
    {
        "id": "desperate-finisher",
        "name": "Basic Devotion: Desperate Finisher",
        "action_cost": None,
        "traits": ["archetype", "champion", "reaction"],
        "description": "Trigger: You miss with a Strike on your turn and have no actions remaining. Reaction: Make a desperate follow-up Strike."
    }
]

ROGUE_FEATS_POOL = [
    {
        "id": "nimble-dodge",
        "name": "Basic Trickery: Nimble Dodge",
        "action_cost": None,
        "traits": ["archetype", "rogue", "reaction"],
        "description": "Trigger: An attacker you can see targets you with a Strike. Reaction: You gain a +2 circumstance bonus to AC against the triggering attack."
    },
    {
        "id": "mobility",
        "name": "Basic Trickery: Mobility",
        "action_cost": None,
        "traits": ["archetype", "rogue"],
        "description": "When you take a Stride action to move half your Speed or less, that movement does not trigger reactions (such as Reactive Strike)."
    },
    {
        "id": "trap-finder",
        "name": "Basic Trickery: Trap Finder",
        "action_cost": None,
        "traits": ["archetype", "rogue"],
        "description": "You gain an intuitive knack for spotting traps. You get a +1 circumstance bonus to Perception checks to notice traps and AC/saves vs traps."
    }
]

# --- ARCHETYPES CATALOG ---
ARCHETYPES_CATALOG: Dict[str, Dict[str, Any]] = {
    "undead-master": {
        "name": "Undead Master",
        "level_2_dedication": {
            "id": "undead-master-dedication",
            "name": "Undead Master Dedication",
            "traits": ["archetype", "dedication"],
            "action_cost": None,
            "description": "You call forth an undead servant to do your bidding (Ghost, Skeleton, or Zombie) with void healing and undead immunities."
        },
        "level_4_feats": [
            {
                "id": "mature-undead-companion",
                "name": "Mature Undead Companion",
                "traits": ["archetype"],
                "action_cost": None,
                "description": "Your undead companion grows stronger, gaining +10 HP, +1 to attack rolls, +2 damage, and increased size."
            }
        ]
    },
    "medic": {
        "name": "Medic",
        "level_2_dedication": {
            "id": "medic-dedication",
            "name": "Medic Dedication",
            "traits": ["archetype", "dedication"],
            "action_cost": None,
            "description": "You become an expert in Medicine. When you use Treat Wounds, you can increase the DC to earn higher HP restoration and reduce the cooldown to 1 hour."
        },
        "level_4_feats": [
            {
                "id": "doctors-visitation",
                "name": "Doctor's Visitation",
                "traits": ["archetype", "flourish"],
                "action_cost": 1,
                "description": "Stride and then use Battle Medicine or Treat Wounds on an adjacent ally as a single action."
            },
            {
                "id": "treat-condition",
                "name": "Treat Condition",
                "traits": ["archetype"],
                "action_cost": 2,
                "description": "Treat an ally's condition (clumsy, enfeebled, or sickened) to reduce its condition value by 1 on a successful Medicine check."
            }
        ]
    },
    "marshal": {
        "name": "Marshal",
        "level_2_dedication": {
            "id": "marshal-dedication",
            "name": "Marshal Dedication",
            "traits": ["archetype", "dedication"],
            "action_cost": None,
            "description": "You radiate a 10-foot marshal aura that bolsters allies against fear and grants a +1 status bonus to saves vs mental effects."
        },
        "level_4_feats": [
            {
                "id": "inspiring-marshal-stance",
                "name": "Inspiring Marshal Stance",
                "traits": ["archetype", "stance"],
                "action_cost": 1,
                "description": "Enter an inspiring stance. While in the stance, allies in your aura gain a +1 status bonus to attack rolls and saves vs mental effects."
            },
            {
                "id": "dread-marshal-stance",
                "name": "Dread Marshal Stance",
                "traits": ["archetype", "stance"],
                "action_cost": 1,
                "description": "Enter a terrifying stance. While in the stance, allies in your aura deal extra weapon damage and inflict frightened on critical hits."
            }
        ]
    },
    "beastmaster": {
        "name": "Beastmaster",
        "level_2_dedication": {
            "id": "beastmaster-dedication",
            "name": "Beastmaster Dedication",
            "traits": ["archetype", "dedication"],
            "action_cost": None,
            "description": "You gain an animal companion (such as a Wolf, Bear, or Raptor) that fights alongside you and follows your commands in battle."
        },
        "level_4_feats": [
            {
                "id": "mature-beastmaster-companion",
                "name": "Mature Beastmaster Companion",
                "traits": ["archetype"],
                "action_cost": None,
                "description": "Your animal companion matures, increasing in size, hit points, attribute modifiers, and damage dice."
            },
            {
                "id": "heal-animal",
                "name": "Heal Animal",
                "traits": ["archetype", "healing"],
                "action_cost": 1,
                "description": "You gain the heal animal focus spell and a focus pool of 1 Focus Point to rapidly restore your companion's HP."
            }
        ]
    },
    "scout": {
        "name": "Scout",
        "level_2_dedication": {
            "id": "scout-dedication",
            "name": "Scout Dedication",
            "traits": ["archetype", "dedication"],
            "action_cost": None,
            "description": "You become trained in Stealth. When you use the Scout exploration activity, your allies gain a +2 circumstance bonus to initiative."
        },
        "level_4_feats": [
            {
                "id": "scouts-charge",
                "name": "Scout's Charge",
                "traits": ["archetype", "flourish"],
                "action_cost": 2,
                "description": "Stride, make a Strike against an unsuspecting foe, and apply the off-guard condition."
            },
            {
                "id": "scouts-speed",
                "name": "Scout's Speed",
                "traits": ["archetype"],
                "action_cost": None,
                "description": "Your Speed increases by 10 feet."
            }
        ]
    },
    "acrobat": {
        "name": "Acrobat",
        "level_2_dedication": {
            "id": "acrobat-dedication",
            "name": "Acrobat Dedication",
            "traits": ["archetype", "dedication"],
            "action_cost": None,
            "description": "Your Acrobatics skill automatically increases to expert, and scales automatically to master at 7th and legendary at 15th."
        },
        "level_4_feats": [
            {
                "id": "dodge-away",
                "name": "Dodge Away",
                "traits": ["archetype", "reaction"],
                "action_cost": None,
                "description": "Trigger: An attacker misses you with a melee attack. Reaction: Step up to 10 feet away from the attacker."
            },
            {
                "id": "contortionist",
                "name": "Contortionist",
                "traits": ["archetype"],
                "action_cost": None,
                "description": "You can Squeeze through tight areas at full speed and gain a +2 circumstance bonus to Escape against Grab."
            }
        ]
    },
    "ostilli-host": {
        "req_any_skill": [{"Arcana": 2}, {"Nature": 2}],
        "req_attrs": {},
        "grants_skill": "Ostilli Lore",
        "grants_rank": 2
    },
    "winged-warrior": {
        "name": "Winged Warrior",
        "level_2_dedication": {
            "id": "winged-warrior-dedication",
            "name": "Winged Warrior Dedication",
            "traits": ["archetype", "dedication"],
            "action_cost": None,
            "description": "You leverage permanent wings in combat. Leap distance increases by 10 feet horizontally (capped at land Speed), and any fly Speed from permanent wings increases by +5 feet."
        },
        "level_4_feats": [
            {
                "id": "wing-deflection",
                "name": "Wing Deflection",
                "traits": ["archetype", "reaction"],
                "action_cost": None,
                "description": "Trigger: An attacker hits you with a ranged physical attack. Reaction: Interpose your wings to gain a +2 circumstance bonus to AC against the triggering attack."
            },
            {
                "id": "wing-buffet",
                "name": "Wing Buffet",
                "traits": ["archetype"],
                "action_cost": 1,
                "description": "Make an agile, finesse unarmed melee Strike with your wings dealing 1d6 bludgeoning damage."
            }
        ]
    },
    "champion-multiclass": {
        "name": "Champion Multiclass",
        "level_2_dedication": {
            "id": "champion-dedication",
            "name": "Champion Dedication",
            "traits": ["archetype", "dedication", "multiclass"],
            "action_cost": None,
            "description": "You gain trained proficiency in light, medium, and heavy armor, trained proficiency in Religion, and follow the champion's moral code."
        },
        "level_4_feats": [
            {
                "id": "healing-touch",
                "name": "Healing Touch (Lay on Hands)",
                "traits": ["archetype", "healing"],
                "action_cost": 1,
                "description": "You gain the lay on hands focus spell and a focus pool of 1 Focus Point to restore 6 HP per rank and grant +2 status AC."
            }
        ]
    },
    "rogue-multiclass": {
        "name": "Rogue Multiclass",
        "level_2_dedication": {
            "id": "rogue-dedication",
            "name": "Rogue Dedication",
            "traits": ["archetype", "dedication", "multiclass"],
            "action_cost": None,
            "description": "You become trained in Stealth or Thievery and gain the Surprise Attack feature to catch foes off-guard on round 1."
        },
        "level_4_feats": [
            {
                "id": "sneak-attacker",
                "name": "Sneak Attacker",
                "traits": ["archetype"],
                "action_cost": None,
                "description": "You gain the Sneak Attack class feature, dealing an extra 1d6 precision damage to off-guard targets."
            }
        ]
    }
}


# Prerequisite checks and granted proficiencies for Dedications
ARCHETYPE_RULES: Dict[str, Dict[str, Any]] = {
    "acrobat": {
        "req_skills": {"Acrobatics": 2},
        "req_attrs": {},
        "grants_skill": "Acrobatics",
        "grants_rank": 4  # Auto-expert
    },
    "medic": {
        "req_skills": {"Medicine": 2},
        "req_attrs": {},
        "grants_skill": "Medicine",
        "grants_rank": 4  # Expert at 2
    },
    "wrestler": {
        "req_skills": {"Athletics": 2},
        "req_attrs": {},
        "grants_skill": "Athletics",
        "grants_rank": 4  # Expert at 2
    },
    "scout": {
        "req_skills": {},
        "req_attrs": {},
        "grants_skill": "Stealth",
        "grants_rank": 2
    },
    "marshal": {
        "req_any_skill": [{"Diplomacy": 2}, {"Intimidation": 2}],
        "req_attrs": {},
        "grants_skill": "Diplomacy",
        "grants_rank": 4
    },
    "winged-warrior": {
        "req_skills": {},
        "req_attrs": {},
        "grants_skill": "Acrobatics",
        "grants_rank": 2,
        "requires_wings": True  # Evaluated or fulfilled via Graft Investment
    },
    "champion-multiclass": {
        "req_skills": {},
        "req_attrs": {"str": 2, "cha": 2},
        "grants_skill": "Religion",
        "grants_rank": 2
    },
    "rogue-multiclass": {
        "req_skills": {},
        "req_attrs": {"dex": 2},
        "grants_skill": "Stealth",
        "grants_rank": 2
    },
    "beastmaster": {
        "req_skills": {},
        "req_attrs": {},
        "grants_skill": "Nature",
        "grants_rank": 2
    },
    "undead-master": {
        "req_skills": {},
        "req_attrs": {},
        "grants_skill": "Religion",
        "grants_rank": 2
    }
}



_KNOWN_ARCHETYPE_ANCESTRIES = {
    "ostilli-host": {"surki"},
    "ostilli host": {"surki"},
}

def _matches_ancestry_requirement(
    feat_or_rule: Optional[Dict[str, Any]],
    ancestry_name: Optional[str],
    heritage_name: Optional[str] = None,
    arch_key: Optional[str] = None,
) -> bool:
    if not ancestry_name:
        return True
    anc_low = ancestry_name.strip().lower()
    her_low = (heritage_name or "").strip().lower()
    owned_tokens = {t for t in (anc_low, her_low) if t}

    if arch_key:
        req_known = _KNOWN_ARCHETYPE_ANCESTRIES.get(arch_key.strip().lower())
        if req_known and not any(req in tok for req in req_known for tok in owned_tokens):
            return False

    if not isinstance(feat_or_rule, dict):
        return True

    req_anc = feat_or_rule.get("req_ancestry")
    if req_anc:
        allowed = {str(req_anc).strip().lower()} if isinstance(req_anc, str) else {str(x).strip().lower() for x in req_anc}
        if allowed and not any(a in tok for a in allowed for tok in owned_tokens):
            return False

    prereq_texts = [str(p).lower() for p in (feat_or_rule.get("prerequisites") or []) if p]
    desc_low = str(feat_or_rule.get("description") or "").lower()
    combined = " ; ".join(prereq_texts + ([desc_low] if desc_low else []))
    if not combined:
        return True

    import re
    required_ancestries = set()
    for pat in (
        r"access\s+([a-z][a-z\s'-]{1,30}?)\s+ancestry",
        r"([a-z][a-z\s'-]{1,30}?)\s+ancestry\s+prerequisite",
        r"you\s+must\s+be\s+(?:a|an)\s+([a-z][a-z\s'-]{1,30}?)(?:\.|,|;|\s+to\s+|\s+with\s+)",
    ):
        for m in re.finditer(pat, combined):
            cand_anc = m.group(1).strip()
            if cand_anc and cand_anc not in {"your", "that", "any", "the", "a", "an"}:
                required_ancestries.add(cand_anc)

    if required_ancestries and not any(req in tok for req in required_ancestries for tok in owned_tokens):
        return False

    return True

def is_archetype_eligible(
    arch_key: str,
    skill_ranks: Dict[str, int],
    mods: Dict[str, int],
    excluded_class: str,
    ancestry_name: Optional[str] = None,
    heritage_name: Optional[str] = None,
) -> bool:
    if arch_key.startswith(excluded_class.lower()):
        return False
    
    rule = ARCHETYPE_RULES.get(arch_key)
    if not rule:
        return True

    # 1. Attribute requirements (e.g. 14 = +2 mod)
    for attr, min_mod in rule.get("req_attrs", {}).items():
        if mods.get(attr, 0) < min_mod:
            return False

    # 2. Strict skill rank requirements
    for sk, min_rank in rule.get("req_skills", {}).items():
        if skill_ranks.get(sk, 0) < min_rank:
            return False

    # 3. Any-skill requirements (e.g. Diplomacy OR Intimidation)
    if "req_any_skill" in rule:
        satisfied = False
        for option in rule["req_any_skill"]:
            if all(skill_ranks.get(sk, 0) >= rank for sk, rank in option.items()):
                satisfied = True
                break
        if not satisfied:
            return False

    if not _matches_ancestry_requirement(rule, ancestry_name, heritage_name, arch_key=arch_key):
        return False

    return True


def pick_archetype(
    excluded_class: str,
    skill_ranks: Dict[str, int] = None,
    mods: Dict[str, int] = None,
    all_feats: List[Dict[str, Any]] = None,
    ancestry_name: Optional[str] = None,
    heritage_name: Optional[str] = None,
) -> Dict[str, Any]:
    exc = excluded_class.lower()
    skill_ranks = skill_ranks or {}
    mods = mods or {}

    # If feats compendium is provided, sample from all valid dedications
    if all_feats:
        candidate_names = []
        for f in all_feats:
            fname = f.get("name", "")
            ftraits = [t.lower() for t in f.get("traits", [])]
            if "dedication" in fname.lower() or "dedication" in ftraits:
                arch_clean = fname.replace(" Dedication", "").strip()
                if arch_clean.lower() == exc or arch_clean.lower().startswith(exc):
                    continue
                candidate_names.append(arch_clean)

        from app.engine.feat_prereqs import check_feat_prerequisites

        ded_by_clean_name: Dict[str, Dict[str, Any]] = {}
        for f in all_feats:
            fname = f.get("name", "")
            ftraits = [t.lower() for t in f.get("traits", [])]
            if "dedication" in fname.lower() or "dedication" in ftraits:
                clean = fname.replace(" Dedication", "").strip().lower()
                if clean and clean not in ded_by_clean_name:
                    ded_by_clean_name[clean] = f

        random.shuffle(candidate_names)
        for cand in candidate_names:
            ded_feat = ded_by_clean_name.get(cand.strip().lower())
            if ded_feat:
                if not _matches_ancestry_requirement(ded_feat, ancestry_name, heritage_name, arch_key=cand):
                    continue
                ftraits_low = [t.lower() for t in (ded_feat.get("traits") or [])]
                # Class archetypes require matching class/subclass/spellcasting prereqs via check_feat_prerequisites
                ok = check_feat_prerequisites(
                    ded_feat,
                    skill_ranks=skill_ranks,
                    owned_feat_names=set(),
                    attribute_mods=mods,
                    character_level=max(2, int(max(skill_ranks.values(), default=2))),
                    subclass_name="",
                    archetype_name=exc,
                )
                if not ok:
                    continue
                if "class" in ftraits_low:
                    prereqs_low = [str(p).strip().lower() for p in (ded_feat.get("prerequisites") or [])]
                    if prereqs_low and not any(
                        (exc and exc in p) or ("spellcasting" in p and exc in {"wizard", "sorcerer", "cleric", "druid", "bard", "witch", "oracle", "psychic", "animist", "summoner", "magus", "necromancer"})
                        for p in prereqs_low
                    ):
                        continue
            arch_obj = resolve_dynamic_archetype(cand, all_feats)
            if arch_obj:
                return arch_obj

    # Fallback to curated catalog
    eligible = [
        k for k in ARCHETYPES_CATALOG.keys()
        if is_archetype_eligible(k, skill_ranks, mods, exc, ancestry_name=ancestry_name, heritage_name=heritage_name)
    ]
    if not eligible:
        eligible = [
            k for k in ARCHETYPES_CATALOG.keys()
            if not k.startswith(exc)
            and _matches_ancestry_requirement(ARCHETYPE_RULES.get(k), ancestry_name, heritage_name, arch_key=k)
        ]

    chosen_key = random.choice(eligible)
    arch = dict(ARCHETYPES_CATALOG[chosen_key])
    arch["key"] = chosen_key
    if chosen_key == "champion-multiclass":
        arch["level_4_feats"] = list(CHAMPION_FEATS_POOL) + arch["level_4_feats"]
    elif chosen_key == "rogue-multiclass":
        arch["level_4_feats"] = list(ROGUE_FEATS_POOL) + arch["level_4_feats"]

    return _attach_multiclass_subclass(arch)


# --- DYNAMIC COMPENDIUM ARCHETYPES ---
from app.engine.subclasses import resolve_subclass

def _attach_multiclass_subclass(arch_dict: Dict[str, Any]) -> Dict[str, Any]:
    if not arch_dict:
        return arch_dict
    arch_copy = dict(arch_dict)
    raw_name = arch_copy.get("name", "")
    base_cls = raw_name.replace("Multiclass", "").replace("Dedication", "").strip().lower()
    sub = resolve_subclass(base_cls)
    if sub:
        arch_copy["subclass"] = sub
        ded = dict(arch_copy.get("level_2_dedication", {}))
        if ded:
            import re
            clean_desc = re.sub(r"@UUID\[[^\]]+\]\{([^}]+)\}", r"", ded.get("description", ""))
            sub_note = f" Selected {sub['title']}: {sub['name']} ({sub['description']})"
            if sub["name"] not in clean_desc:
                ded["description"] = (clean_desc.rstrip() + sub_note).strip()
            else:
                ded["description"] = clean_desc.strip()
            arch_copy["level_2_dedication"] = ded
    return arch_copy

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"


def get_all_archetype_names() -> List[str]:
    feats_file = DATA_DIR / "feats.json"
    names = set()
    # Add hardcoded catalog names first
    for arch in ARCHETYPES_CATALOG.values():
        if "name" in arch: names.add(arch["name"])
    
    if feats_file.exists():
        with open(feats_file, "r", encoding="utf-8") as f:
            feats = json.load(f)
        for ft in feats:
            traits = [t.lower() for t in ft.get("traits", [])]
            name = ft.get("name", "")
            if "dedication" in traits or "Dedication" in name:
                clean_name = name.replace(" Dedication", "").strip()
                if clean_name:
                    names.add(clean_name)
    return sorted(list(names))


def resolve_dynamic_archetype(archetype_name: str, feats_list: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Builds an archetype definition on the fly from feats.json if not in ARCHETYPES_CATALOG.
    """
    target = archetype_name.strip().lower()
    # Check curated catalog first
    for k, v in ARCHETYPES_CATALOG.items():
        if k.lower() == target or v.get("name", "").lower() == target:
            return _attach_multiclass_subclass(v)

    # Find the Dedication feat
    dedication_feat = None
    target_trait = target.replace("-", " ").replace(" multiclass", "").replace(" dedication", "").strip()
    for ft in feats_list:
        ft_name = ft.get("name", "")
        traits = [t.lower() for t in ft.get("traits", [])]
        if "dedication" in traits or "Dedication" in ft_name:
            clean_name = ft_name.replace(" Dedication", "").strip().lower()
            if clean_name == target or clean_name == target_trait or f"{clean_name} multiclass" == target:
                dedication_feat = ft
                break

    if not dedication_feat:
        return None

    # Find matching level 4 feats that carry the archetype trait
    lvl4_feats = []
    for ft in feats_list:
        traits = [t.lower() for t in ft.get("traits", [])]
        if target_trait in traits and ft.get("level") in (2, 4) and ft.get("id") != dedication_feat.get("id"):
            lvl4_feats.append(ft)

    if not lvl4_feats:
        # Fallback if no specific lvl4 feat trait match
        lvl4_feats = [dedication_feat]

    return _attach_multiclass_subclass({
        "id": dedication_feat["id"],
        "name": dedication_feat["name"].replace(" Dedication", "").strip(),
        "level_2_dedication": dedication_feat,
        "level_4_feats": lvl4_feats
    })


import re

_CANONICAL_SKILLS = [
    "Acrobatics", "Arcana", "Athletics", "Crafting", "Deception", "Diplomacy",
    "Intimidation", "Medicine", "Nature", "Occultism", "Performance",
    "Religion", "Society", "Stealth", "Survival", "Thievery",
]

_CURATED_DEDICATION_GRANTED_ACTIONS: Dict[str, Dict[str, Any]] = {
    "unexpected sharpshooter dedication": {
        "id": "feat-archetype-accidental-shot",
        "name": "Accidental Shot",
        "category": "Archetype Action (Unexpected Sharpshooter)",
        "action_cost": 2,
        "traits": ["archetype", "fortune", "unexpected sharpshooter"],
        "description": (
            "Frequency once per day. You make a Strike with a ranged weapon, rolling the attack "
            "and damage twice and using the better results for each. The attack ignores circumstance "
            "penalties to the attack roll and any flat check required due to the target being concealed or hidden."
        ),
    },
    "spirit warrior dedication": {
        "id": "feat-archetype-overwhelming-combination",
        "name": "Overwhelming Combination",
        "category": "Archetype Feature",
        "action_cost": 1,
        "traits": ["archetype", "flourish"],
        "description": (
            "Make two Strikes against a target within your reach: one with a one-handed melee weapon "
            "(or a melee weapon with the agile or finesse trait) and one with your fist, in either order. "
            "Apply your multiple attack penalty to each Strike normally. If both Strikes hit the same target, "
            "combine their damage for the purpose of its resistances and weaknesses."
        ),
    },
    "rogue dedication": {
        "id": "feat-archetype-surprise-attack",
        "name": "Surprise Attack",
        "category": "Archetype Feature",
        "action_cost": None,
        "traits": ["archetype", "rogue"],
        "description": (
            "You act or spring into combat before your foes are ready. On the first round of combat, "
            "if you roll Deception or Stealth for initiative, any creatures that haven't acted yet "
            "are off-guard to you."
        ),
    },
    "ranger dedication": {
        "id": "feat-archetype-hunt-prey",
        "name": "Hunt Prey",
        "category": "Archetype Feature",
        "action_cost": 1,
        "traits": ["archetype", "concentrate", "ranger"],
        "description": (
            "Designate a creature you can see or track as your prey. You gain a +2 circumstance bonus "
            "to Perception checks to Seek or Sense Motive against it, and a +2 circumstance bonus to "
            "Survival checks to Track it. You also ignore the second range increment penalty on ranged "
            "attacks against your prey."
        ),
    },
    "investigator dedication": {
        "id": "feat-archetype-devise-a-stratagem",
        "name": "Devise a Stratagem",
        "category": "Archetype Feature",
        "action_cost": 1,
        "traits": ["archetype", "concentrate", "fortune", "investigator"],
        "description": (
            "Roll a d20. You must use that result for the attack roll of your next Strike this round "
            "against the designated creature, substituting your Intelligence modifier for your Strength or "
            "Dexterity modifier on the attack roll."
        ),
    },
    "thaumaturge dedication": {
        "id": "feat-archetype-glimpse-vulnerability",
        "name": "Glimpse Vulnerability",
        "category": "Archetype Action (Thaumaturge)",
        "action_cost": 1,
        "traits": ["archetype", "concentrate", "esoterica", "manipulate", "thaumaturge"],
        "description": (
            "You swiftly consult your esoterica and implement to Glimpse Vulnerability against one "
            "creature you can observe, learning its highest weakness or creating a custom weakness "
            "equal to 2 + half your level (without gaining Exploit Vulnerability's full benefits "
            "unless you have the class feature)."
        ),
    },
    "bounty hunter dedication": {
        "id": "feat-archetype-bounty-hunt-prey",
        "name": "Hunt Prey",
        "category": "Archetype Action (Bounty Hunter)",
        "action_cost": 1,
        "traits": ["archetype", "concentrate", "ranger"],
        "description": (
            "Designate a creature you can see or track as your prey. You gain a +2 circumstance bonus "
            "to Perception checks to Seek or Sense Motive against it, a +2 circumstance bonus to "
            "Survival checks to Track it, and ignore the second range increment penalty on ranged "
            "attacks against your prey."
        ),
    },
    "pistol phenom dedication": {
        "id": "feat-archetype-pistol-twirl",
        "name": "Pistol Twirl",
        "category": "Archetype Action (Pistol Phenom)",
        "action_cost": 1,
        "traits": ["archetype", "concentrate", "manipulate", "gunslinger"],
        "description": (
            "Flourish with a one-handed ranged weapon you're wielding and attempt a Deception check "
            "against a target's Perception DC; on a success, the target is off-guard against your "
            "next attack with that weapon before the end of your turn."
        ),
    },
}

_CURATED_DEDICATION_SKILL_CHOICES: Dict[str, List[str]] = {
    "thaumaturge dedication": ["Arcana", "Nature", "Occultism", "Religion"],
}


def _clean_foundry_markup(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"@UUID\[[^\]]+\]\{([^}]+)\}", r"", text)
    text = re.sub(r"@UUID\[[^\]]+\.Item\.([^\]]+)\]", r"", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _load_all_dedication_records() -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    seen: set = set()
    for arch in ARCHETYPES_CATALOG.values():
        ded = arch.get("level_2_dedication")
        if isinstance(ded, dict) and ded.get("name"):
            key = ded["name"].strip().lower()
            if key not in seen:
                seen.add(key)
                records.append(ded)
    data_dir = Path(__file__).resolve().parent.parent.parent / "data"
    feats_file = data_dir / "feats.json"
    if feats_file.exists():
        try:
            feats = json.loads(feats_file.read_text(encoding="utf-8"))
            for ft in feats:
                name = (ft.get("name") or "").strip()
                traits = [t.lower() for t in (ft.get("traits") or [])]
                if name and ("dedication" in traits or "dedication" in name.lower()):
                    key = name.lower()
                    if key not in seen:
                        seen.add(key)
                        records.append(ft)
        except Exception:
            pass
    return records


def _extract_skills_from_dedication_desc(raw_desc: str) -> List[str]:
    desc = _clean_foundry_markup(raw_desc)
    found: List[str] = []

    # 1. Explicit choice / grant clauses: "trained in ...", "expert in ...", "Choose <Skill> or <Skill>"
    patterns = [
        r"(?:become|are)\s+(?:trained|an\s+expert)\s+in\s+(?:your\s+choice\s+of\s+|either\s+)?([^.;]+)",
        r"choose\s+([A-Za-z]+(?:\s*,\s*[A-Za-z]+)*(?:\s*,?\s*or\s+[A-Za-z]+)+)\s+and\s+become\s+trained",
    ]
    for pat in patterns:
        for m in re.finditer(pat, desc, flags=re.IGNORECASE):
            clause = m.group(1)
            # Stop before secondary clauses like "if you were already" or "and you gain"
            clause = re.split(r"(?:if\s+you|and\s+you|class\s+dc|armor|weapons|unarmed|lore)", clause, maxsplit=1, flags=re.IGNORECASE)[0]
            for sk in _CANONICAL_SKILLS:
                if re.search(rf"{re.escape(sk)}", clause, flags=re.IGNORECASE) and sk not in found:
                    found.append(sk)

    # 2. Fallback: "trained in a skill of your choice" with no restricted list
    if not found and re.search(r"trained\s+in\s+(?:a|one)\s+skill\s+of\s+your\s+choice", desc, flags=re.IGNORECASE):
        found = list(_CANONICAL_SKILLS)

    return found


def _extract_granted_action_from_dedication(ded: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    ded_name = (ded.get("name") or "").strip()
    ded_key = ded_name.lower()
    if ded_key in _CURATED_DEDICATION_GRANTED_ACTIONS:
        return _CURATED_DEDICATION_GRANTED_ACTIONS[ded_key]

    desc = _clean_foundry_markup(ded.get("description") or "")
    # Match "You gain the <Name> action / reaction / free action / class feature / activity"
    m = re.search(
        r"You\s+gain\s+the\s+([A-Z][A-Za-z0-9' -]{2,45}?)\s+(action|reaction|free\s+action|class\s+feature|activity)",
        desc,
    )
    if not m:
        return None

    act_name = m.group(1).strip()
    kind = m.group(2).strip().lower()
    if act_name.lower() in {"cast a spell", "familiar", "animal companion"}:
        return None

    action_cost: Optional[int] = None
    if kind == "action":
        action_cost = 1
    elif kind == "free action":
        action_cost = 0

    slug = re.sub(r"[^a-z0-9]+", "-", act_name.lower()).strip("-")
    arch_label = ded_name.replace(" Dedication", "").strip()
    return {
        "id": f"feat-archetype-{slug}",
        "name": act_name,
        "category": f"Archetype Feature ({arch_label})" if kind == "class feature" else f"Archetype Action ({arch_label})",
        "action_cost": action_cost,
        "traits": ["archetype", arch_label.lower()],
        "description": f"Granted by {ded_name}: {desc}",
    }


def _build_catalog_dedication_tables() -> tuple[Dict[str, List[str]], Dict[str, Dict[str, Any]]]:
    skill_map: Dict[str, List[str]] = {k: list(v) for k, v in _CURATED_DEDICATION_SKILL_CHOICES.items()}
    action_map: Dict[str, Dict[str, Any]] = dict(_CURATED_DEDICATION_GRANTED_ACTIONS)

    for rec in _load_all_dedication_records():
        key = (rec.get("name") or "").strip().lower()
        if not key:
            continue
        if key not in skill_map:
            extracted_skills = _extract_skills_from_dedication_desc(rec.get("description") or "")
            if extracted_skills:
                skill_map[key] = extracted_skills
        if key not in action_map:
            extracted_action = _extract_granted_action_from_dedication(rec)
            if extracted_action:
                action_map[key] = extracted_action

    return skill_map, action_map


DEDICATION_SKILL_CHOICES, DEDICATION_GRANTED_ACTIONS = _build_catalog_dedication_tables()

RITUAL_POOL_BY_RANK: Dict[int, List[str]] = {
    1: [
        "Animate Object (Rank 1, Uncommon)",
        "Shrink Item (Rank 1, Uncommon)",
        "Ward Domain (Rank 1, Uncommon)",
    ],
    2: [
        "Communicate (Rank 2, Uncommon)",
        "Consecrate Site (Rank 2, Uncommon)",
        "Prying Eye (Rank 2, Uncommon)",
    ],
    3: [
        "Create Undead (Rank 3, Uncommon)",
        "Geas (Rank 3, Uncommon)",
        "Plant Growth (Rank 3, Uncommon)",
    ],
    4: [
        "Call Spirit (Rank 4, Uncommon)",
        "Planar Binding (Rank 4, Uncommon)",
        "Resurrect (Rank 4, Uncommon)",
    ],
    5: [
        "Control Weather (Rank 5, Uncommon)",
        "Hallow (Rank 5, Uncommon)",
        "Synchronize (Rank 5, Uncommon)",
    ],
}


def get_dedication_granted_action_spec(dedication_name: str) -> Optional[Dict[str, Any]]:
    key = (dedication_name or "").strip().lower()
    if key in DEDICATION_GRANTED_ACTIONS:
        return DEDICATION_GRANTED_ACTIONS[key]
    for k, spec in DEDICATION_GRANTED_ACTIONS.items():
        if k in key:
            return spec
    return None




def _load_all_feats_catalog() -> List[Dict[str, Any]]:
    feats_path = Path(__file__).resolve().parents[2] / "data" / "feats.json"
    if not feats_path.exists():
        return []
    try:
        data = json.loads(feats_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _find_dedication_record_by_name(dedication_name: str) -> Optional[Dict[str, Any]]:
    target = (dedication_name or "").strip().lower()
    if not target:
        return None
    records = _load_all_dedication_records()
    for rec in records:
        if (rec.get("name") or "").strip().lower() == target:
            return rec
    for rec in records:
        rname = (rec.get("name") or "").strip().lower()
        if rname and (rname in target or target in rname):
            return rec
    return None


def get_dedication_granted_skill_feats(dedication_name: str) -> List[Dict[str, Any]]:
    rec = _find_dedication_record_by_name(dedication_name)
    if not rec:
        return []
    raw_desc = rec.get("description") or ""
    if not raw_desc:
        return []

    candidate_names: List[str] = []
    # Match Foundry UUID links pointing to feats (e.g., @UUID[Compendium.pf2e.feats-srd.Item.Courtly Graces])
    for m in re.finditer(r"@UUID\[[^\]]*feats[^\]]*\.Item\.([^\]]+)\]", raw_desc, flags=re.IGNORECASE):
        name = m.group(1).strip()
        if name and name.lower() not in {c.lower() for c in candidate_names}:
            candidate_names.append(name)

    cleaned = _clean_foundry_markup(raw_desc)
    # Match "gain the <Feat Name> skill feat"
    for m in re.finditer(r"gain\s+the\s+([A-Z][A-Za-z0-9\x27 -]{1,50}?)\s+skill\s+feat\b", cleaned):
        name = m.group(1).strip(" ,.")
        if name and name.lower() not in {c.lower() for c in candidate_names}:
            candidate_names.append(name)

    # Match "skill feats <Name 1> and <Name 2>"
    for m in re.finditer(
        r"skill\s+feats?\s+([A-Z][A-Za-z0-9\x27 -]{1,40}?(?:\s*,\s*[A-Z][A-Za-z0-9\x27 -]{1,40}?)*(?:\s*,?\s+(?:and|or)\s+[A-Z][A-Za-z0-9\x27 -]{1,40}?))(?=\s*[.,;]|$)",
        cleaned,
    ):
        block = m.group(1)
        parts = re.split(r"\s*,\s*|\s+(?:and|or)\s+", block)
        for part in parts:
            name = part.strip(" ,.")
            if name and name.lower() not in {c.lower() for c in candidate_names}:
                candidate_names.append(name)

    if not candidate_names:
        return []

    all_feats = _load_all_feats_catalog()
    by_lower: Dict[str, List[Dict[str, Any]]] = {}
    for f in all_feats:
        fname = (f.get("name") or "").strip()
        if fname:
            by_lower.setdefault(fname.lower(), []).append(f)

    ded_label = (rec.get("name") or dedication_name).replace(" Dedication", "").strip()
    granted: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()

    for cname in candidate_names:
        matches = by_lower.get(cname.lower(), [])
        if not matches:
            continue
        # Prefer skill feats when multiple feats share a name
        matches_sorted = sorted(
            matches,
            key=lambda item: (
                0 if ("skill" in str(item.get("category") or "").lower() or "skill" in [str(t).lower() for t in (item.get("traits") or [])]) else 1,
                int(item.get("level") or 99),
            ),
        )
        chosen = matches_sorted[0]
        cat_l = str(chosen.get("category") or "").lower()
        traits_l = [str(t).lower() for t in (chosen.get("traits") or [])]
        if "skill" not in cat_l and "skill" not in traits_l:
            continue
        fid = str(chosen.get("id") or f"feat-skill-{re.sub(r"[^a-z0-9]+", "-", chosen["name"].lower()).strip("-")}")
        if fid in seen_ids:
            continue
        seen_ids.add(fid)
        desc_text = str(chosen.get("description") or "").strip()
        granted.append({
            "id": fid,
            "name": chosen["name"],
            "category": "Skill",
            "action_cost": chosen.get("action_cost"),
            "traits": list(chosen.get("traits") or []),
            "description": f"Granted by {rec.get("name") or dedication_name} ({ded_label}): {desc_text}" if desc_text else f"Granted by {rec.get("name") or dedication_name}.",
        })

    return granted


def resolve_dedication_skill_training(
    dedication_name: str,
    cur_skills: Dict[str, int],
    fallback_skills: Optional[List[str]] = None,
) -> Optional[str]:
    key = (dedication_name or "").strip().lower()
    pool: Optional[List[str]] = None
    for k, skills in DEDICATION_SKILL_CHOICES.items():
        if k == key or k in key:
            pool = skills
            break
    if not pool:
        return None

    for sk in pool:
        if cur_skills.get(sk, 0) == 0:
            cur_skills[sk] = 2
            return sk

    for sk in (fallback_skills or []):
        if cur_skills.get(sk, 0) == 0:
            cur_skills[sk] = 2
            return sk

    first_sk = pool[0]
    if cur_skills.get(first_sk, 0) < 2:
        cur_skills[first_sk] = 2
    return first_sk


def format_ritualist_selection(char_level: int) -> str:
    max_rank = max(1, min(5, int(char_level) // 2))
    count = 2 + sum(1 for lvl_mark in (8, 12, 16, 20) if int(char_level) >= lvl_mark)
    candidates: List[str] = []
    for r in range(max_rank, 0, -1):
        candidates.extend(RITUAL_POOL_BY_RANK.get(r, []))
    if not candidates:
        candidates = RITUAL_POOL_BY_RANK[1]
    picked = candidates[:count]
    return f"Chosen Rituals (Rank <= {max_rank}): " + ", ".join(picked) + "."
