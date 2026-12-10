# Samsung SKU→Color Dataset — Audit Report

Generated: 2026-12-10T00:12:15Z by `04_build_outputs.py`

## Headline numbers
- Observations (raw_observations.jsonl lines): **82174**
- Unique validated 14-char SKUs: **30360**
- Unique (model_prefix, color_code) pairs: **2019** (named: 1639, sku-only/name-unobserved: 380)
- Models with ≥1 observation: **692** (seeded: 936, unmapped seeds: 320)
- Pairs flagged needs_review (color conflict or unnamed): **418**
- Observations lacking a parseable color slug: **16809**
- Anomalous SKU log lines: **3492**

## Coverage by series (mapped / seeded)
- A: 136 / 151
- C: 8 / 22
- E: 26 / 28
- F: 29 / 42
- G: 75 / 163
- I: 0 / 1
- J: 29 / 44
- L: 18 / 24
- M: 47 / 49
- N: 23 / 50
- O: 0 / 1
- P: 17 / 27
- R: 21 / 28
- S: 31 / 87
- T: 99 / 140
- W: 1 / 18
- X: 56 / 61
- discovered-not-seeded prefixes: 76 (e.g. SM-A223, SM-B105, SM-B110, SM-B310, SM-B313, SM-B350, SM-B550, SM-C1010)

## Device types of mapped models
- smartphone: 421
- tablet: 196
- watch: 49
- audio: 13
- ring: 11
- other: 2

## Source breakdown
- wayback_cdx: 50328
- regional_sitemap: 31846

## Distinct 2-letter color codes observed
Total distinct codes: **63**
Top 40 by model support: ZK(435), ZW(244), ZS(188), ZA(161), ZB(149), ZD(133), LB(71), ZG(71), LG(70), ZR(47), LV(43), DB(40), ZV(35), ZI(35), ZO(28), ZN(27), LI(26), ZE(26), ZY(23), ID(17), ED(14), ZP(13), ZT(10), AK(9), YK(9), DA(8), DR(7), TK(5), DG(4), ZU(4), ZC(4), ZL(4), SK(4), MB(4), HA(4), TS(4), DW(4), AW(3), CK(3), DS(3)

## Notes & caveats
- `searchapi.samsung.com` product-finder/card endpoints returned HTTP 500 for all
  probed variants (v3/v4/v5, requests + curl_cffi chrome impersonation); official
  chip/hex swatch data was therefore not retrievable → all `hex` values are null
  with `hex_source: "unavailable"` per the no-fabrication rule.
- Color names come from PDP URL slugs (observed, per-source) normalized to Title
  Case; `aliases` retain variant spellings seen across sites.
- `name_unobserved: true` pairs have a validated SKU-derived color_code but no
  observed color name (legacy Wayback /SKU/ directory URLs) — kept, never guessed.
- `second_letter_hue_stats` is keyed by the FIRST letter of the 2-letter color
  code, tabulating hue families of canonical names observed for that letter.
- Historical coverage relies on Wayback CDX archived PDP slugs (capture timestamps
  preserved in observations' `source_url`).
