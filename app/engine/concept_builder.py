from pathlib import Path
import os
import re
from app.engine.heritages import VERSATILE_HERITAGES
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

try:
    from google import genai
    from google.genai import types
except Exception:
    genai = None
    types = None

try:
    from app.engine.archetypes import ARCHETYPE_DATA
except Exception:
    ARCHETYPE_DATA = {}

try:
    from app.engine.spells import SPELL_CATALOG
except Exception:
    SPELL_CATALOG = {}


NATIVE_COMPANION_CLASSES = {"summoner", "witch", "ranger", "druid", "champion", "inventor"}
COMPANION_ARCHETYPES = {
    "beastmaster",
    "familiar master",
    "clockwork reanimator",
    "cavalier",
    "mammoth lord",
    "undead master",
}

SKILL_NAMES = [
    "acrobatics", "arcana", "athletics", "crafting", "deception",
    "diplomacy", "intimidation", "medicine", "nature", "occultism",
    "performance", "religion", "society", "stealth", "survival", "thievery",
]

# --- Druid order detection (deterministic, does not depend on Gemini) ---
DRUID_ORDERS = ("leaf", "animal", "flame", "stone", "storm", "wave", "wild", "untamed")

# subclasses.py uses "<Name> Order" (e.g., "Leaf Order", "Animal Order")
DRUID_ORDER_SUFFIX = " Order"


def detect_druid_order(text_lower: str) -> Optional[str]:
    # Strip parentheticals like "(picking a second druidic order like Animal Order...)" first
    primary_text = re.sub(r"\([^)]*\)", " ", text_lower)
    for scope in (primary_text, text_lower):
        earliest_match: Optional[Tuple[int, str]] = None
        for o in DRUID_ORDERS:
            m = re.search(rf"\b{o}\s+order\b|\border\s+of\s+(?:the\s+)?{o}\b|\b{o}\s+druid\b", scope)
            if m and (earliest_match is None or m.start() < earliest_match[0]):
                earliest_match = (m.start(), o.capitalize() + DRUID_ORDER_SUFFIX)
        if earliest_match:
            return earliest_match[1]
    return None


_ASSET_ITEM_LEVELS: Dict[str, int] = {'accolade robe': 10, 'accolade-robe': 10, 'accompaniment cloak': 11, 'aeon armor': 2, 'aeon-armor': 2, 'aerial cloak': 3, 'angelic opera cloak': 19, 'anima robe': 15, 'armored cloak': 1, 'armorskin robes of air': 9, 'armorskin robes of fire': 9, 'armorskin robes of water': 9, 'aurochs hide armor': 10, 'bastion plate': 2, "berserker's cloak": 12, 'bismuth armor': 13, 'black hole armor': 16, 'bloodline robe': 12, 'breastplate (shoddy)': 1, 'shoddy breastplate': 1, 'breastplate of the mountain': 20, 'broken-armor': 1, 'broken armor': 1, 'buckle armor': 3, 'buckle-armor': 3, "bulky robes (functions as explorer's clothing)": 1, 'bulky robes': 1, 'ceramic plate': 1, 'chain mail (broken)': 1, 'broken chain mail': 1, "chain mail with nin's (dark vampire god) sigil": 12, "chain mail with nin's sigil": 12, 'chain mail with palace insignia': 4}
@dataclass


class LevelRequirement:
    reason: str
    min_level: int


@dataclass
class BuildSpec:
    raw_text: str
    char_name: Optional[str] = None
    ancestry: Optional[str] = None
    heritage: Optional[str] = None
    background: Optional[str] = None
    character_class: Optional[str] = None
    subclass: Optional[str] = None
    archetype: Optional[str] = None
    explicit_level: Optional[int] = None
    requested_feats: List[str] = field(default_factory=list)
    requested_spells: List[str] = field(default_factory=list)
    requested_skills: Dict[str, str] = field(default_factory=dict)  # skill -> rank ("T","E","M","L")
    wants_companion: bool = False
    companion_kind: Optional[str] = None
    companion_species: Optional[str] = None
    companion_name: Optional[str] = None
    wants_secondary_pet: bool = False
    preferred_attribute: Optional[str] = None
    requested_weapons: List[str] = field(default_factory=list)
    requested_weapon_runes: Dict[str, List[str]] = field(default_factory=dict)
    strict_only_weapon: bool = False
    wants_shield: Optional[bool] = None
    shield_kind: Optional[str] = None
    requested_armor: Optional[str] = None
    deity: Optional[str] = None
    domain: Optional[str] = None
    requirements: List[LevelRequirement] = field(default_factory=list)


ConceptSpec = BuildSpec


_ATTR_HINT_PATTERNS = [
    (["strong", "mighty", "muscular", "brawny", "heavy"], "str"),
    (["agile", "nimble", "quick", "swift", "acrobatic", "stealthy"], "dex"),
    (["tough", "sturdy", "hardy", "resilient", "rugged"], "con"),
    (["smart", "clever", "scholarly", "brilliant", "arcane"], "int"),
    (["wise", "perceptive", "insightful", "intuitive"], "wis"),
    (["charismatic", "charming", "persuasive", "inspiring"], "cha"),
]

_WEAPON_INTENT_KEYWORDS = [
    ("glaive", "Glaive"),
    ("laive", "Glaive"),
    ("greatsword", "Greatsword"),
    ("great sword", "Greatsword"),
    ("bastard sword", "Bastard Sword"),
    ("shortsword", "Shortsword"),
    ("longsword", "Longsword"),
    ("sword", "Longsword"),
    ("rapier", "Rapier"),
    ("greataxe", "Greataxe"),
    ("great axe", "Greataxe"),
    ("battle axe", "Battleaxe"),
    ("battleaxe", "Battleaxe"),
    ("axe", "Battleaxe"),
    ("giant hammer", "Maul"),
    ("great hammer", "Maul"),
    ("huge hammer", "Maul"),
    ("massive hammer", "Maul"),
    ("maul", "Maul"),
    ("warhammer", "Warhammer"),
    ("war hammer", "Warhammer"),
    ("longbow", "Longbow"),
    ("long bow", "Longbow"),
    ("short bow", "Shortbow"),
    ("shortbow", "Shortbow"),
    ("bow", "Shortbow"),
    ("dagger", "Dagger"),
    ("spear", "Spear"),
    ("staff", "Staff"),
    ("club", "Club"),
    ("crossbow", "Crossbow"),
]

_ARMOR_INTENT_KEYWORDS = [
    ("full plate", "Full Plate"),
    ("half plate", "Half Plate"),
    ("splint mail", "Splint Mail"),
    ("breastplate", "Breastplate"),
    ("chain mail", "Chain Mail"),
    ("scale mail", "Scale Mail"),
    ("hide armor", "Hide Armor"),
    ("studded leather", "Studded Leather Armor"),
    ("leather armor", "Leather Armor"),
    ("padded armor", "Padded Armor"),
    ("unarmored", "Explorer's Clothing"),
    ("explorer's clothing", "Explorer's Clothing"),
]

_COMPANION_SPECIES_HINTS = [
    (r"\b(?:horseback|warhorse|horse)\b", "Horse"),
    (r"\bwolf\b", "Wolf"),
    (r"\bbear\b", "Bear"),
    (r"\bboar\b", "Boar"),
    (r"\bbadger\b", "Badger"),
    (r"\b(?:hawk|eagle|owl|bird|falcon)\b", "Bird"),
    (r"\b(?:panther|tiger|lion|leopard|cat)\b", "Cat"),
    (r"\bsnake|viper|python\b", "Snake"),
    (r"\bshark\b", "Shark"),
    (r"\bcrocodile|alligator\b", "Crocodile"),
]


class ConceptToSheetBuilder:
    """
    Parses natural-language character concepts (via Gemini + deterministic PF2e
    catalog extraction) and computes the lowest legal PF2e Remaster level that
    satisfies every requirement in the prompt.
    """

    def __init__(self, generator: Any):
        self.generator = generator
        self._build_lookup_indexes()

    def _build_lookup_indexes(self) -> None:
        self.ancestry_map: Dict[str, str] = {}
        raw_anc = self.generator.ancestries
        items_anc = raw_anc.values() if isinstance(raw_anc, dict) else raw_anc
        for a in items_anc:
            name = a["name"] if isinstance(a, dict) else str(a)
            self.ancestry_map[name.lower()] = name

        self.class_map: Dict[str, str] = {}
        raw_cls = self.generator.classes
        items_cls = raw_cls.values() if isinstance(raw_cls, dict) else raw_cls
        for c in items_cls:
            name = c["name"] if isinstance(c, dict) else str(c)
            self.class_map[name.lower()] = name

        self.background_map: Dict[str, str] = {}
        raw_bg = getattr(self.generator, "backgrounds", {}) or {}
        items_bg = raw_bg.values() if isinstance(raw_bg, dict) else raw_bg
        for b in items_bg:
            name = b["name"] if isinstance(b, dict) else str(b)
            self.background_map[name.lower()] = name

        self.archetype_map: Dict[str, str] = {k.lower(): k for k in ARCHETYPE_DATA.keys()}
        for cname in self.class_map.values():
            self.archetype_map.setdefault(cname.lower(), cname)

        # Index feat names -> minimum level
        self.feat_level_map: Dict[str, Tuple[str, int]] = {}
        raw_feats = getattr(self.generator, "feats", {}) or {}
        if isinstance(raw_feats, dict):
            feat_iter = []
            for v in raw_feats.values():
                if isinstance(v, list):
                    feat_iter.extend(v)
                elif isinstance(v, dict):
                    feat_iter.append(v)
        else:
            feat_iter = list(raw_feats)

        for ft in feat_iter:
            if not isinstance(ft, dict):
                continue
            fname = (ft.get("name") or "").strip()
            if not fname:
                continue
            flvl = int(ft.get("level") or ft.get("min_level") or 1)
            key = fname.lower()
            if key not in self.feat_level_map or flvl < self.feat_level_map[key][1]:
                self.feat_level_map[key] = (fname, max(1, flvl))

        # Index all item/weapon/armor/shield/rune levels across generator & data/*.json
        self.item_level_map: Dict[str, Tuple[str, int]] = {}
        raw_eq: List[Any] = []
        for attr_name in ("equipment", "items", "weapons", "armor", "armors", "shields", "runes", "consumables", "gear"):
            val = getattr(self.generator, attr_name, None)
            if isinstance(val, dict):
                for sub in val.values():
                    if isinstance(sub, list):
                        raw_eq.extend(sub)
                    elif isinstance(sub, dict):
                        raw_eq.append(sub)
            elif isinstance(val, list):
                raw_eq.extend(val)

        data_dir = Path(__file__).resolve().parents[2] / "data"
        for json_name in ("equipment.json", "weapons.json", "armor.json", "shields.json", "runes.json", "items.json"):
            jpath = data_dir / json_name
            if jpath.exists():
                try:
                    import json as _json
                    loaded = _json.loads(jpath.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        for sub in loaded.values():
                            if isinstance(sub, list):
                                raw_eq.extend(sub)
                            elif isinstance(sub, dict):
                                raw_eq.append(sub)
                    elif isinstance(loaded, list):
                        raw_eq.extend(loaded)
                except Exception:
                    pass

        for eq_item in raw_eq:
            if not isinstance(eq_item, dict):
                continue
            iname = (eq_item.get("name") or "").strip()
            if not iname:
                continue
            ilvl = eq_item.get("level")
            if ilvl is None:
                ilvl = eq_item.get("min_level", 1)
            try:
                ilvl_int = max(1, min(20, int(ilvl)))
            except (TypeError, ValueError):
                ilvl_int = 1
            key = iname.lower()
            if key not in self.item_level_map or ilvl_int < self.item_level_map[key][1]:
                self.item_level_map[key] = (iname, ilvl_int)

        # Index spell names -> rank
        self.spell_rank_map: Dict[str, Tuple[str, int]] = {}
        for trad_data in SPELL_CATALOG.values():
            if not isinstance(trad_data, dict):
                continue
            for bucket, entries in trad_data.items():
                if not isinstance(entries, list):
                    continue
                default_rank = 0 if "cantrip" in bucket else 1
                m_rank = re.search(r"(\d+)", bucket)
                if m_rank:
                    default_rank = int(m_rank.group(1))
                for sp in entries:
                    if isinstance(sp, dict) and sp.get("name"):
                        sname = sp["name"].strip()
                        srank = int(sp.get("rank", default_rank))
                        self.spell_rank_map[sname.lower()] = (sname, srank)

    def _match_longest_phrase(self, text_lower: str, lookup: Dict[str, str]) -> Optional[str]:
        matches = []
        for k_lower, canonical in lookup.items():
            if len(k_lower) < 3:
                continue
            if re.search(r"\b" + re.escape(k_lower) + r"\b", text_lower):
                matches.append((len(k_lower), canonical))
        if not matches:
            return None
        matches.sort(key=lambda x: x[0], reverse=True)
        return matches[0][1]

    def _parse_with_gemini(self, concept_text: str) -> Dict[str, Any]:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key or genai is None or types is None:
            return {}

        prompt = f"""
Extract Pathfinder 2e Remastered mechanical requirements from the user's character concept.
Return ONLY valid JSON with these exact keys (use null or [] if not mentioned):
{{
  "char_name": string or null,
  "ancestry": string or null,
  "heritage": string or null,
  "background": string or null,
  "character_class": string or null,
  "subclass": string or null,
  "archetype": string or null,
  "explicit_level": integer or null,
  "requested_feats": [string],
  "requested_spells": [string],
  "requested_skills": {{"skill_name": "T|E|M|L"}},
  "requested_weapons": [string],
  "wants_companion": boolean,
  "companion_kind": "animal|familiar|eidolon|construct|undead|plant|null"
}}

Guidance:
- Map descriptive weapons to canonical PF2e weapons where clear (e.g., "giant hammer" or "great hammer" -> "Maul", "warhammer" -> "Warhammer", "light hammer" -> "Light Hammer", "greatsword" -> "Greatsword").
- Distinguish explicit familiars ("familiar") from ordinary animal pets/companions ("pet badger", "pet wolf" -> companion_kind "animal" unless "familiar" is stated).

USER CONCEPT: "{concept_text}"
"""
        for model_name in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                client = genai.Client(api_key=api_key)
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                if resp and resp.text:
                    raw = resp.text.strip()
                    if raw.startswith("```"):
                        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.DOTALL)
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        return data
            except Exception:
                continue
        return {}

    def extract_requirements(self, concept_text: str) -> ConceptSpec:
        text = (concept_text or "").strip()
        text_lower = text.lower()
        llm_data = self._parse_with_gemini(text)

        spec = ConceptSpec(raw_text=text)
        if not spec.archetype and "assassin" in text_lower:
            spec.archetype = "Assassin Dedication"
        m_kv_name = re.search(r"(?im)^\s*name\s*:\s*([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,3})\s*$", text)
        m_lead_prose = re.match(r"^([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,3})\s*,\s*(?:a\s+)?(?:level|lvl|l)\s*\d{1,2}\b", text)
        m_named = re.search(
            r"(?<!familiar\s)(?<!companion\s)(?<!pet\s)(?<!eidolon\s)\b(?:named|called)\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,3})",
            text,
        )
        locked_name = (
            (m_kv_name.group(1).strip() if m_kv_name else None)
            or (m_lead_prose.group(1).strip() if m_lead_prose else None)
            or (m_named.group(1).strip() if m_named else None)
        )
        spec.char_name = locked_name or llm_data.get("char_name") or None

        m_kv_deity = re.search(r"(?im)^\s*deity\s*:\s*([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\s*$", text)
        m_prose_deity = re.search(r"\bdeity\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\b", text)
        m_deity = re.search(r"\b(?:and|with|deity\s*:?)\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})\s+deity\b", text)
        locked_deity = (
            (m_kv_deity.group(1).strip() if m_kv_deity else None)
            or (m_prose_deity.group(1).strip() if m_prose_deity else None)
            or (m_deity.group(1).strip() if m_deity else None)
        )
        spec.deity = locked_deity or llm_data.get("deity") or None

        m_weapons_line = re.search(r"(?im)\bweapons?\s*:\s*(.+?)(?=\s*(?:feats?|spells?|skills?|armor|arm\s+shield|shield|deity|domain|background|abilities?|ancestry|class|level)\s*:|$)", text)
        if m_weapons_line:
            raw_weapons = [w.strip().rstrip(".") for w in re.split(r",\s*(?![^()]*\))", m_weapons_line.group(1)) if w.strip()]
            locked_weapons = []
            for item in raw_weapons:
                cleaned = re.sub(r"\s*\([^)]*\)", "", item).strip()
                cleaned = re.sub(r"^(?:\+\d+\s+|(?:major|greater|striking)\s+)+", "", cleaned, flags=re.I).strip()
                if cleaned:
                    locked_weapons.append(cleaned)
            locked_runes = {}
            for item in raw_weapons:
                m_parens = re.search(r"\(([^)]*)\)", item)
                cleaned = re.sub(r"\s*\([^)]*\)", "", item).strip()
                cleaned = re.sub(r"^(?:\+\d+\s+|(?:major|greater|striking)\s+)+", "", cleaned, flags=re.I).strip()
                if cleaned and m_parens:
                    r_list = [r.strip().title() for r in m_parens.group(1).split(",") if r.strip()]
                    if r_list:
                        locked_runes[cleaned.lower()] = r_list
            if locked_weapons:
                spec.requested_weapons = locked_weapons
            if locked_runes:
                spec.requested_weapon_runes = locked_runes

        # 1. Explicit level extraction ("level 6", "lvl 5", "L4")
        lvl_match = re.search(r"\b(?:level|lvl|l)\s*(\d{1,2})\b", text_lower)
        if lvl_match:
            spec.explicit_level = max(1, min(20, int(lvl_match.group(1))))
        elif isinstance(llm_data.get("explicit_level"), int):
            spec.explicit_level = max(1, min(20, llm_data["explicit_level"]))

        # 2. Ancestry, Heritage, Background, Class, Subclass
        anc_aliases = {
            "yaoguia": "yaoguai",
            "kashiri": "kashrishi",
            "kitsuni": "kitsune",
            "tengu": "tengu",
            "leshi": "leshy",
        }
        norm_text_for_anc = text_lower
        for typo, correct in anc_aliases.items():
            norm_text_for_anc = re.sub(rf"\b{typo}\b", correct, norm_text_for_anc)
        llm_anc = anc_aliases.get((llm_data.get("ancestry") or "").lower(), (llm_data.get("ancestry") or "").lower())
        spec.ancestry = self.ancestry_map.get(llm_anc) or self._match_longest_phrase(norm_text_for_anc, self.ancestry_map)

        spec.heritage = llm_data.get("heritage") or None
        if not spec.heritage:
            if re.search(r"\bhalf[- ]?elf\b", text_lower):
                spec.heritage = "Aiuvarin"
            elif re.search(r"\bhalf[- ]?orc\b", text_lower):
                spec.heritage = "Dromaar"
            elif re.search(r"\b(?:tiefling|aasimar)\b", text_lower):
                spec.heritage = "Nephilim"
            else:
                for vh in VERSATILE_HERITAGES:
                    vh_name = vh.get("name", "")
                    if vh_name and re.search(rf"\b{re.escape(vh_name.lower())}\b", text_lower):
                        spec.heritage = vh_name
                        break

        if not spec.heritage:
            from app.engine.heritages import ANCESTRY_HERITAGES
            anc_key = (spec.ancestry or "").strip().lower()
            candidate_heritages = list(ANCESTRY_HERITAGES.get(anc_key, []))
            if not candidate_heritages:
                for _k, _hlist in ANCESTRY_HERITAGES.items():
                    candidate_heritages.extend(_hlist)
            # Match longest heritage name or distinctive leading word first
            matched_h = None
            best_len = 0
            for h_item in candidate_heritages:
                h_name = (h_item.get("name") or "").strip()
                if not h_name:
                    continue
                h_low = h_name.lower()
                if re.search(rf"\b{re.escape(h_low)}\b", text_lower) and len(h_low) > best_len:
                    matched_h = h_name
                    best_len = len(h_low)
                else:
                    lead_tok = h_low.split()[0] if h_low.split() else ""
                    if len(lead_tok) >= 4 and re.search(rf"\b{re.escape(lead_tok)}\b", text_lower) and len(lead_tok) > best_len:
                        matched_h = h_name
                        best_len = len(lead_tok)
            if matched_h:
                spec.heritage = matched_h

        llm_bg = (llm_data.get("background") or "").lower()
        spec.background = self.background_map.get(llm_bg) or self._match_longest_phrase(text_lower, self.background_map)

        _all_cls_names_pat = "|".join(sorted((re.escape(k) for k in self.class_map.keys()), key=len, reverse=True))
        text_without_dedications = re.sub(
            rf"(?:\b(?:with|and|or|plus|using|as|for|a|an|the)\b\s+)*(?:{_all_cls_names_pat}|[a-z'-]{{2,20}}(?:\s+(?!with\b|and\b|or\b|as\b)[a-z'-]{{2,20}})?)\s+(?:dedication|archetype)\b",
            " ",
            text_lower,
        )
        matched_non_ded_cls = self._match_longest_phrase(text_without_dedications, self.class_map)
        llm_cls = (llm_data.get("character_class") or "").lower()
        resolved_llm_cls = self.class_map.get(llm_cls)
        if (
            resolved_llm_cls
            and matched_non_ded_cls
            and resolved_llm_cls.lower() != matched_non_ded_cls.lower()
            and re.search(rf"\b{re.escape(resolved_llm_cls.lower())}\s+(?:dedication|archetype)\b", text_lower)
        ):
            spec.character_class = matched_non_ded_cls
        else:
            spec.character_class = resolved_llm_cls or matched_non_ded_cls or self._match_longest_phrase(text_lower, self.class_map)

        spec.subclass = llm_data.get("subclass") or None
        if (spec.character_class or "").lower() == "wizard" and not spec.subclass:
            m_school = re.search(
                r"\b(school\s+of\s+(?:the\s+)?[a-z][a-z\s'\-]{2,40}?)(?=\s+(?:named|called|with|who|carrying|and|level|lvl)\b|,|\.|$)",
                text_lower,
            )
            if m_school:
                raw_sch = " ".join(m_school.group(1).split())
                words = [w if w in ("of", "the") else w.capitalize() for w in raw_sch.split()]
                words[0] = "School"
                spec.subclass = " ".join(words)

        # 2a-2. Deterministic Witch patron extraction
        if (spec.character_class or "").lower() == "witch" and not spec.subclass:
            patron_patterns = [
                (r"\bcurse\s+patron\b|\bpatron\s+of\s+the\s+curse\b|\bcurse\b", "Curse"),
                (r"\bwild\s+patron\b|\bpatron\s+of\s+the\s+wild\b", "Wild"),
                (r"\bfaith\s+patron\b|\bpatron\s+of\s+faith\b", "Faith"),
                (r"\bspinner\s+of\s+threads\b", "Spinner of Threads"),
                (r"\bresentment\s+patron\b|\bpatron\s+of\s+resentment\b", "Resentment"),
                (r"\bsilence\s+patron\b|\bpatron\s+of\s+silence\b", "Silence"),
                (r"\bwhispering\s+patron\b|\bpatron\s+of\s+whispering\b", "Whispering"),
            ]
            for pat, patron_name in patron_patterns:
                if re.search(pat, text_lower):
                    spec.subclass = patron_name
                    break

        # 2b. Deterministic Champion cause extraction so holy/redeemer/etc. never fall back randomly
        if (spec.character_class or "").lower() == "champion" and not spec.subclass:
            cause_patterns = [
                (r"\bredeemer\b", "Redeemer (Holy)"),
                (r"\bpaladin\b", "Paladin (Holy)"),
                (r"\bliberator\b", "Liberator (Holy)"),
                (r"\btyrant\b", "Tyrant (Unholy)"),
                (r"\bdesecrator\b", "Desecrator (Unholy)"),
                (r"\bantipaladin\b", "Antipaladin (Unholy)"),
                (r"\bholy\b", "Redeemer (Holy)"),
                (r"\bunholy\b", "Desecrator (Unholy)"),
            ]
            for pat, cause_name in cause_patterns:
                if re.search(pat, text_lower):
                    spec.subclass = cause_name
                    break

        # 2c. Deterministic Barbarian instinct extraction & normalization
        if (spec.character_class or "").lower() == "barbarian":
            sub_cur = (spec.subclass or "").strip().lower()
            dragon_colors = [
                (r"\bred\s+dragon\b", "Dragon Instinct (Red (Fire))"),
                (r"\bgold\s+dragon\b", "Dragon Instinct (Gold (Fire))"),
                (r"\bblue\s+dragon\b", "Dragon Instinct (Blue (Electricity))"),
                (r"\bbronze\s+dragon\b", "Dragon Instinct (Bronze (Electricity))"),
                (r"\bblack\s+dragon\b", "Dragon Instinct (Black (Acid))"),
                (r"\bgreen\s+dragon\b", "Dragon Instinct (Green (Poison))"),
                (r"\bwhite\s+dragon\b", "Dragon Instinct (White (Cold))"),
                (r"\bsilver\s+dragon\b", "Dragon Instinct (Silver (Cold))"),
            ]
            matched_instinct = None
            import re as _re
            for pat, full_name in [
                (r"\bred\s+dragon\b", "Dragon Instinct (Red (Fire))"),
                (r"\bgold\s+dragon\b", "Dragon Instinct (Gold (Fire))"),
                (r"\bblue\s+dragon\b", "Dragon Instinct (Blue (Electricity))"),
                (r"\bbronze\s+dragon\b", "Dragon Instinct (Bronze (Electricity))"),
                (r"\bblack\s+dragon\b", "Dragon Instinct (Black (Acid))"),
                (r"\bgreen\s+dragon\b", "Dragon Instinct (Green (Poison))"),
                (r"\bwhite\s+dragon\b", "Dragon Instinct (White (Cold))"),
                (r"\bsilver\s+dragon\b", "Dragon Instinct (Silver (Cold))"),
            ]:
                if _re.search(pat, text_lower) or _re.search(pat, sub_cur):
                    matched_instinct = full_name
                    break

            if not matched_instinct and ("dragon" in text_lower or "dragon" in sub_cur):
                for color_key, full_name in [
                    ("red", "Dragon Instinct (Red (Fire))"),
                    ("gold", "Dragon Instinct (Gold (Fire))"),
                    ("blue", "Dragon Instinct (Blue (Electricity))"),
                    ("bronze", "Dragon Instinct (Bronze (Electricity))"),
                    ("black", "Dragon Instinct (Black (Acid))"),
                    ("green", "Dragon Instinct (Green (Poison))"),
                    ("white", "Dragon Instinct (White (Cold))"),
                    ("silver", "Dragon Instinct (Silver (Cold))"),
                ]:
                    if _re.search(rf"\b{color_key}\b", text_lower) or _re.search(rf"\b{color_key}\b", sub_cur):
                        matched_instinct = full_name
                        break
                if not matched_instinct:
                    matched_instinct = "Dragon Instinct (Red (Fire))"

            if not matched_instinct:
                for pat, inst_name in [
                    (r"\bgiant\s+instinct\b|\bgiant\s+barbarian\b", "Giant Instinct"),
                    (r"\banimal\s+instinct\b|\banimal\s+barbarian\b", "Animal Instinct"),
                    (r"\bfury\s+instinct\b|\bfury\s+barbarian\b", "Fury Instinct"),
                    (r"\bspirit\s+instinct\b|\bspirit\s+barbarian\b", "Spirit Instinct"),
                    (r"\belemental\s+instinct\b|\belemental\s+barbarian\b", "Elemental Instinct"),
                    (r"\bsuperstition\s+instinct\b|\bsuperstition\s+barbarian\b", "Superstition Instinct"),
                ]:
                    if _re.search(pat, text_lower) or _re.search(pat, sub_cur):
                        matched_instinct = inst_name
                        break

            if matched_instinct:
                spec.subclass = matched_instinct

        # 3. Archetype / Multiclass detection
        def _clean_archetype_phrase(raw: str) -> str:
            s = re.sub(r"\s+(?:archetype|dedication)\s*$", "", (raw or "").lower(), flags=re.I).strip()
            s = re.sub(
                r"^.*?(?:\b(?:with|and|or|plus|using|as|for|of|in|on|a|an|the)\b[,;:\s]*)+",
                "",
                s,
                flags=re.I,
            )
            words = [w for w in re.split(r"\s+", s) if w]
            if len(words) > 3:
                words = words[-2:]
            cleaned = " ".join(words)
            cleaned = re.sub(r"^(?:[,;\s]+|\b(?:and|or|with|plus|the|a|an)\b)+", "", cleaned, flags=re.I)
            return re.sub(r"\s+", " ", cleaned).strip(" ,;:-")

        def _resolve_archetype_candidate(raw: str) -> Optional[str]:
            norm = _clean_archetype_phrase(raw)
            if not norm or norm == "none":
                return None
            if norm in self.archetype_map:
                return self.archetype_map[norm]
            ded_key = f"{norm} dedication"
            if ded_key in self.archetype_map:
                return self.archetype_map[ded_key]
            matched = self._match_longest_phrase(norm, self.archetype_map)
            if matched:
                return matched
            return norm.title()

        llm_arch = (llm_data.get("archetype") or "").strip()
        if llm_arch and llm_arch.lower() != "none":
            spec.archetype = _resolve_archetype_candidate(llm_arch)

        if not spec.archetype:
            # Look for "<Archetype> dedication" or "<Archetype> archetype" or "multiclass <Class>"
            arch_pattern = re.search(
                r"(?:^|[,;\s]|\b(?:with|and|or|plus|a|an|the)\b)+([a-z][a-z'-]{1,20}(?:\s+[a-z][a-z'-]{1,20}){0,2})\s+(?:dedication|archetype)\b|\bmulticlass\s+([a-z][a-z'-]{1,20}(?:\s+[a-z][a-z'-]{1,20}){0,1})\b",
                text_lower,
            )
            if arch_pattern:
                cand = arch_pattern.group(1) or arch_pattern.group(2) or ""
                spec.archetype = _resolve_archetype_candidate(cand)
            else:
                # Check non-class archetype names directly (e.g., Beastmaster, Familiar Master, Sentinel, Medic)
                non_class_archs = {
                    k: v for k, v in self.archetype_map.items() if k not in self.class_map
                }
                spec.archetype = self._match_longest_phrase(text_lower, non_class_archs)

        # Avoid setting archetype equal to primary class
        if spec.archetype and spec.character_class and spec.archetype.lower() == spec.character_class.lower():
            spec.archetype = None

        # 4. Companion / Familiar / Eidolon detection
        # Word-boundary matching so "pet" doesn't hit "carpet" and "mount" doesn't hit "mountain".
        # "leshy" is intentionally NOT a companion keyword (it is an ancestry).
        companion_keywords = ("companion", "familiar", "eidolon", "mount", "steed", "pet", "horseback")
        CONSTRUCT_WORDS = {"metal", "iron", "steel", "robot", "robotic", "golem", "mechanical", "clockwork", "construct", "brass", "mechanism"}
        UNDEAD_WORDS = {"undead", "skeletal", "zombie", "ghostly", "spectral"}
        PLANT_WORDS = {"plant", "vine", "treant", "wooden", "leafy"}
        COMPANION_ANIMALS = (
            "dog|hound|wolf|bear|cat|panther|tiger|lion|bird|hawk|owl|raven|crow|eagle|"
            "horse|pony|boar|badger|ape|snake|spider|drake|dragon|lizard|fox|beetle|scorpion|rat|bat|frog|toad"
        )
        _all_mod_words = "|".join(sorted(CONSTRUCT_WORDS | UNDEAD_WORDS | PLANT_WORDS))
        m_mod_animal = re.search(rf"\b({_all_mod_words})\s+(?:{COMPANION_ANIMALS})s?\b", text_lower)
        has_mount_term = bool(re.search(r"\b(?:mount|steed|horseback|warhorse)\b", text_lower))
        has_pet_term = bool(re.search(r"\b(?:pet|familiar)\b", text_lower))
        if llm_data.get("wants_companion") or m_mod_animal or any(
            re.search(rf"\b{kw}\b", text_lower) for kw in companion_keywords
        ):
            spec.wants_companion = True
            spec.companion_kind = llm_data.get("companion_kind")
            m_desc = re.search(r"\b([a-z\-]+)\s+(?:animal\s+)?(?:companion|pet)\b", text_lower) or m_mod_animal
            desc = m_desc.group(1) if m_desc else ""

            if desc in CONSTRUCT_WORDS:
                spec.companion_kind = "construct"
            elif desc in UNDEAD_WORDS:
                spec.companion_kind = "undead"
            elif desc in PLANT_WORDS:
                spec.companion_kind = "plant"
            elif not spec.companion_kind:
                if "eidolon" in text_lower:
                    spec.companion_kind = "eidolon"
                elif "construct" in text_lower or "clockwork" in text_lower:
                    spec.companion_kind = "construct"
                elif "undead" in text_lower or "skeleton" in text_lower or "zombie" in text_lower:
                    spec.companion_kind = "undead"
                elif "familiar" in text_lower or "leshy familiar" in text_lower:
                    spec.companion_kind = "familiar"
                else:
                    spec.companion_kind = "animal"
            m_pet_name = re.search(
                r"\b(?:familiar|companion|pet|eidolon)\s+(?:named|called)\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+){0,2})",
                text,
            )
            if m_pet_name and hasattr(spec, "companion_name"):
                spec.companion_name = m_pet_name.group(1).strip()
            # Map companion kind to native class or dedication archetype if unspecified
            cls_l = (spec.character_class or "").lower()
            if cls_l == "inventor" and spec.companion_kind == "construct" and not spec.subclass:
                spec.subclass = "Construct Innovation"
            if spec.companion_kind == "eidolon":
                if not spec.character_class and not spec.archetype:
                    spec.character_class = "Summoner"
                elif cls_l != "summoner" and not spec.archetype:
                    spec.archetype = "Summoner"
            # If BOTH a mount/steed AND a separate pet/familiar are requested, unlock the secondary pet via archetype
            if has_mount_term and has_pet_term:
                spec.wants_secondary_pet = True
                if not spec.archetype:
                    spec.archetype = "Familiar Master"
            elif not spec.archetype and spec.companion_kind != "eidolon" and cls_l not in NATIVE_COMPANION_CLASSES:
                if spec.companion_kind == "familiar" or re.search(r"\bfamiliar\b", text_lower):
                    spec.archetype = "Familiar Master"
                elif spec.companion_kind == "construct":
                    spec.archetype = "Clockwork Reanimator"
                elif spec.companion_kind == "undead":
                    spec.archetype = "Undead Master"
                else:
                    spec.archetype = "Beastmaster"

        # 4b. Druid order: explicit primary text beats Gemini, and Gemini beats random
        if (spec.character_class or "").lower() == "druid":
            explicit_order = detect_druid_order(text_lower)
            if explicit_order:
                spec.subclass = explicit_order
            elif spec.subclass:
                cleaned = re.sub(r"^order\s+of\s+(?:the\s+)?|\s*order\s*$", "", spec.subclass, flags=re.I).strip().title()
                spec.subclass = cleaned + DRUID_ORDER_SUFFIX
            elif re.search(r"\banimal companion\b", text_lower):
                spec.subclass = "Animal" + DRUID_ORDER_SUFFIX

        # 5. Requested Feats & Spell Rank / Spell Name matching
        raw_req_feats = list(llm_data.get("requested_feats") or [])
        for fname_l, (canonical_f, _) in self.feat_level_map.items():
            base_fname = re.sub(r"\s*\([^)]*\)$", "", fname_l).strip()
            matched = False
            if len(fname_l) >= 5:
                if fname_l.endswith(")"):
                    matched = bool(re.search(r"\b" + re.escape(fname_l[:-1]) + r"\)", text_lower))
                else:
                    matched = bool(re.search(r"\b" + re.escape(fname_l) + r"\b", text_lower))
            if not matched and len(base_fname) >= 5 and re.search(r"\b" + re.escape(base_fname) + r"\b", text_lower):
                matched = True
            if matched and canonical_f not in raw_req_feats:
                raw_req_feats.append(canonical_f)
        spec.requested_feats = raw_req_feats

        raw_req_spells = list(llm_data.get("requested_spells") or [])
        for sname_l, (canonical_s, _) in self.spell_rank_map.items():
            if len(sname_l) >= 4 and re.search(r"\b" + re.escape(sname_l) + r"\b", text_lower):
                if canonical_s not in raw_req_spells:
                    raw_req_spells.append(canonical_s)
        spec.requested_spells = raw_req_spells

        # 6. Skill proficiency rank mentions ("master in stealth", "expert medicine", "legendary athletics")
        if isinstance(llm_data.get("requested_skills"), dict):
            for sk, rk in llm_data["requested_skills"].items():
                if sk.lower() in SKILL_NAMES and str(rk).upper() in ("T", "E", "M", "L"):
                    spec.requested_skills[sk.lower()] = str(rk).upper()

        for sk in SKILL_NAMES:
            m_sk = re.search(
                rf"\b(trained|expert|master|legendary)\s+(?:in\s+)?{sk}\b|\b{sk}\s*\((trained|expert|master|legendary)\)",
                text_lower,
            )
            if m_sk:
                word = (m_sk.group(1) or m_sk.group(2) or "").lower()
                spec.requested_skills[sk] = word[0].upper()

        # 7. Attribute priority, weapons, shield, armor, and companion species intent (no math)
        for kws, attr_short in _ATTR_HINT_PATTERNS:
            if any(re.search(r"\b" + re.escape(k) + r"\b", text_lower) for k in kws):
                spec.preferred_attribute = attr_short
                break

        req_weapons: List[str] = []
        llm_weapons = llm_data.get("requested_weapons")
        if isinstance(llm_weapons, list):
            for lw in llm_weapons:
                w_clean = str(lw or "").strip()
                if w_clean:
                    mapped = self._match_longest_phrase(w_clean.lower(), dict(_WEAPON_INTENT_KEYWORDS)) or w_clean.title()
                    if mapped not in req_weapons:
                        req_weapons.append(mapped)
        if not req_weapons:
            if re.search(r"\b(?:giant|great|huge|massive)\s+hammer\b", text_lower):
                req_weapons.append("Maul")
            for kw, wname in _WEAPON_INTENT_KEYWORDS:
                if wname in req_weapons:
                    continue
                if kw in ("sword", "bow", "axe") and any(
                    w in req_weapons for w in ("Greatsword", "Bastard Sword", "Shortsword", "Longsword", "Longbow", "Shortbow", "Greataxe", "Battleaxe")
                ):
                    continue
                if re.search(r"\b" + re.escape(kw) + r"\b", text_lower):
                    req_weapons.append(wname)
        if req_weapons and not spec.requested_weapons:
            spec.requested_weapons = req_weapons

        spec.strict_only_weapon = bool(re.search(
            r"\b(?:only|just|solely|exclusively)\s+(?:a|an|one|the|this)?\s*(?:[a-z]+\s+){0,2}(?:weapon|glaive|greatsword|bastard sword|shortsword|longsword|sword|rapier|greataxe|battleaxe|axe|maul|warhammer|longbow|shortbow|bow|dagger|spear|staff|club|crossbow)\b|\bsingle\s+weapon\b|\bno\s+(?:other|extra|secondary|backup)\s+weapons?\b",
            text_lower,
        ))

        if re.search(r"\bno\s+shield\b", text_lower):
            spec.wants_shield = False
        elif re.search(r"\b(?:shield|buckler)\b", text_lower):
            spec.wants_shield = True
            _specific_shields = [
                ("ablative shield plating (true)", "Ablative Shield Plating (True)"),
                ("ablative shield plating (major)", "Ablative Shield Plating (Major)"),
                ("ablative shield plating (greater)", "Ablative Shield Plating (Greater)"),
                ("ablative shield plating (moderate)", "Ablative Shield Plating (Moderate)"),
                ("ablative shield plating (lesser)", "Ablative Shield Plating (Lesser)"),
                ("adamantine buckler (major)", "Adamantine Buckler (Major)"),
                ("adamantine buckler (minor)", "Adamantine Buckler (Minor)"),
                ("adamantine shield (major)", "Adamantine Shield (Major)"),
                ("adamantine shield (minor)", "Adamantine Shield (Minor)"),
                ("cold iron buckler (high-grade)", "Cold Iron Buckler (High-Grade)"),
                ("cold iron buckler (standard-grade)", "Cold Iron Buckler (Standard-Grade)"),
                ("cold iron buckler (low-grade)", "Cold Iron Buckler (Low-Grade)"),
                ("cold iron shield (high-grade)", "Cold Iron Shield (High-Grade)"),
                ("cold iron shield (standard-grade)", "Cold Iron Shield (Standard-Grade)"),
                ("cold iron shield (low-grade)", "Cold Iron Shield (Low-Grade)"),
                ("black dragonhide buckler (high-grade)", "Black Dragonhide Buckler (High-Grade)"),
                ("black dragonhide buckler", "Black Dragonhide Buckler"),
                ("broadleaf shield (greater)", "Broadleaf Shield (Greater)"),
                ("broadleaf shield (major)", "Broadleaf Shield (Major)"),
                ("broadleaf shield (true)", "Broadleaf Shield (True)"),
                ("clockwork shield (greater)", "Clockwork Shield (Greater)"),
                ("arctic worm chitin shield", "Arctic Worm Chitin Shield"),
                ("arrow-catching shield", "Arrow-Catching Shield"),
                ("arrow catching shield", "Arrow-Catching Shield"),
                ("steel shield (supreme)", "Steel Shield (Supreme)"),
                ("steel shield (major)", "Steel Shield (Major)"),
                ("steel shield (greater)", "Steel Shield (Greater)"),
                ("steel shield (moderate)", "Steel Shield (Moderate)"),
                ("steel shield (lesser)", "Steel Shield (Lesser)"),
                ("steel shield (minor)", "Steel Shield (Minor)"),
                ("agile shield grip", "Agile Shield Grip"),
                ("acavna\'s shield", "Acavna's Shield"),
                ("acavna shield", "Acavna's Shield"),
                ("broadleaf shield", "Broadleaf Shield"),
                ("chitinous shield", "Chitinous Shield"),
                ("clockwork shield", "Clockwork Shield"),
                ("bloodroot shield", "Bloodroot Shield"),
                ("blessed shield", "Blessed Shield"),
                ("barrier shield", "Barrier Shield"),
                ("animal shield", "Animal Shield"),
                ("blood shield", "Blood Shield"),
                ("body shield", "Body Shield"),
                ("bone shield", "Bone Shield"),
                ("burr shield", "Burr Shield"),
                ("carbon shield", "Carbon Shield"),
                ("bark shield", "Bark Shield"),
                ("steel shield", "Steel Shield"),
                ("consecrated shield", "Consecrated Shield"),
                ("corundum (high-grade) shield", "Corundum (High-Grade) Shield"),
                ("corundum shield", "Corundum Shield"),
                ("dart shield", "Dart Shield"),
                ("dawnsilver buckler (high-grade)", "Dawnsilver Buckler (High-Grade)"),
                ("dawnsilver buckler (standard-grade)", "Dawnsilver Buckler (Standard-Grade)"),
                ("dawnsilver shield (high-grade)", "Dawnsilver Shield (High-Grade)"),
                ("dawnsilver shield (standard-grade)", "Dawnsilver Shield (Standard-Grade)"),
                ("dragon shield", "Dragon Shield"),
                ("dragonhide buckler (high-grade)", "Dragonhide Buckler (High-Grade)"),
                ("dragonhide buckler (standard-grade)", "Dragonhide Buckler (Standard-Grade)"),
                ("dragonhide shield (high-grade)", "Dragonhide Shield (High-Grade)"),
                ("dragonhide shield (standard-grade)", "Dragonhide Shield (Standard-Grade)"),
                ("duskwood buckler (high-grade)", "Duskwood Buckler (High-Grade)"),
                ("duskwood buckler (standard-grade)", "Duskwood Buckler (Standard-Grade)"),
                ("duskwood shield (high-grade)", "Duskwood Shield (High-Grade)"),
                ("duskwood shield (standard-grade)", "Duskwood Shield (Standard-Grade)"),
                ("duskwood tower shield (high-grade)", "Duskwood Tower Shield (High-Grade)"),
                ("duskwood tower shield (standard-grade)", "Duskwood Tower Shield (Standard-Grade)"),
                ("elegant buckler", "Elegant Buckler"),
                ("elemental wooden shield", "Elemental Wooden Shield"),
                ("emergency escape shield", "Emergency Escape Shield"),
                ("energized shield (greater)", "Energized Shield (Greater)"),
                ("energized shield (lesser)", "Energized Shield (Lesser)"),
                ("energized shield (major)", "Energized Shield (Major)"),
                ("energized shield (moderate)", "Energized Shield (Moderate)"),
                ("energy shield tunic", "Energy Shield Tunic"),
                ("energy shield tunic (greater)", "Energy Shield Tunic (Greater)"),
                ("evil-reflecting shield", "Evil-Reflecting Shield"),
                ("exploding shield", "Exploding Shield"),
                ("fan buckler", "Fan Buckler"),
                ("fiendsbane shield", "Fiendsbane Shield"),
                ("flashing shield", "Flashing Shield"),
                ("floating shield", "Floating Shield"),
                ("floating shield (greater)", "Floating Shield (Greater)"),
                ("force shield", "Force Shield"),
                ("fortress shield", "Fortress Shield"),
                ("gauntlet buckler", "Gauntlet Buckler"),
                ("glamorous buckler", "Glamorous Buckler"),
                ("glass shield", "Glass Shield"),
                ("guardian shield", "Guardian Shield"),
                ("buckler", "Buckler"),
            ]
            matched_shield = None
            for kw, label in sorted(_specific_shields, key=lambda x: len(x[0]), reverse=True):
                if re.search(r"\b" + re.escape(kw) + r"\b", text_lower):
                    matched_shield = label
                    break
            spec.shield_kind = matched_shield or ("Buckler" if "buckler" in text_lower else "Steel Shield")

        for akw, aname in _ARMOR_INTENT_KEYWORDS:
            if re.search(r"\b" + re.escape(akw) + r"\b", text_lower):
                spec.requested_armor = aname
                break

        if not spec.requested_armor:
            _lead_trim = {
                "a", "an", "the", "my", "your", "his", "her", "their", "our",
                "with", "and", "or", "but", "wearing", "wear", "wore", "in",
                "using", "use", "equipped", "equip", "carrying", "carry",
                "familiar", "pet", "companion", "mount", "steed", "eidolon",
                "wizard", "sorcerer", "witch", "druid", "bard", "magus", "summoner",
                "alchemist", "fighter", "rogue", "ranger", "cleric", "champion",
                "monk", "barbarian", "halfling", "human", "elf", "dwarf", "gnome",
                "goblin", "orc", "leshy", "am", "im", "i",
            }
            _stop_words = {
                "and", "or", "with", "who", "that", "which", "where", "when",
                "familiar", "pet", "companion", "mount", "steed", "eidolon",
            }
            _head_nouns = (
                r"(?:armorskin\s+robes?|robes?|vestments?|garb|mantles?|cloaks?|"
                r"armor|armour|plate|mail|brigandine|tunics?)"
            )
            m_gear = re.search(
                rf"\b((?:[a-z0-9'-]+\s+){{0,4}}{_head_nouns}(?:\s+of\s+[a-z0-9'-]+(?:\s+[a-z0-9'-]+)?)?)\b",
                text_lower,
            )
            if m_gear:
                phrase = m_gear.group(1)
                of_m = re.search(r"\s+of\s+(.+)$", phrase)
                prefix = phrase[: of_m.start()] if of_m else phrase
                suffix = of_m.group(0) if of_m else ""
                p_tokens = prefix.split()
                while p_tokens and re.sub(r"[^a-z]", "", p_tokens[0]) in _lead_trim:
                    p_tokens.pop(0)
                if suffix:
                    s_tokens = suffix.split()
                    trimmed_s = []
                    for tok in s_tokens:
                        clean_tok = re.sub(r"[^a-z]", "", tok)
                        if clean_tok in _stop_words:
                            break
                        trimmed_s.append(tok)
                    suffix = " " + " ".join(trimmed_s) if trimmed_s else ""
                cleaned = (" ".join(p_tokens) + suffix).strip()
                if cleaned:
                    spec.requested_armor = cleaned

        if spec.wants_companion:
            for spat, sp_label in _COMPANION_SPECIES_HINTS:
                if re.search(spat, text_lower):
                    spec.companion_species = sp_label
                    break

        # Final deterministic lock: prose Name/Weapons/runes win over mid-method LLM merges
        _m_name = (
            re.search(r"(?im)^\s*name\s*:\s*([^\r\n]+?)\s*$", text)
            or re.match(r"(?i)^([^,\r\n]+?)\s*,\s*(?:a\s+)?(?:level|lvl|l)\s*\d{1,2}\b", text)
            or re.search(r"(?<!familiar\s)(?<!companion\s)(?<!pet\s)(?<!eidolon\s)\b(?:named|called)\s+([^,\r\n]+?)(?:,|\s+a\s+level\b)", text)
        )
        if _m_name:
            spec.char_name = _m_name.group(1).strip()

        _m_wep = re.search(r"(?im)\bweapons?\s*:\s*(.+?)(?=\s*(?:feats?|spells?|skills?|armor|arm\s+shield|shield|deity|domain|background|abilities?|ancestry|class|level)\s*:|$)", text)
        if _m_wep:
            _items = [w.strip().rstrip(".") for w in re.split(r",\s*(?![^()]*\))", _m_wep.group(1)) if w.strip()]
            _names, _runes = [], {}
            for _it in _items:
                _mp = re.search(r"\(([^)]*)\)", _it)
                _cl = re.sub(r"\s*\([^)]*\)", "", _it).strip()
                _cl = re.sub(r"^(?:\+\d+\s+|(?:major|greater|striking)\s+)+", "", _cl, flags=re.I).strip()
                if _cl:
                    _names.append(_cl)
                    if _mp:
                        _rl = [r.strip().title() for r in _mp.group(1).split(",") if r.strip()]
                        if _rl:
                            _runes[_cl.lower()] = _rl
            if _names:
                spec.requested_weapons = _names
                spec.requested_weapon_runes = _runes

        return spec

    def compute_minimum_level(self, spec: ConceptSpec) -> Tuple[int, List[LevelRequirement]]:
        reqs: List[LevelRequirement] = [LevelRequirement("Base PF2e Remaster character", 1)]

        if spec.explicit_level:
            reqs.append(LevelRequirement(f"Explicitly requested Level {spec.explicit_level}", spec.explicit_level))

        if spec.archetype:
            reqs.append(LevelRequirement(f"{spec.archetype} Dedication feat slot", 2))

        if spec.wants_shield and spec.shield_kind:
            _shield_min_levels = {
                "burr shield": 2,
                "clockwork shield": 3,
                "clockwork shield (greater)": 7,
                "adamantine buckler (minor)": 8,
                "adamantine buckler (major)": 16,
                "adamantine shield (minor)": 8,
                "adamantine shield (major)": 16,
                "cold iron buckler (low-grade)": 2,
                "cold iron buckler (standard-grade)": 7,
                "cold iron buckler (high-grade)": 15,
                "cold iron shield (low-grade)": 2,
                "cold iron shield (standard-grade)": 7,
                "cold iron shield (high-grade)": 15,
                "black dragonhide buckler": 8,
                "black dragonhide buckler (high-grade)": 16,
                "broadleaf shield": 4,
                "broadleaf shield (greater)": 8,
                "broadleaf shield (major)": 12,
                "broadleaf shield (true)": 16,
                "arrow-catching shield": 11,
                "blessed shield": 13,
                "blood shield": 12,
                "bloodroot shield": 9,
                "barrier shield": 7,
                "arctic worm chitin shield": 7,
                "animal shield": 6,
                "bark shield": 4,
                "bone shield": 3,
                "body shield": 5,
                "carbon shield": 6,
                "chitinous shield": 3,
                "agile shield grip": 3,
                "acavna's shield": 18,
                "ablative shield plating (lesser)": 3,
                "ablative shield plating (moderate)": 6,
                "ablative shield plating (greater)": 10,
                "ablative shield plating (major)": 14,
                "ablative shield plating (true)": 18,
                "steel shield (minor)": 4,
                "steel shield (lesser)": 7,
                "steel shield (moderate)": 10,
                "steel shield (greater)": 13,
                "steel shield (major)": 16,
                "consecrated shield": 7,
                "corundum (high-grade) shield": 14,
                "corundum shield": 10,
                "dart shield": 1,
                "dawnsilver buckler (high-grade)": 16,
                "dawnsilver buckler (standard-grade)": 8,
                "dawnsilver shield (high-grade)": 16,
                "dawnsilver shield (standard-grade)": 8,
                "dragon shield": 13,
                "dragonhide buckler (high-grade)": 16,
                "dragonhide buckler (standard-grade)": 8,
                "dragonhide shield (high-grade)": 16,
                "dragonhide shield (standard-grade)": 8,
                "duskwood buckler (high-grade)": 16,
                "duskwood buckler (standard-grade)": 8,
                "duskwood shield (high-grade)": 16,
                "duskwood shield (standard-grade)": 8,
                "duskwood tower shield (high-grade)": 16,
                "duskwood tower shield (standard-grade)": 8,
                "elegant buckler": 2,
                "elemental wooden shield": 3,
                "emergency escape shield": 4,
                "energized shield (greater)": 12,
                "energized shield (lesser)": 4,
                "energized shield (major)": 16,
                "energized shield (moderate)": 8,
                "energy shield tunic": 3,
                "energy shield tunic (greater)": 9,
                "evil-reflecting shield": 6,
                "exploding shield": 5,
                "fan buckler": 1,
                "fiendsbane shield": 9,
                "flashing shield": 4,
                "floating shield": 6,
                "floating shield (greater)": 13,
                "force shield": 7,
                "fortress shield": 3,
                "gauntlet buckler": 2,
                "glamorous buckler": 4,
                "glass shield": 1,
                "guardian shield": 5,
                "steel shield (supreme)": 19,
            }
            _sh_key = spec.shield_kind.strip().lower()
            sh_lvl = _shield_min_levels.get(_sh_key, 1)
            if _sh_key in self.item_level_map:
                sh_lvl = max(sh_lvl, self.item_level_map[_sh_key][1])
            if _sh_key in _ASSET_ITEM_LEVELS:
                sh_lvl = max(sh_lvl, _ASSET_ITEM_LEVELS[_sh_key])
            if sh_lvl > 1:
                reqs.append(LevelRequirement(f'Shield "{spec.shield_kind}"', sh_lvl))

        if spec.wants_companion:
            cls_l = (spec.character_class or "").lower()
            arch_l = (spec.archetype or "").lower()
            if spec.wants_secondary_pet and cls_l in NATIVE_COMPANION_CLASSES:
                reqs.append(LevelRequirement(f"Native {spec.character_class} mount/steed", 1))
                reqs.append(LevelRequirement("Secondary pet/familiar (Familiar Master Dedication)", 2))
            elif cls_l in NATIVE_COMPANION_CLASSES and not any(a in arch_l for a in COMPANION_ARCHETYPES):
                reqs.append(LevelRequirement(f"Native {spec.character_class} {spec.companion_kind or 'companion'}", 1))
            elif not spec.archetype:
                reqs.append(LevelRequirement(f"Archetype {spec.companion_kind or 'companion'} dedication", 2))

            if "mature" in spec.raw_text.lower():
                reqs.append(LevelRequirement("Mature Animal Companion feat", 4))
            if "incredible" in spec.raw_text.lower():
                reqs.append(LevelRequirement("Incredible Companion feat", 8))
            if "specialized" in spec.raw_text.lower():
                reqs.append(LevelRequirement("Specialized Companion feat", 14))

        # Skill proficiency rank floors
        rank_floors = {"T": 1, "E": 3, "M": 7, "L": 15}
        rank_labels = {"T": "Trained", "E": "Expert", "M": "Master", "L": "Legendary"}
        for sk, rk in spec.requested_skills.items():
            floor = rank_floors.get(rk, 1)
            if floor > 1:
                reqs.append(LevelRequirement(f"{rank_labels[rk]} proficiency in {sk.title()}", floor))

        # Named feat prerequisites
        for feat_name in spec.requested_feats:
            hit = self.feat_level_map.get(feat_name.lower())
            if hit:
                canonical_f, flvl = hit
                if "dedication" in canonical_f.lower():
                    flvl = max(2, flvl)
                reqs.append(LevelRequirement(f"Feat prerequisite: {canonical_f} (Level {flvl})", flvl))

        # Explicit spell rank mentions ("3rd-rank spells", "rank 4 spell", "5th level spells")
        for m in re.finditer(r"\b(\d{1,2})(?:st|nd|rd|th)?[- ]rank\s+spell|\brank\s+(\d{1,2})\s+spell", spec.raw_text.lower()):
            rank = int(m.group(1) or m.group(2))
            if 1 <= rank <= 10:
                min_lvl = max(1, (rank * 2) - 1)
                reqs.append(LevelRequirement(f"Cast Rank {rank} spells", min_lvl))

        # Named spells
        for sp_name in spec.requested_spells:
            hit = self.spell_rank_map.get(sp_name.lower())
            if hit:
                canonical_s, srank = hit
                min_lvl = 1 if srank == 0 else max(1, (srank * 2) - 1)
                reqs.append(LevelRequirement(f"Spell '{canonical_s}' (Rank {srank})", min_lvl))

        # Equipment, armor, weapon, and item level floors
        _eq_candidates: List[Tuple[str, str]] = []
        if getattr(spec, "requested_armor", None):
            _arm_raw = str(spec.requested_armor).strip()
            _arm_clean = re.sub(
                r"^(?:.*?\b(?:dedication|archetype|feat|with|and)\b\s+)+",
                "",
                _arm_raw,
                flags=re.I,
            ).strip()
            for _noun_pat in (
                r"\b((?:armorskin\s+)?robes?\s+of\s+[\w\s'-]+)$",
                r"\b((?:armorskin\s+)?robes?)$",
                r"\b([\w'-]+\s+(?:armor|mail|plate|breastplate|leathers?|robes?))$",
            ):
                _nm = re.search(_noun_pat, _arm_clean, flags=re.I)
                if _nm:
                    _arm_clean = _nm.group(1).strip()
                    break
            spec.requested_armor = _arm_clean or _arm_raw
            _eq_candidates.append(("Armor", spec.requested_armor))
        for _w in (getattr(spec, "requested_weapons", None) or []):
            _eq_candidates.append(("Weapon", str(_w)))
        for _it in (getattr(spec, "requested_items", None) or []):
            _eq_candidates.append(("Item", str(_it)))
        for _kind, _raw_name in _eq_candidates:
            _clean = re.sub(r"\s*\((?:level|lv)\.?\s*\d+\)\s*$", "", _raw_name.strip(), flags=re.I).strip()
            _lvl_match = re.search(r"\b(?:level|lv)\.?\s*(\d{1,2})\b", _raw_name, flags=re.I)
            _resolved_lvl = int(_lvl_match.group(1)) if _lvl_match else None
            _hit = self.item_level_map.get(_clean.lower())
            if not _hit and _clean.lower() in _ASSET_ITEM_LEVELS:
                _hit = (_clean, _ASSET_ITEM_LEVELS[_clean.lower()])
            if _hit:
                _cname, _ilvl = _hit
                _resolved_lvl = max(_resolved_lvl or 1, _ilvl)
                if _resolved_lvl > 1:
                    reqs.append(LevelRequirement(f"{_kind} '{_cname}' (Level {_resolved_lvl})", _resolved_lvl))
            elif _resolved_lvl and _resolved_lvl > 1:
                reqs.append(LevelRequirement(f"{_kind} '{_clean}' (Level {_resolved_lvl})", _resolved_lvl))

        # Check weapon/armor fundamental rune prefixes and free-text catalog matches
        _w_rune_floors = [
            (r"\+3\b", 16, "+3 Weapon Potency rune"),
            (r"\+2\b", 10, "+2 Weapon Potency rune"),
            (r"\+1\b", 2, "+1 Weapon Potency rune"),
            (r"\bmajor striking\b", 19, "Major Striking rune"),
            (r"\bgreater striking\b", 12, "Greater Striking rune"),
            (r"\bstriking\b", 4, "Striking rune"),
        ]
        for _w in (getattr(spec, "requested_weapons", None) or []):
            _wl = str(_w).lower()
            for _pat, _rlvl, _rlabel in _w_rune_floors:
                if re.search(_pat, _wl):
                    reqs.append(LevelRequirement(f"{_rlabel} on '{_w}'", _rlvl))

        _a_rune_floors = [
            (r"\+3\b", 18, "+3 Armor Potency rune"),
            (r"\+2\b", 11, "+2 Armor Potency rune"),
            (r"\+1\b", 5, "+1 Armor Potency rune"),
            (r"\bmajor resilient\b", 20, "Major Resilient rune"),
            (r"\bgreater resilient\b", 14, "Greater Resilient rune"),
            (r"\bresilient\b", 8, "Resilient rune"),
        ]
        if getattr(spec, "requested_armor", None):
            _al = str(spec.requested_armor).lower()
            for _pat, _rlvl, _rlabel in _a_rune_floors:
                if re.search(_pat, _al):
                    reqs.append(LevelRequirement(f"{_rlabel} on '{spec.requested_armor}'", _rlvl))

        # Scan raw concept text for any multi-word catalog item/asset with level > 1 not yet captured
        _raw_lower = spec.raw_text.lower()
        for _cat_map in (
            {k: v[1] for k, v in self.item_level_map.items()},
            _ASSET_ITEM_LEVELS,
        ):
            for _k, _lvl in _cat_map.items():
                if _lvl > 1 and len(_k) >= 6 and (" " in _k or "-" in _k):
                    if re.search(r"\b" + re.escape(_k) + r"\b", _raw_lower):
                        reqs.append(LevelRequirement(f"Catalog item '{_k}' (Level {_lvl})", _lvl))

        min_level = max(1, min(20, max(r.min_level for r in reqs)))
        spec.requirements = reqs
        return min_level, reqs

    def build_lowest_level_sheet(self, concept_text: str) -> Dict[str, Any]:
        """Stage 1 (Intent): parse free text into BuildSpec and delegate all selection/math to PF2eGenerator."""
        spec = self.extract_requirements(concept_text)
        min_level, reqs = self.compute_minimum_level(spec)

        # Sanitize archetype name if it picked up compound phrases or companion types
        archetype_to_use = spec.archetype
        if spec.requested_feats:
            for feat in spec.requested_feats:
                if "dedication" in feat.lower():
                    archetype_to_use = feat
                    break
        elif archetype_to_use and not any(k in archetype_to_use.lower() for k in ["dedication", "archetype"]):
            archetype_to_use = archetype_to_use.title()
            if not archetype_to_use.endswith("Dedication") and archetype_to_use not in ["Familiar Master", "Clockwork Reanimator", "Undead Master"]:
                archetype_to_use += " Dedication"

        if archetype_to_use and min_level >= 2:
            spec.archetype = archetype_to_use
            if not any(archetype_to_use.lower() in (f or "").lower() for f in (spec.requested_feats or [])):
                spec.requested_feats = list(spec.requested_feats or []) + [archetype_to_use]

        sheet = self.generator.generate(
            ancestry_name=spec.ancestry,
            class_name=spec.character_class,
            background_name=spec.background,
            archetype_name=archetype_to_use if min_level >= 2 else None,
            char_name=spec.char_name,
            level=min_level,
            use_dedication=bool(archetype_to_use) and min_level >= 2,
            heritage_name=spec.heritage,
            subclass_name=spec.subclass,
            concept_text=spec.raw_text,
            requested_feats=spec.requested_feats,
            deity_name=spec.deity,
            domain_name=spec.domain,
            build_spec=spec,
        )

        # Verify companion requirement was satisfied; bump to Level 2 if needed
        if spec.wants_companion and sheet.companion is None and min_level < 2:
            min_level = 2
            reqs.append(LevelRequirement("Archetype companion unlock", 2))
            fallback_arch = archetype_to_use or spec.archetype or "Beastmaster"
            spec.archetype = fallback_arch
            sheet = self.generator.generate(
                ancestry_name=spec.ancestry,
                class_name=spec.character_class,
                background_name=spec.background,
                archetype_name=fallback_arch,
                char_name=spec.char_name,
                level=min_level,
                use_dedication=True,
                heritage_name=spec.heritage,
                subclass_name=spec.subclass,
                concept_text=spec.raw_text,
                requested_feats=spec.requested_feats,
                deity_name=spec.deity,
                domain_name=spec.domain,
                build_spec=spec,
            )

        payload = sheet.model_dump()
        if spec.char_name:
            payload["name"] = spec.char_name
            payload["char_name"] = spec.char_name
        if spec.deity and not (isinstance(payload.get("deity"), dict) and payload["deity"].get("name")):
            from app.engine.deities import get_deity
            _d = get_deity(spec.deity)
            payload["deity"] = _d if isinstance(_d, dict) and _d.get("name") else {"name": spec.deity}
        payload["concept_resolution"] = {
            "concept_text": spec.raw_text,
            "minimum_level": min_level,
            "extracted": {
                "ancestry": spec.ancestry or payload.get("ancestry"),
                "heritage": spec.heritage or payload.get("heritage"),
                "background": spec.background or payload.get("background"),
                "character_class": spec.character_class or payload.get("character_class"),
                "subclass": spec.subclass or payload.get("subclass"),
                "archetype": spec.archetype or payload.get("archetype"),
                "wants_companion": spec.wants_companion,
                "requested_feats": spec.requested_feats,
                "requested_spells": spec.requested_spells,
                "requested_skills": spec.requested_skills,
                "requested_weapons": spec.requested_weapons,
                "requested_armor": spec.requested_armor,
                "preferred_attribute": spec.preferred_attribute,
            },
            "level_drivers": [
                {"reason": r.reason, "min_level": r.min_level}
                for r in sorted(reqs, key=lambda x: (-x.min_level, x.reason))
            ],
        }
        return payload
