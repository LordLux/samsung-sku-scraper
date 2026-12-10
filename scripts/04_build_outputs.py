"""Phase 4 — Cross-validate, normalize, and build output/ artifacts.

Reads workspace/raw_observations.jsonl (+ seed_models.json, anomalous_skus.jsonl).
Writes:
  output/samsung_sku_colors.json      full canonical dataset
  output/samsung_colors_compact.json  compact Android asset format (named pairs only)
  output/unmapped_models.json         seed prefixes still without colors
  output/audit_report.md              coverage / conflicts / anomalies summary

Rules honored:
  - majority-supported canonical name per (model_prefix, color_code); conflicts kept
    in `aliases` + `needs_review: true`
  - pairs whose color name was never observed (e.g. legacy /SKU/ directory URLs from
    Wayback) are included with name=null + name_unobserved=true — never fabricated
  - hex only when an observation carried an official swatch value ("official_swatch");
    otherwise null with hex_source="unavailable"
  - empirical fallback tables computed from verified observations only
"""
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import OUTPUT, WORKSPACE, load_json, read_observations  # noqa: E402

HUE_FAMILIES = {
    "black": ["black", "onyx", "midnight", "raven", "eclipse", "noir", "shadow"],
    "white": ["white", "snow", "cream", "ivory", "pearl", "glacier", "fog", "porcelain"],
    "gray": ["gray", "grey", "silver", "graphite", "titanium", "slate", "stone", "ash", "smoke", "iron", "meteor", "pewter", "lunar"],
    "blue": ["blue", "navy", "azure", "cobalt", "sapphire", "indigo", "cyan", "aqua", "teal", "ocean", "sky", "celadon", "iris"],
    "green": ["green", "mint", "olive", "pistachio", "sage", "emerald", "jade", "forest", "lime", "basil", "aviator", "camo", "khaki"],
    "gold/bronze": ["gold", "golden", "champagne", "amber", "bronze", "copper", "honey", "sand", "desert"],
    "purple": ["purple", "violet", "lavender", "lilac", "mauve", "plum", "grape", "amethyst", "orchid"],
    "pink/red": ["pink", "rose", "coral", "peach", "blush", "flamingo", "sakura", "petal", "carmine", "burgundy", "ruby", "red"],
    "yellow": ["yellow", "lemon", "citrine"],
    "orange": ["orange", "tangerine", "rust", "terracotta", "clay"],
    "brown": ["brown", "mocha", "beige", "taupe", "chocolate", "caramel", "espresso", "walnut", "umber"],
}
SYNONYMS = {"grey": "gray"}


def hue_family(name: str) -> str:
    words = set(name.lower().replace("-", " ").split())
    for fam, keys in HUE_FAMILIES.items():
        if words & set(keys):
            return fam
    return "other"


def display_name(slug: str) -> str:
    s = " ".join(slug.lower().split())
    return " ".join(w.capitalize() for w in s.split(" ") if w)


def canonicalize(name: str) -> str:
    return SYNONYMS.get(name.lower(), name.lower())


def main():
    obs = read_observations()
    seeds = load_json(WORKSPACE / "seed_models.json", {"models": {}}).get("models", {})
    anom_path = WORKSPACE / "anomalous_skus.jsonl"
    n_anom = sum(1 for _ in open(anom_path, encoding="utf-8")) if anom_path.exists() else 0

    pair_obs = defaultdict(list)   # (prefix, code) -> all observations
    src_types = Counter()
    no_slug_obs = 0
    for o in obs:
        src_types[o.get("source_type", "?")] += 1
        mp, cc = o.get("model_prefix"), o.get("color_code")
        if mp and cc:
            pair_obs[(mp, cc)].append(o)
            if not o.get("color_slug"):
                no_slug_obs += 1

    # ---- per-pair canonicalization ----
    pair_records = {}
    model_meta = defaultdict(lambda: {"device_types": Counter(), "skus": set()})
    for (mp, cc), olist in pair_obs.items():
        named = [o for o in olist if o.get("color_slug")]
        skus = sorted({o["raw_sku"] for o in olist if o.get("raw_sku")})
        model_meta[mp]["device_types"].update(
            o["device_type"] for o in olist if o.get("device_type"))
        model_meta[mp]["skus"].update(skus)
        sites = sorted({o.get("site_code") for o in olist if o.get("site_code")})[:12]
        urls3 = [o.get("source_url") for o in olist[:3]]
        hexval, hex_source = None, "unavailable"
        for o in olist:
            if o.get("hex"):
                hexval, hex_source = o["hex"], "official_swatch"
                break
        if named:
            names = Counter(canonicalize(o["color_slug"]) for o in named)
            total = sum(names.values())
            ordered = sorted(names.items(), key=lambda kv: (-kv[1], kv[0]))
            canon, top_count = ordered[0]
            aliases = sorted({display_name(n) for n, _ in ordered
                              if canonicalize(n) != canon})
            conflict = len(ordered) > 1 and ordered[1][1] >= 2 and top_count / total < 0.6
            pair_records[(mp, cc)] = {
                "name": display_name(canon),
                "normalized": canon,
                "aliases": aliases,
                "name_unobserved": False,
                "hex": hexval,
                "hex_source": hex_source,
                "needs_review": conflict,
                "observation_count": len(olist),
                "named_observation_count": total,
                "unique_sku_count": len(skus),
                "sample_skus": skus[:3],
                "source_urls": urls3,
                "site_codes": sites,
            }
        else:
            pair_records[(mp, cc)] = {
                "name": None,
                "normalized": None,
                "aliases": [],
                "name_unobserved": True,
                "hex": hexval,
                "hex_source": hex_source,
                "needs_review": True,
                "observation_count": len(olist),
                "named_observation_count": 0,
                "unique_sku_count": len(skus),
                "sample_skus": skus[:3],
                "source_urls": urls3,
                "site_codes": sites,
            }

    # ---- assemble models ----
    models_out = {}
    for (mp, cc), rec in sorted(pair_records.items()):
        mo = models_out.setdefault(mp, {
            "series": mp[3],
            "marketing_names": seeds.get(mp, {}).get("marketing_names", []),
            "in_seed": mp in seeds,
            "colors": {},
            "observation_count": 0,
        })
        mo["colors"][cc] = rec
        mo["observation_count"] += rec["observation_count"]
    for mp, mo in models_out.items():
        dt = model_meta[mp]["device_types"].most_common(1)
        mo["device_type"] = dt[0][0] if dt else None

    # ---- empirical fallback tables ----
    code_names = defaultdict(Counter)
    letter_stats = defaultdict(Counter)
    for (mp, cc), rec in pair_records.items():
        if not rec["normalized"]:
            continue
        w = rec["named_observation_count"]
        code_names[cc][rec["normalized"]] += w
        letter_stats[cc[0]][hue_family(rec["name"])] += w
    generic_fallback = {}
    for cc, cnt in sorted(code_names.items()):
        top, n = cnt.most_common(1)[0]
        tot = sum(cnt.values())
        generic_fallback[cc] = {
            "name": display_name(top),
            "hue_family": hue_family(top),
            "support": tot,
            "model_support": len({k[0] for k in pair_records if k[1] == cc}),
            "confidence": round(n / tot, 3) if tot else 0,
            "alternates": [[display_name(a), b] for a, b in cnt.most_common(6)[1:]],
        }
    second_letter_hue_stats = {
        letter: {
            "pairs": sum(hue_counts.values()),
            "hue_distribution": dict(sorted(hue_counts.items(), key=lambda kv: -kv[1])),
            "note": "hue families of canonical names observed for color_codes starting with this letter",
        }
        for letter, hue_counts in sorted(letter_stats.items())
    }

    # ---- unmapped seed models ----
    unmapped = []
    for mp, seed in sorted(seeds.items()):
        if mp not in models_out:
            unmapped.append({"model_prefix": mp, "series": mp[3],
                             "marketing_names": seed.get("marketing_names", [])[:4]})

    all_skus = sorted({o["raw_sku"] for o in obs if o.get("raw_sku")})
    n_pairs = len(pair_records)
    n_named = sum(1 for r in pair_records.values() if r["name"])
    n_unnamed = n_pairs - n_named
    n_conflicts = sum(1 for r in pair_records.values() if r["needs_review"])
    n_models = len(models_out)

    # ---- write outputs ----
    meta = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generator": "04_build_outputs.py",
        "sku_pattern": "^SM-[A-Z][0-9]{3,4}[A-Z0-9]{1,2}[A-Z]{2}[A-Z0-9][A-Z0-9]{3}$",
        "color_code_rule": "sku[-6:-4] (2 letters before [storage(1)][CSC(3)])",
        "observation_count": len(obs),
        "unique_sku_count": len(all_skus),
        "unique_pair_count": n_pairs,
        "named_pair_count": n_named,
        "unnamed_pair_count": n_unnamed,
        "mapped_model_count": n_models,
        "seeded_model_count": len(seeds),
        "conflict_count": n_conflicts,
        "observations_without_color_slug": no_slug_obs,
        "anomalous_sku_log_lines": n_anom,
        "source_type_breakdown": dict(src_types),
        "hex_policy": "hex is null unless observed from an official Samsung swatch/chip field; never fabricated",
    }
    full = {
        "metadata": meta,
        "models": models_out,
        "sample_skus": all_skus[:50],
        "source_urls": [o.get("source_url") for o in obs[:50]],
        "observation_count": len(obs),
        "generic_code_fallback": generic_fallback,
        "second_letter_hue_stats": second_letter_hue_stats,
    }
    compact = {
        "models": {mp: {cc: [v["name"], v["hex"]] for cc, v in m["colors"].items() if v["name"]}
                   for mp, m in models_out.items()},
        "fallback": {cc: [v["name"], None] for cc, v in generic_fallback.items()},
    }
    (OUTPUT / "samsung_sku_colors.json").write_text(
        json.dumps(full, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUTPUT / "samsung_colors_compact.json").write_text(
        json.dumps(compact, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (OUTPUT / "unmapped_models.json").write_text(
        json.dumps({"count": len(unmapped), "models": unmapped}, ensure_ascii=False, indent=1),
        encoding="utf-8")

    # ---- audit report ----
    series_cov, series_map = Counter(), Counter()
    for mp in seeds:
        series_cov[mp[3]] += 1
    for mp in models_out:
        if mp in seeds:
            series_map[mp[3]] += 1
    dtype_cov = Counter(m.get("device_type") or "?" for m in models_out.values())
    code_counts = Counter(cc for (_, cc) in pair_records)
    lines = []
    A = lines.append
    A("# Samsung SKU→Color Dataset — Audit Report")
    A("")
    A(f"Generated: {meta['generated_at']} by `04_build_outputs.py`")
    A("")
    A("## Headline numbers")
    A(f"- Observations (raw_observations.jsonl lines): **{len(obs)}**")
    A(f"- Unique validated 14-char SKUs: **{len(all_skus)}**")
    A(f"- Unique (model_prefix, color_code) pairs: **{n_pairs}** "
      f"(named: {n_named}, sku-only/name-unobserved: {n_unnamed})")
    A(f"- Models with ≥1 observation: **{n_models}** (seeded: {len(seeds)}, "
      f"unmapped seeds: {len(unmapped)})")
    A(f"- Pairs flagged needs_review (color conflict or unnamed): **{n_conflicts}**")
    A(f"- Observations lacking a parseable color slug: **{no_slug_obs}**")
    A(f"- Anomalous SKU log lines: **{n_anom}**")
    A("")
    A("## Coverage by series (mapped / seeded)")
    for s in sorted(series_cov):
        A(f"- {s}: {series_map.get(s,0)} / {series_cov[s]}")
    extra = sorted(set(models_out) - set(seeds))
    if extra:
        A(f"- discovered-not-seeded prefixes: {len(extra)} (e.g. {', '.join(extra[:8])})")
    A("")
    A("## Device types of mapped models")
    for dt, c in dtype_cov.most_common():
        A(f"- {dt}: {c}")
    A("")
    A("## Source breakdown")
    for st, c in src_types.most_common():
        A(f"- {st}: {c}")
    A("")
    A("## Distinct 2-letter color codes observed")
    A(f"Total distinct codes: **{len(code_counts)}**")
    A("Top 40 by model support: " + ", ".join(f"{c}({n})" for c, n in code_counts.most_common(40)))
    A("")
    A("## Notes & caveats")
    A("- `searchapi.samsung.com` product-finder/card endpoints returned HTTP 500 for all")
    A("  probed variants (v3/v4/v5, requests + curl_cffi chrome impersonation); official")
    A("  chip/hex swatch data was therefore not retrievable → all `hex` values are null")
    A("  with `hex_source: \"unavailable\"` per the no-fabrication rule.")
    A("- Color names come from PDP URL slugs (observed, per-source) normalized to Title")
    A("  Case; `aliases` retain variant spellings seen across sites.")
    A("- `name_unobserved: true` pairs have a validated SKU-derived color_code but no")
    A("  observed color name (legacy Wayback /SKU/ directory URLs) — kept, never guessed.")
    A("- `second_letter_hue_stats` is keyed by the FIRST letter of the 2-letter color")
    A("  code, tabulating hue families of canonical names observed for that letter.")
    A("- Historical coverage relies on Wayback CDX archived PDP slugs (capture timestamps")
    A("  preserved in observations' `source_url`).")
    (OUTPUT / "audit_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"outputs written: {n_models} models, {n_pairs} pairs ({n_named} named), {len(all_skus)} skus")
    print(f"conflicts={n_conflicts} unmapped_seed={len(unmapped)} anomalies={n_anom} no_slug_obs={no_slug_obs}")
    print("files:", ", ".join(sorted(p.name for p in OUTPUT.iterdir())))


if __name__ == "__main__":
    main()