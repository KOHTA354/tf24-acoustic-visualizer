import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import render_sequence as rs  # noqa: E402


def test_resume_takes_missing_frames_and_the_newest_file(tmp_path):
    def path(f):
        return tmp_path / f"{f:04d}.exr"

    assert rs.frames_to_render(range(1, 4), path, True) == [1, 2, 3]
    for f in (1, 2, 4):
        path(f).write_bytes(b"x")
        os.utime(path(f), (1000 + f, 1000 + f))
    assert rs.frames_to_render(range(1, 7), path, True) == [3, 4, 5, 6]
    assert rs.frames_to_render(range(1, 7), path, False) == [1, 2, 3, 4, 5, 6]


def test_stops_when_the_disk_is_nearly_full(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "MIN_FREE_GB", 1e9)
    assert "free" in rs.reason_to_stop(tmp_path)
