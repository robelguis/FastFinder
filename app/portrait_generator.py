import uuid
import base64
import hashlib
import io
import json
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


MAX_PORTRAIT_WIDTH = 768
MAX_PORTRAIT_HEIGHT = 1024


def _clamp_portrait_dimensions(img: "Image.Image") -> "Image.Image":
    if Image is None or img is None:
        return img
    w, h = img.size
    if w > MAX_PORTRAIT_WIDTH or h > MAX_PORTRAIT_HEIGHT:
        resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
        img = img.copy()
        img.thumbnail((MAX_PORTRAIT_WIDTH, MAX_PORTRAIT_HEIGHT), resample)
    return img


def _strip_outer_background(raw_bytes: bytes, tolerance: int = 34) -> tuple[bytes, str]:
    """Removes solid/studio backgrounds (including interior pockets between limbs/weapons) with soft alpha edges."""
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

    # Sample border pixels to estimate the dominant backdrop color accurately
    border_samples: list[tuple[int, int, int]] = []
    step_x = max(1, w // 32)
    step_y = max(1, h // 32)
    for x in range(0, w, step_x):
        border_samples.append(pixels[x, 0][:3])
        border_samples.append(pixels[x, h - 1][:3])
    for y in range(0, h, step_y):
        border_samples.append(pixels[0, y][:3])
        border_samples.append(pixels[w - 1, y][:3])

    bg_rgb = tuple(
        sorted(s[i] for s in border_samples)[len(border_samples) // 2]
        for i in range(3)
    )
    bg_is_neutral = (max(bg_rgb) - min(bg_rgb)) <= 36
    tol_sq = tolerance * tolerance

    def _color_dist_sq(rgb: tuple[int, int, int]) -> int:
        dr = rgb[0] - bg_rgb[0]
        dg = rgb[1] - bg_rgb[1]
        db = rgb[2] - bg_rgb[2]
        return dr * dr + dg * dg + db * db

    def _is_bg_candidate(rgb: tuple[int, int, int], strict_scale: float = 1.0) -> bool:
        if bg_is_neutral and (max(rgb) - min(rgb)) > 42:
            return False
        return _color_dist_sq(rgb) <= int(tol_sq * strict_scale)

    # Pass 1: 8-directional flood fill from all image borders
    visited = [[False] * h for _ in range(w)]
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if not visited[x][y] and _is_bg_candidate(pixels[x, y][:3], 1.15):
                visited[x][y] = True
                q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if not visited[x][y] and _is_bg_candidate(pixels[x, y][:3], 1.15):
                visited[x][y] = True
                q.append((x, y))

    while q:
        cx, cy = q.popleft()
        pixels[cx, cy] = (0, 0, 0, 0)
        for nx in range(max(0, cx - 1), min(w, cx + 2)):
            for ny in range(max(0, cy - 1), min(h, cy + 2)):
                if not visited[nx][ny] and _is_bg_candidate(pixels[nx][ny][:3], 1.0):
                    visited[nx][ny] = True
                    q.append((nx, ny))

    # Pass 2: Remove enclosed interior background pockets (between legs, under arms, inside bow/shield gaps)
    if bg_is_neutral and sum(bg_rgb) >= 600:
        for y in range(1, h - 1):
            for x in range(1, w - 1):
                r, g, b, a = pixels[x, y]
                if a > 0 and (max(r, g, b) - min(r, g, b)) <= 24 and _color_dist_sq((r, g, b)) <= int(tol_sq * 0.55):
                    pixels[x, y] = (0, 0, 0, 0)

    # Pass 3: Feather edge pixels bordering transparency to eliminate white fringe halos
    edge_updates: list[tuple[int, int, tuple[int, int, int, int]]] = []
    feather_tol_sq = int(tol_sq * 1.85)
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            r, g, b, a = pixels[x, y]
            if a == 0:
                continue
            transparent_neighbors = 0
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if pixels[nx, ny][3] == 0:
                    transparent_neighbors += 1
            if transparent_neighbors > 0:
                dist_sq = _color_dist_sq((r, g, b))
                if dist_sq <= feather_tol_sq:
                    alpha_ratio = min(1.0, max(0.0, (dist_sq / max(1, feather_tol_sq)) ** 0.75))
                    new_a = int(a * alpha_ratio)
                    edge_updates.append((x, y, (r, g, b, new_a)))
    for x, y, rgba in edge_updates:
        pixels[x, y] = rgba

    img = _clamp_portrait_dimensions(img)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), "image/png"
def _extract_label(val: Any, fallback: str = "") -> str:
    if isinstance(val, dict):
        return str(val.get("name") or val.get("title") or fallback).strip()
    if val is None:
        return fallback
    return str(val).strip() or fallback


def _clean_label(val: Any) -> str:
    if isinstance(val, dict):
        raw = val.get("name") or val.get("title") or val.get("label") or ""
    elif val is None:
        raw = ""
    else:
        raw = str(val)
    return re.sub(r"\s+", " ", raw).strip()


def _extract_traits(d: Dict[str, Any]) -> list[str]:
    traits: list[str] = []
    for key in ("traits", "ancestry_traits", "heritage_traits"):
        raw = d.get(key)
        if isinstance(raw, (list, tuple, set)):
            for item in raw:
                lbl = _clean_label(item).lower()
                if lbl and lbl not in traits:
                    traits.append(lbl)
    return traits


def _extract_gear_summary(d: Dict[str, Any]) -> list[str]:
    eq = d.get("equipment") if isinstance(d.get("equipment"), dict) else {}
    parts: list[str] = []

    armor = _clean_label(eq.get("armor") or d.get("armor"))
    if armor:
        armor_clean = re.sub(
            r"\b(\+[0-9]+|potency|resilient|greater|major|moderate|lesser)\b",
            "",
            armor,
            flags=re.IGNORECASE,
        )
        armor_clean = re.sub(r"\s+", " ", armor_clean).strip(" ,.-")
        if armor_clean:
            parts.append(f"wearing {armor_clean}")

    shield = _clean_label(eq.get("shield") or d.get("shield"))
    if shield:
        shield_clean = re.sub(
            r"\b(\+[0-9]+|sturdy|greater|major|moderate|lesser)\b",
            "",
            shield,
            flags=re.IGNORECASE,
        )
        shield_clean = re.sub(r"\s+", " ", shield_clean).strip(" ,.-")
        if shield_clean:
            parts.append(f"with a {shield_clean}")

    raw_weapons = []
    for source in (eq.get("strikes"), d.get("strikes"), eq.get("weapons"), d.get("weapons")):
        if isinstance(source, list):
            raw_weapons.extend(source)

    weapons: list[str] = []
    for w in raw_weapons:
        w_name = _clean_label(w)
        if not w_name:
            continue
        w_clean = re.sub(
            r"\b(\+[0-9]+|striking|major|greater|moderate|lesser|flaming|frost|shock|corrosive|thundering|returning|ghost\s+touch|shifting|holy|unholy|anarchic|axiomatic)\b",
            "",
            w_name,
            flags=re.IGNORECASE,
        )
        w_clean = re.sub(r"\s+", " ", w_clean).strip(" ,.-")
        if not w_clean:
            continue
        if re.search(r"\b(fist|claw|bite|jaw|fang|talon|horn|hoof|tail|wing|unarmed)\b", w_clean, flags=re.IGNORECASE):
            continue
        if w_clean.lower() not in {x.lower() for x in weapons}:
            weapons.append(w_clean)
        if len(weapons) >= 2:
            break

    if weapons:
        parts.append(f"wielding {' and '.join(weapons)}")

    return parts


def _extract_companion_summary(d: Dict[str, Any]) -> list[str]:
    partners = []
    if isinstance(d.get("companion"), dict) and d["companion"]:
        partners.append(d["companion"])
    if isinstance(d.get("additional_partners"), list):
        for p in d["additional_partners"]:
            if isinstance(p, dict) and p:
                partners.append(p)

    summaries: list[str] = []
    for p in partners[:2]:
        p_kind = (
            _clean_label(p.get("creature_type"))
            or _clean_label(p.get("sub_type"))
            or _clean_label(p.get("species"))
            or _clean_label(p.get("kind"))
            or _clean_label(p.get("role"))
            or _clean_label(p.get("name"))
        )
        if p_kind and p_kind.lower() not in {s.lower() for s in summaries}:
            summaries.append(f"accompanied by a {p_kind}")
    return summaries


def build_highland_realism_prompt(char_data: Dict[str, Any]) -> str:
    d = char_data or {}
    ancestry = _clean_label(d.get("ancestry"))
    heritage = _clean_label(d.get("heritage"))
    char_class = _clean_label(d.get("class") or d.get("character_class"))
    archetype = _clean_label(d.get("archetype"))
    traits = _extract_traits(d)

    lineage_bits: list[str] = []
    if heritage and ancestry and heritage.lower() != ancestry.lower():
        lineage_bits.append(f"{heritage} {ancestry}")
    elif ancestry:
        lineage_bits.append(ancestry)
    elif heritage:
        lineage_bits.append(heritage)

    if traits:
        notable_traits = [t for t in traits if t not in " ".join(lineage_bits).lower()][:3]
        if notable_traits:
            lineage_bits.append(f"({', '.join(notable_traits)} traits)")

    subject = " ".join(lineage_bits).strip() or "fantasy adventurer"

    role_parts: list[str] = []
    if char_class:
        role_parts.append(char_class)
    if archetype and archetype.lower() != char_class.lower():
        role_parts.append(f"{archetype} archetype")

    subject_clause = f"{subject} {' / '.join(role_parts)}".strip()
    visual_details = _extract_gear_summary(d) + _extract_companion_summary(d)
    details_clause = f", {', '.join(visual_details)}" if visual_details else ""

    return (
        f"Full-body Pathfinder 2e Remaster character illustration of a {subject_clause}{details_clause}, "
        f"rendered in authentic Paizo Pathfinder ancestry character art style blended with grounded daytime highland realism. "
        f"True-to-canon {ancestry or 'Pathfinder'} anatomy, silhouette, and proportions, tactile weathered leather, iron, cloth, and natural textures, "
        f"crisp natural daylight, isolated cutout character on a pure solid #FFFFFF white background, no scenery, no ground shadow, no text, no watermark."
    )


def _character_seed(char_data: Dict[str, Any]) -> int:
    d = char_data or {}
    key = "|".join([
        _clean_label(d.get("name")),
        str(d.get("level") or ""),
        _clean_label(d.get("ancestry")),
        _clean_label(d.get("heritage")),
        _clean_label(d.get("class") or d.get("character_class")),
        _clean_label(d.get("archetype")),
        str(d.get("portrait_nonce") or ""),
    ])
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _sanitize_fallback_prompt(prompt: str, max_len: int = 220) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 ,.-]+", " ", prompt or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rsplit(" ", 1)[0].strip(" ,.-")
    return cleaned or "fantasy adventurer portrait highland realism"


def _is_unarmed_strike(label: str) -> bool:
    return bool(
        re.search(
            r"\b(unarmed|fist|claw|claws|bite|jaw|jaws|fang|fangs|talon|talons|horn|horns|hoof|hooves|tail|wing|wings|thorn|thorns|spine|spines|slam|tendril|tentacle|hooves)\b",
            label or "",
            flags=re.IGNORECASE,
        )
    )


def _normalize_weapon_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(name or "")).strip()
    cleaned = re.sub(r"^[+-]\d+\s+", "", cleaned)
    cleaned = re.sub(r"\b(potency|striking|greater striking|major striking|returning|ghost touch|shifting|flaming|frost|shock|corrosive|thundering|holy|unholy|anarchic|axiomatic)\b", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _stringify_companion(val: Any) -> str:
    if not val:
        return ""
    if isinstance(val, str):
        return val.strip().lower()
    if isinstance(val, dict):
        return _clean_label(val).lower()
    if isinstance(val, list):
        parts = [_clean_label(x).strip() for x in val if _clean_label(x).strip()]
        return " | ".join(sorted(p.lower() for p in parts))
    return str(val).strip().lower()


def compute_portrait_visual_signature(char_data: Dict[str, Any]) -> str:
    """Signature of only the sheet elements that visually change a character's loadout or companions."""
    d = char_data or {}
    eq = d.get("equipment") if isinstance(d.get("equipment"), dict) else {}
    weapons = []
    for src_list in (eq.get("strikes"), d.get("strikes"), eq.get("weapons"), d.get("weapons")):
        if isinstance(src_list, list):
            for item in src_list:
                if isinstance(item, dict):
                    traits_text = " ".join(str(t) for t in (item.get("traits") or []))
                    if "unarmed" in traits_text.lower():
                        continue
                lbl = _clean_label(item)
                norm = _normalize_weapon_name(lbl)
                if norm and not _is_unarmed_strike(norm) and norm.lower() not in {w.lower() for w in weapons}:
                    weapons.append(norm)
    sig_payload = {
        "ancestry": _clean_label(d.get("ancestry")).lower(),
        "heritage": _clean_label(d.get("heritage")).lower(),
        "armor": _normalize_weapon_name(_clean_label(eq.get("armor") or d.get("armor"))).lower(),
        "shield": _normalize_weapon_name(_clean_label(eq.get("shield") or d.get("shield"))).lower(),
        "weapons": sorted(w.lower() for w in weapons[:3]),
        "companion": _stringify_companion(_extract_companion_summary(d)),
    }
    raw_sig = json.dumps(sig_payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw_sig.encode("utf-8")).hexdigest()[:16]


def _stable_character_seed(char_data: Dict[str, Any]) -> int:
    """Seed anchored to core character identity + visual signature so leveling up keeps the character consistent."""
    d = char_data or {}
    core_key = "|".join(
        [
            str(d.get("id") or d.get("character_id") or "").strip().lower(),
            _clean_label(d.get("name")).lower(),
            _clean_label(d.get("ancestry")).lower(),
            _clean_label(d.get("heritage")).lower(),
            _clean_label(d.get("class") or d.get("character_class")).lower(),
            compute_portrait_visual_signature(d),
        ]
    )
    digest = hashlib.sha256(core_key.encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _lookup_remaster_ancestry_and_heritage(ancestry_name: str, heritage_name: str) -> tuple[str, str]:
    anc_desc = ""
    her_desc = ""
    anc_key = (ancestry_name or "").strip().lower()
    her_key = (heritage_name or "").strip().lower()

    try:
        from app.engine.generator import load_data
        for item in (load_data("ancestries.json") or []):
            if not isinstance(item, dict):
                continue
            item_name = str(item.get("name") or "").strip().lower()
            if anc_key and (item_name == anc_key or anc_key in item_name):
                anc_desc = re.sub(r"<[^>]+>", " ", str(item.get("description") or "")).strip()
                break
    except Exception:
        pass

    try:
        from app.engine.heritages import ANCESTRY_HERITAGES
        candidates = []
        if anc_key in ANCESTRY_HERITAGES:
            candidates.extend(ANCESTRY_HERITAGES.get(anc_key) or [])
        for k, h_list in ANCESTRY_HERITAGES.items():
            if anc_key and (anc_key in k.lower() or k.lower() in anc_key):
                candidates.extend(h_list or [])
        if not candidates:
            for h_list in ANCESTRY_HERITAGES.values():
                candidates.extend(h_list or [])
        for h in candidates:
            if not isinstance(h, dict):
                continue
            h_name = str(h.get("name") or "").strip().lower()
            if her_key and (h_name == her_key or her_key in h_name):
                her_desc = re.sub(r"<[^>]+>", " ", str(h.get("description") or "")).strip()
                break
    except Exception:
        pass

    return anc_desc, her_desc


def _build_closed_world_sheet_snapshot(d: Dict[str, Any]) -> Dict[str, Any]:
    eq = d.get("equipment") if isinstance(d.get("equipment"), dict) else {}
    strikes = []
    for src_list in (eq.get("strikes"), d.get("strikes"), eq.get("weapons"), d.get("weapons")):
        if isinstance(src_list, list):
            for item in src_list:
                if isinstance(item, dict):
                    traits_text = " ".join(str(t) for t in (item.get("traits") or []))
                    if "unarmed" in traits_text.lower():
                        continue
                lbl = _clean_label(item)
                norm_w = _normalize_weapon_name(lbl)
                if norm_w and not _is_unarmed_strike(norm_w) and norm_w not in strikes:
                    strikes.append(norm_w)
    anc_name = _clean_label(d.get("ancestry"))
    her_name = _clean_label(d.get("heritage"))
    remaster_anc_desc, remaster_her_desc = _lookup_remaster_ancestry_and_heritage(anc_name, her_name)
    raw_anc_desc = str(d.get("ancestry_description") or "").strip() or remaster_anc_desc
    raw_her_desc = str(d.get("heritage_description") or "").strip() or remaster_her_desc
    return {
        "ancestry": anc_name,
        "ancestry_description": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_anc_desc)).strip()[:700],
        "heritage": her_name,
        "heritage_description": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw_her_desc)).strip()[:400],
        "class": _clean_label(d.get("class") or d.get("character_class")),
        "archetype": _clean_label(d.get("archetype")),
        "armor": _clean_label(eq.get("armor") or d.get("armor")),
        "shield": _clean_label(eq.get("shield") or d.get("shield")),
        "weapons": strikes[:3],
        "companion": _extract_companion_summary(d),
    }


def _distill_sheet_visual_prompt(char_data: Dict[str, Any], account_id: str, api_token: str) -> str:
    """Uses Cloudflare Workers AI to translate sheet facts into literal visual anatomy with zero invented concepts."""
    fallback_prompt = build_highland_realism_prompt(char_data)
    snapshot = _build_closed_world_sheet_snapshot(char_data or {})
    if not snapshot.get("ancestry") and not snapshot.get("class"):
        return fallback_prompt

    distiller_model = (os.getenv("CLOUDFLARE_DISTILLER_MODEL") or "@cf/meta/llama-4-scout-17b-16e-instruct").strip()
    endpoint = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{distiller_model.lstrip('/')}"
    system_prompt = (
        "You convert a Pathfinder 2e Remaster character sheet JSON into ONE detailed image-generation prompt (65-95 words) blending authentic Paizo Pathfinder 2e ancestry character art with grounded highland realism. "
        "STRICT RULES: "
        "1. Anchor the character's silhouette, proportions, and physical anatomy strictly to official Pathfinder 2e ancestry and heritage canon using ancestry_description and heritage_description (for example, Leshy as small living botanical plant-folk with bark/vine/leaf body and foliage head rather than a generic human; Goblin with wide head and large ears; Dwarf/Elf/Gnome/Kobold/etc. in authentic Pathfinder proportions). Never output unexplained RPG proper nouns alone. "
        "2. Include ONLY the exact weapons, armor, shield, and companion/eidolon listed in the JSON, rendered with realistic proportions and proper grip. Do not invent extra weapons or animals. "
        "3. Combine Pathfinder's iconic expressive character design with grounded daytime highland realism: crisp natural light, weathered leather, hand-forged steel, woven wool, and organic bark/skin textures. "
        "4. Strip all numbers, +1 runes, and game mechanics. "
        "5. Output ONLY the prompt text, starting with 'Full-body Pathfinder 2e character art illustration of' and ending with 'blended Paizo Pathfinder ancestry style and highland realism, crisp edge silhouette, isolated on a pure solid #FFFFFF white background, no scenery, no ground shadow, no text.'"
    )
    payload = json.dumps(
        {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(snapshot, ensure_ascii=False)},
            ],
            "temperature": 0.0,
            "max_tokens": 220,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
            "User-Agent": "FastFinder/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        result = body.get("result") if isinstance(body.get("result"), dict) else body
        text = ""
        if isinstance(result, dict):
            text = str(result.get("response") or "").strip()
            if not text and isinstance(result.get("choices"), list) and result["choices"]:
                msg = result["choices"][0].get("message") or {}
                text = str(msg.get("content") or "").strip()
        text = re.sub(r"\s+", " ", text).strip(' "\'')
        if len(text) >= 25:
            return text[:900]
    except Exception:
        pass
    return fallback_prompt


def _encode_multipart_form(fields: Dict[str, str]) -> tuple[bytes, str]:
    boundary = f"----FastFinderBoundary{uuid.uuid4().hex}"
    chunks = []
    for k, v in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode("utf-8"))
        chunks.append(str(v).encode("utf-8"))
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _run_cloudflare_image_request(prompt: str, account_id: str, api_token: str, cf_model: str) -> tuple[bytes, str]:
    endpoint = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{cf_model.lstrip('/')}"
    model_lower = cf_model.lower()
    if "flux-2" in model_lower:
        body_bytes, content_type_hdr = _encode_multipart_form(
            {
                "prompt": prompt[:2048],
            }
        )
    else:
        body_bytes = json.dumps(
            {
                "prompt": prompt[:2048],
                "steps": 8,
            }
        ).encode("utf-8")
        content_type_hdr = "application/json"

    req = urllib.request.Request(
        endpoint,
        data=body_bytes,
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": content_type_hdr,
            "User-Agent": "FastFinder/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=55) as resp:
        raw_resp = resp.read()
        content_type = (resp.headers.get("Content-Type") or "").lower()

    if "image/" in content_type:
        if not raw_resp:
            raise PortraitGenerationError("Cloudflare Workers AI returned empty image bytes.", status_code=502)
        return raw_resp, cf_model

    body = json.loads(raw_resp.decode("utf-8"))
    if body.get("success") is False:
        errors = body.get("errors") or []
        detail = "; ".join(str(e.get("message") or e) for e in errors if isinstance(e, dict)) or str(errors)
        raise PortraitGenerationError(f"Cloudflare Workers AI error: {detail}", status_code=502)

    result = body.get("result") if isinstance(body.get("result"), dict) else body
    b64_img = result.get("image") if isinstance(result, dict) else None
    if not b64_img:
        raise PortraitGenerationError("Cloudflare Workers AI returned no image payload.", status_code=502)

    if isinstance(b64_img, str) and b64_img.startswith("data:"):
        _, b64_img = b64_img.split(",", 1)

    raw = base64.b64decode(b64_img)
    if not raw:
        raise PortraitGenerationError("Cloudflare Workers AI decoded empty image bytes.", status_code=502)
    return raw, cf_model


def _fetch_cloudflare_portrait(prompt: str, account_id: str, api_token: str, cf_model: str) -> tuple[bytes, str]:
    try:
        return _run_cloudflare_image_request(prompt, account_id, api_token, cf_model)
    except Exception as primary_err:
        fallback_cf = "@cf/black-forest-labs/flux-1-schnell"
        if cf_model.strip() != fallback_cf:
            try:
                return _run_cloudflare_image_request(prompt, account_id, api_token, fallback_cf)
            except Exception as fallback_err:
                raise PortraitGenerationError(
                    f"Primary ({cf_model}) failed: {primary_err} | Fallback ({fallback_cf}) failed: {fallback_err}",
                    status_code=502,
                ) from fallback_err
        raise


def _fetch_fal_portrait(prompt: str, seed: int, fal_key: str, fal_model: str) -> tuple[bytes, str]:
    endpoint = f"https://fal.run/{fal_model.lstrip('/')}"
    payload = json.dumps(
        {
            "prompt": prompt,
            "seed": int(seed) % 2147483647,
            "image_size": "portrait_4_3",
            "num_images": 1,
            "sync_mode": True,
            "output_format": "png",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Authorization": f"Key {fal_key}",
            "Content-Type": "application/json",
            "User-Agent": "FastFinder/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    images = body.get("images") or []
    if not images or not isinstance(images[0], dict) or not images[0].get("url"):
        raise PortraitGenerationError("fal.ai returned no image output.", status_code=502)

    img_url = str(images[0]["url"])
    if img_url.startswith("data:"):
        _, b64_part = img_url.split(",", 1)
        raw = base64.b64decode(b64_part)
    else:
        img_req = urllib.request.Request(img_url, headers={"User-Agent": "FastFinder/1.0"})
        with urllib.request.urlopen(img_req, timeout=30) as img_resp:
            raw = img_resp.read()

    if not raw:
        raise PortraitGenerationError("fal.ai returned empty image bytes.", status_code=502)
    return raw, fal_model


def _fetch_pollinations_portrait(prompt: str, seed: int) -> bytes:
    short_prompt = _sanitize_fallback_prompt(prompt)
    encoded = urllib.parse.quote(short_prompt)
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=512&height=680&seed={seed}&nologo=true"
    req = urllib.request.Request(url, headers={"User-Agent": "FastFinder/1.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = resp.read()
    if not data:
        raise PortraitGenerationError("Fallback portrait provider returned empty data.", status_code=502)
    return data


def generate_character_portrait(char_data: Dict[str, Any]) -> Dict[str, Any]:
    prompt = build_highland_realism_prompt(char_data or {})
    vis_sig = compute_portrait_visual_signature(char_data or {})
    seed = _stable_character_seed(char_data or {})
    cf_account_id = (os.getenv("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    cf_api_token = (os.getenv("CLOUDFLARE_API_TOKEN") or "").strip()
    cf_model = (os.getenv("CLOUDFLARE_PORTRAIT_MODEL") or "@cf/black-forest-labs/flux-2-klein-9b").strip() or "@cf/black-forest-labs/flux-2-klein-9b"
    fal_key = (os.getenv("FAL_KEY") or "").strip()
    fal_model = (os.getenv("FAL_PORTRAIT_MODEL") or "fal-ai/flux-2/flash").strip() or "fal-ai/flux-2/flash"
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    model_name = (os.getenv("PORTRAIT_MODEL") or DEFAULT_PORTRAIT_MODEL).strip() or DEFAULT_PORTRAIT_MODEL
    has_primary = bool((cf_account_id and cf_api_token) or fal_key)
    allow_fallback = (os.getenv("PORTRAIT_FALLBACK_POLLINATIONS") or ("false" if has_primary else "true")).strip().lower() not in {"0", "false", "no"}

    if cf_account_id and cf_api_token:
        try:
            cf_prompt = _distill_sheet_visual_prompt(char_data or {}, cf_account_id, cf_api_token)
            raw, used_model = _fetch_cloudflare_portrait(cf_prompt, cf_account_id, cf_api_token, cf_model)
            cleaned, mime = _strip_outer_background(raw)
            return {
                "image_base64": base64.b64encode(cleaned).decode("ascii"),
                "mime_type": mime,
                "style": "Highland realism",
                "model": used_model,
                "visual_signature": vis_sig,
            }
        except urllib.error.HTTPError as exc:
            err_detail = exc.read().decode("utf-8", errors="ignore")[:300]
            if not allow_fallback:
                raise PortraitGenerationError(
                    f"Cloudflare Workers AI portrait request failed ({exc.code}): {err_detail or exc.reason}",
                    status_code=exc.code if exc.code in (401, 402, 403, 429) else 502,
                ) from exc
        except Exception as exc:
            if not allow_fallback:
                raise PortraitGenerationError(f"Cloudflare Workers AI portrait generation failed: {exc}", status_code=502) from exc

    if fal_key:
        try:
            raw, used_model = _fetch_fal_portrait(prompt, seed, fal_key, fal_model)
            cleaned, mime = _strip_outer_background(raw)
            return {
                "image_base64": base64.b64encode(cleaned).decode("ascii"),
                "mime_type": mime,
                "style": "Highland realism",
                "model": used_model,
            }
        except urllib.error.HTTPError as exc:
            err_detail = exc.read().decode("utf-8", errors="ignore")[:300]
            if not allow_fallback:
                raise PortraitGenerationError(
                    f"fal.ai portrait request failed ({exc.code}): {err_detail or exc.reason}",
                    status_code=exc.code if exc.code in (401, 402, 403, 429) else 502,
                ) from exc
        except Exception as exc:
            if not allow_fallback:
                raise PortraitGenerationError(f"fal.ai portrait generation failed: {exc}", status_code=502) from exc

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
                "visual_signature": vis_sig,
            }
        except Exception as exc:
            raise PortraitGenerationError(f"Portrait generation failed: {exc}", status_code=502) from exc

    raise PortraitGenerationError("Missing CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN (or FAL_KEY / GEMINI_API_KEY).", status_code=503)
