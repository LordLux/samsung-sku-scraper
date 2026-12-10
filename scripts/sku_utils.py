"""Shared utilities for the Samsung SKU-to-color dataset build.

- Strict SKU validation / parsing (slice color code from the END of the SKU)
- JSONL append-only observation store
- Frontier (resumable task tracking)
- Small HTTP helpers with throttling / retries (used by phase scripts)
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace"
OUTPUT = ROOT / "output"
WORKSPACE.mkdir(exist_ok=True)
OUTPUT.mkdir(exist_ok=True)

# Standard 14-char Samsung SKU: SM- <letter><3-4 digits> <1-2 alnum> <2 letters=color> <1 alnum=storage> <3 alnum=CSC>
SKU_RE = re.compile(r"^SM-[A-Z][0-9]{3,4}[A-Z0-9]{1,2}[A-Z]{2}[A-Z0-9][A-Z0-9]{3}$")
PREFIX_RE = re.compile(r"^(SM-[A-Z][0-9]{3,4})")
# looser finder for sm- tokens inside slugs/HTML (10-16 chars after SM-)
SKU_FINDER_RE = re.compile(r"\bSM-[A-Z][0-9]{3,4}[A-Z0-9]{1,2}[A-Z]{2}[A-Z0-9][A-Z0-9]{3}\b")
SKU_TOKEN_RE = re.compile(r"sm-[a-z0-9]{10,16}", re.IGNORECASE)


def is_valid_sku(s: str) -> bool:
    s = s.strip().upper()
    return len(s) == 14 and bool(SKU_RE.match(s))


def parse_sku(sku: str):
    """Return (model_prefix, color_code) for a valid 14-char SKU, else None.

    color_code is sku[-6:-4] — the 2 letters before [storage(1)][CSC(3)].
    """
    s = sku.strip().upper()
    if len(s) != 14 or not SKU_RE.match(s):
        return None
    prefix = PREFIX_RE.match(s).group(1)
    color = s[-6:-4]
    return prefix, color


def find_skus(text: str):
    """Find all strictly-valid 14-char SKUs in free text (case-insensitive scan)."""
    out = []
    for tok in SKU_TOKEN_RE.findall(text.upper().replace(" ", "")):
        cand = tok.upper()
        if is_valid_sku(cand):
            out.append(cand)
    return out


def log_anomaly(payload: dict):
    payload.setdefault("logged_at", _now())
    with open(WORKSPACE / "anomalous_skus.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---------------------------------------------------------------- JSONL store
def append_observations(records):
    """Append dict(s) to workspace/raw_observations.jsonl (append-only)."""
    if isinstance(records, dict):
        records = [records]
    path = WORKSPACE / "raw_observations.jsonl"
    with open(path, "a", encoding="utf-8") as f:
        for r in records:
            r.setdefault("observed_at", _now())
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_observations():
    path = WORKSPACE / "raw_observations.jsonl"
    if not path.exists():
        return []
    out = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def observed_pairs():
    """Set of (model_prefix, color_code) already in raw_observations."""
    pairs = set()
    for o in read_observations():
        mp, cc = o.get("model_prefix"), o.get("color_code")
        if mp and cc:
            pairs.add((mp, cc))
    return pairs


# ---------------------------------------------------------------- JSON I/O
def load_json(path, default=None):
    p = Path(path)
    if not p.exists():
        return default
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


# ---------------------------------------------------------------- Frontier
class Frontier:
    """Resumable task tracker persisted to workspace/frontier.json."""

    def __init__(self, name="default"):
        self.name = name
        self.path = WORKSPACE / "frontier.json"
        data = load_json(self.path, {"tasks": {}})
        data.setdefault("tasks", {})
        data.setdefault(self.name, {})
        self.data = data
        self.bucket = data[self.name]

    def is_done(self, key):
        return key in self.bucket

    def result(self, key):
        return self.bucket.get(key, {}).get("result")

    def mark_done(self, key, result=None, **meta):
        entry = {"done_at": _now()}
        if result is not None:
            entry["result"] = result
        entry.update(meta)
        self.bucket[key] = entry
        self.save()

    def keys(self):
        return list(self.bucket.keys())

    def save(self):
        save_json(self.path, self.data)


# ---------------------------------------------------------------- PDP slug parsing
STORAGE_RE = re.compile(r"^\d{1,4}(gb|tb|mb|mm)$")
MODEL_TOK_RE = re.compile(r"^[a-z]{1,6}\d{1,4}[a-z]{0,2}$")
# tokens that end the device-name part (backward color collection stops here)
NAME_STOP = {
    "galaxy", "tab", "book", "phone", "smartphone", "tablet", "watch", "buds",
    "band", "ring", "note", "ultra", "plus", "fe", "lite", "pro", "active",
    "duos", "duo", "fold", "flip", "core", "live", "fit", "pop", "go", "iconx",
    "studio", "cover", "case", "kids", "edition", "limited", "special", "ux",
    "5g", "4g", "lte", "5glte", "s", "a", "z", "m", "f", "n", "w", "q", "t",
    "x", "p", "e", "j", "c", "g",
}
# tokens stripped from the end (storage/size/connectivity noise)
STRIP_TOKENS = {"sku", "ds", "dualsim", "sim", "unlocked", "size", "gb", "tb", "mb", "mm"}
TAIL_NOISE = {"buy", "shop", "offer", "offers", "compare", "specs", "index"}


def parse_pdp_url(url: str):
    """Parse a Samsung PDP URL slug into {skus, color_slug, storage, category, url}.

    Slug pattern (observed): <family...>-<model>-<5g?>-<color words>-<storage>-sm-<14char>
    Returns None when no sm- token is present.
    """
    u = url.split("#")[0].split("?")[0]
    segs = [s for s in u.split("/") if s]
    while segs and segs[-1].lower() in TAIL_NOISE:
        segs.pop()
    if not segs:
        return None
    slug_seg = segs[-1].lower()
    tokens = slug_seg.split("-")
    # slug splits the SKU across tokens: "...-sm-a066bzkgins" -> ["sm", "a066bzkgins"]
    sku_i = next((i for i, t in enumerate(tokens) if t == "sm" or t.startswith("sm-")), None)
    if sku_i is None:
        return None
    skus, anomalous = [], []
    i = sku_i
    while i < len(tokens):
        t = tokens[i]
        if t == "sm" and i + 1 < len(tokens):
            cand = "SM-" + tokens[i + 1]
            i += 2
        elif t.startswith("sm-"):
            cand = t
            i += 1
        else:
            i += 1
            continue
        cand = cand.upper()
        if is_valid_sku(cand):
            skus.append(cand)
        else:
            anomalous.append(cand)
    before = tokens[:sku_i]
    # trailing strip: storage/size/sku/digit noise
    j = len(before)
    storage = None
    while j > 0:
        t = before[j - 1].lower()
        if STORAGE_RE.match(t):
            storage = storage or t
            j -= 1
        elif t.isdigit() or t in STRIP_TOKENS:
            j -= 1
        else:
            break
    # backward color collection, stopping at name vocabulary / model codes / storage
    color = []
    while j > 0:
        t = before[j - 1].lower()
        if t in NAME_STOP or MODEL_TOK_RE.match(t) or STORAGE_RE.match(t) or t.isdigit():
            break
        color.insert(0, t)
        j -= 1
    color_slug = " ".join(color) or None
    path = "/" + "/".join(segs) + "/"
    if "/smartphones/" in path:
        category = "smartphone"
    elif "/tablets/" in path:
        category = "tablet"
    elif "/watch" in path or "wearable" in path:
        category = "watch"
    elif "audio" in path or "buds" in path:
        category = "audio"
    elif "/rings/" in path:
        category = "ring"
    else:
        category = "other"
    return {
        "skus": skus, "anomalous_tokens": anomalous, "color_slug": color_slug,
        "storage": storage, "category": category, "url": url,
        "site_code": (segs[2] if len(segs) > 2 and re.match(r"^[a-z]{2}(_[a-z]{2})?$", segs[2])
                      else (segs[0] if len(segs) > 1 else "")),
    }


# ---------------------------------------------------------------- HTTP
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36")


def http_get(url, timeout=30, headers=None, session=None, retries=3,
             backoff=2.0, impersonate=None, stream=False):
    """GET with exponential backoff on 429/5xx. Returns Response or None.

    If `impersonate` is set (e.g. 'chrome124'), uses curl_cffi browser TLS.
    """
    hdrs = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
    if headers:
        hdrs.update(headers)
    use_cffi = impersonate is not None
    if use_cffi:
        from curl_cffi import requests as creq
        sess = session or creq.Session(impersonate=impersonate)
    else:
        sess = session or __import__("requests").Session()
        sess.headers.update(hdrs)
    last = None
    for attempt in range(retries):
        try:
            r = sess.get(url, timeout=timeout, stream=stream)
            if r.status_code in (429, 500, 502, 503, 504):
                last = r
                time.sleep(backoff * (2 ** attempt))
                continue
            return r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(backoff * (2 ** attempt))
    if hasattr(last, "status_code"):
        return last
    print(f"  [http_get] FAILED {url}: {last}")
    return None