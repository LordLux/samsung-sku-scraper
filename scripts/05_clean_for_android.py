"""Phase 5 — Clean the compact dataset for an Android (Jetpack Compose) onboarding screen.

Input : output/samsung_colors_compact.json   {models: {prefix: {code: [name, hex]}}, fallback: {code: [name, hex]}}
Output: output/samsung_colors_android.json   same shape; phones/tablets only, artifacts cleaned, hex always filled.

Steps:
  1. Keep phone/tablet series only: SM-S/F/G/N/A/M/E/J/C/W/T/X/P* (drops watches SM-L*,
     rings SM-R*, trackers SM-Q*, hotspots SM-H*, ...).
  2. Strip slug noise tokens (Wi Fi / Wifi / Ram / Edge / Trifold / Bluetooth / Bt),
     drop non-color entries ("" / Wi Fi / Wifi / Docomo / Au / Thom Browne),
     fix typos + glued compounds (Cloud Lavendar -> Cloud Lavender, Coralred -> Coral Red, ...).
  3. Fill sRGB hex from android_color_hex.COLOR_HEX so zero entries stay null.
  4. Verify: every emitted name maps to a valid #RRGGBB (unmapped must be 0);
     models left with an empty color map are removed. Exits non-zero without
     writing if any name is unmapped.
"""
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import OUTPUT  # noqa: E402
from android_color_hex import COLOR_HEX  # noqa: E402

PHONE_PREFIXES = ("SM-S", "SM-F", "SM-G", "SM-N", "SM-A", "SM-M",
                  "SM-E", "SM-J", "SM-C", "SM-W", "SM-T", "SM-X", "SM-P")
NOISE_TOKENS = {"wi", "fi", "wifi", "ram", "edge", "trifold", "bluetooth", "bt",
                "dual", "sim", "inch", "xcover", "4s"}
INVALID_NAMES = {"", "wi fi", "wifi", "docomo", "au", "thom browne",
                 "product galaxys8", "product galaxys8plus",  # image-dir leaks, not colors
                 "vodafone",                                    # carrier branding
                 "keystone3 blue",                              # feature-phone product-name leak
                 "prime", "thom browne white"}                  # bare product-name / collab-branding leaks
MAX_WORDS = 3  # longer cleaned names are marketing-copy leakage, not colors
WORD_FIXES = {
    "lavendar": "lavender",
    "coralred": "coral red",
    "blueblack": "blue black",
    "jetblack": "jet black",
    "icyblue": "icy blue",
    "iceblue": "ice blue",
    "pinkgold": "pink gold",
    "lightgray": "light gray",
    "graygreen": "gray green",
    "awesomeblue": "awesome blue",
    "forestgreen": "forest green",
    "silverblue": "silver blue",
    "whitesilver": "white silver",
    # glued "Phantom*" compounds from Wayback-era slugs (verified: same
    # Phantom finish family, e.g. s21-ultra "phantomtitanium" slug)
    "phantomblack": "phantom black",
    "phantombrown": "phantom brown",
    "phantomgold": "phantom gold",
    "phantomgray": "phantom gray",
    "phantomnavy": "phantom navy",
    "phantompink": "phantom pink",
    "phantomred": "phantom red",
    "phantomsilver": "phantom silver",
    "phantomtitanium": "phantom titanium",
    "phantomviolet": "phantom violet",
    "phantomwhite": "phantom white",
}
HEX_RE = re.compile(r"^#[0-9A-F]{6}$")
HEX_LOOKUP = {k.lower(): v for k, v in COLOR_HEX.items()}


def clean_name(raw):
    """Strip noise tokens, fix typos/compounds, title-case. Returns '' when nothing left."""
    words = [w for w in str(raw).lower().replace("-", " ").split()
             if w not in NOISE_TOKENS and len(w) > 1]
    out = []
    for w in words:
        out.extend(WORD_FIXES.get(w, w).split())
    return " ".join(w.capitalize() for w in out)


def is_junk(cleaned):
    """True when the cleaned name is not a usable color for swatches."""
    return cleaned.lower() in INVALID_NAMES or len(cleaned.split()) > MAX_WORDS


def fill(name, unmapped):
    """Return hex for a cleaned name, recording misses."""
    hexval = HEX_LOOKUP.get(name.lower())
    if not hexval:
        unmapped.add(name)
    return hexval


def main():
    src = OUTPUT / "samsung_colors_compact.json"
    dst = OUTPUT / "samsung_colors_android.json"
    data = json.loads(src.read_text(encoding="utf-8"))
    models_in = data.get("models", {})
    fallback_in = data.get("fallback", {})

    unmapped = set()
    dropped = Counter()
    renamed = 0
    models_out = {}
    pairs_kept = 0
    for mp, colors in models_in.items():
        if not mp.startswith(PHONE_PREFIXES):
            continue
        kept = {}
        for cc, entry in colors.items():
            raw_name = entry[0] if isinstance(entry, (list, tuple)) else None
            cleaned = clean_name(raw_name)
            if is_junk(cleaned):
                dropped[" ".join(cleaned.split()[:4]) or "(empty)"] += 1
                continue
            if cleaned != (raw_name or ""):
                renamed += 1
            kept[cc] = [cleaned, fill(cleaned, unmapped)]
        if kept:
            models_out[mp] = kept
            pairs_kept += len(kept)

    fallback_out = {}
    for cc, entry in fallback_in.items():
        raw_name = entry[0] if isinstance(entry, (list, tuple)) else None
        cleaned = clean_name(raw_name)
        if is_junk(cleaned):
            dropped["fallback:" + (" ".join(cleaned.split()[:4]) or "(empty)")] += 1
            continue
        fallback_out[cc] = [cleaned, fill(cleaned, unmapped)]

    # hex format sanity
    bad_hex = [v for v in HEX_LOOKUP.values() if not HEX_RE.match(v)]
    nulls = sum(1 for m in models_out.values() for e in m.values() if not e[1])
    nulls += sum(1 for e in fallback_out.values() if not e[1])

    print(f"models kept: {len(models_out)}/{len(models_in)} (phone/tablet prefixes only)")
    print(f"(model, code) pairs kept: {pairs_kept}")
    print(f"junk entries dropped: {sum(dropped.values())} {dict(dropped.most_common(6))}")
    print(f"names cleaned/renamed: {renamed}")
    print(f"unmapped color names: {len(unmapped)} {sorted(unmapped)[:10]}")
    print(f"null hex remaining: {nulls} | invalid dict hex: {len(bad_hex)}")
    if unmapped or nulls or bad_hex:
        print("REFUSING TO WRITE — unmapped names or null/invalid hex present")
        sys.exit(1)

    dst.write_text(json.dumps({"models": models_out, "fallback": fallback_out},
                              ensure_ascii=False, separators=(",", ":")),
                   encoding="utf-8")
    print(f"wrote {dst.name}: {os.path.getsize(dst) / 1024:.1f} KB")


if __name__ == "__main__":
    main()