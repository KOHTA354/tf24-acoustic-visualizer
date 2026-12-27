"""Compare looks of the flow curves on a few frames, next to the PoC. The saved scene, caches and EXRs are not touched.

    hython scripts/look_test.py A B C --frames 1271 1279 1303 1304 1305 1306 1486
    hython scripts/look_test.py C --proxy          # the whole range at 640x360, for tf24-av-check

Made to choose the look of v02; it needs the v01 scene and its caches. The scene is changed in memory only. It
reads the particle, map and stroke caches of the PoC and writes
cache/look_tests/<case>/ (flow curves) and renders/look_tests/<case>/. Case 0 is the PoC look (no new cache).
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import load_tf24_csv as ctrl  # noqa: E402

BAKED = (ctrl.LOUD_RISE_S, ctrl.LOUD_FALL_S, 0.05)  # exposure already in the cached `bright`: 1 - loud_weight = 0.05
# case: (flow_fraction, line width in m, exposure of the flow curves = (rise s, fall s, floor))
CASES = {
    "0": (0.06, 0.008, BAKED),
    "A": (0.03, 0.006, BAKED),
    "B": (0.018, 0.006, (0.15, 0.12, 0.02)),
    "C": (0.03, 0.006, (0.20, 0.12, 0.02)),
}


def exposure(rms, fps, rise, fall, floor):
    raw = _raw(rms)
    return [floor + (1.0 - floor) * x for x in ctrl._lag(raw, fps, rise, fall, raw[0])]


def _raw(rms):
    """ctrl.loudness() before its easing."""
    return [min(1.0, max(0.0, 1.0 + 20.0 * math.log10(max(1e-5, r)) / ctrl.LOUD_RANGE_DB)) for r in rms]


def flow_gain(curve, rows, wav, fps=60):
    """Per CSV row: wanted exposure / exposure in the cache."""
    rms = ctrl.wav_frame_rms(wav, fps, rows)
    return [n / o for n, o in zip(exposure(rms, fps, *curve), exposure(rms, fps, *BAKED), strict=True)]


def folder_mb(path):
    return sum(f.stat().st_size for f in path.glob("*.bgeo.sc")) / 1e6


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cases", nargs="+", choices=list(CASES))
    ap.add_argument("--frames", type=int, nargs="+", default=[])
    ap.add_argument("--proxy", action="store_true", help="render the whole range at 640x360")
    a = ap.parse_args(argv)
    import hou

    for case in a.cases:
        hou.hipFile.load(
            str(ROOT / "hip" / "tf24_hybrid_v01.hipnc"), suppress_save_prompt=True, ignore_load_warnings=True
        )
        obj, rop = hou.node("/obj/tf24"), hou.node("/stage/render_poc")
        start, end = (int(rop.parm(p).eval()) for p in ("f1", "f2"))
        fraction, width, curve = CASES[case]
        if case != "0":
            obj.node("flow_select").parm("flow_fraction").set(fraction)
            obj.node("trail_cleanup").parm("width").set(width)
            cache = obj.node("cache_flow_curves")
            folder = ROOT / "cache" / "look_tests" / case
            cache.parm("file").set(f"{folder}/flow.$F4.bgeo.sc")
            if len(list(folder.glob("*.bgeo.sc"))) != end - start + 1:
                folder.mkdir(parents=True, exist_ok=True)
                cache.parm("loadfromdisk").set(0)
                t = time.time()
                cache.parm("execute").pressButton()
                print(
                    f"{case}: flow cache {time.time() - t:.1f} s, {folder_mb(folder):.0f} MB {cache.errors()}",
                    flush=True,
                )
            cache.parm("loadfromdisk").set(1)
            gains = flow_gain(curve, 2037, ROOT.parent / "data/raw/music/forever_test.wav")
            parm = obj.node("fade_flow").parm("gain")
            keys = []
            for f in range(start, end + 1):
                key = hou.Keyframe()
                key.setFrame(f)
                key.setValue(gains[f - 1])
                key.setExpression("constant()", hou.exprLanguage.Hscript)
                keys.append(key)
            parm.setKeyframes(keys)
        out = ROOT / "renders" / "look_tests" / (f"{case}_proxy" if a.proxy else case)
        out.mkdir(parents=True, exist_ok=True)
        karma = hou.node("/stage/karma_poc")
        karma.parm("picture").set(f"{out}/{case}.$F4.exr")
        if a.proxy:
            for name, value in (("resolutionx", 640), ("resolutiony", 360)):
                karma.parm(name).set(value)
            t = time.time()
            rop.render(frame_range=(start, end, 1))
            print(f"{case}: proxy {time.time() - t:.0f} s", flush=True)
        for f in a.frames:
            t = time.time()
            rop.render(frame_range=(f, f, 1))
            print(f"{case} {f}: {time.time() - t:.2f} s", flush=True)


if __name__ == "__main__":
    main()
