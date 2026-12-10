# Samsung SKU → Color Dataset

Exhaustively crawled, checkpointed dataset mapping Samsung mobile `SM-*` SKUs to
official marketing color names.

## Dataset (`output/`)

| File | Contents |
|---|---|
| `samsung_sku_colors.json` | Full dataset: every observation keyed by `(model_prefix, color_code)` |
| `samsung_colors_compact.json` | Compact `{model: {code: [name, hex]}}` |
| `samsung_colors_android.json` | Curated Android swatch asset (phones/tablets only, hex always filled) |
| `unmapped_models.json` | Seed models with no color data yet |
| `audit_report.md` | Coverage + conflict statistics |

Hex policy: the crawl dataset keeps `hex: null` unless a value was actually
observed from Samsung's own data — never fabricated. The Android asset uses a
curated design-tone table (`scripts/android_color_hex.py`), with every name
verified against a real observed PDP source URL before mapping.

## Pipeline (`scripts/`)

1. `01_seed_models.py` — seed model prefixes from Samsung sitemaps
2. `02_harvest_samsung.py` — live samsung.com PDP slug harvest
3. `03_backfill_historical.py` — Wayback CDX backfill (per-region, per-year-slice checkpoints)
4. `04_build_outputs.py` — rebuild dataset + audit report
5. `05_clean_for_android.py` — curated Android asset build (hard-fails on unmapped names)
6. `06*_probe_*.py` — non-Samsung brand source feasibility probes

State (`workspace/`): `raw_observations.jsonl` (append-only, zero-hallucination
provenance), `frontier.json` (resumable checkpoints), `seed_models.json`,
`anomalous_skus.jsonl` (non-matching `SM-*` strings, never guessed).

## Running

**Local:** `.venv/Scripts/python scripts/03_backfill_historical.py` — resumable,
safe to interrupt at any time (worst case: the in-flight year-slice re-queries).

**CI:** GitHub Actions → `crawl` workflow → *Run workflow* (time-budget input).
The runner pulls state from `main`, crawls within budget, pushes checkpoint
commits every ~10 minutes, and rebuilds `output/` at the end. The `smoke`
workflow probes endpoint reachability (archive.org CDX, samsung.com, GSMArena)
from the runner's datacenter IP — run it before any long crawl.

Every run is checkpointed, so the 6-hour GitHub Actions job cap (or a crash)
only costs the slice that was in flight.