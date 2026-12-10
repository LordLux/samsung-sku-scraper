"""Phase 6 probe — feasibility of color data sources for non-Samsung Android brands.

Python-only networking. Prints status codes + marker counts only (never bodies).
Probes: OEM product pages (JSON-LD / swatch hex), GSMArena (name listings),
Xiaomi firmware-directory style seed sources, and local image tooling for the
dominant-color-extraction fallback.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import http_get  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}

PROBES = [
    # (label, url, [markers to count in body])
    ("gsmarena-pixel9", "https://www.gsmarena.com/google_pixel_9-13445.php",
     ["Available colours", "colou?r", "specifications"]),
    ("gsmarena-brand", "https://www.gsmarena.com/asus-30.php", ["phones", "specifications"]),
    ("google-store", "https://store.google.com/product/pixel_9",
     ["ld\\+json", "color", "finish"]),
    ("mi-com-global", "https://www.mi.com/global/product/xiaomi-14t/",
     ["ld\\+json", "color", "gallery"]),
    ("oneplus", "https://www.oneplus.com/global/13", ["ld\\+json", "color"]),
    ("nothing-tech", "https://nothingtech.com/products/phone-3a",
     ["ld\\+json", "color", "myshopify"]),
    ("xiaomi-firmware-updater", "https://xiaomifirmwareupdater.com/",
     ["codename", "download"]),
    ("moto", "https://www.motorola.com/us/en/smartphones", ["ld\\+json", "color"]),
]


def probe(label, url, markers):
    r = http_get(url, timeout=30, retries=1, headers=UA)
    if r is None:
        print(f"{label}: REQUEST-FAILED")
        return
    body = r.text
    counts = {}
    for m in markers:
        counts[m] = len(re.findall(m, body, re.I))
    # any raw hex colors visible in markup? (swatch metadata signal)
    hexes = re.findall(r"#[0-9a-fA-F]{6}\\b", body)
    print(f"{label}: {r.status_code} len={len(body)} {counts} raw_hex_in_html={len(hexes)}")


def tooling():
    try:
        import PIL  # noqa: F401
        print("pillow: AVAILABLE", PIL.__version__)
    except ImportError:
        print("pillow: MISSING")
    try:
        import curl_cffi  # noqa: F401
        print("curl_cffi: AVAILABLE (anti-bot impersonation possible)")
    except ImportError:
        print("curl_cffi: MISSING")


if __name__ == "__main__":
    tooling()
    for label, url, markers in PROBES:
        probe(label, url, markers)