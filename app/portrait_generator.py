import base64
import hashlib
import io
import os
import re
import urllib.parse
import urllib.request
from collections import deque
from typing import Any, Dict

from google import genai
from google.genai import types

try:
    from PIL import Image
except ImportError:
    Image = None

DEFAULT_PORTRAIT_MODEL = "gemini-2.5-flash-image"


class PortraitGenerationError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


def _is_quota_error(exc: Exception) -> bool:
    msg = str(exc or "").lower()
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return (
        str(code) == "429"
        or "429" in msg
        or "resource_exhausted" in msg
        or "quota exceeded" in msg
    )


def _strip_outer_background(raw_bytes: bytes, tolerance: int = 16) -> tuple[bytes, str]:
    if Image is None:
        return raw_bytes, "image/png"
    try:
        img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    except Exception:
        return raw_bytes, "image/png"
    w, h = img.size
    if w < 4 or h < 4:
        return raw_bytes, "image/png"
    pixels = img.load()
    corners = [pixels[0, 0][:3], pixels[w - 1, 0][:3], pixels[0, h - 1][:3], pixels[w - 1, h - 1][:3]]
    bg_rgb = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    # Only strip if the outer corners are actually a light/neutral backdrop
    if sum(bg_rgb) < 540:
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue(), "image/png"

    def _matches(rgb: tuple[int, int, int]) -> bool:
        r, g, b = rgb
        max_c = max(r, g, b)
        min_c = min(r, g, b)
        # Require low saturation so colorful armor/cloaks/wings aren't flooded
        if (max_c - min_c) > 28:
            return False
        return all(abs(rgb[i] - bg_rgb[i]) <= tolerance for i in range(3))

    visited = [[False] * h for _ in range(w)]
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if not visited[x][y] and _matches(pixels[x, y][:3]):
                visited[x][y] = True
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if not visited[x][y] and _matches(pixels[x, y][:3]):
                visited[x][y] = True
                q.append((x, y))
    while q:
        cx, cy = q.popleft()
        pixels[cx, cy] = (0, 0, 0, 0)
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h and not visited[nx][ny] and _matches(pixels[nx, ny][:3]):
                visited[nx][ny] = True
                q.append((nx, ny))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), "image/png"


def _extract_label(val: Any, fallback: str = "") -> str:
    if isinstance(val, dict):
        return str(val.get("name") or val.get("title") or fallback).strip()
    if val is None:
        return fallback
    return str(val).strip() or fallback


_ANCESTRY_VISUALS = {
    "skeleton": "undead skeletal warrior with exposed bone skull, jaw, and ribcage",
    "dragonet": "small winged miniature dragon with scaled wings, horns, and sharp teeth",
    "tengu": "corvid bird-folk humanoid with dark feathers, beak, and taloned feet",
    "surki": "chitinous insectoid humanoid with compound eyes, antennae, and carapaced limbs",
    "automaton": "ancient clockwork and stone construct humanoid with glowing core seams",
    "leshy": "small plant-folk spirit humanoid with leaf foliage, bark skin, and vine limbs",
    "yaoguai": "mythic awakened nature spirit humanoid with gnarled bark, blooming branches, and glowing primal eyes",
    "awakened animal": "upright anthropomorphic wild beast humanoid in adventurer gear",
    "conrasu": "wooden humanoid exoskeleton housing a glowing cosmic orb core with thorny branches",
    "ghoran": "floral plant-folk humanoid with layered petal crest and woody sinew",
    "poppet": "small stitched cloth and wooden clockwork doll construct adventurer",
    "kitsune": "fox-folk humanoid with pointed fox ears and bushy fox tail",
    "catfolk": "feline humanoid with fur, cat ears, and tail",
    "lizardfolk": "reptilian humanoid with scales, snout, and heavy tail",
    "ratfolk": "small rodent humanoid with whiskers, ears, and tail",
    "kobold": "small draconic reptilian humanoid with horns and scaly snout",
    "anadi": "humanoid with subtle spider-like eyes and woven silk garments",
    "strix": "winged humanoid with large dark feathered wings and pointed ears",
    "fetchling": "pale shadow-touched humanoid with glowing eyes and wispy dark aura",
    "orc": "muscular orc with tusks and rugged build",
    "goblin": "small wiry goblin with large ears and wide grin",
    "dwarf": "stocky bearded dwarf with broad shoulders",
    "elf": "slender elf with pointed ears",
    "gnome": "small lively gnome with expressive features",
    "halfling": "small nimble halfling",
    "human": "human adventurer",
}

_HERITAGE_VISUALS = {
    "awakened plant": "living bark skin, blooming vines, moss, and leafy branches",
    "awakened beast": "bestial features, fur, and wild fangs",
    "awakened object": "animated antique relic body with carved wood and brass",
    "metallic": "gleaming metallic scales",
    "brutal": "heavy battle-scarred bone frame",
    "woodland": "forest-garbed woodland",
    "arctic": "frost-rimed winter",
    "volcanic": "ember-veined ash",
}

_COMPANION_VISUALS = {
    "owl": "small feathered owl perched nearby",
    "wolf": "gray wolf companion beside them",
    "hound": "hunting hound companion beside them",
    "dog": "loyal dog companion beside them",
    "bear": "brown bear companion beside them",
    "cat": "panther feline companion beside them",
    "bird": "bird of prey companion nearby",
    "drake": "small drake companion nearby",
    "eidolon": "construct guardian eidolon with golden-gilded plating and heavy fists",
    "construct": "gilded construct sentinel with heavy fists and joints",
}


def _visual_ancestry_phrase(anc_label: str, her_label: str) -> str:
    anc_low = (anc_label or "").lower()
    her_low = (her_label or "").lower()
    combined = f"{her_low} {anc_low}"

    base = None
    for key, desc in _ANCESTRY_VISUALS.items():
        if re.search(rf"\b{re.escape(key)}\b", anc_low):
            base = desc
            break
    if not base:
        for key, desc in _ANCESTRY_VISUALS.items():
            if re.search(rf"\b{re.escape(key)}\b", combined):
                base = desc
                break
    if not base:
        clean_anc = re.sub(r"\([^)]*\)", "", anc_label or "").strip() or "fantasy humanoid"
        base = clean_anc.lower()

    her_traits = []
    for key, desc in _HERITAGE_VISUALS.items():
        if re.search(rf"\b{re.escape(key)}\b", her_low):
            her_traits.append(desc)

    if her_traits:
        return f"{base} with {', '.join(her_traits)}"
    return base


def _visual_gear_phrases(d: Dict[str, Any]) -> list[str]:
    phrases: list[str] = []
    eq = d.get("equipment") if isinstance(d.get("equipment"), dict) else {}

    armor = _extract_label(eq.get("armor") or d.get("armor"), "")
    shield = _extract_label(eq.get("shield") or d.get("shield"), "")
    raw_strikes = eq.get("strikes") or d.get("strikes") or eq.get("weapons") or []
    strikes = [_extract_label(s, "") for s in raw_strikes if _extract_label(s, "")]

    if armor:
        a_low = armor.lower()
        if "plate" in a_low:
            phrases.append("wearing heavy plate armor")
        elif "mail" in a_low or "chain" in a_low:
            phrases.append("wearing chainmail")
        elif "leather" in a_low or "hide" in a_low:
            phrases.append("wearing worn leather armor")
        else:
            cleaned_a = re.sub(r"^[+0-9]+\s*(resilient|potency)?\s*", "", a_low).strip()
            if cleaned_a:
                phrases.append(f"wearing {cleaned_a}")

    if shield:
        s_low = shield.lower()
        if "buckler" in s_low:
            phrases.append("with a small buckler")
        elif "tower" in s_low:
            phrases.append("with a tall tower shield")
        elif "wood" in s_low or "wooden" in s_low:
            phrases.append("with a round wooden shield")
        else:
            phrases.append("with a shield")

    seen_weapons: list[str] = []
    for raw_w in strikes:
        w_clean = re.sub(
            r"\b(\+[0-9]+|striking|major|greater|moderate|lesser|flaming|frost|shock|corrosive|thundering|returning|ghost touch|shifting)\b",
            "",
            raw_w.lower(),
        )
        w_clean = re.sub(r"\s+", " ", w_clean).strip()
        if not w_clean or any(k in w_clean for k in ("fist", "claw", "bite", "jaw", "tail", "wing", "unarmed")):
            continue
        if w_clean not in seen_weapons:
            seen_weapons.append(w_clean)
        if len(seen_weapons) >= 2:
            break

    if seen_weapons:
        phrases.append(f"holding {' and '.join(seen_weapons)}")

    return phrases


def _visual_partner_phrases(d: Dict[str, Any]) -> list[str]:
    out: list[str] = []
    raw_partners = []
    if isinstance(d.get("companion"), dict) and d["companion"].get("name"):
        raw_partners.append(d["companion"])
    if isinstance(d.get("additional_partners"), list):
        for p in d["additional_partners"]:
            if isinstance(p, dict) and p.get("name"):
                raw_partners.append(p)

    for p in raw_partners[:2]:
        blob = " ".join(
            str(p.get(k) or "")
            for k in ("name", "creature_type", "sub_type", "species", "kind", "role")
        ).lower()
        matched = None
        for key, desc in _COMPANION_VISUALS.items():
            if re.search(rf"\b{re.escape(key)}\b", blob):
                matched = desc
                break
        if matched and matched not in out:
            out.append(matched)
    return out


def build_highland_realism_prompt(char_data: Dict[str, Any]) -> str:
    d = char_data or {}
    anc_name = _extract_label(d.get("ancestry"), "")
    her_name = _extract_label(d.get("heritage"), "")
    cls_name = _extract_label(d.get("class") or d.get("character_class"), "")
    arch_name = _extract_label(d.get("archetype"), "")

    subject = _visual_ancestry_phrase(anc_name, her_name)
    role_bits = [x.lower() for x in (cls_name, arch_name) if x]
    if role_bits:
        subject = f"{subject}, {' '.join(dict.fromkeys(role_bits))}"

    details = _visual_gear_phrases(d) + _visual_partner_phrases(d)
    detail_str = f", {', '.join(details)}" if details else ""

    return (
        f"Full-body fantasy character illustration of a {subject}{detail_str}. "
        f"Highland realism painting style, crisp details, solid plain light off-white background, "
        f"no scenery, no text."
    )


def _character_seed(char_data: Dict[str, Any]) -> int:
    d = char_data or {}
    key = "|".join([
        str(d.get("name") or ""),
        str(d.get("level") or ""),
        _extract_label(d.get("ancestry")),
        _extract_label(d.get("heritage")),
        _extract_label(d.get("class") or d.get("character_class")),
        _extract_label(d.get("archetype")),
        str(d.get("portrait_nonce") or ""),
    ])
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _fetch_pollinations_portrait(prompt: str, seed: int) -> bytes:
    encoded = urllib.parse.quote(prompt)
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=512&height=680&seed={seed}&nologo=true"
    req = urllib.request.Request(url, headers={"User-Agent": "FastFinder/1.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = resp.read()
    if not data:
        raise PortraitGenerationError("Fallback portrait provider returned empty data.", status_code=502)
    return data


def generate_character_portrait(char_data: Dict[str, Any]) -> Dict[str, Any]:
    prompt = build_highland_realism_prompt(char_data or {})
    seed = _character_seed(char_data or {})
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    model_name = (os.getenv("PORTRAIT_MODEL") or DEFAULT_PORTRAIT_MODEL).strip() or DEFAULT_PORTRAIT_MODEL
    allow_fallback = (os.getenv("PORTRAIT_FALLBACK_POLLINATIONS") or "true").strip().lower() not in {"0", "false", "no"}

    if api_key:
        try:
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_modalities=["IMAGE"]),
            )
            for cand in (getattr(resp, "candidates", None) or []):
                for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                    inline = getattr(part, "inline_data", None)
                    if inline and getattr(inline, "data", None):
                        raw = base64.b64decode(inline.data) if isinstance(inline.data, str) else inline.data
                        cleaned, mime = _strip_outer_background(raw)
                        return {
                            "image_base64": base64.b64encode(cleaned).decode("ascii"),
                            "mime_type": mime,
                            "style": "Highland realism",
                            "model": model_name,
                        }
        except Exception as exc:
            if not allow_fallback:
                if _is_quota_error(exc):
                    raise PortraitGenerationError(
                        f"Gemini image quota exceeded (429 RESOURCE_EXHAUSTED) for model '{model_name}'.",
                        status_code=429,
                    ) from exc
                raise PortraitGenerationError(str(exc), status_code=500) from exc

    if allow_fallback:
        try:
            raw = _fetch_pollinations_portrait(prompt, seed)
            cleaned, mime = _strip_outer_background(raw)
            return {
                "image_base64": base64.b64encode(cleaned).decode("ascii"),
                "mime_type": mime,
                "style": "Highland realism",
                "model": "pollinations-fallback",
            }
        except Exception as exc:
            raise PortraitGenerationError(f"Portrait generation failed: {exc}", status_code=502) from exc

    raise PortraitGenerationError("Missing GEMINI_API_KEY or GOOGLE_API_KEY.", status_code=503)
