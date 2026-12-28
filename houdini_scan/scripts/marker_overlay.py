"""Thin 2D markers for the source and the TF24, projected from their 3D positions. The EXRs are never touched.

    uv run python houdini_scan/scripts/marker_overlay.py --view v04 --frames 301 919 --out <folder>

Writes white-on-black grey PNGs (one per frame, 1280x720) to ADD to the finished picture in the edit, so opacity, blur
and on / off stay free. --view takes a camera file name without 'camera_' and '.json' or 'v04' (the one take).
M1 = reticle: a small ring with four short ticks, plus an optional label. The TF24 gets a dot in a ring.
--pulse s1 | s3 lets the ring of the source follow the music (centre dot, ticks and label stand still):
  s1 = breathing: radius 1.0 -> 1.6 x with the level; s3 = 1.0 -> 1.35 x, plus one thin ripple on strong attacks.
All sizes are pixels of the 1280x720 picture, so they are the same close to the source and high above the hall.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera_path as C  # noqa: E402
import load_tf24_csv as L  # noqa: E402
from load_tf24_csv import hall_lines  # noqa: E402

W, H, SS = 1280, 720, 4  # drawn SS times larger, then reduced: clean thin lines
LEVEL = {"source_pos": 0.60, "tf24_pos": 0.40, "hall": 0.14}
EDGE_PX = (24, 90)  # a marker fades out between these distances from the border of the picture


RING_PX, RING_MAX_PX = 8.0, 13.0  # radius at rest and at most
PULSE = {"s1": 0.60, "s3": 0.35}  # growth of the ring at full level
LEVEL_DB = (-22.0, -7.5)  # RMS of the final mix: at rest .. full
RISE_S, FALL_S = 0.10, 0.70  # time to 90 %
ATTACK, ATTACK_GAP_S, LAST_ATTACK_S = 0.9, 1.4, 60.0  # kick strength, shortest time between two ripples
RIPPLE_S, RIPPLE_PX, RIPPLE_LEVEL = 0.70, 26.0, 0.75  # duration, final radius, brightness relative to the ring


def envelope(rms, fps=60.0):
    """0..1 for every frame: the level of the music, up quickly and back slowly."""
    db = 20 * np.log10(np.maximum(rms, 1e-5))
    raw = np.clip((db - LEVEL_DB[0]) / (LEVEL_DB[1] - LEVEL_DB[0]), 0, 1)
    return C.smooth(0, 1, np.array(L._lag(raw.tolist(), fps, RISE_S, FALL_S, 0.0)))


def strong_attacks(kicks, fps=60.0):
    """Frame indices of the strongest attacks (sum of the bands), never closer than ATTACK_GAP_S."""
    peak, total = np.max(kicks, 0), np.sum(kicks, 0)
    rows = [
        i
        for i in range(1, min(len(peak), round(LAST_ATTACK_S * fps)))
        if peak[i] >= ATTACK and total[i] == total[max(0, i - 6) : i + 7].max()
    ]
    chosen = []
    for i in sorted(rows, key=lambda i: (-total[i], i)):
        if all(abs(i - j) >= ATTACK_GAP_S * fps for j in chosen):
            chosen.append(i)
    return sorted(chosen)


def pulse_track(mode, csv, wav, fps=60.0):
    """[frames, (ring radius, ring level, ripple radius, ripple level)]; row 0 = frame 1. Levels are relative."""
    cols, _means, info = L.control_table(csv, wav)
    e = envelope(np.array(L.wav_frame_rms(wav, fps, info["rows"])), fps)
    r = np.minimum(RING_PX * (1 + PULSE[mode] * e), RING_MAX_PX)
    out = np.column_stack([r, np.sqrt(RING_PX / r), np.zeros_like(r), np.zeros_like(r)])  # wider = a little fainter
    if mode == "s3":
        n = round(RIPPLE_S * fps)
        for i in strong_attacks([cols[f"kick_{b}"] for b in L.BANDS], fps):
            for k in range(min(n, len(r) - i)):
                u = k / n
                out[i + k, 2] = r[i] + (RIPPLE_PX - r[i]) * (1 - (1 - u) ** 2)
                out[i + k, 3] = RIPPLE_LEVEL * min(k / 3, 1) * (1 - u) ** 1.2
    return out


def ring(image, x, y, radius, level, width=1.0):
    """Adds one antialiased circle; the radius may change by any fraction of a pixel."""
    if level <= 0:
        return
    pad = int(radius + 3)
    x0, x1, y0, y1 = (int(np.clip(v, 0, m)) for v, m in ((x - pad, W), (x + pad, W), (y - pad, H), (y + pad, H)))
    yy, xx = np.mgrid[y0:y1, x0:x1] + 0.5
    cover = np.clip(width / 2 + 0.5 - np.abs(np.hypot(xx - x, yy - y) - radius), 0, min(width, 1.0))
    image[y0:y1, x0:x1] = np.maximum(image[y0:y1, x0:x1], level * cover)


def view_track(view, frames):
    file = {"v04": "camera_v04_one_take.json"}.get(view, f"camera_{view}.json")
    return C.evaluate_take(C.load_take(C.SPECS / file), frames)


def screen(point, track, i=0):
    """(x, y) in pixels and the depth of a point."""
    eye, target, fov = (q[i : i + 1] for q in track)
    x, y, z = C.project(point, eye, target, fov)
    return (x[0] + 1) * W / 2, (1 - y[0]) * H / 2, z[0]


def edge_fade(x, y, z):
    """1 well inside the picture, 0 at its border or behind the camera."""
    if z <= 0.1:
        return 0.0
    s = np.clip((min(x, y, W - x, H - y) - EDGE_PX[0]) / (EDGE_PX[1] - EDGE_PX[0]), 0, 1)
    return float(s * s * (3 - 2 * s))


def outline_level(view, frames):
    """0..1 for the outline of the hall: fades in with the camera height if the view has a look_ramp."""
    take = C.load_take(C.SPECS / f"camera_{view}.json") if view != "v04" else {}
    if "look_keys" in take:
        return np.array([C.key_value(take["look_keys"]["outline"], f) for f in frames])
    if "look_ramp" not in take:
        return np.ones(len(frames))
    return C.smooth(*take["look_ramp"]["outline_fade_y"], C.evaluate_take(take, frames)[0][:, 1]) * (
        np.asarray(frames) > take["pullout"]["branch_frame"]
    )


def draw_marker(d, x, y, level, kind, label=True, still=False):
    """Ring radius 8 px, ticks 5 px, lines 1 px (in final pixels). still = a centre dot instead of the ring."""
    v, s, w = round(255 * level), SS, SS
    r = 8 if kind == "source_pos" else 5
    if still:
        d.ellipse([(x - 1) * s, (y - 1) * s, (x + 1) * s, (y + 1) * s], fill=v)
    else:
        d.ellipse([(x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s], outline=v, width=w)
    if kind == "source_pos":
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            d.line([(x + dx * 11) * s, (y + dy * 11) * s, (x + dx * 16) * s, (y + dy * 16) * s], fill=v, width=w)
    else:
        d.ellipse([(x - 1) * s, (y - 1) * s, (x + 1) * s, (y + 1) * s], fill=v)
    if label:
        font = ImageFont.load_default(size=11 * s)
        d.text(((x + 14) * s, (y - 20) * s), "SP" if kind == "source_pos" else "TF24", font=font, fill=round(v * 0.85))


def overlay(track, i=0, markers=("source_pos",), label=True, hall=0.0, pulse=None):
    """Grey picture [H, W], 0..1 in display values. pulse = one row of pulse_track() for the ring of the source."""
    image = Image.new("L", (W * SS, H * SS))
    d = ImageDraw.Draw(image)
    if hall > 0:
        for line in hall_lines(C.HALL):
            for a, b in zip(line[:-1], line[1:], strict=True):
                (x0, y0, z0), (x1, y1, z1) = screen(a, track, i), screen(b, track, i)
                if min(z0, z1) > 0.1:
                    d.line([x0 * SS, y0 * SS, x1 * SS, y1 * SS], fill=round(255 * LEVEL["hall"] * hall), width=SS)
    rings = []
    for name in markers:
        x, y, z = screen(C.HALL[name], track, i)
        level = LEVEL[name] * edge_fade(x, y, z)
        if level > 0:
            moving = pulse is not None and name == "source_pos"
            draw_marker(d, x, y, level, name, label, still=moving)
            if moving:
                rings += [(x, y, pulse[0], level * pulse[1], 1.0), (x, y, pulse[2], level * pulse[3], 0.8)]
    out = np.array(image.resize((W, H), Image.BOX), "f4") / 255
    for r in rings:
        ring(out, *r)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--view", default="v04")
    ap.add_argument("--frames", type=int, nargs="+", required=True)
    ap.add_argument("--tf24", action="store_true", help="mark the TF24 too")
    ap.add_argument("--no-label", action="store_true")
    ap.add_argument("--hall", action="store_true", help="thin outline of the octagon (fades in after a pull-out)")
    ap.add_argument("--pulse", choices=sorted(PULSE), help="the ring of the source follows the music")
    ap.add_argument("--csv", type=Path, default=C.SPECS.parents[1] / "output/td_timeline/forever_v04_td_60fps.csv")
    ap.add_argument("--wav", type=Path, default=C.SPECS.parent / "audio/forever_v04_final.wav")
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    track = view_track(a.view, np.array(a.frames))
    names = ("source_pos", "tf24_pos") if a.tf24 else ("source_pos",)
    hall = outline_level(a.view, a.frames) * a.hall
    pulse = pulse_track(a.pulse, a.csv, a.wav) if a.pulse else None
    for i, f in enumerate(a.frames):
        image = overlay(track, i, names, not a.no_label, hall[i], None if pulse is None else pulse[f - 1])
        Image.fromarray((image * 255 + 0.5).astype("u1")).save(a.out / f"marker_{a.view}.{f:04d}.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
