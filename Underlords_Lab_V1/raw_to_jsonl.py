"""Recover JSON GSI objects from the lossless raw capture; no changes to input."""
import argparse, base64, json
from pathlib import Path

def convert(source, target):
    good = bad = 0
    with open(source, encoding="utf-8") as src, open(target, "x", encoding="utf-8") as dst:
        for line in src:
            try:
                envelope = json.loads(line)
                packet = json.loads(base64.b64decode(envelope["body"], validate=True))
                if not isinstance(packet, dict):
                    raise ValueError("not a JSON object")
                dst.write(json.dumps(packet, ensure_ascii=False) + "\n")
                good += 1
            except (ValueError, KeyError, TypeError):
                bad += 1
    return good, bad

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("target", type=Path)
    a = p.parse_args()
    print("JSON-Objekte / übersprungene Zeilen:", *convert(a.source, a.target))
