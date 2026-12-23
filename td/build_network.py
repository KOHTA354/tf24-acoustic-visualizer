"""TF24 TouchDesigner network builder.

Builds the whole network described in docs/touchdesigner_setup.md inside ``/project1/tf24``:
scene parameters, timeline-locked audio + CSV sync, GPU particle simulation (GLSL TOP feedback),
octagonal hall wireframe, markers, point / streak rendering, non-saturating trails and cameras.

Usage (shortest path)
    1. Start TouchDesigner, File > Save As...  ->  <repo>/td/tf24_viewer.toe
    2. In /project1 create a Text DAT, set its File parameter to ``build_network.py``
       (or paste this file into it) and choose "Run Script" (Ctrl/Cmd + R).
    3. Read the report printed to the Textport (Alt + T).

Re-running is safe: ``/project1/tf24`` is destroyed and rebuilt from scratch.
Every shader / callback lives in ``td/shaders`` and ``td/scripts`` and is linked with
File + Sync to File, so edits on disk show up in TouchDesigner immediately.

Parameter / operator names differ slightly between TouchDesigner builds, so every setter tries a
list of candidates and records what it could not set in the report instead of aborting.
"""

import math
import os

try:  # only available inside TouchDesigner
    import td
except ImportError:  # imported by tests / linters
    td = None
if td is not None and not hasattr(td, "op"):  # the repo's own td/ folder imported as a package
    td = None

# --------------------------------------------------------------------------------------------------
# configuration (pure data: also checked by tests/test_td_assets.py)
# --------------------------------------------------------------------------------------------------

PARENT_PATH = "/project1"
ROOT_NAME = "tf24"
DEFAULT_TRACK = "test_track"
FPS = 60
SIM_RESOLUTION = (512, 256)  # 131,072 particles


def track_files(name, prefix=".."):
    """(audio, csv) for TouchDesigner, as seen from <repo>/td/*.toe.

    audio = the dry source (data/raw/music/<name>.wav) for the speakers; csv = the TF24 timeline computed from the
    source convolved with the hall IR (drives the particles). Both written by `uv run tf24-prepare-track`.
    """
    return (f"{prefix}/data/raw/music/{name}.wav", f"{prefix}/output/td_timeline/{name}_td_{FPS}fps.csv")


SCRIPT_FILES = {
    "hall_sop_py": "scripts/hall_sop.py",
    "floor_grid_sop_py": "scripts/floor_grid_sop.py",
    "markers_sop_py": "scripts/markers_sop.py",
    "timeline_sync": "scripts/timeline_sync.py",
    "scene_parexec": "scripts/scene_parexec.py",
    "track_parexec": "scripts/track_parexec.py",
    "cook_driver": "scripts/cook_driver.py",
    "manual_nav": "scripts/manual_nav.py",
    "view_cam": "scripts/view_cam.py",
    "hud": "scripts/hud.py",
}
# DAT type per script (default: Text DAT)
DAT_TYPES = {
    "scene_parexec": ("parameterexecuteDAT", "parexecDAT"),
    "track_parexec": ("parameterexecuteDAT", "parexecDAT"),
    "cook_driver": ("executeDAT",),
}
SHADER_FILES = {
    "sim_pixel": "shaders/sim_pixel.glsl",
    "points_vertex": "shaders/points_vertex.glsl",
    "streaks_vertex": "shaders/streaks_vertex.glsl",
    "particle_pixel": "shaders/particle_pixel.glsl",
    "hits_vertex": "shaders/hits_vertex.glsl",
    "lines_vertex": "shaders/lines_vertex.glsl",
}

# (page, kind, name, label, default). kind: float | int | str | file | xyz | pulse | menu
SCENE_PARS = [
    ("Hall", "float", "Hallcx", "Hall Center X", 0.5),
    ("Hall", "float", "Hallcz", "Hall Center Z", 0.0),
    ("Hall", "float", "Hallr", "Hall Half Width R", 11.5),
    ("Hall", "float", "Halla", "Straight Edge Half Length a", 2.59),
    ("Hall", "float", "Ceiling", "Ceiling Height", 8.0),
    ("Hall", "xyz", "Src", "Source", (0.0, 1.2, -8.0)),
    ("Hall", "xyz", "Mic", "TF24", (0.0, 1.2, 0.0)),
    ("Motion", "float", "Speed", "Speed (m/s)", 6.5),
    ("Motion", "float", "Drag", "Drag (1/s)", 0.5),
    ("Motion", "float", "Restitution", "Restitution", 0.75),
    ("Motion", "float", "Diffuse", "Diffuse", 0.35),
    ("Field", "float", "Curlamp", "Curl Amplitude", 2.5),
    ("Field", "float", "Curlfreq", "Curl Frequency (1/m)", 0.35),
    ("Field", "float", "Steerradius", "Steer Radius (m)", 1.2),
    ("Field", "float", "Steer", "Steer Strength", 1.0),
    ("Spawn", "float", "Spawnrate", "Spawn Rate (1/s)", 0.3),
    ("Spawn", "float", "Cone", "Cone Half-Angle (deg)", 65.0),
    ("Spawn", "float", "Srcradius", "Source Radius (m)", 0.15),
    # warm start on timeline frame 1: the hall opens (and every loop restarts) already filled at the steady state
    ("Spawn", "float", "Prewarm", "Pre-roll Warm Start (0-1)", 1.0),
    ("Spawn", "float", "Streak", "Streak Time (s)", 0.04),
    ("Spawn", "pulse", "Resetsim", "Reset Simulation", None),
    ("Look", "menu", "Camera", "Camera", ("overview", "section", "plan")),
    # contrast: short-lived particles, brightness that follows the music, flashes on attacks
    ("Dynamics", "float", "Lifescale", "Life Scale (x base life)", 0.7),
    ("Dynamics", "float", "Levelfloor", "Brightness at Silence (0-1)", 0.35),
    ("Dynamics", "float", "Levelgamma", "Level Gamma", 1.8),
    ("Dynamics", "float", "Flashgain", "Attack Flash Gain (newborn particles)", 5.0),
    ("Dynamics", "float", "Kickspeed", "Attack Speed Boost", 0.6),
    ("Dynamics", "float", "Kicklag", "Attack Decay (s)", 0.15),
    ("Dynamics", "float", "Flashage", "Attack Flash Particle Age (s)", 0.25),
    ("Dynamics", "float", "Loudrise", "Exposure Rise (s)", 0.15),
    ("Dynamics", "float", "Loudfall", "Exposure Fall (s)", 0.35),
    ("Dynamics", "float", "Traildecay", "Trail Decay (per frame)", 0.70),
    ("Dynamics", "float", "Loudweight", "Exposure from Audio (0-1)", 0.95),
    ("Dynamics", "float", "Loudrange", "Exposure Range (dB)", 18.0),
    # opening lift: for Openhold s after the start of the timeline (and every loop) the brightness floor is held at
    # least at Openfloor and the exposure is multiplied by Opengain (a gain, not a floor: the beat keeps its
    # loud / quiet ratio), then both ease back to the music over Openfade s
    ("Dynamics", "float", "Openfloor", "Opening Brightness Floor (0-1)", 0.5),
    ("Dynamics", "float", "Opengain", "Opening Exposure Gain (x)", 1.8),
    ("Dynamics", "float", "Openhold", "Opening Lift Hold (s)", 8.0),
    ("Dynamics", "float", "Openfade", "Opening Lift Fade (s)", 6.0),
    # every reflection leaves at least this much energy on the wall, so quiet passages still trace the hall
    ("Dynamics", "float", "Wallfloor", "Wall Hit Energy at Silence (0-1)", 0.1),
]

VIEW = "float(op('VIEW')['inside'])"  # 0 exterior .. 1 interior (view_cam.py)


def by_view(outside, inside):
    """Expression that is exactly `outside` for the exterior view and `inside` for the interior view."""
    return f"({outside}) + {VIEW} * (({inside}) - ({outside}))"


S = "op('scene').par."
WARM_EMIT = (
    "(sum(op('csv_chop')['emission_{b}'].vals) / max(1, op('csv_chop').numSamples)"
    " if me.time.frame < 1.5 and op('csv_chop')['emission_{b}'] is not None else 0.0)"
)
# opening lift weight: 1 for Openhold s from the start of the timeline, smoothstep down to 0 over Openfade s
_OPEN_X = f"min(1.0, max(0.0, (me.time.seconds - {S}Openhold) / max(1e-3, {S}Openfade)))"
OPEN_LIFT = f"(1.0 - {_OPEN_X} ** 2 * (3.0 - 2.0 * {_OPEN_X}))"
SIM_UNIFORMS = [
    ("uDt", [f"1/{FPS}"]),
    ("uFrame", ["absTime.frame"]),
    ("uTime", ["absTime.seconds"]),
    ("uSrc", [S + "Srcx", S + "Srcy", S + "Srcz"]),
    ("uMic", [S + "Micx", S + "Micy", S + "Micz"]),
    ("uHall", [S + "Hallcx", S + "Hallcz", S + "Hallr", "(" + S + "Hallr + " + S + "Halla) / 2**0.5"]),
    ("uCeil", [S + "Ceiling"]),
    ("uEmit", ["float(op('CTRL')['emit1k'])", "float(op('CTRL')['emit2k'])", "float(op('CTRL')['emit4k'])"]),
    ("uMag", ["float(op('CTRL')['mag1k'])", "float(op('CTRL')['mag2k'])", "float(op('CTRL')['mag4k'])"]),
    ("uCurl", ["float(op('CTRL')['curl1k'])", "float(op('CTRL')['curl2k'])", "float(op('CTRL')['curl4k'])"]),
]
for _b in ("1k", "2k", "4k"):
    SIM_UNIFORMS.append(
        ("uDir" + _b, [f"float(op('CTRL')['dir{_b}_{c}'])" for c in "xyz"]),
    )
SIM_UNIFORMS += [
    ("uMotion", [S + "Speed", S + "Drag", S + "Restitution", S + "Diffuse"]),
    ("uField", [S + "Curlamp", S + "Curlfreq", S + "Steerradius", S + "Steer"]),
    ("uSpawn", [S + "Spawnrate", S + "Cone", S + "Srcradius", S + "Streak"]),
    ("uDyn", [S + "Lifescale", S + "Levelfloor", S + "Levelgamma", S + "Flashgain"]),
    ("uKick", [f"float(op('KICK')['kick{_b}'])" for _b in ("1k", "2k", "4k")] + [S + "Kickspeed"]),
    ("uLoud", ["float(op('LOUD')['loud'])", by_view(S + "Loudweight", "parent().par.Interiorweight")]),
    ("uWall", [by_view("parent().par.Wallhold", "parent().par.Interiorhold"), "0"]),
    # x: Prewarm on the first timeline frame only (start of playback and every loop); yzw: the track's mean
    # emission per band (evaluated on that frame only). See the warm start in sim_pixel.glsl.
    (
        "uWarm",
        [S + "Prewarm * (1.0 if me.time.frame < 1.5 else 0.0)"] + [WARM_EMIT.format(b=_b) for _b in ("1k", "2k", "4k")],
    ),
    ("uFlash", [S + "Flashage", "0"]),
    ("uOpen", [OPEN_LIFT, S + "Openfloor", S + "Opengain", S + "Wallfloor"]),
]

# exposure from the played audio: 0 at -Loudrange dBFS, 1 at 0 dBFS (max over channels of the frame RMS)
LOUD_EXPR = (
    "max(0.0, min(1.0, 1.0 + 20.0 * math.log10(max(1e-5, max(c[0] for c in op('audio_mono').chans())))"
    " / op('scene').par.Loudrange))"
)

# attack kick per band: emission minus a lagged copy (rises on the attack frame, decays over Kicklag seconds)
KICK_GAIN = 2.0
KICK_CHANNELS = [
    (f"kick{_b}", f"min(1.0, {KICK_GAIN} * max(0.0, {_e} - {_lagged}))")
    for _b in ("1k", "2k", "4k")
    for _e, _lagged in [(f"float(op('CTRL')['emit{_b}'])", f"float(op('emit_lag')['emit{_b}'])")]
]

# CTRL channels: TF24 [x_front, y_right, z_up] -> TD [X right, Y up, Z back] = (y, z, -x). No sign flip otherwise.
CTRL_CHANNELS = []
for _b in ("1k", "2k", "4k"):
    CTRL_CHANNELS += [
        (f"dir{_b}_x", f"float(op('CSV')['dir_y_{_b}'])"),
        (f"dir{_b}_y", f"float(op('CSV')['dir_z_{_b}'])"),
        (f"dir{_b}_z", f"-float(op('CSV')['dir_x_{_b}'])"),
        (f"emit{_b}", f"float(op('CSV')['emission_{_b}'])"),
        (f"mag{_b}", f"float(op('CSV')['magnitude_visual_{_b}'])"),
        (f"curl{_b}", f"float(op('CSV')['curl_strength_{_b}'])"),
    ]

# camera presets: (eye, look-at target) for overview / section / plan, all at the Camfov lens (60 deg).
# Each frames the whole hall (16 corners) within 90 % of the 16:9 frame and keeps the source -> TF24 pair near
# the centre (tests/test_td_assets.py::test_preset_cameras_frame_hall). Plan looks straight down with the
# source on the left and the TF24 on the right, so the fan reads left -> right across the wide frame.
CAMERA_PRESETS = {
    "overview": ((24.5, 16.8, 18.6), (0.5, 2.5, -3.0)),
    "section": ((32.5, 6.0, -3.0), (0.5, 3.0, -3.0)),
    "plan": ((-0.5, 48.0, -3.0), (0.5, 0.0, -3.0)),
}

# custom parameters on the root COMP (/project1/tf24) itself: camera mode + auto orbit
# Cammode: orbit = cam_orbit circles the TF24, manual = cam_manual (free, mouse driven),
#          preset = cam (scene Camera menu: overview / section / plan)
# Track: Audiofile / Csvfile (file dialogs) switch the sound + CSV pair; the timeline end follows the CSV.
ROOT_PARS = [
    ("Track", "file", "Audiofile", "Audio File (dry: data/raw/music/<name>.wav)", track_files(DEFAULT_TRACK)[0]),
    ("Track", "file", "Csvfile", "CSV File (convolved: <name>_td_60fps.csv)", track_files(DEFAULT_TRACK)[1]),
    ("Track", "int", "Avoffset", "A/V Offset (frames)", 0),
    ("Track", "pulse", "Applytimeline", "Apply Timeline", None),
    ("Camera", "menu", "Cammode", "Camera Mode", ("orbit", "manual", "preset")),
    ("Camera", "float", "Orbitspeed", "Orbit Speed (deg/s, average)", 6.0),
    # low view 5 m / r 25 m / 80 deg <-> overview 17 m / r 37 m / 60 deg, aimed 20 % of the way from the TF24 to
    # the source at 1.5 m: the whole hall (16 corners) stays inside 88 % of the 16:9 frame at every orbit angle,
    # height, breathing and drift phase, and the source -> TF24 pair stays near the centre
    # (tests/test_td_assets.py::test_default_cameras_frame_hall)
    ("Camera", "float", "Orbitradius", "Orbit Radius (m, mid height)", 30.0),
    ("Camera", "float", "Orbitheight", "Orbit Height (m, centre of the drift)", 11.0),
    ("Camera", "float", "Orbitbob", "Height Drift (+- m)", 6.0),
    ("Camera", "float", "Orbitperiod", "Height Drift Period (s)", 40.0),
    # fit: the period becomes track length / n (n = whole cycles closest to Orbitperiod, >= 1), so every track opens
    # and ends on the overview (and loops seamlessly); free: Orbitperiod as is
    ("Camera", "menu", "Orbitfit", "Height Cycle", ("fit", "free")),
    # height shape w = ((1 + cos phase) / 2) ^ Orbitlowdwell (1 overview .. 0 low view): > 1 stays longer low
    ("Camera", "float", "Orbitlowdwell", "Low View Dwell (1 = cosine)", 1.6),
    # radius and lens follow the height: low = close + wide (strong floor / wall perspective, near particles slide
    # fast against the fogged far side), high = far + normal lens (the plan of the octagon)
    ("Camera", "float", "Orbitdepth", "Radius Near Low / Far High (+- m)", 6.0),
    ("Camera", "float", "Orbitlowfov", "Low View FOV (deg, horizontal)", 80.0),
    # orbit angle at the (first) low point: 0 = on the TF24 side of the source -> TF24 axis, 45 = front oblique
    ("Camera", "float", "Orbitlowangle", "Low View Angle (deg)", 45.0),
    # small extra breathing on top (closest while crossing the middle height)
    ("Camera", "float", "Orbitbreath", "Radius Breathing (+- m)", 1.0),
    # angle easing: speed x (1 + Orbitease cos 4a) -> quick past the front / side of the source -> TF24 axis,
    # slow around the 45 deg quarter views
    ("Camera", "float", "Orbitease", "Linger at Quarter Views (0-0.6)", 0.35),
    # low-frequency floating drift of the eye (and 40 % of it on the aim point), in metres
    ("Camera", "float", "Orbitdrift", "Floating Drift (m)", 0.6),
    ("Camera", "float", "Orbitlead", "Aim Toward Source (0 TF24 - 1 source)", 0.2),
    ("Camera", "float", "Orbitaim", "Aim Height (m)", 1.5),
    # timeline: the camera move is part of the piece (same framing every playback / recording);
    # absolute: keeps turning while the timeline is paused
    ("Camera", "menu", "Orbitclock", "Orbit Clock", ("timeline", "absolute")),
    ("Camera", "float", "Camfov", "Orbit / Manual FOV (deg, horizontal)", 60.0),
    # exterior: the Cammode cameras above, unchanged; interior: cam_interior inside the hall (scripts/view_cam.py);
    # auto: exterior at both ends of the track, flying into the hall for the middle part
    ("Camera", "menu", "Viewmode", "View Mode", ("exterior", "interior", "auto")),
    # tf24: behind the TF24 toward the source; corner: low by a wall, source and TF24 obliquely; drift: floating pan
    ("Camera", "menu", "Interiorpose", "Interior Pose", ("tf24", "corner", "drift")),
    ("Camera", "float", "Interiorfov", "Interior FOV (deg, horizontal)", 85.0),
    ("Camera", "float", "Interiordrift", "Interior Drift Amount (x)", 1.0),
    # everything below is weighted by VIEW (0 outside), so the exterior picture does not depend on it
    ("Interior", "float", "Nearfade", "Interior Near Fade (m, dark below 1/3 of it)", 1.5),
    ("Interior", "float", "Interiorfog", "Interior Distance Fog (0-1)", 0.4),
    ("Interior", "float", "Interiorgain", "Interior Flow Brightness (x Flowgain)", 0.9),
    # wall strokes, hall outline and floor grid: the octagon has to read through the flow that surrounds the camera
    ("Interior", "float", "Interiorwalls", "Interior Wall / Line Brightness (x)", 2.0),
    # the flow fills the whole frame inside, so a kick lifts the whole picture: ease the exposure in a bit slower
    ("Interior", "float", "Interiorrise", "Interior Exposure Rise (s)", 0.34),
    # and let the gaps between the beats get dark again (faster fall, lower floor, shorter wall afterglow)
    ("Interior", "float", "Interiorfall", "Interior Exposure Fall (s)", 0.25),
    ("Interior", "float", "Interiorweight", "Interior Exposure from Audio (0-1)", 0.965),
    ("Interior", "float", "Interiorhold", "Interior Wall Glow Hold (s)", 0.7),
    ("Camera", "float", "Autoin", "Auto: Fly In At (fraction of the track)", 0.4),
    ("Camera", "float", "Autoout", "Auto: Back Outside At (fraction)", 0.9),
    ("Camera", "float", "Autofade", "Auto: Flight Time (s)", 6.0),
    # minimal look: depth fog, a near-invisible hall that only appears where sound reflects, point markers
    ("Look", "float", "Fog", "Distance Fog (0-1)", 0.85),
    # thin spatial references: the octagon outline and the 1 m floor grid (depth and floor slope at a glance)
    ("Look", "float", "Hallbase", "Hall Line Base Alpha (0-1)", 0.10),
    ("Look", "float", "Gridbase", "Floor Grid Alpha (0-1)", 0.06),
    # sound-flow particles / streaks only (the wall strokes have their own Wallglow)
    ("Look", "float", "Flowgain", "Flow Particle Brightness (x)", 2.3),
    ("Look", "float", "Wallglow", "Wall Reflection Glow (0-1)", 0.6),
    # the stroke afterglow lives in world space (each stroke stays on its wall while the camera orbits)
    ("Look", "float", "Wallhold", "Wall Glow Hold (s, world-space afterglow)", 1.2),
    ("Look", "float", "Wallstroke", "Wall Stroke Length (m)", 0.6),
    ("Look", "float", "Floorglow", "Floor / Ceiling Hit Weight (walls = 1)", 0.3),
    # floor / ceiling strokes fade out below this |cos| between the view ray and the plane normal (no edge-on band)
    ("Look", "float", "Grazefade", "Floor / Ceiling Edge-on Fade (|cos|)", 0.35),
    # dark ring around the source marker (drawn after the bloom) so it stays readable inside the bright fan
    ("Look", "float", "Markeroutline", "Source Marker Dark Outline (0-1)", 0.8),
    # screen-space feedback on top: kept short, a long one smears every stroke across the screen as the camera moves
    ("Look", "float", "Wallafterglow", "Wall Screen Afterglow (per frame)", 0.5),
    ("Look", "float", "Heightfog", "Height Fog (0-1, darker toward the floor)", 0.35),
    ("Look", "float", "Heightfogh", "Height Fog Top (m)", 3.0),
    ("Look", "float", "Markers", "Markers / Reticle Brightness (0-1)", 0.6),
    ("Look", "float", "Sourceglow", "Source Marker Glow", 1.0),
    ("HUD", "toggle", "Hud", "Show Data HUD", True),
    ("HUD", "float", "Hudbright", "HUD Brightness (0-1)", 0.2),
    ("HUD", "float", "Hudsize", "HUD Font Size (px)", 11.0),
]

# fog uniforms shared by every GLSL MAT (see fogFactor() in the vertex shaders)
# inside, the camera stands next to the TF24 and the walls surround it: weaker fog over twice the depth, less height fog
FOG_UNIFORMS = [
    ("uFog", [S + "Micx", S + "Micy", S + "Micz", by_view("parent().par.Fog", "parent().par.Interiorfog")]),
    ("uFogR", [by_view(S + "Hallr", "2 * " + S + "Hallr")]),
    ("uFogH", [by_view("parent().par.Heightfog", "0.4 * parent().par.Heightfog"), "parent().par.Heightfogh"]),
    ("uNear", ["parent().par.Nearfade", VIEW]),
]
# points / streaks materials only
FLOW_UNIFORM = ("uFlow", [by_view("parent().par.Flowgain", "parent().par.Flowgain * parent().par.Interiorgain")])
INTERIOR_GRAZE = 0.28  # Grazefade inside: the eye is only ~2 m above the floor, which is always seen at a low angle
WALLS = by_view("1.0", "parent().par.Interiorwalls")
HUD_BRIGHT = by_view("parent().par.Hudbright", "min(1.0, 1.8 * parent().par.Hudbright)")  # over the bright flow
GRAZE = by_view("parent().par.Grazefade", f"min({INTERIOR_GRAZE}, parent().par.Grazefade)")
SIM_HALL = dict(SIM_UNIFORMS)  # uHall / uCeil, shared with the wall-stroke shader
KICK_MAX = "max(" + ", ".join(f"float(op('KICK')['kick{_b}'])" for _b in ("1k", "2k", "4k")) + ")"
# 0.2 at silence -> 1.0 at full loudness or on a strong attack (squared: stays dark until the music is clearly on)
SRC_PULSE = f"(0.2 + 0.8 * max(float(op('LOUD')['loud']) ** 2, {KICK_MAX} ** 2))"
MAG_MAX = "max(" + ", ".join(f"float(op('CTRL')['mag{_b}'])" for _b in ("1k", "2k", "4k")) + ")"
# line geometry: (geo, Script SOP callbacks, alpha expression, fog amount)
LINE_GEOS = [
    ("geo_room", "hall_sop_py", f"parent().par.Hallbase * ({WALLS})", 1.0),
    ("geo_floor", "floor_grid_sop_py", f"parent().par.Gridbase * ({WALLS})", 1.0),
    ("geo_paths", "markers_sop_py", "0.042", 1.0),
    # the source breathes with the dry audio being played and flashes on attacks ("sound radiates from here")
    ("geo_src", "markers_sop_py", f"parent().par.Markers * parent().par.Sourceglow * {SRC_PULSE}", 0.3),
    # the TF24 marker flashes sharply when the direct sound arrives (attack kick, squared = short and sharp)
    ("geo_tf24", "markers_sop_py", f"parent().par.Markers * (0.3 + 0.7 * {KICK_MAX} ** 2)", 0.0),
    ("geo_reticle", "markers_sop_py", f"parent().par.Markers * (0.2 + 0.5 * {MAG_MAX})", 0.3),
]
MARK_GEOS = ("geo_src",)  # rendered in render_marks (crisp, after the bloom, with a dark outline)
MARK_HALO_PX = 3.0  # blur radius of the dark outline [px]
HUD_CORNERS = {  # name: (align x, align y)
    "hud_tl": ("left", "top"),
    "hud_tr": ("right", "top"),
    "hud_bl": ("left", "bottom"),
    "hud_br": ("right", "bottom"),
}
HUD_MARGIN = 22  # px
INTERIOR_CAM = "cam_interior"
CAMERA_OPS = {"orbit": "cam_orbit", "manual": "cam_manual", "preset": "cam"}
MANUAL_CAM_POS = (21.21, 11.0, 21.21)  # on the default orbit circle (r = 30 m, centre height), 45 deg
ORBIT_TARGET = (0.0, 1.5, -1.6)  # Mic + Orbitlead * (Src - Mic) at Orbitaim (scene defaults)
# orbit clock (seconds) and the camera height drift, as TD expressions on the orbit COMPs (parent() = root)
ORBIT_T = "(me.time.seconds if parent().par.Orbitclock.eval() == 'timeline' else absTime.seconds)"
# track length [s] of the timeline (frame range start..end at the timeline rate)
TRACK_S = "((me.time.end - me.time.start + 1) / me.time.rate)"
ORBIT_PERIOD = (
    f"({TRACK_S} / max(1, round({TRACK_S} / max(1.0, parent().par.Orbitperiod.eval())))"
    " if parent().par.Orbitfit.eval() == 'fit' else max(1.0, parent().par.Orbitperiod.eval()))"
)
_PHASE = f"(2 * math.pi * {ORBIT_T} / {ORBIT_PERIOD})"
# height weight: 1 at the overview (start / end of every cycle), 0 at the low oblique view half way
ORBIT_W = f"(max(0.0, (1 + math.cos({_PHASE})) / 2) ** parent().par.Orbitlowdwell)"
ORBIT_Y = f"(parent().par.Orbitheight + parent().par.Orbitbob * (2 * {ORBIT_W} - 1))"
ORBIT_R = (
    f"(parent().par.Orbitradius + parent().par.Orbitdepth * (2 * {ORBIT_W} - 1)"
    f" + parent().par.Orbitbreath * math.cos(2 * {_PHASE}))"
)
ORBIT_FOV = f"(parent().par.Camfov + (parent().par.Orbitlowfov - parent().par.Camfov) * (1 - {ORBIT_W}))"
# eased orbit angle [deg]: a = s + (e / 4) sin(4 s), s = Orbitspeed (t - P / 2) + Orbitlowangle
# -> da/ds = 1 + e cos(4 s), and the first low point (t = P / 2) looks from Orbitlowangle
_ORBIT_S = f"(parent().par.Orbitspeed * ({ORBIT_T} - {ORBIT_PERIOD} / 2) + parent().par.Orbitlowangle)"
ORBIT_A = f"({_ORBIT_S} + parent().par.Orbitease / 4 * 180 / math.pi * math.sin(math.radians(4 * {_ORBIT_S})))"
# floating drift: two incommensurate slow sines per axis, (weight, period [s], phase) -> |drift| <= Orbitdrift
ORBIT_DRIFT = {
    "x": ((0.6, 17.0, 0.3), (0.4, 29.0, 1.9)),
    "y": ((0.6, 23.0, 2.4), (0.4, 37.0, 0.7)),
    "z": ((0.6, 19.0, 4.1), (0.4, 31.0, 5.2)),
}
ORBIT_AIM_DRIFT = 0.4  # the aim point drifts 40 % as much as the eye (phase-shifted), so the view sways


def _drift_value(axis, t, shift=0.0):
    return sum(w * math.sin(2 * math.pi * t / per + ph + shift) for w, per, ph in ORBIT_DRIFT[axis])


def drift_expr(axis, scale=1.0, shift=0.0):
    """TD expression for the floating drift on one axis (mirrors _drift_value)."""
    terms = " + ".join(
        f"{w} * math.sin(2 * math.pi * {ORBIT_T} / {per} + {ph + shift})" for w, per, ph in ORBIT_DRIFT[axis]
    )
    return f"{scale} * parent().par.Orbitdrift * ({terms})"


def height_period(root_pars, track_s=None):
    """Effective height-cycle period [s] (mirrors ORBIT_PERIOD): whole cycles per track when Orbitfit = fit."""
    period = max(1.0, root_pars["Orbitperiod"])
    if track_s is None or root_pars.get("Orbitfit", ("fit",))[0] != "fit":
        return period
    return track_s / max(1, round(track_s / period))


def _orbit_w(t, rp, track_s=None):
    """Height weight (mirrors ORBIT_W): 1 at the overview, 0 at the low oblique view."""
    ph = 2 * math.pi * t / height_period(rp, track_s)
    return max(0.0, (1 + math.cos(ph)) / 2) ** rp["Orbitlowdwell"], ph


def orbit_fov(t, root_pars, track_s=None):
    """Horizontal FOV [deg] of cam_orbit at clock t (mirrors ORBIT_FOV): wider at the low view."""
    w, _ = _orbit_w(t, root_pars, track_s)
    return root_pars["Camfov"] + (root_pars["Orbitlowfov"] - root_pars["Camfov"]) * (1 - w)


def orbit_pose(t, root_pars, mic, src, track_s=None):
    """(eye, target) of cam_orbit at clock t [s]: mirrors the TD expressions (used by the framing tests).

    The pivot at the TF24 (floor level) turns by the eased angle; the camera sits on the pivot's local +Z at the
    height-coupled radius and height, plus the floating drift in the pivot's local frame."""
    rp = root_pars
    s = math.radians(rp["Orbitspeed"] * (t - height_period(rp, track_s) / 2) + rp["Orbitlowangle"])
    ang = s + rp["Orbitease"] / 4 * math.sin(4 * s)
    w, ph = _orbit_w(t, rp, track_s)
    y = rp["Orbitheight"] + rp["Orbitbob"] * (2 * w - 1)
    r = rp["Orbitradius"] + rp["Orbitdepth"] * (2 * w - 1) + rp["Orbitbreath"] * math.cos(2 * ph)
    dx, dy, dz = (rp["Orbitdrift"] * _drift_value(a, t) for a in "xyz")
    lx, lz = dx, r + dz  # local -> world: rotation about +Y by ang
    eye = (mic[0] + lx * math.cos(ang) + lz * math.sin(ang), y + dy, mic[2] - lx * math.sin(ang) + lz * math.cos(ang))
    lead, k = rp["Orbitlead"], ORBIT_AIM_DRIFT * rp["Orbitdrift"]
    target = (
        mic[0] + lead * (src[0] - mic[0]) + k * _drift_value("x", t, 2.0),
        rp["Orbitaim"] + k * _drift_value("y", t, 2.0),
        mic[2] + lead * (src[2] - mic[2]) + k * _drift_value("z", t, 2.0),
    )
    return eye, target


def look_rotation(eye, target):
    """(rx, ry) in degrees so a TD camera (looking down -Z, rotate order XYZ) at `eye` faces `target`."""
    dx, dy, dz = (t - e for e, t in zip(eye, target, strict=True))
    ry = math.degrees(math.atan2(-dx, -dz))
    rx = math.degrees(math.atan2(dy, math.hypot(dx, dz)))
    return rx, ry


GRID_X, GRID_Y = 180, 150


# --------------------------------------------------------------------------------------------------
# builder
# --------------------------------------------------------------------------------------------------


def _find_td_dir():
    """Directory that holds shaders/ and scripts/ (normally the folder of the saved .toe)."""
    cands = [globals().get("TF24_TD_DIR"), os.environ.get("TF24_TD_DIR")]
    folder = td.project.folder
    cands += [folder, os.path.join(folder, "td")]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, SHADER_FILES["sim_pixel"])):
            return os.path.abspath(c)
    return None


class Builder:
    def __init__(self, td_dir):
        self.td_dir = td_dir
        self.repo_dir = os.path.dirname(td_dir)
        folder = os.path.abspath(td.project.folder)
        self.relative = os.path.normcase(folder) == os.path.normcase(td_dir)
        self.issues = []
        self.created = []

    # ---------- paths ----------
    def td_path(self, rel):
        return rel if self.relative else os.path.join(self.td_dir, rel)

    def media_prefix(self):
        return ".." if self.relative else self.repo_dir

    # ---------- report ----------
    def issue(self, where, msg):
        self.issues.append((where, msg))

    # ---------- operators ----------
    def optype(self, *names):
        for n in names:
            t = getattr(td, n, None)
            if t is not None:
                return t
        return None

    def create(self, parent, types, name, col, row):
        if isinstance(types, str):
            types = (types,)
        t = self.optype(*types)
        if t is None:
            self.issue(parent.path + "/" + name, f"operator type not found: {types}")
            return None
        o = parent.create(t, name)
        o.nodeX = int(col * GRID_X)
        o.nodeY = int(-row * GRID_Y)
        self.created.append(o)
        return o

    def connect(self, src, dst, index=0):
        if src is None or dst is None:
            return
        try:
            dst.inputConnectors[index].connect(src)
        except Exception as e:
            self.issue(dst.path, f"connect input {index} <- {src.name}: {e}")

    def parent3d(self, child, parent):
        """3D (transform) parenting: wire parent's COMP output into child's COMP input."""
        if child is None or parent is None:
            return
        try:
            child.inputCOMPConnectors[0].connect(parent)
        except Exception as e:
            self.issue(child.path, f"3D parent <- {parent.name}: {e}")

    # ---------- parameters ----------
    def _par(self, o, names):
        if isinstance(names, str):
            names = (names,)
        for n in names:
            p = getattr(o.par, n, None)
            if p is not None:
                return p
        return None

    def set(self, o, names, value=None, expr=None, menu=None, required=True):
        if o is None:
            return None
        p = self._par(o, names)
        if p is None:
            if required:
                self.issue(o.path, f"parameter not found: {names}")
            return None
        try:
            if menu is not None:
                self._set_menu(p, menu)
            elif expr is not None:
                p.expr = expr
                # ParMode is not exported by the `td` module in every build; take it from the par.
                p.mode = type(p.mode).EXPRESSION
            else:
                p.val = value
        except Exception as e:
            self.issue(o.path, f"{p.name} = {menu or expr or value!r}: {e}")
        return p

    def _set_menu(self, p, wants):
        if isinstance(wants, str):
            wants = (wants,)
        names, labels = list(p.menuNames), list(p.menuLabels)
        for w in wants:
            wl = w.lower()
            for n, lab in zip(names, labels, strict=True):
                if wl in (n.lower(), lab.lower()):
                    p.val = n
                    return
        for w in wants:
            wl = w.lower()
            for n, lab in zip(names, labels, strict=True):
                if wl in lab.lower() or wl in n.lower():
                    p.val = n
                    return
        raise ValueError(f"menu value {wants} not in {labels}")

    def seq_blocks(self, o, seqnames, n):
        seq = getattr(o, "seq", None)
        for s in seqnames:
            block = getattr(seq, s, None) if seq is not None else None
            if block is not None:
                block.numBlocks = n
                return True
        return False

    # ---------- external files ----------
    def link_file(self, dat, rel):
        """Load a DAT from an external file and keep it in sync (File + Sync to File)."""
        if dat is None:
            return
        self.set(dat, "file", self.td_path(rel))
        p = self._par(dat, "syncfile")
        if p is not None:
            p.val = True
        else:
            self.issue(dat.path, "no Sync to File parameter; text loaded once")
        try:
            if not dat.text.strip():
                with open(os.path.join(self.td_dir, rel), encoding="utf-8") as f:
                    dat.text = f.read()
        except Exception as e:
            self.issue(dat.path, f"could not read {rel}: {e}")


def _snapshot(td_dir):
    data = {}
    for rel in list(SCRIPT_FILES.values()) + list(SHADER_FILES.values()):
        with open(os.path.join(td_dir, rel), encoding="utf-8") as f:
            data[rel] = f.read()
    return data


def _restore_if_changed(td_dir, snap, b):
    """Guard: Sync to File must never overwrite the repository files with DAT contents."""
    for rel, text in snap.items():
        path = os.path.join(td_dir, rel)
        with open(path, encoding="utf-8") as f:
            now = f.read()
        if now != text:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            b.issue(path, "file was modified during the build and has been restored")


# --------------------------------------------------------------------------------------------------
# network sections
# --------------------------------------------------------------------------------------------------


def add_custom_pars(comp, spec):
    pages = {}
    for page, kind, name, label, default in spec:
        pg = pages.get(page) or comp.appendCustomPage(page)
        pages[page] = pg
        if kind == "float":
            p = pg.appendFloat(name, label=label)[0]
            p.default = default
            p.val = default
        elif kind == "int":
            p = pg.appendInt(name, label=label)[0]
            p.default = default
            p.val = default
        elif kind in ("str", "file"):
            p = (pg.appendFile if kind == "file" else pg.appendStr)(name, label=label)[0]
            p.default = default
            p.val = default
        elif kind == "xyz":
            grp = pg.appendXYZ(name, label=label)
            for p, v in zip(grp, default, strict=True):
                p.default = v
                p.val = v
        elif kind == "toggle":
            p = pg.appendToggle(name, label=label)[0]
            p.default = default
            p.val = default
        elif kind == "pulse":
            pg.appendPulse(name, label=label)
        elif kind == "menu":
            p = pg.appendMenu(name, label=label)[0]
            p.menuNames = list(default)
            p.menuLabels = [d.capitalize() for d in default]
            p.default = default[0]
            p.val = default[0]


def build_scene(b, root):
    add_custom_pars(root, ROOT_PARS)
    if not b.relative:  # .toe is not in <repo>/td: point the default track at absolute paths
        defaults = track_files(DEFAULT_TRACK, b.media_prefix())
        for p, path in zip((root.par.Audiofile, root.par.Csvfile), defaults, strict=True):
            p.default = path
            p.val = path
    scene = b.create(root, "baseCOMP", "scene", 0, 0)
    add_custom_pars(scene, SCENE_PARS)
    return scene


def build_text_dats(b, root):
    dats = {}
    rows = list(SCRIPT_FILES.items()) + list(SHADER_FILES.items())
    for i, (name, rel) in enumerate(rows):
        dtype = DAT_TYPES.get(name, ("textDAT",))
        d = b.create(root, dtype, name, i % 3, 1.2 + i // 3 * 0.8)
        b.link_file(d, rel)
        dats[name] = d
    pe = dats.get("scene_parexec")
    if pe is not None:
        b.set(pe, "op", root.op("scene").path)
        b.set(pe, "pars", "*")
        b.set(pe, ("valuechange",), True, required=False)
        b.set(pe, ("onpulse",), True, required=False)
        b.set(pe, ("active",), True, required=False)
    tp = dats.get("track_parexec")
    if tp is not None:
        b.set(tp, "op", root.path)
        b.set(tp, "pars", "Audiofile Csvfile Applytimeline Viewmode Interiorpose Interiorfov Interiordrift")
        b.set(tp, ("valuechange",), True, required=False)
        b.set(tp, ("onpulse",), True, required=False)
        b.set(tp, ("active",), True, required=False)
    cd = dats.get("cook_driver")
    if cd is not None:
        b.set(cd, "framestart", True)
        b.set(cd, ("active",), True, required=False)
    return dats


def build_sync(b, root):
    col0, row0 = 4, 0
    table = b.create(root, "tableDAT", "csv_table", col0, row0)
    b.set(table, "file", expr="parent().par.Csvfile.eval()")
    b.set(table, "syncfile", True, required=False)  # auto-reload when the pipeline rewrites the CSV

    d2c = b.create(root, ("dattoCHOP",), "csv_chop", col0 + 1, row0)
    b.set(d2c, "dat", table.path if table else "")
    b.set(d2c, "output", menu=("Channel per Column", "percolumn", "column"))
    b.set(d2c, "firstrow", menu=("Names",))
    b.set(d2c, "firstcolumn", menu=("Values",))

    idx = b.create(root, "constantCHOP", "frame_index", col0 + 1, row0 + 1)
    b.seq_blocks(idx, ("const",), 1)
    b.set(idx, ("const0name", "name0"), "index")
    b.set(idx, ("const0value", "value0"), expr="me.time.frame - 1 + parent().par.Avoffset")

    look = b.create(root, "lookupCHOP", "csv_lookup", col0 + 2, row0)
    b.connect(idx, look, 0)
    b.connect(d2c, look, 1)
    b.set(look, ("index1", "indexrange1", "indexrangestart"), 0)
    b.set(look, ("index2", "indexrange2", "indexrangeend"), expr="op('csv_chop').numSamples - 1")
    csv = b.create(root, "nullCHOP", "CSV", col0 + 3, row0)
    b.connect(look, csv)

    ctrl = b.create(root, "constantCHOP", "ctrl", col0 + 4, row0)
    b.seq_blocks(ctrl, ("const",), len(CTRL_CHANNELS))
    for i, (name, expr) in enumerate(CTRL_CHANNELS):
        b.set(ctrl, (f"const{i}name", f"name{i}"), name)
        b.set(ctrl, (f"const{i}value", f"value{i}"), expr=expr)
    ctrl_null = b.create(root, "nullCHOP", "CTRL", col0 + 5, row0)
    b.connect(ctrl, ctrl_null)

    # attack kick: emission minus a copy that rises slowly (Lag CHOP) and falls instantly
    lag = b.create(root, "lagCHOP", "emit_lag", col0 + 5, row0 + 1)
    b.connect(ctrl_null, lag)
    b.set(lag, ("lag1", "lagup"), expr="op('scene').par.Kicklag")
    b.set(lag, ("lag2", "lagdown"), 0.0)
    kick = b.create(root, "constantCHOP", "kick", col0 + 6, row0 + 1)
    b.seq_blocks(kick, ("const",), len(KICK_CHANNELS))
    for i, (name, expr) in enumerate(KICK_CHANNELS):
        b.set(kick, (f"const{i}name", f"name{i}"), name)
        b.set(kick, (f"const{i}value", f"value{i}"), expr=expr)
    kick_null = b.create(root, "nullCHOP", "KICK", col0 + 7, row0 + 1)
    b.connect(kick, kick_null)

    audio = b.create(root, "audiofileinCHOP", "audio_in", col0, row0 + 2)
    b.set(audio, "file", expr="parent().par.Audiofile.eval()")
    b.set(audio, "playmode", menu=("Locked to Timeline", "locked"))
    out = b.create(root, ("audiodevoutCHOP", "audiodeviceoutCHOP"), "audio_out", col0 + 1, row0 + 2)
    b.connect(audio, out)
    b.set(out, "active", True, required=False)

    # loudness of the audio actually played (dry source): RMS per frame -> 0..1 over Loudrange dB, smoothed
    rms = b.create(root, "analyzeCHOP", "audio_rms", col0, row0 + 3)
    b.connect(audio, rms)
    b.set(rms, "function", menu=("RMS Power", "rmspower"))
    mono = b.create(root, "mathCHOP", "audio_mono", col0 + 1, row0 + 3)
    b.connect(rms, mono)
    b.set(mono, ("chopop", "combchops", "chanop"), menu=("Maximum", "max"), required=False)
    loud = b.create(root, "constantCHOP", "loud", col0 + 2, row0 + 3)
    b.seq_blocks(loud, ("const",), 1)
    b.set(loud, ("const0name", "name0"), "loud")
    b.set(loud, ("const0value", "value0"), expr=LOUD_EXPR)
    loud_lag = b.create(root, "lagCHOP", "loud_lag", col0 + 3, row0 + 3)
    b.connect(loud, loud_lag)
    # a short rise keeps the exposure from jumping in one frame; a longer fall keeps it from pumping on every beat
    b.set(loud_lag, ("lag1", "lagup"), expr=by_view(S + "Loudrise", "parent().par.Interiorrise"))
    b.set(loud_lag, ("lag2", "lagdown"), expr=by_view(S + "Loudfall", "parent().par.Interiorfall"))
    loud_null = b.create(root, "nullCHOP", "LOUD", col0 + 4, row0 + 3)
    b.connect(loud_lag, loud_null)


def _top_format(b, o, label="32-bit float (RGBA)"):
    b.set(o, "format", menu=(label, "rgba32float", "32-bit float"))


def build_sim(b, root):
    col0, row0 = 0, 5
    w, h = SIM_RESOLUTION
    inits = {}
    for i, name in enumerate(("pos_init", "vel_init", "hit_init")):
        c = b.create(root, "constantTOP", name, col0, row0 + i)
        b.set(c, "outputresolution", menu=("Custom Resolution", "custom"))
        b.set(c, "resolutionw", w)
        b.set(c, "resolutionh", h)
        _top_format(b, c)
        for par in ("colorr", "colorg", "colorb", "alpha"):
            b.set(c, par, 0.0)  # all zero = every particle dead (w = 0)
        inits[name] = c

    sim = b.create(root, "glslTOP", "sim", col0 + 2, row0)
    fbs = {}
    pairs = (("fb_pos", "sel_pos", "pos_init"), ("fb_vel", "sel_vel", "vel_init"), ("fb_hit", "sel_hit", "hit_init"))
    for i, (fb_name, sel_name, init) in enumerate(pairs):
        fb = b.create(root, "feedbackTOP", fb_name, col0 + 1, row0 + i)
        b.connect(inits[init], fb)
        b.connect(fb, sim, i)
        fbs[sel_name] = fb

    b.set(sim, ("pixeldat", "pdat"), root.op("sim_pixel").path)
    b.set(sim, "outputresolution", menu=("Use Input", "useinput"))
    _top_format(b, sim)
    b.set(sim, ("numcolorbufs", "numcolorbuffers", "colorbuffers"), 5)
    if not b.seq_blocks(sim, ("vec", "uniform"), len(SIM_UNIFORMS)):
        b.issue(sim.path, "no 'vec' sequence; using fixed uniform slots")
    for i, (name, exprs) in enumerate(SIM_UNIFORMS):
        b.set(sim, (f"vec{i}name", f"uniname{i}"), name)
        for comp, ex in zip("xyzw", exprs, strict=False):
            b.set(sim, (f"vec{i}value{comp}", f"value{i}{comp}"), expr=ex)

    sels = {}
    for i, name in enumerate(("sel_pos", "sel_vel", "sel_col", "sel_streak", "sel_hit")):
        s = b.create(root, "renderselectTOP", name, col0 + 3, row0 + i)
        b.set(s, "top", sim.path)
        b.set(s, ("colorbufferindex", "colorbufindex", "colorbuffer", "index"), i)
        _top_format(b, s)  # keep float state (default would be 8-bit)
        sels[name] = s
    for sel_name, fb in fbs.items():
        b.set(fb, "top", sels[sel_name].path)
    return sels


def _lens(b, cam, fov=40.0):
    if isinstance(fov, str):
        b.set(cam, "fov", expr=fov, required=False)
    else:
        b.set(cam, "fov", fov, required=False)
    b.set(cam, "near", 0.1, required=False)
    b.set(cam, "far", 200.0, required=False)


def _mat_uniforms(b, mat, uniforms):
    """GLSL MAT Vectors page: one block per uniform (up to 4 expression components)."""
    if mat is None:
        return
    b.seq_blocks(mat, ("vec", "uniform"), len(uniforms))
    for i, (name, exprs) in enumerate(uniforms):
        b.set(mat, (f"vec{i}name", f"uniname{i}"), name)
        for comp, ex in zip("xyzw", exprs, strict=False):
            b.set(mat, (f"vec{i}value{comp}", f"value{i}{comp}"), expr=ex)


def _blend(b, mat, additive=True, depth=True):
    b.set(mat, "blending", True)
    b.set(mat, ("srcblend", "srcblendfactor"), menu=("One",) if additive else ("Source Alpha",))
    b.set(mat, ("destblend", "dstblend", "destblendfactor"), menu=("One",))
    b.set(mat, "depthtest", depth, required=False)
    b.set(mat, ("depthwriting", "writedepth"), False, required=False)


def _geo(b, root, name, col, row):
    g = b.create(root, "geometryCOMP", name, col, row)
    if g is not None:
        for c in list(g.children):
            c.destroy()
    return g


def _flag(sop):
    if sop is not None:
        sop.render = True
        sop.display = True


def build_render(b, root, sels):
    col0, row0 = 5, 5
    # interior weight 0..1, written every frame by scripts/view_cam.py
    state = b.create(root, "constantCHOP", "view_state", col0 + 6, row0 + 6)
    b.seq_blocks(state, ("const",), 1)
    b.set(state, ("const0name", "name0"), "inside")
    b.set(state, ("const0value", "value0"), 0.0)
    b.connect(state, b.create(root, "nullCHOP", "VIEW", col0 + 7, row0 + 6))
    # --- hall, floor grid, paths, markers, reticle (Script SOP + shared GLSL MAT lines with fog) ---
    geos = []
    mark_geos = []  # the source marker: its own pass, composited after the bloom with a dark outline
    for i, (gname, cb, alpha_expr, fog) in enumerate(LINE_GEOS):
        g = _geo(b, root, gname, col0, row0 + i * 0.7)
        (mark_geos if gname in MARK_GEOS else geos).append(g)
        if g is None:
            continue
        sop = b.create(g, "scriptSOP", gname.replace("geo_", "") + "_sop", 0, 0)
        b.set(sop, "callbacks", root.op(cb).path)
        _flag(sop)
        mat = b.create(root, "glslMAT", "mat_" + gname.replace("geo_", ""), col0 + 1, row0 + i * 0.7)
        b.set(mat, ("vdat", "vertexdat"), root.op("lines_vertex").path)
        b.set(mat, ("pdat", "pixeldat"), root.op("particle_pixel").path)
        _mat_uniforms(b, mat, [("uLine", [alpha_expr, str(fog)])] + FOG_UNIFORMS)
        _blend(b, mat, additive=True, depth=False)
        b.set(g, "material", mat.path if mat else "")

    # --- particles: tiny spheres, streak lines and wall-hit strokes, instanced from the simulation textures ---
    hit_geos = []
    for i, (gname, vdat, inst, samplers, extra) in enumerate(
        (
            ("geo_points", "points_vertex", "sel_pos", (("sCol", "sel_col"),), [FLOW_UNIFORM]),
            (
                "geo_streaks",
                "streaks_vertex",
                "sel_pos",
                (("sCol", "sel_col"), ("sStreak", "sel_streak")),
                [FLOW_UNIFORM],
            ),
            (
                "geo_hits",
                "hits_vertex",
                "sel_hit",
                (("sHit", "sel_hit"),),
                [
                    ("uHitA", [f"parent().par.Wallglow * ({WALLS})"]),
                    ("uStroke", ["parent().par.Wallstroke", f"parent().par.Floorglow / ({WALLS})", GRAZE]),
                    ("uHall", SIM_HALL["uHall"]),
                    ("uCeil", SIM_HALL["uCeil"]),
                ],
            ),
        )
    ):
        g = _geo(b, root, gname, col0, row0 + 4.5 + i)
        (hit_geos if gname == "geo_hits" else geos).append(g)
        if g is None:
            continue
        if gname == "geo_hits":  # short stroke along the surface, bright middle (3 points)
            sop = b.create(g, "lineSOP", "stroke", 0, 0)
            for par, v in (("pax", -0.5), ("pay", 0.0), ("paz", 0.0), ("pbx", 0.5), ("pby", 0.0), ("pbz", 0.0)):
                b.set(sop, par, v)
            b.set(sop, ("points", "divisions"), 3, required=False)
        elif gname == "geo_points":
            sop = b.create(g, "sphereSOP", "dot", 0, 0)
            for par in ("radx", "rady", "radz"):
                b.set(sop, par, 0.008)  # radius in the SOP: the COMP transform would also scale positions
            b.set(sop, "rows", 3, required=False)
            b.set(sop, "cols", 4, required=False)
        else:
            sop = b.create(g, "lineSOP", "streak", 0, 0)
            for par, v in (("pax", 0.0), ("pay", 0.0), ("paz", 0.0), ("pbx", 0.0), ("pby", 0.0), ("pbz", -1.0)):
                b.set(sop, par, v)
            b.set(sop, ("points", "divisions"), 2, required=False)
        _flag(sop)
        b.set(g, "instancing", True)
        b.set(g, ("instanceop", "instancetop", "instancechop"), sels[inst].path)
        for par, ch in (("instancetx", "r"), ("instancety", "g"), ("instancetz", "b")):
            b.set(g, par, ch)

        mat = b.create(root, "glslMAT", "mat_" + gname.replace("geo_", ""), col0 + 1, row0 + 4.5 + i)
        b.set(mat, ("vdat", "vertexdat"), root.op(vdat).path)
        b.set(mat, ("pdat", "pixeldat"), root.op("particle_pixel").path)
        b.seq_blocks(mat, ("sampler",), len(samplers))
        for k, (uname, top) in enumerate(samplers):
            b.set(mat, (f"sampler{k}name",), uname)
            b.set(mat, (f"sampler{k}top", f"top{k}"), sels[top].path)
        _mat_uniforms(b, mat, extra + FOG_UNIFORMS)
        _blend(b, mat, additive=True, depth=False)
        b.set(g, "material", mat.path if mat else "")

    # --- camera ---
    target = b.create(root, "nullCOMP", "target", col0 + 2, row0 + 7)
    cam = b.create(root, "cameraCOMP", "cam", col0 + 2, row0 + 6)
    order = ("overview", "section", "plan")
    for k, axis in enumerate("xyz"):
        eyes = [CAMERA_PRESETS[n][0][k] for n in order]
        looks = [CAMERA_PRESETS[n][1][k] for n in order]
        b.set(cam, "t" + axis, expr=f"{eyes}[op('scene').par.Camera.menuIndex]")
        b.set(target, "t" + axis, expr=f"{looks}[op('scene').par.Camera.menuIndex]")
    b.set(cam, "lookat", target.path if target else "")
    _lens(b, cam, "parent().par.Camfov")

    # manual: free camera without Look At / expressions, so viewer mouse drags can edit it
    man = b.create(root, "cameraCOMP", CAMERA_OPS["manual"], col0 + 3, row0 + 6)
    rx, ry = look_rotation(MANUAL_CAM_POS, ORBIT_TARGET)
    for axis, v in zip("xyz", MANUAL_CAM_POS, strict=True):
        b.set(man, "t" + axis, v)
    b.set(man, "rx", round(rx, 3))
    b.set(man, "ry", round(ry, 3))
    b.set(man, "rz", 0.0)
    _lens(b, man, "parent().par.Camfov")

    # orbit: pivot at the TF24 (floor level) spins around Y; the camera sits on its local +Z axis, its height
    # drifts (Orbitbob / Orbitperiod), the radius breathes (Orbitbreath), the turn lingers at the quarter views
    # (Orbitease), eye and aim float slightly (Orbitdrift), and it looks a little toward the source (Orbitlead)
    tgt = b.create(root, "nullCOMP", "orbit_target", col0 + 4, row0 + 7)
    aim_drift = {a: drift_expr(a, ORBIT_AIM_DRIFT, 2.0) for a in "xyz"}
    for axis in "xz":
        b.set(
            tgt,
            "t" + axis,
            expr=f"{S}Mic{axis} + parent().par.Orbitlead * ({S}Src{axis} - {S}Mic{axis}) + {aim_drift[axis]}",
        )
    b.set(tgt, "ty", expr=f"parent().par.Orbitaim + {aim_drift['y']}")
    piv = b.create(root, "nullCOMP", "orbit_pivot", col0 + 4, row0 + 6)
    b.set(piv, "tx", expr="op('scene').par.Micx")
    b.set(piv, "ty", 0.0)
    b.set(piv, "tz", expr="op('scene').par.Micz")
    b.set(piv, "ry", expr=ORBIT_A)
    orb = b.create(root, "cameraCOMP", CAMERA_OPS["orbit"], col0 + 5, row0 + 6)
    b.parent3d(orb, piv)
    b.set(orb, "tx", expr=drift_expr("x"))
    b.set(orb, "ty", expr=f"{ORBIT_Y} + {drift_expr('y')}")
    b.set(orb, "tz", expr=f"{ORBIT_R} + {drift_expr('z')}")
    b.set(orb, "lookat", tgt.path if tgt else "")
    _lens(b, orb, ORBIT_FOV)

    # interior: plain constants, written every frame by scripts/view_cam.py while the interior weight is > 0
    inner = b.create(root, "cameraCOMP", INTERIOR_CAM, col0 + 6, row0 + 7)
    _lens(b, inner, 85.0)
    b.set(inner, "near", 0.05, required=False)

    render = _render_top(b, root, "render", geos, col0 + 3, row0)
    # wall-hit strokes in their own pass: build_post gives them a longer afterglow than the particle trails
    render_hits = _render_top(b, root, "render_hits", hit_geos, col0 + 3, row0 + 1)
    render_marks = _render_top(b, root, "render_marks", mark_geos, col0 + 3, row0 + 2)
    return render, render_hits, render_marks


def _render_top(b, root, name, geos, col, row):
    render = b.create(root, "renderTOP", name, col, row)
    modes = next(p[4] for p in ROOT_PARS if p[2] == "Cammode")
    names = [CAMERA_OPS[m] for m in modes]
    b.set(render, "camera", expr=f"'{INTERIOR_CAM}' if {VIEW} > 0 else {names}[parent().par.Cammode.menuIndex]")
    b.set(render, "geometry", " ".join(g.path for g in geos if g is not None))
    b.set(render, "lights", "", required=False)
    b.set(render, "outputresolution", menu=("Custom Resolution", "custom"), required=False)
    b.set(render, "resolutionw", 1920, required=False)
    b.set(render, "resolutionh", 1080, required=False)
    b.set(render, "antialias", menu=("8x", "4x"), required=False)
    _top_format(b, render, "16-bit float (RGBA)")
    for par, v in (("bgcolorr", 0.0), ("bgcolorg", 0.0), ("bgcolorb", 0.0)):
        b.set(render, par, v, required=False)
    b.set(render, ("bgalpha", "bgcolora"), 1.0, required=False)
    return render


def build_post(b, root, render, render_hits=None, render_marks=None):
    col0, row0 = 9, 5
    comp = b.create(root, "compositeTOP", "trail_max", col0, row0)
    trail = b.create(root, "nullTOP", "trail", col0 + 1, row0)
    fb = b.create(root, "feedbackTOP", "fb_trail", col0, row0 + 1)
    decay = b.create(root, "levelTOP", "decay", col0 + 1, row0 + 1)
    b.connect(render, comp, 0)
    b.connect(decay, comp, 1)
    b.connect(comp, trail)
    b.connect(render, fb)
    b.connect(fb, decay)
    b.set(fb, "top", trail.path if trail else "")
    b.set(comp, "operand", menu=("Maximum", "max"))
    decay_expr = "op('scene').par.Traildecay + 0.10 * float(op('CSV')['global_curl'])"
    b.set(decay, ("brightness1", "brightness"), expr=decay_expr)
    b.set(decay, "blacklevel", 0.004, required=False)
    for o in (comp, trail, fb, decay):
        _top_format(b, o, "16-bit float (RGBA)")

    # wall-hit afterglow: the same max-feedback as the trails, with a slower decay (Wallafterglow), added on top
    if render_hits is not None:
        hcomp = b.create(root, "compositeTOP", "hits_max", col0, row0 + 2)
        htrail = b.create(root, "nullTOP", "hits_trail", col0 + 1, row0 + 2)
        hfb = b.create(root, "feedbackTOP", "fb_hits", col0, row0 + 3)
        hdecay = b.create(root, "levelTOP", "hits_decay", col0 + 1, row0 + 3)
        b.connect(render_hits, hcomp, 0)
        b.connect(hdecay, hcomp, 1)
        b.connect(hcomp, htrail)
        b.connect(render_hits, hfb)
        b.connect(hfb, hdecay)
        b.set(hfb, "top", htrail.path if htrail else "")
        b.set(hcomp, "operand", menu=("Maximum", "max"))
        b.set(hdecay, ("brightness1", "brightness"), expr="parent().par.Wallafterglow")
        b.set(hdecay, "blacklevel", 0.002, required=False)
        for o in (hcomp, htrail, hfb, hdecay):
            _top_format(b, o, "16-bit float (RGBA)")

    bloom = b.create(root, "bloomTOP", "bloom", col0 + 2, row0)
    grade = b.create(root, "levelTOP", "grade", col0 + 3, row0)
    lit = trail
    if bloom is not None:
        b.connect(trail, bloom)
        b.set(bloom, ("threshold", "bloomthreshold"), 0.8, required=False)
        b.set(bloom, ("bloomintensity", "intensity", "strength"), 0.25, required=False)
        lit = bloom
    # the wall strokes join after the bloom, so they stay thin crisp lines instead of soft blobs
    if render_hits is not None:
        both = b.create(root, "compositeTOP", "bloom_plus_hits", col0 + 2.5, row0 + 1)
        b.connect(lit, both, 0)
        b.connect(htrail, both, 1)
        b.set(both, "operand", menu=("Add", "add"))
        _top_format(b, both, "16-bit float (RGBA)")
        lit = both
    b.connect(lit, grade)
    b.set(grade, ("gamma1", "gamma"), 0.9, required=False)
    shown = build_marks(b, root, grade, render_marks, col0 + 3, row0 + 3)
    hud = build_hud(b, root, shown, col0 + 4, row0 + 2)
    out = b.create(root, "nullTOP", "OUT", col0 + 4, row0)
    b.connect(hud if hud is not None else grade, out)
    build_manual_view(b, root, out, col0 + 4, row0 + 1.2)
    return out


def build_marks(b, root, src, render_marks, col, row):
    """Source marker over the graded image: src - Markeroutline * blur(marker) + marker (a dark ring around it)."""
    if render_marks is None:
        return src
    halo = b.create(root, "blurTOP", "marks_halo", col, row)
    gain = b.create(root, "levelTOP", "marks_halo_gain", col + 1, row)
    cut = b.create(root, "compositeTOP", "marks_cut", col + 1, row + 1)
    over = b.create(root, "compositeTOP", "marks_over", col + 2, row + 1)
    b.connect(render_marks, halo)
    b.set(halo, ("size", "filtersize"), MARK_HALO_PX, required=False)
    b.connect(halo, gain)
    # the thin lines blur to a faint smudge: lift it to a solid ring, then scale by Markeroutline
    b.set(gain, ("brightness1", "brightness"), expr="6.0 * parent().par.Markeroutline")
    b.set(gain, ("clamp", "clamphigh"), True, required=False)
    b.connect(src, cut, 0)
    b.connect(gain, cut, 1)
    b.set(cut, "operand", menu=("Subtract", "subtract"))
    b.connect(cut, over, 0)
    b.connect(render_marks, over, 1)
    b.set(over, "operand", menu=("Add", "add"))
    for o in (halo, gain, over):
        _top_format(b, o, "16-bit float (RGBA)")
    # 8-bit fixed clamps the subtraction at 0 (float would go negative and swallow the marker added back on top);
    # the graded image is final-range here, so nothing is lost
    _top_format(b, cut, "8-bit fixed (RGBA)")
    return over


def build_hud(b, root, src, col, row):
    """Four tiny monospaced read-outs over the graded image (after the trails, so they never smear)."""
    prev = src
    for i, (name, (ax, ay)) in enumerate(HUD_CORNERS.items()):
        t = b.create(root, "textTOP", name, col + i, row)
        if t is None:
            return None
        b.connect(prev, t)
        b.set(t, "text", name)
        b.set(t, ("font", "fontfile"), "Menlo", required=False)
        b.set(t, ("fontsizex", "fontsize"), expr="parent().par.Hudsize")
        b.set(t, ("alignx", "horzalign"), menu=(ax.capitalize(), ax))
        b.set(t, ("aligny", "vertalign"), menu=(ay.capitalize(), ay))
        b.set(t, ("positionx", "posx"), HUD_MARGIN if ax == "left" else -HUD_MARGIN, required=False)
        b.set(t, ("positiony", "posy"), -HUD_MARGIN * 0.8 if ay == "top" else HUD_MARGIN * 0.8, required=False)
        for par in ("fontcolorr", "fontcolorg", "fontcolorb"):
            b.set(t, par, expr=HUD_BRIGHT, required=False)
        b.set(t, ("bgalpha", "bgcolora"), 0.0, required=False)
        b.set(t, ("linespacing",), 4, required=False)
        prev = t
    sw = b.create(root, "switchTOP", "hud_switch", col + 4, row)
    b.connect(src, sw, 0)
    b.connect(prev, sw, 1)
    b.set(sw, "index", expr="int(parent().par.Hud)")
    return sw


def build_manual_view(b, root, out, col, row):
    """Container that shows OUT; with Viewer Active on, mouse drags drive cam_manual."""
    view = b.create(root, "containerCOMP", "manual_view", col, row)
    if view is None:
        return None
    b.set(view, "top", out.path if out else "")
    b.set(view, "w", 1280)
    b.set(view, "h", 720)
    view.store("nav_dist", math.dist(MANUAL_CAM_POS, ORBIT_TARGET))
    view.viewer = True
    try:
        view.activeViewer = True
    except Exception:
        b.issue(view.path, "turn on Viewer Active (+ at the bottom right of the node) by hand")
    return view


def build():
    td_dir = _find_td_dir()
    if td_dir is None:
        raise RuntimeError(
            "td/ directory not found. Save this project as <repo>/td/tf24_viewer.toe first, "
            "or set TF24_TD_DIR to the absolute path of <repo>/td before running."
        )
    snap = _snapshot(td_dir)
    parent = td.op(PARENT_PATH)
    old = parent.op(ROOT_NAME)
    if old is not None:
        old.destroy()

    b = Builder(td_dir)
    root = b.create(parent, "baseCOMP", ROOT_NAME, 0, 0)
    root.nodeX, root.nodeY = 0, 0
    build_scene(b, root)
    build_text_dats(b, root)
    build_sync(b, root)
    sels = build_sim(b, root)
    render, render_hits, render_marks = build_render(b, root, sels)
    out = build_post(b, root, render, render_hits, render_marks)

    # timeline: 60 fps, range = CSV length
    n = 0
    try:
        n = root.op("timeline_sync").module.apply_timeline(root)
    except Exception as e:
        b.issue("timeline", str(e))
    if out is not None and hasattr(root.par, "opviewer"):
        root.par.opviewer = out.path

    # cook once and collect operator errors (e.g. GLSL compile errors)
    for o in b.created:
        try:
            o.cook(force=True)
        except Exception:
            pass
    for o in b.created:
        try:
            err = o.errors(recurse=False)
        except Exception:
            err = ""
        if err:
            b.issue(o.path, "error: " + err.strip())

    _restore_if_changed(td_dir, snap, b)

    report = root.create(td.tableDAT, "build_report")
    report.nodeX, report.nodeY = 0, int(-4.5 * GRID_Y)
    report.clear()
    report.appendRow(["where", "message"])
    for where, msg in b.issues:
        report.appendRow([where, msg])

    print("=" * 72)
    print(f"[tf24] built {len(b.created)} operators in {root.path}")
    print("[tf24] td dir: {}  (paths {})".format(td_dir, "relative" if b.relative else "absolute"))
    print(f"[tf24] timeline: {FPS} fps, frames 1..{n}")
    if b.issues:
        print(f"[tf24] {len(b.issues)} issue(s) (also in {report.path}):")
        for where, msg in b.issues:
            print(f"  - {where}: {msg}")
    else:
        print("[tf24] no issues")
    print("=" * 72)
    return root


if td is not None:
    build()
