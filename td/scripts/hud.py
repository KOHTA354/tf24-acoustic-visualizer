# Micro data HUD (Text DAT module, File = scripts/hud.py, Sync to File = On).
#
# Four tiny monospaced read-outs in the corners of the output, updated every frame from cook_driver.py:
#   top-left     track name and data source
#   top-right    playback time [ms] and frame
#   bottom-left  intensity azimuth / elevation of the strongest band (TF24 convention: azimuth clockwise
#                from the front, 0 = front, 90 = right; elevation + = up), from the CSV row on screen
#   bottom-right active particle count (alive texels of the simulation, refreshed every COUNT_EVERY frames)

import math
import os

BANDS = ("1k", "2k", "4k")
COUNT_EVERY = 6
CORNERS = ("hud_tl", "hud_tr", "hud_bl", "hud_br")


def az_el(x_front, y_right, z_up):
    """TF24 [front, right, up] vector -> (azimuth 0..360 clockwise from front, elevation -90..90) in degrees."""
    n = math.sqrt(x_front * x_front + y_right * y_right + z_up * z_up)
    if n < 1e-12:
        return 0.0, 0.0
    az = math.degrees(math.atan2(y_right, x_front)) % 360.0
    el = math.degrees(math.asin(max(-1.0, min(1.0, z_up / n))))
    return az, el


def strongest(mags):
    best = max(mags.values())
    return "2k" if mags.get("2k", -1.0) == best else max(mags, key=mags.get)


def lines(track, time_ms, frame, end, band, az, el, mag, alive):
    """Text of the four corners (pure function: tested in tests/test_td_assets.py)."""
    return {
        "hud_tl": f"TF24 / C-C INTENSITY\n{track.upper()}",
        "hud_tr": f"T {time_ms:09.1f} MS\nF {frame:05d} / {end:05d}",
        "hud_bl": f"AZ {az:05.1f}  EL {el:+05.1f}\nBAND {band}  LEVEL {mag:4.2f}",
        "hud_br": f"PARTICLES\n{alive:07d}",
    }


def _count_alive(root):
    pos = root.op("sel_pos")
    if pos is None:
        return 0
    a = pos.numpyArray(delayed=True)
    if a is None:
        return 0
    return int((a[..., 3] > 0.5).sum())


def update(root):
    if not root.par.Hud.eval():
        return
    csv = root.op("CSV")
    if csv is None or csv["frame"] is None:
        return
    row = int(csv["frame"].eval())
    mags = {b: float(csv["magnitude_visual_" + b].eval()) for b in BANDS}
    band = strongest(mags)
    az, el = az_el(*(float(csv[f"dir_{c}_{band}"].eval()) for c in "xyz"))
    t = op("/local/time")
    view = root.op("manual_view")
    store = view if view is not None else root
    frame = int(t.frame)
    if frame % COUNT_EVERY == 0 or store.fetch("hud_alive", None) is None:
        store.store("hud_alive", _count_alive(root))
    track = os.path.splitext(os.path.basename(root.par.Csvfile.eval()))[0].replace("_td_60fps", "")
    text = lines(
        track,
        row * 1000.0 / 60.0,
        frame,
        int(t.par.end.eval()),
        band,
        az,
        el,
        mags[band],
        int(store.fetch("hud_alive", 0)),
    )
    for name in CORNERS:
        top = root.op(name)
        if top is not None and top.par.text.eval() != text[name]:
            top.par.text = text[name]
