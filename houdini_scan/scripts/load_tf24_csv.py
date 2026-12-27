"""Load a TF24 timeline CSV as a Houdini control table.

Two uses, one file:
- plain Python (no Houdini needed): ``python load_tf24_csv.py <csv> [<wav>]`` prints a summary
- Python SOP ``CTRL``: ``cook_python_sop(hou.pwd())`` makes one point per CSV row with the attributes the VEX reads

Point attributes per band b (1k / 2k / 4k): emission_b, magnitude_b, curl_b, kick_b (float), dir_b (vector, Houdini
axes); plus loud (walls), flow_loud (flow curves), time_s (float) and csv_frame (int).
Detail attributes mean_* hold the track means used for the pre-roll rows before the start of the track.
Point number = CSV row = Houdini frame - 1.
"""

from __future__ import annotations

import csv
import json
import math
import sys
import wave
from pathlib import Path

BANDS = ("1k", "2k", "4k")
PER_BAND = ("dir_x", "dir_y", "dir_z", "magnitude_visual", "emission", "direction_change", "curl_strength")
COLUMNS = (
    ["frame", "time_s"]
    + [f"{c}_{b}" for b in BANDS for c in PER_BAND]
    + ["global_activity", "global_emission", "global_curl"]
)
KICK_GAIN = 2.0
KICK_LAG_S = 0.15  # Kicklag
LOUD_RANGE_DB = 18.0  # Loudrange
LOUD_RISE_S = 0.15  # Loudrise
LOUD_FALL_S = 0.35  # Loudfall
# exposure of the flow curves (not in TouchDesigner): a fast fall, so that the lines go dark between the beats
FLOW_RISE_S = 0.20
FLOW_FALL_S = 0.12
LAG_LN = math.log(10.0)  # a lag time is read as "reaches 90 %", like the TouchDesigner Lag CHOP


def tf24_to_houdini(x_front, y_right, z_up):
    """TF24 [front, right, up] -> Houdini [X right, Y up, Z back]. An axis swap: the propagation sign is kept."""
    return (y_right, z_up, -x_front)


def load_csv(path):
    """{column: list of floats}; checks the column set, the frame numbering and that every value is finite."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path}: missing columns {missing}")
        data = {c: [] for c in COLUMNS}
        for row in reader:
            for c in COLUMNS:
                data[c].append(float(row[c]))
    if not data["frame"]:
        raise ValueError(f"{path}: no rows")
    if any(int(v) != i for i, v in enumerate(data["frame"])):
        raise ValueError(f"{path}: frame must count 0, 1, 2, ...")
    if not all(math.isfinite(v) for col in data.values() for v in col):
        raise ValueError(f"{path}: NaN or infinite values")
    return data


def csv_fps(data):
    """Frame rate from the time_s column (60.0 for *_td_60fps.csv)."""
    t = data["time_s"]
    return round((len(t) - 1) / (t[-1] - t[0]), 3) if len(t) > 1 else 60.0


def _lag(values, fps, rise_s, fall_s, start):
    out, y = [], start
    for x in values:
        tau = rise_s if x > y else fall_s
        y = x + (y - x) * math.exp(-LAG_LN / (fps * tau)) if tau > 0 else x
        out.append(y)
    return out


def kick(emission, fps):
    """Attack 0..1: emission minus a copy that rises over Kicklag and falls instantly (emit_lag / KICK_CHANNELS)."""
    lagged = _lag(emission, fps, KICK_LAG_S, 0.0, emission[0])
    return [min(1.0, KICK_GAIN * max(0.0, e - g)) for e, g in zip(emission, lagged, strict=True)]


def wav_frame_rms(path, fps, rows):
    """RMS (max over channels) of each video frame of a PCM WAV; silence after the end."""
    import numpy as np

    with wave.open(str(path), "rb") as w:
        rate, ch, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = np.frombuffer(w.readframes(n), dtype=np.uint8)
    if width == 2:
        x = raw.view("<i2").astype(np.float64) / 2**15
    elif width == 3:
        b = raw.reshape(-1, 3).astype(np.int32)
        x = ((b[:, 0] << 8 | b[:, 1] << 16 | b[:, 2] << 24) >> 8) / 2**23
    elif width == 4:
        x = raw.view("<i4").astype(np.float64) / 2**31
    else:
        raise ValueError(f"{path}: unsupported sample width {width}")
    x = x.reshape(-1, ch)
    out = []
    for i in range(rows):
        seg = x[round(i * rate / fps) : round((i + 1) * rate / fps)]
        out.append(float(np.sqrt((seg**2).mean(axis=0)).max()) if len(seg) else 0.0)
    return out


def loudness(rms, fps, rise_s=LOUD_RISE_S, fall_s=LOUD_FALL_S, range_db=LOUD_RANGE_DB, ref_db=0.0, start=None):
    """Exposure 0..1 of the dry audio: 1 at ref_db, 0 range_db below it, eased in over rise_s and out over fall_s.

    start: the value before the first row (default: the level of the first row)."""
    raw = [min(1.0, max(0.0, 1.0 + (20.0 * math.log10(max(1e-5, r)) - ref_db) / range_db)) for r in rms]
    return _lag(raw, fps, rise_s, fall_s, raw[0] if start is None else start)


def control_table(csv_path, wav_path=None, flow_range_db=LOUD_RANGE_DB, loud_ref_db=0.0):
    """(rows, means, info): the values the VEX needs, one dict of columns per track.

    loud_ref_db: the RMS that counts as full level, i.e. the gain that was applied to make headroom (edit_track.py).
    flow_range_db: loudness range of the flow curves only; a smaller one brings back the dark gaps in dense music."""
    data = load_csv(csv_path)
    fps = csv_fps(data)
    n = len(data["frame"])
    cols = {"time_s": data["time_s"]}
    for b in BANDS:
        cols[f"emission_{b}"] = data[f"emission_{b}"]
        cols[f"magnitude_{b}"] = data[f"magnitude_visual_{b}"]
        cols[f"curl_{b}"] = data[f"curl_strength_{b}"]
        cols[f"kick_{b}"] = kick(data[f"emission_{b}"], fps)
        cols[f"dir_{b}"] = [
            tf24_to_houdini(x, y, z)
            for x, y, z in zip(data[f"dir_x_{b}"], data[f"dir_y_{b}"], data[f"dir_z_{b}"], strict=True)
        ]
    if wav_path and Path(wav_path).is_file():
        rms = wav_frame_rms(wav_path, fps, n)
        cols["loud"] = loudness(rms, fps, ref_db=loud_ref_db)
        cols["flow_loud"] = loudness(rms, fps, FLOW_RISE_S, FLOW_FALL_S, flow_range_db, loud_ref_db, start=0.0)
        loud_source = "wav"
    else:  # stand-in: the band level of the CSV
        cols["loud"] = list(data["global_activity"])
        cols["flow_loud"] = list(data["global_activity"])
        loud_source = "global_activity"
    means = {f"mean_{k}": sum(v) / n for k, v in cols.items() if k != "time_s" and not k.startswith("dir_")}
    return cols, means, {"rows": n, "fps": fps, "loud_source": loud_source}


def cook_python_sop(node):
    """Body of the CTRL Python SOP. Parameters on the node: csv_path, wav_path and, since v04, flow_range_db (read
    after the caches, free to tune) and loud_ref_db (also drives the walls, which are in the caches)."""
    import hou

    geo = node.geometry()
    geo.clear()
    try:
        extra = {n: node.evalParm(n) for n in ("flow_range_db", "loud_ref_db") if node.parm(n) is not None}
        cols, means, info = control_table(node.evalParm("csv_path"), node.evalParm("wav_path") or None, **extra)
    except (OSError, ValueError, wave.Error) as err:
        raise hou.NodeError(str(err)) from err
    geo.createPoints([(0.0, 0.0, 0.0)] * info["rows"])
    for name, values in cols.items():
        if name.startswith("dir_"):
            geo.addAttrib(hou.attribType.Point, name, (0.0, 0.0, 0.0))
            geo.setPointFloatAttribValues(name, [c for v in values for c in v])
        else:
            geo.addAttrib(hou.attribType.Point, name, 0.0)
            geo.setPointFloatAttribValues(name, values)
    geo.addAttrib(hou.attribType.Point, "csv_frame", 0)
    geo.setPointIntAttribValues("csv_frame", list(range(info["rows"])))
    for name, value in {**means, "csv_fps": info["fps"]}.items():
        geo.addAttrib(hou.attribType.Global, name, 0.0)
        geo.setGlobalAttribValue(name, float(value))
    geo.addAttrib(hou.attribType.Global, "loud_source", "")
    geo.setGlobalAttribValue("loud_source", info["loud_source"])


def hall_lines(hall):
    """Polylines (lists of points) of the octagonal hall: floor ring, ceiling ring, 8 vertical edges."""
    cx, cz, r, a = (hall[k] for k in ("hall_center_x", "hall_center_z", "wall_apothem", "wall_straight_half_length"))
    uv = [(-a, -r), (a, -r), (r, -a), (r, a), (a, r), (-a, r), (-r, a), (-r, -a)]
    ph = hall["wall_phase_rad"]
    ring = [(cx + u * math.cos(ph) - w * math.sin(ph), cz + u * math.sin(ph) + w * math.cos(ph)) for u, w in uv]
    y0, y1 = hall["floor_y"], hall["ceiling_y"]
    closed = ring + ring[:1]
    return [[(x, y, z) for x, z in closed] for y in (y0, y1)] + [[(x, y0, z), (x, y1, z)] for x, z in ring]


def cook_hall_guide(node, hall_json):
    """Body of the hall_guide Python SOP: viewport reference only, never rendered."""
    geo = node.geometry()
    geo.clear()
    with open(hall_json, encoding="utf-8") as f:
        lines = hall_lines(json.load(f))
    for line in lines:
        poly = geo.createPolygon(is_closed=False)
        for pos in line:
            pt = geo.createPoint()
            pt.setPosition(pos)
            poly.addVertex(pt)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python load_tf24_csv.py <timeline.csv> [<dry.wav>]")
    _cols, _means, _info = control_table(*sys.argv[1:3])
    print(_info)
    for _k, _v in _means.items():
        print(f"  {_k:20s} {_v:.4f}")
