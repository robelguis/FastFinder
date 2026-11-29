import base64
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


def _strip_outer_background(raw_bytes: bytes, tolerance: int = 24) -> tuple[bytes, str]:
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

    def _matches(rgb: tuple[int, int, int]) -> bool:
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


def build_highland_realism_prompt(char_data: Dict[str, Any]) -> str:
    name = str(char_data.get("name") or "Adventurer").strip()
    level = int(char_data.get("level") or 1)
    anc = char_data.get("ancestry")
    anc_name = anc.get("name") if isinstance(anc, dict) else (anc or "Automaton")
    her = char_data.get("heritage")
    her_name = her.get("name") if isinstance(her, dict) else (her or "")
    cls = char_data.get("class") or char_data.get("character_class")
    cls_name = cls.get("name") if isinstance(cls, dict) else (cls or "Monk")
    bg = char_data.get("background")
    bg_name = bg.get("name") if isinstance(bg, dict) else (bg or "")
    eq = char_data.get("equipment")
    strikes = [
        str(s.get("name")).strip()
        for s in (eq.get("strikes") if isinstance(eq, dict) else []) or []
        if isinstance(s, dict) and s.get("name")
    ]
    lineage = " ".join(p for p in (anc_name, her_name, cls_name) if p)
    gear_clause = f", carrying {', '.join(strikes[:3])}" if strikes else ""
    bg_clause = f", {bg_name} background" if bg_name else ""
    return (
        f"Full-body character portrait of {name}, a level {level} {lineage}{bg_clause}{gear_clause} "
        f"from Pathfinder 2e Remaster. Rendered in Highland realism style with crisp tactile materials, "
        f"natural daylight, and fine edge detail, isolated cleanly against a solid plain light neutral "
        f"backdrop with no background scenery, no landscape, no props, and no frame."
    )


def _fetch_pollinations_portrait(prompt: str) -> bytes:
    encoded = urllib.parse.quote(prompt)
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=512&height=680&nologo=true"
    req = urllib.request.Request(url, headers={"User-Agent": "FastFinder/1.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = resp.read()
    if not data:
        raise PortraitGenerationError("Fallback portrait provider returned empty data.", status_code=502)
    return data


def generate_character_portrait(char_data: Dict[str, Any]) -> Dict[str, Any]:
    prompt = build_highland_realism_prompt(char_data or {})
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
            raw = _fetch_pollinations_portrait(prompt)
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
