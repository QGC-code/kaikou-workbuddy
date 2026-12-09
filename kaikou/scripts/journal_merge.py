"""Idempotent local journal merge; remote version checks are caller's responsibility."""
import argparse
import json
import re
from pathlib import Path

MARK = re.compile(r"^<!-- (/?kaikou:event:)([A-Za-z0-9_.:-]+) -->\r?$", re.M)

def merge(existing, events):
    blocks = {}
    opened = None
    for m in MARK.finditer(existing):
        key = m[2]
        if not m[1].startswith("/"):
            if opened or key in blocks:
                raise ValueError("Nested or duplicate event: " + key)
            opened = (key, m.end())
        else:
            if not opened or opened[0] != key:
                raise ValueError("Unmatched close: " + key)
            blocks[key] = existing[opened[1]:m.start()].strip("\r\n")
            opened = None
    if opened:
        raise ValueError("Unclosed event: " + opened[0])
    result = existing
    for event in events:
        key, body = event["event_id"], event["body_markdown"].strip("\r\n")
        if not re.fullmatch(r"[A-Za-z0-9_.:-]+", key) or MARK.search(body):
            raise ValueError("Invalid identifier or embedded marker")
        if key in blocks:
            if blocks[key] != body:
                raise ValueError("Conflicting payload: " + key)
            continue
        result += ("" if not result else "\n" if result.endswith("\n") else "\n\n")
        result += f"<!-- kaikou:event:{key} -->\n{body}\n<!-- /kaikou:event:{key} -->\n"
        blocks[key] = body
    return result

def main():
    p = argparse.ArgumentParser()
    p.add_argument("journal")
    p.add_argument("events")
    p.add_argument("output")
    a = p.parse_args()
    src, dst = Path(a.journal), Path(a.output)
    if src.resolve() == dst.resolve():
        p.error("Use separate output path")
    dst.write_bytes(merge(src.read_bytes().decode("utf-8"), json.loads(Path(a.events).read_text(encoding="utf-8"))).encode("utf-8"))

if __name__ == "__main__":
    main()
