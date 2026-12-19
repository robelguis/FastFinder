from pydantic import BaseModel, field_validator, Field, ConfigDict
from typing import List, Optional, Dict, Any, Union

class AttributeModifiers(BaseModel):
    strength: int = Field(..., alias="str")
    dexterity: int = Field(..., alias="dex")
    constitution: int = Field(..., alias="con")
    intelligence: int = Field(..., alias="int")
    wisdom: int = Field(..., alias="wis")
    charisma: int = Field(..., alias="cha")

    model_config = ConfigDict(populate_by_name=True)
class Proficiency(BaseModel):
    rank: int          # 0=Untrained, 2=Trained, 4=Expert, 6=Master, 8=Legendary
    rank_letter: str   # U, T, E, M, L
    modifier: int

class Defenses(BaseModel):
    ac: int
    shield_bonus: int = 0
    hp: int
    fortitude: Proficiency
    reflex: Proficiency
    will: Proficiency

class SkillEntry(BaseModel):
    name: str
    attribute: str
    rank: int
    rank_letter: str
    modifier: int


class Strike(BaseModel):
    name: str
    attack_bonus: Union[str, int] = ""
    damage: str = "1d6"
    damage_dice: str = "1d6"
    damage_type: str = "slashing"
    traits: Optional[List[str]] = []
    map_second: Union[str, int] = ""
    map_third: Union[str, int] = ""
    bespoke: bool = False

    @field_validator('attack_bonus', 'map_second', 'map_third', mode='before')
    @classmethod
    def coerce_to_str(cls, v):
        if v is not None:
            return str(v)
        return ""

    @field_validator('damage', 'damage_dice', 'damage_type', mode='before')
    @classmethod
    def coerce_damage_fields(cls, v):
        if v is not None and str(v).strip() != "":
            return str(v)
        return "1d6"

    @field_validator('damage', mode='before')
    @classmethod
    def coerce_damage(cls, v):
        if v is not None and str(v).strip() != "":
            return str(v)
        return "1d6"

class Item(BaseModel):
    name: str
    bulk: Union[str, float, int] = "0"
    cost_sp: Optional[int] = 0

ItemEntry = Item

class ConsumableItem(BaseModel):
    name: str
    quantity: int = 1
    item_type: str = "potion"
    bulk: Union[str, float, int] = "L"
    description: str = ""

class Wealth(BaseModel):
    pp: int = 0
    gp: int = 0
    sp: int = 0
    cp: int = 0
    formatted: str = ""

CurrencyPurse = Wealth

class EquipmentLoadout(BaseModel):
    weapons: List[Item] = []
    armor: Optional[Item] = None
    shield: Optional[Item] = None
    gear: List[str] = []
    consumables: List[ConsumableItem] = []
    money: Wealth = Wealth()
    strikes: List[Strike] = []

class SpellSummary(BaseModel):
    name: str
    rank: int
    actions: str
    languages: List[str] = ["Common"]
    traits: List[str] = []
    range: Optional[str] = None
    targets: Optional[str] = None
    defense: Optional[str] = None
    description: str

SpellEntry = SpellSummary

class SpellSlotTracker(BaseModel):
    rank: int
    max_slots: int
    used_slots: int = 0

class SpellcastingData(BaseModel):
    tradition: str
    casting_attribute: str
    spell_dc: int
    spell_attack: int
    cantrips: List[SpellSummary] = []
    rank_1_spells: List[SpellSummary] = []
    rank_2_spells: List[SpellSummary] = []
    rank_3_spells: List[SpellSummary] = []
    rank_4_spells: List[SpellSummary] = []
    rank_5_spells: List[SpellSummary] = []
    rank_6_spells: List[SpellSummary] = []
    rank_7_spells: List[SpellSummary] = []
    rank_8_spells: List[SpellSummary] = []
    rank_9_spells: List[SpellSummary] = []
    rank_10_spells: List[SpellSummary] = []
    slots: List[SpellSlotTracker] = []

SpellcastingLoadout = SpellcastingData

class FocusSpellData(BaseModel):
    focus_points: int = 1
    max_focus_points: int = 1
    tradition: str = "Divine"
    casting_attribute: str = "CHA"
    spell_dc: int = 10
    spell_attack: int = 0
    spells: List[SpellSummary] = []
    # Oracle Remaster fields:
    cursebound_limit: Optional[int] = None
    curse_mystery: Optional[str] = None
    cursebound_effects: Optional[Dict[str, str]] = None

class PartnerCreatureData(BaseModel):
    name: str
    creature_type: str
    sub_type: str
    stage: str
    size: str
    speed: str
    ac: int
    hp: Union[int, str]
    fortitude: int
    reflex: int
    will: int
    perception: int
    strikes: List[Strike] = []
    primary_ability: str
    secondary_ability: Optional[str] = None
    languages: List[str] = ["Common"]
    traits: List[str] = []
    senses: str = "Low-Light Vision, Scent (Imprecise) 30 ft"
    attributes: Optional[Dict[str, int]] = None
    skills: Optional[Dict[str, int]] = None
    support_benefit: Optional[str] = None
    advanced_maneuver: Optional[str] = None

AnimalCompanionData = PartnerCreatureData

class DeitySummary(BaseModel):
    name: str
    category: str = ""
    attributes: List[str] = []
    sanctification: Dict[str, Any] = {}
    domains: Dict[str, List[str]] = {}
    font: List[str] = []
    favored_weapon: Optional[str] = None
    skill: Optional[str] = None
    chosen_domains: List[str] = []
    domain_spells: List[str] = []

class SubclassSummary(BaseModel):
    title: str
    name: str
    description: str

class FeatSummary(BaseModel):
    id: str
    name: str
    category: str
    action_cost: Optional[int] = None
    languages: List[str] = ["Common"]
    traits: List[str] = []
    description: str
    chosen_skills: Optional[List[str]] = None

class CharacterSheet(BaseModel):
    name: str
    level: int = 1
    ancestry: str
    ancestry_description: Optional[str] = None
    heritage: Optional[str] = None
    background: str
    background_description: Optional[str] = None
    origin: Optional[str] = None
    character_class: str
    subclass: Optional[SubclassSummary] = None
    deity: Optional[DeitySummary] = None
    archetype: Optional[str] = None
    archetype_description: Optional[str] = None
    size: str
    speed: int
    attributes: AttributeModifiers
    defenses: Defenses
    perception: Proficiency
    senses: List[str] = []
    all_skills: List[SkillEntry] = []
    equipment: EquipmentLoadout
    spellcasting: Optional[SpellcastingData] = None
    focus_spells: Optional[FocusSpellData] = None
    companion: Optional[PartnerCreatureData] = None
    additional_partners: List[PartnerCreatureData] = []
    feats: List[FeatSummary] = []
    languages: List[str] = ["Common"]
    traits: List[str] = []
