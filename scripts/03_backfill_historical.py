"""Phase 3 — Historical backfill via Wayback CDX + open catalogs.

Recovers discontinued models (S6-S23, Note, J/C, early Fold/Flip/A/Tab) whose PDP
URL slugs embed color + full 14-char SKU. No archived HTML fetching needed.

CDX strategy (per region, year-sliced for politeness/timeout avoidance):
  url=www.samsung.com/{region}  matchType=prefix
  filter=original:.*{region}/(smartphones|tablets)/.*sm-...
  fl=original,timestamp  collapse=urlkey  statuscode:200  output=json

Then targeted per-prefix domain queries for still-unmapped seed prefixes,
and a small best-effort GitHub open-catalog sweep.

Resumable via frontier keys: cdx:{region}, cdxprefix:{PREFIX}
"""
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import (Frontier, append_observations, http_get, load_json,  # noqa: E402
                       log_anomaly, parse_pdp_url, parse_sku, read_observations)

CDX = "https://web.archive.org/cdx/search/cdx"
MISSION_REGIONS = ["us", "in", "uk", "de", "fr", "it", "es", "pl", "nl", "kr", "jp",
                   "au", "br", "ca", "sg", "my", "id", "th", "ph", "vn", "tr", "ae",
                   "za", "eg", "sa", "mx", "pt", "be", "ch", "at", "gr", "il", "qa",
                   "kw", "bh", "om", "jo", "ng", "ke", "co", "cl", "pe", "ar"]
# slug sm- token can be case-varied; character classes avoid regex-flag dependence
SKU_FILTER = r".*/(smartphones|tablets)/.*[sS][mM]-[a-zA-Z0-9]{8,16}.*"
YEAR_SLICES = [(2010, 2014), (2015, 2018), (2019, 2021), (2022, 2026)]
CDX_TIMEOUT = 240
SLEEP = 1.2


def cdx_query(params, timeout=CDX_TIMEOUT):
    """Run one CDX query. params: list of (key, value) tuples (repeatable keys OK).

    Returns list of [original, timestamp] rows, [] when no matches, None on failure.
    """
    from urllib.parse import quote
    q = "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params)
    url = f"{CDX}?{q}"
    r = http_get(url, timeout=timeout, retries=2, backoff=5.0)
    if r is None or r.status_code != 200:
        return None
    txt = r.text.strip()
    if not txt:
        return []
    try:
        data = json.loads(txt)
    except json.JSONDecodeError:
        return None
    if not data:
        return []
    rows = [row for row in data
            if isinstance(row, list) and row and isinstance(row[0], str)
            and row[0] not in ("urlkey", "original", "comodo")]
    return rows


def harvest_region(region, seen_urls, pairs_seen, fr):
    """Harvest one region, year-slice by year-slice.

    Each slice is checkpointed independently (cdxslice:{region}:{y0}-{y1}) and
    its records are appended to disk BEFORE the checkpoint is written, so an
    interrupted or partially-failed run only re-queries the slices that had not
    yet succeeded instead of re-scanning the whole region.
    """
    key = f"cdx:{region}"
    if fr.is_done(key):
        return fr.result(key) or {}, True
    res = {"new_skus": 0, "new_pairs": 0, "urls": 0, "truncated": False}
    failed = 0
    for (y0, y1) in YEAR_SLICES:
        skey = f"cdxslice:{region}:{y0}-{y1}"
        if fr.is_done(skey):
            continue
        rows = cdx_query([
            ("url", f"www.samsung.com/{region}"),
            ("matchType", "prefix"),
            ("filter", f"original:.*{re.escape(region)}/(smartphones|tablets)/.*[sS][mM]-[a-zA-Z0-9]{{8,16}}.*"),
            ("filter", "statuscode:200"),
            ("fl", "original,timestamp"),
            ("collapse", "urlkey"),
            ("output", "json"),
            ("limit", "100000"),
            ("from", f"{y0}0101"),
            ("to", f"{y1}1231"),
        ])
        if rows is None:
            print(f"  {region} {y0}-{y1}: CDX query failed")
            failed += 1
            time.sleep(SLEEP)
            continue
        urls = {}  # original -> timestamp
        for row in rows:
            orig = row[0]
            ts = row[1] if len(row) > 1 else ""
            if orig not in urls:
                urls[orig] = ts
        r = _process_urls(region, urls, seen_urls, pairs_seen, len(rows) >= 100000)
        res["new_skus"] += r["new_skus"]
        res["new_pairs"] += r["new_pairs"]
        res["urls"] += r["urls"]
        res["truncated"] = res["truncated"] or r["truncated"]
        fr.mark_done(skey, result={"urls": len(rows)})
        time.sleep(SLEEP)
    res["failed_slices"] = failed
    res["complete"] = failed == 0
    return res, False


def _process_urls(source_label, urls, seen_urls, pairs_seen, truncated=False):
    new_skus = new_pairs = 0
    recs = []
    for orig, ts in urls.items():
        if orig in seen_urls:
            continue
        parsed = parse_pdp_url(orig)
        if parsed is None:
            continue
        for a in parsed["anomalous_tokens"]:
            log_anomaly({"raw_sku": a, "source_url": orig, "source_type": "wayback_cdx",
                         "reason": "sm-token not valid 14-char SKU"})
        if not parsed["skus"]:
            continue
        for sku in parsed["skus"]:
            pr = parse_sku(sku)
            key = (pr[0], pr[1]) if pr else None
            is_new = bool(key) and key not in pairs_seen
            if key:
                pairs_seen.add(key)
            seen_urls.add(orig)
            new_skus += 1
            new_pairs += is_new
            recs.append({
                "model_prefix": pr[0] if pr else None,
                "color_code": pr[1] if pr else None,
                "raw_sku": sku,
                "color_slug": parsed["color_slug"],
                "storage": parsed["storage"],
                "device_type": parsed["category"],
                "site_code": source_label,
                "capture_ts": ts,
                "source_type": "wayback_cdx",
                "source_url": f"https://web.archive.org/web/{ts}/{orig}" if ts else orig,
                "original_url": orig,
            })
    if recs:
        append_observations(recs)
    return {"new_skus": new_skus, "new_pairs": new_pairs, "urls": len(urls),
            "truncated": truncated}


def targeted_prefix_backfill(prefix, seen_urls, pairs_seen, fr):
    """Domain-wide CDX query for one unmapped prefix's SKU slugs.

    DEPRECATED / UNUSED: archive.org's gateway 504s domain-wide samsung.com
    queries after ~60s (verified 120/120 failures), so this never returns data.
    Kept for reference only; do not re-enable.
    """
    key = f"cdxprefix:{prefix}"
    if fr.is_done(key):
        return fr.result(key) or {}
    suf = re.escape(prefix.lower()[3:])  # e.g. 's928' from SM-S928
    rows = cdx_query([
        ("url", "www.samsung.com"),
        ("matchType", "domain"),
        ("filter", f"original:.*[sS][mM]-{suf}[a-zA-Z0-9]*.*"),
        ("filter", "statuscode:200"),
        ("fl", "original,timestamp"),
        ("collapse", "urlkey"),
        ("output", "json"),
        ("limit", "20000"),
    ], timeout=180)
    if rows is None:
        print(f"  {prefix}: CDX failed - not checkpointed, will retry on next run")
        return {"failed": True, "new_skus": 0, "new_pairs": 0, "urls": 0}
    urls = {}
    for row in rows:
        urls.setdefault(row[0], row[1] if len(row) > 1 else "")
    res = _process_urls(f"cdxprefix:{prefix}", urls, seen_urls, pairs_seen)
    fr.mark_done(key, result=res)
    return res


def github_catalog_sweep(seen_urls, pairs_seen):
    """Best-effort: search GitHub for open Samsung SKU/model lists, harvest SM- tokens."""
    import requests
    H = {"User-Agent": "sku-research", "Accept": "application/vnd.github+json"}
    found = 0
    for qstr in ["samsung+sku+list", "samsung+model+code", "samsung+csc+code"]:
        try:
            r = requests.get(f"https://api.github.com/search/repositories?q={qstr}&per_page=5",
                             headers=H, timeout=30)
            if r.status_code != 200:
                print(f"  gh search '{qstr}': {r.status_code}")
                continue
            for item in r.json().get("items", []):
                full = item.get("full_name")
                if not full:
                    continue
                rr = requests.get(f"https://api.github.com/repos/{full}/readme",
                                  headers=H, timeout=30)
                if rr.status_code != 200:
                    continue
                import base64
                try:
                    text = base64.b64decode(rr.json().get("content", "")).decode("utf-8", "replace")
                except Exception:
                    continue
                toks = set(re.findall(r"SM-[A-Z][0-9]{3,4}[A-Z0-9]{0,6}", text))
                found += len(toks)
                print(f"  gh {full}: {len(toks)} SM- tokens (colors not reliably associated; seeding only)")
        except Exception as e:  # noqa: BLE001
            print(f"  gh sweep err: {e}")
        time.sleep(2)
    return found


def discover_regions():
    r = http_get("https://www.samsung.com/sitemap.xml", timeout=60, retries=1)
    live = set()
    if r is not None and r.status_code == 200:
        for l in re.findall(r"<loc>([^<]+)</loc>", r.text):
            m = re.match(r"https://www\.samsung\.com/([^/]+)/sitemap\.xml$", l)
            if m:
                live.add(m.group(1))
    if not live:
        # sitemap unreachable (e.g. blocked from a datacenter IP): fall back to
        # the full mission list instead of silently shrinking to kr/jp only
        print("WARN sitemap unreachable - falling back to full MISSION_REGIONS")
        return list(MISSION_REGIONS)
    ordered = [x for x in MISSION_REGIONS if x in live or x in ("kr", "jp")]
    ordered += sorted(live - set(ordered))
    return ordered


def main():
    fr = Frontier("03_backfill")
    # single pass over observations (memory-light): dedupe URLs by BOTH
    # archive-wrapped source_url and original_url, plus collect known pairs
    seen_urls, pairs_seen = set(), set()
    for o in read_observations():
        for u in (o.get("source_url"), o.get("original_url")):
            if u:
                seen_urls.add(u)
        mp, cc = o.get("model_prefix"), o.get("color_code")
        if mp and cc:
            pairs_seen.add((mp, cc))
    base_pairs = len(pairs_seen)
    seeds = load_json("workspace/seed_models.json", {"models": {}})["models"]

    # NOTE: the former targeted per-prefix backfill (domain-wide CDX queries:
    # url=www.samsung.com + per-prefix SKU regex) was REMOVED after a verified
    # full run: archive.org's gateway 504s every such query after ~60s —
    # 120/120 targets failed, 0 pairs, hours of wasted retries. The per-region
    # prefix scans below are a superset for every harvested region and complete
    # within the gateway limit far more often.

    # ---- per-region CDX harvest (best-effort; slices checkpoint independently,
    # so reruns only retry the slices that failed last time) ----
    regions = discover_regions()
    print(f"regions for CDX: {len(regions)}")
    tot = Counter()
    for region in regions:
        res, skipped = harvest_region(region, seen_urls, pairs_seen, fr)
        if skipped:
            print(f"{region} | skipped (cached) urls={res.get('urls')}")
            continue
        tot["new_skus"] += res.get("new_skus", 0)
        tot["new_pairs"] += res.get("new_pairs", 0)
        print(f"{region} | cdx urls={res.get('urls')} new_skus={res.get('new_skus')} "
              f"new_pairs={res.get('new_pairs')} pairs_total={len(pairs_seen)}"
              + (" TRUNCATED" if res.get("truncated") else ""))
        if res.get("complete"):
            fr.mark_done(f"cdx:{region}", result=res)
        else:
            print(f"{region} | INCOMPLETE ({res.get('failed_slices')} failed slices) "
                  f"- not checkpointed, will retry on next run")
    print(f"CDX SUMMARY new_skus={tot['new_skus']} new_pairs={tot['new_pairs']} "
          f"pairs {base_pairs}->{len(pairs_seen)}")

    github_catalog_sweep(seen_urls, pairs_seen)

    mapped = len({k[0] for k in pairs_seen})
    print(f"COVERAGE mapped_models={mapped}/{len(seeds)} "
          f"({100.0*mapped/max(1,len(seeds)):.1f}%) pairs={len(pairs_seen)}")


if __name__ == "__main__":
    main()