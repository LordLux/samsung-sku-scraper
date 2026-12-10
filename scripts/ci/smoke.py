"""CI smoke test — probe the pipeline's key endpoints from the runner's IP.

Runners usually egress from datacenter ranges, which archive.org and friends
rate-limit more aggressively than residential lines. This probe answers
"go/no-go" before committing to a multi-hour crawl.

Prints one line per probe: label, status, bytes, elapsed. Never prints bodies.
Exit code 0 only if every probe returned an acceptable status.
"""
import time
from urllib.parse import quote

import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}

CDX = "https://web.archive.org/cdx/search/cdx"
_SKU_FILTER = "original:.*de/(smartphones|tablets)/.*[sS][mM]-[a-zA-Z0-9]{8,16}.*"


def cdx_url(limit, y0=None, y1=None):
    q = [f"url={quote('www.samsung.com/de', safe='')}", "matchType=prefix",
         f"filter={quote(_SKU_FILTER, safe='')}", "filter=statuscode:200",
         "fl=original,timestamp", "collapse=urlkey", "output=json",
         f"limit={limit}"]
    if y0:
        q += [f"from={y0}", f"to={y1}"]
    return f"{CDX}?{'&'.join(q)}"


# (label, url, timeout_s, acceptable statuses, min bytes)
PROBES = [
    ("samsung-sitemap", "https://www.samsung.com/sitemap.xml",
     60, {200}, 1000),
    ("cdx-small-de", cdx_url(5),
     120, {200}, 10),
    ("cdx-slice-de-2022-2026", cdx_url(1000, "20220101", "20261231"),
     240, {200}, 0),
    ("gsmarena-pixel9", "https://www.gsmarena.com/google_pixel_9-13445.php",
     30, {200}, 10000),
]


def main():
    failures = 0
    for label, url, timeout, ok_status, min_bytes in PROBES:
        t0 = time.time()
        try:
            r = requests.get(url, headers=UA, timeout=timeout)
            dt = time.time() - t0
            ok = r.status_code in ok_status and len(r.content) >= min_bytes
            print(f"{label}: status={r.status_code} bytes={len(r.content)} "
                  f"elapsed={dt:.1f}s {'OK' if ok else 'FAIL'}")
            failures += 0 if ok else 1
        except Exception as e:  # noqa: BLE001
            dt = time.time() - t0
            print(f"{label}: EXCEPTION {type(e).__name__}: {e} "
                  f"elapsed={dt:.1f}s FAIL")
            failures += 1
    print(f"SMOKE RESULT: {'PASS' if failures == 0 else f'FAIL ({failures} probes)'}")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()