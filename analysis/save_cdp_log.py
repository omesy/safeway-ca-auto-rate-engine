"""Extract a JSON string returned by a browser Runtime.evaluate call into a walk log file.

Usage: python analysis/save_cdp_log.py <cdp_output_file> <dest.json> [key]
"""
import json
import re
import sys
from pathlib import Path


def extract(path):
    text = Path(path).read_text()
    m = re.search(r"File: (\S+\.json)", text)
    if m:
        text = Path(m.group(1)).read_text()
    start = text.index("{")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    while isinstance(obj, dict) and "result" in obj:
        obj = obj["result"]
    val = obj.get("value") if isinstance(obj, dict) and "value" in obj else obj
    return json.loads(val) if isinstance(val, str) else val


if __name__ == "__main__":
    data = extract(sys.argv[1])
    if len(sys.argv) > 3:
        data = data[sys.argv[3]]
    Path(sys.argv[2]).write_text(json.dumps(data, indent=1))
    print(f"saved {len(data)} entries to {sys.argv[2]}")
