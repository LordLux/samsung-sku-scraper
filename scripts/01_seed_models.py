"""Phase 1 — Seed all Samsung SM-* base model prefixes.

Sources:
  1. Google Play supported_devices.csv (UTF-16)
  2. GitHub KHwang9883/MobileModels samsung markdown files (global + CN + early)

Output: workspace/seed_models.json  {prefix: {marketing_names, sources, series}}
"""
import csv
import io
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import (WORKSPACE, PREFIX_RE, http_get, load_json, save_json,  # noqa: E402
                       Frontier)

CSV_URL = "https://storage.googleapis.com/play_public/supported_devices.csv"
GH_FILES = [
    "brands/samsung_global_en.md",
    "brands/samsung_cn.md",
    "misc/early-samsung-models.md",
]
GH_RAW = "https://raw.githubusercontent.com/KHwang9883/MobileModels/master/{}"

# any SM- token in text (device codes are shorter than full SKUs; we only keep the prefix)
SM_TOKEN_RE = re.compile(r"SM-[A-Z][0-9]{3,4}[A-Z0-9]{0,4}", re.IGNORECASE)

fr = Frontier("01_seed")


def series_of(prefix: str) -> str:
    return prefix[3]  # SM-<X>...


def main():
    seeds = defaultdict(lambda: {"marketing_names": set(), "sources": set()})

    # ---- Source 1: Google Play CSV (UTF-16) ----
    r = http_get(CSV_URL, timeout=120)
    if r is None or r.status_code != 200:
        print("CSV fetch failed:", getattr(r, "status_code", r))
    else:
        text = r.content.decode("utf-16", errors="replace")
        rdr = csv.reader(io.StringIO(text))
        header = next(rdr, None)
        print("csv header:", header)
        n_rows = 0
        for row in rdr:
            if len(row) < 4:
                continue
            branding, mkt, device, model = (c.strip() for c in row[:4])
            blob = " ".join([branding, mkt, device, model])
            if not re.search(r"SM-[A-Z][0-9]{3,4}", blob, re.IGNORECASE):
                continue
            n_rows += 1
            for tok in SM_TOKEN_RE.findall(blob):
                t = tok.upper()
                m = PREFIX_RE.match(t)
                if not m:
                    continue
                pfx = m.group(1)
                seeds[pfx]["sources"].add("play_public_csv")
                name = mkt if "galaxy" in mkt.lower() else (model if model else device)
                if name and name.lower() not in {"", "unknown"}:
                    seeds[pfx]["marketing_names"].add(name[:80])
        print(f"csv samsung SM- rows: {n_rows}")

    # ---- Source 2: GitHub MobileModels ----
    for path in GH_FILES:
        url = GH_RAW.format(path)
        r = http_get(url, timeout=60)
        if r is None or r.status_code != 200:
            print(f"gh fetch failed {path}:", getattr(r, "status_code", r))
            continue
        text = r.text
        toks = {t.upper() for t in SM_TOKEN_RE.findall(text)}
        # marketing names: lines like "SM-S928B ... Galaxy S24 Ultra" or table rows
        name_by_pfx = defaultdict(set)
        for line in text.splitlines():
            mtoks = [PREFIX_RE.match(t.upper()).group(1)
                     for t in SM_TOKEN_RE.findall(line) if PREFIX_RE.match(t.upper())]
            if not mtoks:
                continue
            # candidate marketing name: quoted string or text after | or last long word group
            cands = re.findall(r"[\"'\`]([^\"'\`]{4,60})[\"'\`]", line)
            cands += re.findall(r"\|\s*([^|]{4,60}?)\s*(?:\||$)", line)
            good = [c.strip() for c in cands
                    if re.search(r"galaxy|note|tab|book|watch|fold|flip", c.strip(), re.I)]
            for pfx in set(mtoks):
                name_by_pfx[pfx].update(good[:3])
        n = 0
        for tok in toks:
            m = PREFIX_RE.match(tok)
            if not m:
                continue
            pfx = m.group(1)
            n += 1
            seeds[pfx]["sources"].add(f"gh:{path}")
            for nm in name_by_pfx.get(pfx, ()):
                seeds[pfx]["marketing_names"].add(nm[:80])
        print(f"gh {path}: {len(toks)} SM- tokens, {n} prefixes touched")

    # ---- Serialize ----
    out = {}
    for pfx in sorted(seeds):
        out[pfx] = {
            "marketing_names": sorted(seeds[pfx]["marketing_names"])[:8],
            "sources": sorted(seeds[pfx]["sources"]),
            "series": series_of(pfx),
        }
    save_json(WORKSPACE / "seed_models.json", {
        "generated_by": "01_seed_models.py",
        "total_prefixes": len(out),
        "models": out,
    })

    # ---- Compact summary ----
    by_series = Counter(v["series"] for v in out.values())
    print("TOTAL prefixes:", len(out))
    print("by series:", dict(sorted(by_series.items())))
    fr.mark_done("seed_models", result=len(out))


if __name__ == "__main__":
    main()