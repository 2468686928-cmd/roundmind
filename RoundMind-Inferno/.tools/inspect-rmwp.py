import json
import math
import struct
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent / "assets" / "weapons"
for name in sys.argv[1:]:
    raw = (root / (name + ".rmwp")).read_bytes()
    sig, size = struct.unpack("<4sI", raw[:8])
    manifest = json.loads(raw[8:8 + size])
    base = math.ceil((8 + size) / 4) * 4
    lo = [1e9] * 3
    hi = [-1e9] * 3
    verts = 0
    for part in manifest["parts"]:
        offset = base + part["position"][0]
        values = struct.unpack("<%df" % (part["vertices"] * 3), raw[offset:offset + part["vertices"] * 12])
        verts += part["vertices"]
        for i in range(part["vertices"]):
            for k in range(3):
                v = values[i * 3 + k]
                lo[k] = min(lo[k], v)
                hi[k] = max(hi[k], v)
    print(name, "verts", verts, "parts", len(manifest["parts"]))
    print("  min", [round(v, 2) for v in lo], "max", [round(v, 2) for v in hi],
          "size", [round(hi[i] - lo[i], 2) for i in range(3)])
