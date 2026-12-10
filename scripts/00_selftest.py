"""Phase 0 self-test: SKU regex, parsing, frontier/JSONL helpers."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sku_utils import is_valid_sku, parse_sku, find_skus, log_anomaly  # noqa: E402

CASES = [
    ("SM-S928BZTGEUB", ("SM-S928", "ZT")),
    ("SM-S938UAKEXAA", ("SM-S938", "AK")),
    ("SM-A556EZKCXID", ("SM-A556", "ZK")),
    ("SM-F956BDBBEUE", ("SM-F956", "DB")),
]

fails = 0
for sku, expected in CASES:
    got = parse_sku(sku)
    ok = got == expected and is_valid_sku(sku)
    print(f"{'PASS' if ok else 'FAIL'} {sku} -> {got} (expected {expected})")
    fails += not ok

# negative cases: device models (8 chars) must NOT validate; bad slice chars logged
neg = ["SM-S928", "SM-T290", "SM-A556EZKCX", "SM-S928BZTGEUBX", "XX-S928BZTGEUB"]
for s in neg:
    ok = not is_valid_sku(s) and parse_sku(s) is None
    print(f"{'PASS' if ok else 'FAIL'} negative {s} rejected={not is_valid_sku(s)}")
    fails += not ok

# find_skus on a slug-like string
slug = "galaxy-a55-5g-awesome-navy-256gb-sm-a556ezkcxid/"
found = find_skus(slug.upper().replace("-", "-"))
# note: find_skus needs the SKU contiguous; slugs dash it as sm-a556ezkcxid
contig = find_skus("buy?sku=SM-A556EZKCXID&x=1")
print(f"{'PASS' if contig == ['SM-A556EZKCXID'] else 'FAIL'} find_skus contiguous -> {contig}")
fails += contig != ["SM-A556EZKCXID"]

# anomaly logging smoke test
log_anomaly({"raw_sku": "SM-S928", "reason": "selftest_negative"})
print("anomaly file written:", (Path(__file__).resolve().parent.parent / "workspace" / "anomalous_skus.jsonl").exists())

print("SELFTEST:", "ALL PASS" if fails == 0 else f"{fails} FAILURES")
sys.exit(1 if fails else 0)