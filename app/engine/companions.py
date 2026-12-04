import random
import re
from typing import Dict, Any, List, Optional
from app.engine.models import AnimalCompanionData, Strike, FeatSummary

COMPANION_NAMES = [
    "Fang", "Shadow", "Ghost", "Bruno", "Copper", "Grizz",
    "Storm", "Zephyr", "Rowan", "Onyx", "Talon", "Bramble",
    "Pip", "Squeak", "Barnaby", "Cinder", "Feather", "Pebble"
]

COMPANION_SPECIES: Dict[str, Dict[str, Any]] = {
    # --- SMALL / FAMILIAR & BIRDS ---
    "mouse": {
        "species": "Mouse / Rodent",
        "young_size": "Tiny",
        "mature_size": "Small",
        "speed": "25 ft, burrow 10 ft",
        "base_hp": 4,
        "con_mod": 1,
        "str_mod": 0,
        "dex_mod": 3,
        "wis_mod": 2,
        "strikes": [
            {"name": "Jaws", "dice": "1d4", "type": "Piercing", "traits": ["Finesse", "Agile", "Unarmed"], "finesse": True}
        ],
        "support_benefit": "Your mouse scurries through distractions. Enemies adjacent to your mouse are off-guard against your attacks.",
        "advanced_maneuver": "Squeeze By: The mouse can move through enemy spaces effortlessly."
    },
    "bat": {
        "species": "Giant Bat",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "20 ft, fly 40 ft",
        "base_hp": 4,
        "con_mod": 1,
        "str_mod": 1,
        "dex_mod": 3,
        "wis_mod": 2,
        "strikes": [
            {"name": "Jaws", "dice": "1d6", "type": "Piercing", "traits": ["Finesse", "Unarmed"], "finesse": True}
        ],
        "support_benefit": "Your bat emits disorienting screeches. Targets you hit within your bat's reach are dazzled until the start of your next turn.",
        "advanced_maneuver": "Echolocating Swoop: The bat ignores concealment against targets it targets."
    },
    "owl": {
        "species": "Owl",
        "young_size": "Tiny",
        "mature_size": "Small",
        "speed": "10 ft, fly 50 ft",
        "base_hp": 4,
        "con_mod": 1,
        "str_mod": 1,
        "dex_mod": 3,
        "wis_mod": 3,
        "strikes": [
            {"name": "Talons", "dice": "1d6", "type": "Slashing", "traits": ["Finesse", "Unarmed", "Silent"], "finesse": True}
        ],
        "support_benefit": "Your owl spots weak points from above. Your ranged or melee strikes against targets illuminated or observed by your owl ignore circumstance bonuses to AC from cover.",
        "advanced_maneuver": "Silent Strike: The owl Strikes from stealth without revealing its position."
    },
    "dog": {
        "species": "Hound / Dog",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "40 ft",
        "base_hp": 6,
        "con_mod": 2,
        "str_mod": 2,
        "dex_mod": 2,
        "wis_mod": 2,
        "strikes": [
            {"name": "Jaws", "dice": "1d8", "type": "Piercing", "traits": ["Trip", "Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your hound corners your quarry. Whenever you hit a creature in your dog's reach, the target cannot take reactions until the start of your next turn.",
        "advanced_maneuver": "Guard Dog: Intercepts attacks directed at adjacent allies."
    },
    "flamingo": {
        "species": "Flamingo",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "30 ft, fly 30 ft, swim 20 ft",
        "base_hp": 4,
        "con_mod": 1,
        "str_mod": 1,
        "dex_mod": 3,
        "wis_mod": 2,
        "strikes": [
            {"name": "Beak", "dice": "1d6", "type": "Piercing", "traits": ["Finesse", "Reach 10 ft", "Unarmed"], "finesse": True}
        ],
        "support_benefit": "Your flamingo disorients foes with elegant defensive wading. Enemies within your flamingo's reach take a -1 circumstance penalty to Reflex saves.",
        "advanced_maneuver": "Wading Kick: A sweeping kick that pushes an enemy 5 feet."
    },

    # --- CORE CLASSICS ---
    "wolf": {
        "species": "Wolf",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "40 ft",
        "base_hp": 6,
        "con_mod": 2,
        "str_mod": 2,
        "dex_mod": 3,
        "wis_mod": 1,
        "strikes": [
            {"name": "Jaws", "dice": "1d8", "type": "Piercing", "traits": ["Trip", "Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your wolf tears at your foe's tendons. If you hit a creature in the wolf's reach, that creature is off-guard against your attacks until the start of your next turn.",
        "advanced_maneuver": "Knockdown: When the wolf hits with a Jaws strike, it attempts an Athletics check to Trip the target without triggering reactions."
    },
    "bear": {
        "species": "Bear",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "35 ft",
        "base_hp": 8,
        "con_mod": 2,
        "str_mod": 3,
        "dex_mod": 2,
        "wis_mod": 1,
        "strikes": [
            {"name": "Jaws", "dice": "1d8", "type": "Piercing", "traits": ["Unarmed"], "finesse": False},
            {"name": "Claw", "dice": "1d6", "type": "Slashing", "traits": ["Agile", "Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your bear mauls your enemies. Whenever you hit a creature in your bear's reach, the bear deals 1d8 slashing damage to that creature.",
        "advanced_maneuver": "Bear Hug: If the bear hits with two consecutive claw strikes, it grabs the target automatically."
    },
    "cat": {
        "species": "Big Cat (Leopard / Tiger)",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "40 ft",
        "base_hp": 6,
        "con_mod": 1,
        "str_mod": 2,
        "dex_mod": 3,
        "wis_mod": 1,
        "strikes": [
            {"name": "Jaws", "dice": "1d6", "type": "Piercing", "traits": ["Finesse", "Unarmed"], "finesse": True},
            {"name": "Claw", "dice": "1d4", "type": "Slashing", "traits": ["Agile", "Finesse", "Unarmed"], "finesse": True}
        ],
        "support_benefit": "Your cat stalks with lethal focus. If you hit a creature within the cat's reach, that target is off-guard against your companion's attacks.",
        "advanced_maneuver": "Pounce: The cat Strides and then makes a Strike; if it was hidden, it deals an extra 1d6 precision damage."
    },
    "badger": {
        "species": "Badger",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "25 ft, burrow 10 ft",
        "base_hp": 8,
        "con_mod": 2,
        "str_mod": 2,
        "dex_mod": 2,
        "wis_mod": 2,
        "strikes": [
            {"name": "Bite", "dice": "1d8", "type": "Piercing", "traits": ["Unarmed"], "finesse": False},
            {"name": "Claw", "dice": "1d6", "type": "Slashing", "traits": ["Agile", "Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your badger snarls viciously. Enemies within the badger's reach take a -1 circumstance penalty to attack rolls.",
        "advanced_maneuver": "Badger Rage: The badger gains temporary HP and a status bonus to melee damage rolls."
    },
    "horse": {
        "species": "Horse (Mount)",
        "young_size": "Large",
        "mature_size": "Large",
        "speed": "50 ft",
        "base_hp": 8,
        "con_mod": 2,
        "str_mod": 3,
        "dex_mod": 2,
        "wis_mod": 1,
        "strikes": [
            {"name": "Hoof", "dice": "1d8", "type": "Bludgeoning", "traits": ["Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your horse carries you swiftly into battle. You gain a +5-foot status bonus to your Speed when you Stride closer to an enemy your horse is adjacent to.",
        "advanced_maneuver": "Gallop: The horse Strides twice."
    },
    
    # --- DINOSAURS & REPTILES ---
    "deinonychus": {
        "species": "Deinonychus",
        "young_size": "Medium",
        "mature_size": "Medium",
        "speed": "40 ft",
        "base_hp": 6,
        "con_mod": 2,
        "str_mod": 3,
        "dex_mod": 3,
        "wis_mod": 1,
        "strikes": [
            {"name": "Talon", "dice": "1d8", "type": "Slashing", "traits": ["Finesse", "Unarmed"], "finesse": True},
            {"name": "Jaws", "dice": "1d6", "type": "Piercing", "traits": ["Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your deinonychus leaps on foes. Your Strikes against a creature flanked by you and your deinonychus deal 2 additional precision damage.",
        "advanced_maneuver": "Dino Leap: The deinonychus Leaps up to twice its normal distance."
    },
    "crocodile": {
        "species": "Crocodile",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "25 ft, swim 25 ft",
        "base_hp": 8,
        "con_mod": 3,
        "str_mod": 3,
        "dex_mod": 2,
        "wis_mod": 1,
        "strikes": [
            {"name": "Jaws", "dice": "1d8", "type": "Piercing", "traits": ["Grab", "Unarmed"], "finesse": False},
            {"name": "Tail", "dice": "1d6", "type": "Bludgeoning", "traits": ["Agile", "Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your crocodile clamps down. If the crocodile has a creature grabbed, your attacks against that creature ignore circumstance bonuses to AC from shields or cover.",
        "advanced_maneuver": "Death Roll: The crocodile rolls with a grabbed target, dealing automatic bite damage and knocking it prone."
    },

    # --- INSECTS & ARTHROPODS ---
    "beetle": {
        "species": "Stag Beetle",
        "young_size": "Medium",
        "mature_size": "Large",
        "speed": "25 ft, burrow 10 ft",
        "base_hp": 10,
        "con_mod": 3,
        "str_mod": 4,
        "dex_mod": 1,
        "wis_mod": 1,
        "strikes": [
            {"name": "Mandible", "dice": "1d10", "type": "Piercing", "traits": ["Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your beetle locks its mandibles as a bulwark. Your attacks gain the Grapple trait when targeting creatures adjacent to your beetle.",
        "advanced_maneuver": "Carapace Wall: The beetle tucks in, granting cover to adjacent allies."
    },
    "spider": {
        "species": "Giant Spider",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "30 ft, climb 30 ft",
        "base_hp": 6,
        "con_mod": 2,
        "str_mod": 2,
        "dex_mod": 3,
        "wis_mod": 2,
        "strikes": [
            {"name": "Fangs", "dice": "1d6", "type": "Piercing", "traits": ["Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your spider webs the area. Enemies damaged by your strikes take a -10-foot status penalty to Speed until they break free.",
        "advanced_maneuver": "Web Trap: The spider spins a web wall across a 10-foot square."
    },

    # --- AQUATIC ---
    "shark": {
        "species": "Shark",
        "young_size": "Medium",
        "mature_size": "Large",
        "speed": "swim 45 ft",
        "base_hp": 8,
        "con_mod": 2,
        "str_mod": 3,
        "dex_mod": 3,
        "wis_mod": 1,
        "strikes": [
            {"name": "Jaws", "dice": "1d10", "type": "Piercing", "traits": ["Unarmed"], "finesse": False}
        ],
        "support_benefit": "Your shark senses blood in the water. Your attacks against bleeding or off-guard targets in water deal 2 additional damage.",
        "advanced_maneuver": "Feeding Frenzy: The shark makes consecutive attacks against targets in water with reduced multiple attack penalties."
    },
    "octopus": {
        "species": "Octopus",
        "young_size": "Small",
        "mature_size": "Medium",
        "speed": "swim 40 ft",
        "base_hp": 6,
        "con_mod": 2,
        "str_mod": 2,
        "dex_mod": 3,
        "wis_mod": 2,
        "strikes": [
            {"name": "Tentacle", "dice": "1d6", "type": "Bludgeoning", "traits": ["Agile", "Grab", "Unarmed"], "finesse": True}
        ],
        "support_benefit": "Your octopus releases a cloud of ink. Adjacent enemies are concealed from your attacks, but you can see through the ink.",
        "advanced_maneuver": "Ink Jet: The octopus squirts ink and rushes away safely."
    }
}

def _pick_contextual_species(
    cls_lower: str,
    ancestry_name: str = "",
    heritage_name: str = "",
    background_name: str = "",
    subclass_name: str = "",
    feat_names: Optional[List[str]] = None,
) -> str:
    """Select a thematic PF2e animal companion species based on character context."""
    if cls_lower == "champion":
        return "horse"

    context_blob = " ".join([
        cls_lower,
        ancestry_name or "",
        heritage_name or "",
        background_name or "",
        subclass_name or "",
        " ".join(feat_names or []),
    ]).lower()

    wants_water = any(
        tok in context_blob
        for tok in ("aquatic", "marine", "ocean", "sea", "tide", "swim", "water", "wave", "coast", "sailor", "pirate", "azarketi", "athamaru")
    )
    has_fire_theme = any(
        tok in context_blob
        for tok in ("ifrit", "efreet", "fire", "flame", "ember", "cinder", "magma", "ash", "forge", "volcan", "heat", "scorch")
    )
    wants_mount = any(
        tok in context_blob
        for tok in ("ride", "cavalier", "mount", "joust", "outrider", "steed")
    )
    wants_stealth_scout = any(
        tok in context_blob
        for tok in ("stealth", "scout", "scouting", "sneak", "ambush", "hunter", "tracker", "investigator", "detective")
    )

    weights: Dict[str, float] = {}
    for k, cfg_item in ANIMAL_COMPANIONS.items():
        text_profile = " ".join([
            str(cfg_item.get("species") or ""),
            str(cfg_item.get("young_size") or ""),
            str(cfg_item.get("mature_size") or ""),
            str(cfg_item.get("speed") or ""),
            str(cfg_item.get("support_benefit") or ""),
            str(cfg_item.get("advanced_maneuver") or ""),
            " ".join(
                str(t)
                for s in (cfg_item.get("strikes") or [])
                for t in (s.get("traits") or [])
            ),
        ]).lower()

        is_aquatic_entry = (
            "swim" in text_profile
            or any(w in text_profile for w in ("water", "ink", "blood in the water", "tide", "ocean", "marine"))
        )
        is_mount_capable = (
            str(cfg_item.get("mature_size") or "").lower() in ("large", "huge")
            and any(w in text_profile for w in ("mount", "stride", "speed", "charge", "gallop", "rush"))
        )
        has_agile_or_stealth = "agile" in text_profile or "finesse" in text_profile or "conceal" in text_profile

        score = 1.5
        if is_aquatic_entry:
            if wants_water:
                score += 6.0
            elif has_fire_theme:
                score = 0.0
            else:
                score = 0.15
        elif wants_water:
            score *= 0.5

        if wants_mount and is_mount_capable:
            score += 6.0
        if wants_stealth_scout and has_agile_or_stealth:
            score += 2.5
        if has_fire_theme and not is_aquatic_entry and any(w in text_profile for w in ("grab", "jaws", "claw", "gore", "stride")):
            score += 1.0

        weights[k] = max(0.0, score)

    keys = list(weights.keys())
    total_w = sum(weights[k] for k in keys)
    if total_w <= 0:
        fallback_keys = [k for k in keys if "swim" not in str(ANIMAL_COMPANIONS[k].get("speed") or "").lower()] or keys
        return random.choice(fallback_keys)
    return random.choices(keys, weights=[weights[k] for k in keys], k=1)[0]


def resolve_companion(
    class_name: str,
    feats: List[FeatSummary],
    archetype: Optional[str],
    level: int = 1,
    force_qualify: bool = False,
    concept_text: Optional[str] = None,
    ancestry_name: str = "",
    heritage_name: str = "",
    background_name: str = "",
    subclass_name: str = "",
) -> Optional[AnimalCompanionData]:
    cls_lower = class_name.lower()
    feat_names = [(f.lower() if isinstance(f, str) else getattr(f, 'name', '').lower()) for f in (feats or [])]
    has_companion_feat = any("animal companion" in fn or "beastmaster" in fn for fn in feat_names)
    is_beastmaster = archetype and "beastmaster" in archetype.lower()
    
    has_concept_companion = bool(concept_text and any(w in concept_text.lower() for w in ("companion", "pet", "mouse", "moose", "wolf", "bear")))
    should_qualify = force_qualify or has_companion_feat or is_beastmaster or has_concept_companion or cls_lower in ("ranger", "champion") or (cls_lower == "druid" and ("order: animal" in " ".join(feat_names) or has_concept_companion))

    if not should_qualify:
        return None

    matched_species_key = None
    search_corpus = f"{concept_text or ''} {' '.join(feat_names)}".lower()
    
    # Direct safety net: if 'mouse' is typed anywhere, lock it in immediately
    if "mouse" in search_corpus:
        matched_species_key = "mouse"
    else:
        sorted_keys = sorted(COMPANION_SPECIES.keys(), key=len, reverse=True)
        for key in sorted_keys:
            if re.search(rf"\b{key}\b", search_corpus):
                matched_species_key = key
                break

    if matched_species_key and matched_species_key in COMPANION_SPECIES:
        cfg = COMPANION_SPECIES[matched_species_key]
    else:
        # Dynamic fallback for any other animal name typed in
        custom_animal_name = "Beast"
        if concept_text:
            if "mouse" in concept_text.lower():
                custom_animal_name = "Mouse"
            else:
                words = concept_text.split()
                # Structural extraction without word lists: look specifically for a noun right
                # before "companion"/"mount" or right after "pet"/"companion", and reject anything
                # that is part of a known build term or immediately precedes rule/section nouns.
                known_terms = {
                    t.strip().lower()
                    for t in [
                        ancestry_name or "",
                        heritage_name or "",
                        background_name or "",
                        subclass_name or "",
                        class_name or "",
                        archetype or "",
                    ] + list(feat_names or [])
                    if t
                }
                role_following_nouns = {
                    "background", "order", "deity", "domain", "feat", "feats",
                    "feature", "features", "class", "ancestry", "heritage", "skill",
                    "skills", "lore", "spell", "spells", "pack", "potion", "elixir",
                }
                patterns = [
                    r"\b([a-z][a-z\-]*)\s+(?:animal\s+)?companion\b",
                    r"\b([a-z][a-z\-]*)\s+mount\b",
                    r"\b(?:pet|mount|animal\s+companion)\s+(?:named\s+[a-z0-9'\-]+\s+)?(?:a|an|the)?\s*([a-z][a-z\-]*)\b",
                ]
                for pat in patterns:
                    m = re.search(pat, concept_text.lower())
                    if not m:
                        continue
                    cand = m.group(1).strip(".,!?:;-")
                    if not cand or len(cand) < 3 or cand in known_terms:
                        continue
                    after_match = concept_text.lower()[m.end():].lstrip()
                    next_word = re.match(r"^([a-z]+)", after_match)
                    if next_word and next_word.group(1) in role_following_nouns:
                        continue
                    custom_animal_name = cand
                    break

        if custom_animal_name.lower() == "beast":
            picked_key = _pick_contextual_species(
                cls_lower=cls_lower,
                ancestry_name=ancestry_name,
                heritage_name=heritage_name,
                background_name=background_name,
                subclass_name=subclass_name,
                feat_names=feat_names,
            )
            cfg = COMPANION_SPECIES[picked_key]
        else:
            cfg = {
                "species": custom_animal_name.capitalize(),
                "young_size": "Small",
                "mature_size": "Medium",
                "speed": "30 ft",
                "base_hp": 6,
                "con_mod": 2,
                "str_mod": 2,
                "dex_mod": 2,
                "wis_mod": 1,
                "strikes": [
                    {"name": "Natural Attack", "dice": "1d6", "type": "Piercing", "traits": ["Unarmed"], "finesse": False}
                ],
                "support_benefit": f"Your {custom_animal_name.lower()} harries and distracts your foes, granting you an opening. Enemies in its reach are off-guard to your strikes.",
                "advanced_maneuver": f"Feral Surge: The {custom_animal_name.lower()} unleashes a coordinated assault."
            }

    is_mature = level >= 4 or any("mature" in fn for fn in feat_names)
    is_specialized = level >= 8
    stage = "Specialized" if is_specialized else ("Mature" if is_mature else "Young")
    size = cfg["mature_size"] if is_mature else cfg["young_size"]

    adv_rank_bonus = 2 if level >= 14 else (1 if level >= 8 else 0)
    prof_bonus = 2 + level + adv_rank_bonus
    stat_boosts = (1 if is_mature else 0) + (1 if level >= 8 else 0) + (1 if level >= 14 else 0) + (1 if level >= 18 else 0)
    con_mod = cfg["con_mod"] + stat_boosts
    str_mod = cfg["str_mod"] + stat_boosts
    dex_mod = cfg["dex_mod"] + stat_boosts
    wis_mod = cfg["wis_mod"] + stat_boosts

    hp = cfg["base_hp"] + (level * (6 + con_mod)) + (10 if is_mature else 0)
    ac = 10 + dex_mod + prof_bonus + (1 if is_mature else 0)

    fort_save = prof_bonus + con_mod + (1 if is_mature else 0)
    ref_save = prof_bonus + dex_mod + (1 if is_mature else 0)
    will_save = prof_bonus + wis_mod + (1 if is_mature else 0)
    perception = prof_bonus + wis_mod

    striking_dice = 3 if level >= 15 else (2 if level >= 8 else 1)
    companion_strikes: List[Strike] = []
    for st in cfg["strikes"]:
        is_fin = st.get("finesse", False)
        atk_mod = max(str_mod, dex_mod) if is_fin else str_mod
        atk_bonus = prof_bonus + atk_mod

        die_face = st["dice"].split("d", 1)[1] if "d" in st["dice"] else "6"
        dmg_bonus = str_mod + (2 if is_mature else 0) + (2 if is_specialized else 0)
        dmg_str = f"{striking_dice}d{die_face}+{dmg_bonus}" if dmg_bonus > 0 else f"{striking_dice}d{die_face}"

        is_agile = "Agile" in st.get("traits", [])
        map_second = atk_bonus - (4 if is_agile else 5)
        map_third = atk_bonus - (8 if is_agile else 10)

        companion_strikes.append(Strike(
            name=st["name"],
            attack_bonus=atk_bonus,
            map_second=map_second,
            map_third=map_third,
            damage_dice=dmg_str,
            damage_type=st["type"],
            traits=st.get("traits", [])
        ))

    c_name = random.choice(COMPANION_NAMES)

    companion_attrs = {
        "STR": str_mod,
        "DEX": dex_mod,
        "CON": con_mod,
        "INT": -4,
        "WIS": wis_mod,
        "CHA": -4
    }
    companion_skills = {
        "Athletics": prof_bonus + str_mod,
        "Acrobatics": prof_bonus + dex_mod,
        "Stealth": prof_bonus + dex_mod,
        "Survival": prof_bonus + wis_mod
    }

    comp_traits = ["Animal", "Minion"]
    if is_mature:
        comp_traits.append("Mature")

    return AnimalCompanionData(
        name=f"{c_name} ({cfg['species']})",
        creature_type=cfg['species'],
        sub_type="Animal Companion",  
        primary_ability=cfg.get("support_benefit", ""),
        secondary_ability=cfg.get("advanced_maneuver") if is_mature else None,
        stage=stage,
        size=size,
        speed=cfg["speed"],
        ac=ac,
        hp=hp,
        fortitude=fort_save,
        reflex=ref_save,
        will=will_save,
        perception=perception,
        strikes=companion_strikes,
        traits=comp_traits,
        senses="Low-Light Vision, Scent (Imprecise) 30 ft",
        attributes=companion_attrs,
        skills=companion_skills,
        languages=[],
        support_benefit=cfg["support_benefit"],
        advanced_maneuver=cfg.get("advanced_maneuver") if is_mature else None
    )

ANIMAL_COMPANIONS = COMPANION_SPECIES
