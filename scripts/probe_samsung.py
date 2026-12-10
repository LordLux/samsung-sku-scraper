"""Probe Samsung searchapi endpoints + robots/sitemap structure. Prints compact schema info only."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import http_get  # noqa: E402

API_CANDIDATES = [
    "https://searchapi.samsung.com/v3/search/product/total?siteCode=us",
    "https://searchapi.samsung.com/v4/search/product/total?siteCode=us",
    "https://searchapi.samsung.com/v3/search/product/finder?siteCode=us",
    "https://searchapi.samsung.com/v4/search/product/finder?siteCode=us",
    "https://searchapi.samsung.com/v5/search/product/finder?siteCode=us",
    "https://searchapi.samsung.com/v3/b2c/product/finder?siteCode=us",
    "https://searchapi.samsung.com/v4/b2c/product/finder?siteCode=us",
    "https://searchapi.samsung.com/v3/b2c/product/card?siteCode=us",
    "https://searchapi.samsung.com/v4/b2c/product/card?siteCode=us",
    "https://searchapi.samsung.com/v5/b2c/product/card?siteCode=us",
]


def probe_api():
    print("== searchapi probes (requests) ==")
    for url in API_CANDIDATES:
        r = http_get(url, timeout=20, retries=1)
        if r is None:
            print(f"{r} ERR {url.split('?')[0]}")
            continue
        ct = r.headers.get("content-type", "")
        body_head = ""
        keys = ""
        if "json" in ct and r.status_code == 200:
            try:
                j = r.json()
                keys = str(sorted(j.keys())[:8]) if isinstance(j, dict) else f"list[{len(j)}]"
            except Exception:
                keys = "unparseable"
        print(f"{r.status_code} {url.split('samsung.com')[1][:52]} ct={ct[:24]} {keys}")


def probe_cffi():
    print("== searchapi probe with curl_cffi chrome impersonation ==")
    for url in API_CANDIDATES[:6] + ["https://searchapi.samsung.com/v5/search/product/list?siteCode=us"]:
        r = http_get(url, timeout=25, retries=1, impersonate="chrome124")
        st = getattr(r, "status_code", "ERR")
        keys = ""
        if r is not None and st == 200 and "json" in r.headers.get("content-type", ""):
            try:
                j = r.json()
                keys = str(sorted(j.keys())[:8]) if isinstance(j, dict) else f"list[{len(j)}]"
            except Exception:
                keys = "unparseable"
        print(f"{st} {url.split('samsung.com')[1][:52]} {keys}")


def probe_robots():
    print("== robots.txt sitemaps ==")
    for sc in ["us", "uk", "kr", "in"]:
        r = http_get(f"https://www.samsung.com/{sc}/robots.txt", timeout=20, retries=1)
        st = getattr(r, "status_code", "ERR")
        sm = []
        if r is not None and st == 200:
            sm = [l.strip() for l in r.text.splitlines() if l.lower().startswith("sitemap")]
        print(f"{sc}: {st} sitemaps={sm[:4]}")


def probe_listing_page():
    print("== listing page: searchapi endpoint references ==")
    for url in ["https://www.samsung.com/us/smartphones/",
                "https://www.samsung.com/uk/smartphones/"]:
        r = http_get(url, timeout=30, retries=1)
        st = getattr(r, "status_code", "ERR")
        refs = set()
        if r is not None and st == 200:
            refs = set(re.findall(r"https://searchapi[^\"'\\\s<>]+", r.text))
        print(f"{url} -> {st}, {len(r.text) if r is not None and st==200 else 0} bytes, searchapi refs: {len(refs)}")
        for ref in list(refs)[:5]:
            print("   ", ref[:130])


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "api"):
        probe_api()
    if which in ("all", "cffi"):
        probe_cffi()
    if which in ("all", "robots"):
        probe_robots()
    if which in ("all", "page"):
        probe_listing_page()