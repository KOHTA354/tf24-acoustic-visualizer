# Timeline sync helpers (Text DAT module, File = scripts/timeline_sync.py, Sync to File = On).
#
# The timeline is the single master clock:
#   timeline frame f (1-based)  ->  CSV row f - 1 (0-based `frame` column)  ->  audio time (f - 1) / 60 s
# Audio File In CHOP runs "Locked to Timeline", the CSV is read through a Lookup CHOP indexed by f - 1.

FPS = 60


def apply_timeline(root):
    """Set the project timeline to 60 fps and the frame range to the CSV length. Returns the frame count."""
    table = root.op("csv_table")
    n = max(1, table.numRows - 1) if table is not None else 1  # minus header row
    t = op("/local/time")
    for name, value in (("rate", FPS), ("start", 1), ("end", n), ("rangestart", 1), ("rangeend", n)):
        p = getattr(t.par, name, None)
        if p is not None:
            p.val = value
    project.cookRate = FPS
    project.realTime = True
    return n
