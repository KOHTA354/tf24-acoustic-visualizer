"""Check the header of a rendered EXR: are R, G, B (and A) stored as HALF?

    python scripts/check_exr.py renders/poc/tf24_poc.1277.exr

Reads the header only, no libraries needed. Exit code 1 if a channel is missing or not 16 bit half float.
"""

from __future__ import annotations

import struct
import sys

TYPES = {0: "UINT", 1: "HALF", 2: "FLOAT"}


def read_header(path):
    """(channels {name: type}, attributes {name: raw bytes}) of the first part."""
    with open(path, "rb") as f:
        data = f.read(1 << 20)
    if data[:4] != b"\x76\x2f\x31\x01":
        raise ValueError(f"{path}: not an OpenEXR file")
    pos, attrs = 8, {}

    def text(p):
        end = data.index(b"\0", p)
        return data[p:end].decode("latin-1"), end + 1

    while data[pos] != 0:
        name, pos = text(pos)
        _kind, pos = text(pos)
        (size,) = struct.unpack_from("<i", data, pos)
        attrs[name] = data[pos + 4 : pos + 4 + size]
        pos += 4 + size
    channels, raw, p = {}, attrs["channels"], 0
    while raw[p] != 0:
        end = raw.index(b"\0", p)
        channels[raw[p:end].decode("latin-1")] = TYPES.get(struct.unpack_from("<i", raw, end + 1)[0], "?")
        p = end + 17
    return channels, attrs


def main(paths):
    if not paths:
        sys.exit(__doc__)
    ok = True
    for path in paths:
        channels, attrs = read_header(path)
        x0, y0, x1, y1 = struct.unpack("<4i", attrs["displayWindow"])
        good = all(any(c == k or c.endswith("." + k) for c in channels) for k in "RGB")
        good = good and all(t == "HALF" for c, t in channels.items() if c.rsplit(".", 1)[-1] in "RGBA")
        ok &= good
        print(f"{'OK' if good else 'NG'}  {path}  {x1 - x0 + 1}x{y1 - y0 + 1}  {channels}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
