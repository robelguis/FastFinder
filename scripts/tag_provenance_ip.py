#!/usr/bin/env python3
"""Add non-destructive provenance & IP classification metadata to data/*.json."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from audit_orc_reserved import RESERVED_TERMS  # noqa: E402

COMPILED_TERMS: list[tuple[str, str, re.Pattern[str]]] = [
    (cat, term, re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE))
    for cat, terms in RESERVED_TERMS.items()
    for term in terms
]

DATA_FILES = [
    "ancestries.json",
    "backgrounds.json",
    "classes.json",
    "deities_domains.json",
    "equipment.json",
    "feats.json",
    "spells.json",
]


def _collect_strings(obj: object) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        out: list[str] = []
        for k, v in obj.items():
            if k == "provenance":
                continue
            out.extend(_collect_strings(v))
        return out
    if isinstance(obj, list):
        out = []
        for item in obj:
            out.extend(_collect_strings(item))
        return out
    return []


def classify_entry(entry: object, *, is_deity_catalog: bool = False) -> dict:
    blob = " ".join(_collect_strings(entry))
    matches: list[str] = []
    for cat, term, regex in COMPILED_TERMS:
        if regex.search(blob):
            tag = f"{cat}:{term}"
            if tag not in matches:
                matches.append(tag)

    if is_deity_catalog:
        scope = "PAIZO_PRODUCT_IDENTITY"
    elif any(m.startswith(("trademarks:", "locations_and_regions:", "factions_and_lore:")) for m in matches):
        scope = "PAIZO_PRODUCT_IDENTITY"
    elif any(m.startswith("deities:") for m in matches):
        scope = "MIXED_SETTING_MECHANIC"
    else:
        scope = "ORC_MECHANIC"

    return {
        "source_framework": "ORC / PF2e Remaster Prototype",
        "license_scope": scope,
        "orc_compatible": scope == "ORC_MECHANIC",
        "matched_terms": matches,
    }


def tag_all_data() -> dict[str, dict[str, int]]:
    summary: dict[str, dict[str, int]] = {}
    for fname in DATA_FILES:
        fpath = ROOT / "data" / fname
        if not fpath.exists():
            continue
        raw = json.loads(fpath.read_text(encoding="utf-8"))
        counts = {"ORC_MECHANIC": 0, "MIXED_SETTING_MECHANIC": 0, "PAIZO_PRODUCT_IDENTITY": 0}

        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    prov = classify_entry(item, is_deity_catalog=False)
                    item["provenance"] = prov
                    counts[prov["license_scope"]] += 1
        elif isinstance(raw, dict):
            # Handle deities_domains.json structure (top-level keys or nested dicts)
            for k, val in raw.items():
                if isinstance(val, dict):
                    if fname == "deities_domains.json":
                        # If val is a mapping of entry dicts (e.g. deities / domains)
                        if all(isinstance(v, dict) for v in val.values()) and val:
                            for sub_v in val.values():
                                prov = classify_entry(sub_v, is_deity_catalog=True)
                                sub_v["provenance"] = prov
                                counts[prov["license_scope"]] += 1
                        else:
                            prov = classify_entry(val, is_deity_catalog=True)
                            val["provenance"] = prov
                            counts[prov["license_scope"]] += 1
                    else:
                        prov = classify_entry(val, is_deity_catalog=False)
                        val["provenance"] = prov
                        counts[prov["license_scope"]] += 1

        fpath.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        summary[fname] = counts

    return summary


def main() -> None:
    summary = tag_all_data()
    print("=== PROVENANCE & IP CLASSIFICATION SUMMARY ===")
    for fname, counts in summary.items():
        total = sum(counts.values())
        print(
            f"{fname:<24} total={total:4d} | "
            f"ORC={counts['ORC_MECHANIC']:4d} | "
            f"MIXED={counts['MIXED_SETTING_MECHANIC']:4d} | "
            f"PI={counts['PAIZO_PRODUCT_IDENTITY']:4d}"
        )


if __name__ == "__main__":
    main()
