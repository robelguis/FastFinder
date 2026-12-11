from pathlib import Path
import re
from typing import Dict, Optional

# Adjust if your working directory differs on Render
STATIC_ROOT = Path(__file__).resolve().parents[1] / "static"
SHIELDS_DIR = STATIC_ROOT / "Armor" / "Shields"

_RE_LV_SUFFIX = re.compile(r"_Lv\d+$", re.IGNORECASE)
_RE_RUNE_PREFIX = re.compile(
    r"^(?:\+\d+\s+|(?:minor|lesser|moderate|greater|major|true|supreme)\s+)+",
    re.IGNORECASE,
)

def _norm_key(text: str) -> str:
    """Normalize display names and filename stems into a canonical matching key."""
    s = (text or "").strip().lower()
    # Turn "Sturdy Shield (Minor)" -> "sturdy shield minor"
    s = re.sub(r"[()]", " ", s)
    # Turn hyphens/underscores/apostrophes into spaces or clean tokens
    s = s.replace("'", "")
    s = re.sub(r"[-_]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def build_shield_icon_index(shields_dir: Path = SHIELDS_DIR) -> Dict[str, str]:
    """
    Scan app/static/Armor/Shields/ and map normalized shield keys -> '/static/Armor/Shields/<filename>'.
    Automatically handles _Lv<N> suffixes and mixed .jpeg / .jfif extensions.
    """
    index: Dict[str, str] = {}
    if not shields_dir.is_dir():
        return index

    for fpath in sorted(shields_dir.iterdir()):
        if not fpath.is_file():
            continue
        if fpath.suffix.lower() not in {".jpeg", ".jpg", ".jfif", ".png", ".webp"}:
            continue

        stem_no_lv = _RE_LV_SUFFIX.sub("", fpath.stem)
        url = f"/static/Armor/Shields/{fpath.name}"

        # Primary normalized key (e.g., "broadleaf shield", "sturdy shield minor")
        key = _norm_key(stem_no_lv)
        index[key] = url

        # Alias without trailing "shield" if filename has "_Buckler_Shield"
        if key.endswith(" buckler shield"):
            index[key.replace(" buckler shield", " buckler")] = url

    # Helpful generic aliases
    if "steel shield" in index:
        index.setdefault("shield", index["steel shield"])
    if "wooden tower shield" in index:
        index.setdefault("tower shield", index["wooden tower shield"])
    if "fan shield" in index:
        index.setdefault("fan buckler", index["fan shield"])
    if "bow shield" in index:
        index.setdefault("shield bow", index["bow shield"])
    if "pistol shield" in index:
        index.setdefault("shield pistol", index["pistol shield"])

    return index

SHIELD_ICON_INDEX: Dict[str, str] = build_shield_icon_index()

def resolve_shield_icon(shield_name: Optional[str], as_filesystem_path: bool = False) -> str:
    """
    Resolve a shield name to its static URL (for web UI) or local Path (for PDF/WeasyPrint/ReportLab).
    Returns '' if not found.
    """
    if not shield_name:
        return ""

    raw_norm = _norm_key(shield_name)
    url = SHIELD_ICON_INDEX.get(raw_norm)

    # Fallback: strip leading tier/rune words if someone passed "Minor Sturdy Shield"
    if not url:
        stripped = _norm_key(_RE_RUNE_PREFIX.sub("", shield_name))
        url = SHIELD_ICON_INDEX.get(stripped)

    # Fallback: move leading tier word to end ("Greater Broadleaf Shield" -> "broadleaf shield greater")
    if not url:
        m = re.match(
            r"^(minor|lesser|moderate|greater|major|true|supreme|low grade|standard grade|high grade)\s+(.+)$",
            raw_norm,
        )
        if m:
            reordered = f"{m.group(2)} {m.group(1)}"
            url = SHIELD_ICON_INDEX.get(reordered)

    if not url:
        return ""

    if as_filesystem_path:
        rel = url.removeprefix("/static/")
        return str(STATIC_ROOT / rel)

    return url
