"""Phase 2 — Harvest current SKUs + color slugs from Samsung regional sitemaps.

Yield path (verified by probe):
  root sitemap.xml -> {region}/sitemap.xml -> {region}/b2c-sitemap.xml (index)
    -> {region}/im-sitemap.xml (IT & Mobile PDPs, color+SKU slugs)

searchapi.samsung.com probes (requests + curl_cffi chrome impersonation) returned
HTTP 500 for every bare endpoint variant; noted in audit, sitemaps are primary.

Resumable: frontier key per siteCode. Prints one summary line per region.
"""
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import (Frontier, WORKSPACE, append_observations, http_get,  # noqa: E402
                       load_json, log_anomaly, observed_pairs, parse_pdp_url,
                       parse_sku, read_observations)

ROOT_SITEMAP = "https://www.samsung.com/sitemap.xml"
MISSION_SITES = ["us", "uk", "de", "it", "fr", "es", "nl", "pl", "kr", "jp", "in",
                 "au", "br", "ca", "sg", "my", "id", "ae", "sa_en", "za"]
SM_LOC_RE = re.compile(r"sm-[a-z0-9]{8,16}", re.IGNORECASE)
THROTTLE = 0.35


def get_locs(url, timeout=120):
    r = http_get(url, timeout=timeout, retries=2, stream=True)
    if r is None or r.status_code != 200:
        return None, getattr(r, "status_code", "ERR")
    return re.findall(r"<loc>([^<]+)</loc>", r.text), 200


def discover_regions():
    regions = list(MISSION_SITES)
    locs, st = get_locs(ROOT_SITEMAP, timeout=60)
    if locs:
        for l in locs:
            m = re.match(r"https://www\.samsung\.com/([^/]+)/sitemap\.xml$", l)
            if m and m.group(1) not in regions:
                regions.append(m.group(1))
    return regions


def child_sitemaps_for(site):
    """Return list of mobile-relevant child sitemap URLs for a siteCode."""
    urls = []
    locs, st = get_locs(f"https://www.samsung.com/{site}/sitemap.xml", timeout=60)
    if locs is None:
        locs, st = get_locs(f"https://www.samsung.com/{site}/b2c-sitemap.xml", timeout=60)
    if locs is None:
        return urls, st
    for l in locs:
        low = l.lower()
        if re.search(r"(im-sitemap|mobile|phone|tablet)", low):
            urls.append(l)
    if not urls:  # fall back: b2c index -> im-sitemap
        idx, st2 = get_locs(f"https://www.samsung.com/{site}/b2c-sitemap.xml", timeout=60)
        if idx:
            for l in idx:
                if "im-sitemap" in l.lower():
                    urls.append(l)
    return urls, st


def harvest_region(site, seen_urls, pairs_seen, fr):
    children, st = child_sitemaps_for(site)
    if not children:
        return {"status": f"no_sitemap({st})", "new_skus": 0, "new_pairs": 0, "locs": 0}
    all_locs = []
    for c in children:
        locs, cst = get_locs(c, timeout=180)
        if locs:
            all_locs.extend(locs)
        time.sleep(THROTTLE)
    # dedupe by normalized PDP url (drop trailing /buy/)
    pdp = {}
    for l in all_locs:
        if not SM_LOC_RE.search(l):
            continue
        norm = re.sub(r"/(buy|shop)/?$", "/", l.split("#")[0].split("?")[0]).rstrip("/") + "/"
        if norm not in pdp:
            pdp[norm] = l
    new_skus = 0
    new_pairs = 0
    recs = []
    cats = Counter()
    for norm, url in pdp.items():
        parsed = parse_pdp_url(url)
        if parsed is None:
            continue
        cats[parsed["category"]] += 1
        for a in parsed["anomalous_tokens"]:
            log_anomaly({"raw_sku": a, "source_url": url, "site_code": site,
                         "reason": "sm-token not valid 14-char SKU"})
        if not parsed["skus"]:
            if parsed["anomalous_tokens"]:
                continue
            log_anomaly({"raw_sku": None, "source_url": url, "site_code": site,
                         "reason": "no sm- token after parse"})
            continue
        if not parsed["color_slug"]:
            log_anomaly({"raw_sku": parsed["skus"][0], "source_url": url,
                         "site_code": site, "reason": "sku present but color slug empty"})
        for sku in parsed["skus"]:
            if url in seen_urls:
                continue
            pr = parse_sku(sku)
            key = (pr[0], pr[1]) if pr else None
            is_new_pair = bool(key) and key not in pairs_seen
            if key:
                pairs_seen.add(key)
            new_pairs += is_new_pair
            new_skus += 1
            seen_urls.add(url)
            recs.append({
                "model_prefix": pr[0] if pr else None,
                "color_code": pr[1] if pr else None,
                "raw_sku": sku,
                "color_slug": parsed["color_slug"],
                "storage": parsed["storage"],
                "device_type": parsed["category"],
                "site_code": site,
                "source_type": "regional_sitemap",
                "source_url": url,
            })
    if recs:
        append_observations(recs)
    fr.mark_done(f"sitemap:{site}", result={"new_skus": new_skus, "new_pairs": new_pairs,
                                            "pdp_urls": len(pdp), "locs": len(all_locs)})
    return {"status": "ok", "new_skus": new_skus, "new_pairs": new_pairs,
            "locs": len(all_locs), "cats": dict(cats)}


def main():
    fr = Frontier("02_harvest")
    regions = discover_regions()
    args = sys.argv[1:]
    limit = None
    only = None
    if "--limit" in args:
        limit = int(args[args.index("--limit") + 1])
    if "--only" in args:
        only = set(args[args.index("--only") + 1].split(","))
    if only:
        regions = [r for r in regions if r in only]
    elif limit:
        regions = regions[:limit]
    print(f"regions to process: {len(regions)}")
    seen_urls = {o.get("source_url") for o in read_observations()}
    pairs_seen = observed_pairs()
    base_pairs = len(pairs_seen)
    tot_new_skus = 0
    done = skipped = 0
    fails = []
    for site in regions:
        if fr.is_done(f"sitemap:{site}"):
            skipped += 1
            continue
        try:
            res = harvest_region(site, seen_urls, pairs_seen, fr)
        except Exception as e:  # noqa: BLE001
            res = {"status": f"ERR {e}", "new_skus": 0, "new_pairs": 0}
            fails.append(site)
        tot_new_skus += res.get("new_skus", 0)
        if res.get("status") == "ok":
            done += 1
            print(f"{site} | new_skus={res['new_skus']} | new_pairs={res['new_pairs']} | "
                  f"pairs_total={len(pairs_seen)} | cats={res.get('cats')}")
        else:
            print(f"{site} | {res['status']}")
        time.sleep(THROTTLE)
    print(f"SUMMARY sites_done={done} skipped={skipped} failed={len(fails)} {fails[:8]}")
    print(f"new_skus_this_run={tot_new_skus} pairs_before={base_pairs} pairs_after={len(pairs_seen)}")


if __name__ == "__main__":
    main()