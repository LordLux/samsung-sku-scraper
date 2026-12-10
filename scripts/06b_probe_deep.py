"""Phase 6 probe b — can we actually EXTRACT color names/hex from the viable pages?

Small output only: JSON key names, @type values, short text snippets (tag-stripped,
truncated). No raw HTML dumps.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import http_get  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}


def snippets_around(body, pat, n=3, width=140):
    """Tag-stripped snippets around regex matches (context proof, tiny output)."""
    out = []
    for m in list(re.finditer(pat, body, re.I))[:n]:
        s = body[max(0, m.start() - 40): m.end() + width]
        s = re.sub(r"<[^>]+>", " ", s)
        s = re.sub(r"\s+", " ", s).strip()
        out.append(s[:160])
    return out


def ldjson_types(body):
    blocks = re.findall(
        r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', body, re.S | re.I)
    types = []
    for b in blocks:
        try:
            d = json.loads(b.strip())
        except json.JSONDecodeError:
            types.append("PARSE-ERR")
            continue
        items = d if isinstance(d, list) else [d]
        for it in items:
            if isinstance(it, dict):
                types.append(str(it.get("@type")))
    return types


def json_color_keys(body):
    """Unique JSON-ish key names containing 'color' (from any embedded JSON)."""
    keys = set(re.findall(r'"([A-Za-z_]*[Cc]olor[A-Za-z_]*)"\s*:', body))
    return sorted(keys)[:12]


def main():
    # 1. GSMArena spec table color row
    r = http_get("https://www.gsmarena.com/google_pixel_9-13445.php",
                 timeout=30, retries=1, headers=UA)
    if r is not None:
        print("gsmarena snippets:", snippets_around(r.text, r"colou?r", 4))

    # 2. Google Store embedded JSON
    r = http_get("https://store.google.com/product/pixel_9", timeout=30, retries=1, headers=UA)
    if r is not None:
        print("google-store ldjson:", ldjson_types(r.text))
        print("google-store color keys:", json_color_keys(r.text))
        print("google-store hexish:", snippets_around(r.text, r'"[Ff]inish[Nn]ame"\s*:\s*"[^"]+"', 4))

    # 3. mi.com
    r = http_get("https://www.mi.com/global/product/xiaomi-14t/", timeout=30, retries=1, headers=UA)
    if r is not None:
        print("mi ldjson:", ldjson_types(r.text))
        print("mi color keys:", json_color_keys(r.text))

    # 4. oneplus + moto
    for name, url in [("oneplus", "https://www.oneplus.com/global/13"),
                      ("moto", "https://www.motorola.com/us/en/smartphones")]:
        r = http_get(url, timeout=30, retries=1, headers=UA)
        if r is not None:
            print(f"{name} ldjson:", ldjson_types(r.text))
            print(f"{name} color keys:", json_color_keys(r.text))


if __name__ == "__main__":
    main()