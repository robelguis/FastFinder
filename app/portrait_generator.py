import base64
import hashlib
import io
import os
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


def build_highland_realism_prompt(char_data: Dict[str, Any]) -> str:
    d = char_data or {}
    name = str(d.get("name") or "Adventurer").strip()
    level = int(d.get("level") or 1)
    anc_name = _extract_label(d.get("ancestry"), "Humanoid")
    her_name = _extract_label(d.get("heritage"), "")
    cls_name = _extract_label(d.get("class") or d.get("character_class"), "Adventurer")
    arch_name = _extract_label(d.get("archetype"), "")
    bg_name = _extract_label(d.get("background"), "")

    eq = d.get("equipment") if isinstance(d.get("equipment"), dict) else {}
    armor_name = _extract_label(eq.get("armor"), "")
    shield_name = _extract_label(eq.get("shield"), "")
    strikes = [
        _extract_label(s, "")
        for s in (eq.get("strikes") or [])
        if _extract_label(s, "")
    ]

    partners = []
    if isinstance(d.get("companion"), dict) and d["companion"].get("name"):
        partners.append(d["companion"])
    if isinstance(d.get("additional_partners"), list):
        for p in d["additional_partners"]:
            if isinstance(p, dict) and p.get("name"):
                partners.append(p)

    partner_clauses = []
    for p in partners[:2]:
        p_name = str(p.get("name")).strip()
        p_type = str(p.get("creature_type") or p.get("sub_type") or p.get("species") or "").strip()
        partner_clauses.append(f"{p_name} ({p_type})" if p_type else p_name)

    subject_bits = [x for x in (her_name, anc_name, cls_name) if x]
    subject_line = " ".join(subject_bits)
    if arch_name:
        subject_line += f", {arch_name} archetype"
    if bg_name:
        subject_line += f", {bg_name} background"

    gear_items = []
    if armor_name:
        gear_items.append(f"wearing {armor_name}")
    if shield_name:
        gear_items.append(f"with {shield_name}")
    if strikes:
        gear_items.append(f"armed with {', '.join(dict.fromkeys(strikes[:3]))}")

    gear_line = "; ".join(gear_items)
    companion_line = f" Accompanied by {', '.join(partner_clauses)}." if partner_clauses else ""

    return (
        f"Pathfinder 2e character illustration of {name}, a level {level} {subject_line}"
        f"{', ' + gear_line if gear_line else ''}.{companion_line} "
        f"Highland realism painting style, crisp anatomical and material detail, clean plain solid off-white "
        f"background with no scenery, no text, and no border."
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
