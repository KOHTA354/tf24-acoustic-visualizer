"""Marker M2: the source as a thin wireframe box, rendered by Karma as a pass of its own (no particles, no caches).

    hython scripts/render_marker.py --camera specs/camera_v04_one_take.json --frames 301 919 2383 3391

Nothing is saved but renders/v04_marker/tf24_v04_marker_<view>.####.exr: grey lines, linear, to add to the finished
picture. The size of the box is a placeholder (the real loudspeaker was not measured); its front line points at the
TF24. The lines keep the same width in pixels at every distance.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_houdini_scene as b  # noqa: E402

BOX = (0.30, 0.50, 0.35)  # width, height, depth [m]: NOT measured
FRONT = 0.45  # length of the front line [m]
RING = 0.15  # radius of the TF24 rings [m]
LEVEL = {"source": 0.30, "tf24": 0.16}  # linear
LINE_PX = 1.1


def box_lines():
    """Polylines of the source box: two rings, four edges and the front line, facing the TF24."""
    (x, y, z), (w, h, d) = b.HALL["source_pos"], BOX
    ring = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    s = math.copysign(1.0, b.HALL["tf24_pos"][2] - z)
    lines = [[(x + u, y + v, z + q) for u, q in ring + ring[:1]] for v in (-h / 2, h / 2)]
    lines += [[(x + u, y - h / 2, z + q), (x + u, y + h / 2, z + q)] for u, q in ring]
    return [*lines, [(x, y, z + s * d / 2), (x, y, z + s * (d / 2 + FRONT))]]


def ring_lines(n=32):
    """TF24: a horizontal and a vertical ring."""
    x, y, z = b.HALL["tf24_pos"]
    a = [2 * math.pi * i / n for i in range(n + 1)]
    flat = [(x + RING * math.cos(t), y, z + RING * math.sin(t)) for t in a]
    return [flat, [(x + RING * math.cos(t), y + RING * math.sin(t), z) for t in a]]


def cook(node):
    """Body of the Python SOP: the lines with colour, opacity and a width that is constant on the screen."""
    import hou

    geo = node.geometry()
    geo.clear()
    cam = hou.node(b.CAM)
    eye = [cam.parm(p).evalAtFrame(hou.frame()) for p in ("tx", "ty", "tz")]
    px = b.RES[0] * cam.evalParm("focal") / cam.evalParm("aperture")  # pixels per metre at 1 m
    for name, default in (("Cd", (1.0, 1.0, 1.0)), ("tf24_alpha", 0.0), ("width", 0.0)):
        geo.addAttrib(hou.attribType.Point, name, default)
    groups = [(box_lines(), LEVEL["source"])]
    if node.evalParm("tf24"):
        groups.append((ring_lines(), LEVEL["tf24"]))
    for lines, level in groups:
        for line in lines:
            poly = geo.createPolygon(is_closed=False)
            for p in line:
                pt = geo.createPoint()
                pt.setPosition(p)
                pt.setAttribValue("tf24_alpha", level)
                pt.setAttribValue("width", LINE_PX * math.dist(eye, p) / px)
                poly.addVertex(pt)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--camera", type=Path, required=True)
    ap.add_argument("--frames", type=int, nargs="+", required=True)
    ap.add_argument("--tf24", action="store_true", help="draw the TF24 rings too")
    a = ap.parse_args(argv)
    import hou

    take, rep = json.loads(a.camera.read_text(encoding="utf-8")), b.Report(hou)
    hou.setFps(b.FPS)
    b.build_camera(hou, rep, min(a.frames), max(a.frames) + 1, take)
    geo = hou.node("/obj").createNode("geo", "tf24_marker")
    code = f"import sys\nsys.path.insert(0, {str(b.HERE)!r})\nimport render_marker\nrender_marker.cook(hou.pwd())\n"
    sop = b.python_sop(hou, rep, geo, "marker", code, {"tf24": int(a.tf24)})
    view = a.camera.stem.removeprefix("camera_v04_")
    out = b.ROOT / "renders" / "v04_marker" / f"tf24_v04_marker_{view}.$F4.exr"
    rop = b.build_stage(hou, rep, {"marker": sop}, min(a.frames), max(a.frames), str(out))
    if sop.errors():
        sys.exit(str(sop.errors()))
    for f in a.frames:
        t = time.time()
        rop.render(frame_range=(f, f, 1))
        size = Path(str(out).replace("$F4", f"{f:04d}")).stat().st_size
        print(f"frame {f}: {time.time() - t:.2f} s, {size / 1e3:.0f} kB", flush=True)
    print(*rep.manual, sep="\n")


if __name__ == "__main__":
    main()
