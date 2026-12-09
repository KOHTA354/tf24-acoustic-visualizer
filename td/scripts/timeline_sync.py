# Timeline sync helpers (Text DAT module, File = scripts/timeline_sync.py, Sync to File = On).
#
# The timeline is the single master clock:
#   timeline frame f (1-based)  ->  CSV row f - 1 (0-based `frame` column)  ->  audio time (f - 1) / 60 s
# Audio File In CHOP runs "Locked to Timeline", the CSV is read through a Lookup CHOP indexed by f - 1.
# The files come from the /project1/tf24 parameters Audiofile / Csvfile (see track_parexec.py).

import os
import posixpath

FPS = 60
STEREO_SUFFIX = "_stereo.wav"


def _track_name(audio):
    """(repo, name) for `<repo>/data/raw/music/<name>.wav` (dry source, default) or
    `<repo>/data/processed/<name>_stereo.wav` (convolved), else None."""
    parts = str(audio).replace("\\", "/").split("/")
    if len(parts) >= 4 and parts[-4:-1] == ["data", "raw", "music"] and parts[-1].lower().endswith(".wav"):
        name = parts[-1][:-4]
        return "/".join(parts[:-4]), name
    if len(parts) >= 3 and parts[-3:-1] == ["data", "processed"] and parts[-1].endswith(STEREO_SUFFIX):
        name = parts[-1][: -len(STEREO_SUFFIX)]
        return "/".join(parts[:-3]), name
    return None


def paired_csv(audio, base_dir, fps=FPS):
    """Audio file of a track -> `<repo>/output/td_timeline/<name>_td_<fps>fps.csv` if that CSV exists.

    Accepts the dry source `data/raw/music/<name>.wav` or the convolved `data/processed/<name>_stereo.wav`.
    Keeps the style of `audio` (relative paths stay relative to the project folder). Returns None otherwise.
    """
    found = _track_name(audio)
    if found is None or not found[1]:
        return None
    repo, name = found
    csv = posixpath.join(repo, "output", "td_timeline", f"{name}_td_{fps}fps.csv")
    full = csv if os.path.isabs(csv) else os.path.join(base_dir, csv)
    return csv if os.path.isfile(full) else None


def apply_timeline(root):
    """Reload the CSV / audio, set the timeline to 60 fps and the frame range to the CSV length.

    Returns the frame count (CSV rows minus the header).
    """
    table = root.op("csv_table")
    if table is not None:
        table.cook(force=True)  # pick up a new Csvfile right now, not at the next frame
    audio = root.op("audio_in")
    if audio is not None:
        audio.cook(force=True)
    n = max(1, table.numRows - 1) if table is not None else 1  # minus header row
    if table is None or table.numRows < 2:
        print(f"[tf24] CSV not found or empty: {root.par.Csvfile.eval()}")
    t = op("/local/time")
    for name, value in (("rate", FPS), ("start", 1), ("end", n), ("rangestart", 1), ("rangeend", n)):
        p = getattr(t.par, name, None)
        if p is not None:
            p.val = value
    try:
        if t.frame > n:  # the new track is shorter than the playhead position
            t.frame = 1
    except Exception:
        pass
    project.cookRate = FPS
    project.realTime = True
    return n
