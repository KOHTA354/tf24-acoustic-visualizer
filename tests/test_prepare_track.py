from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import soundfile as sf

from tf24_td.prepare_track import default_name, main, td_relative, validate_name
from tf24_td.visual_features import csv_columns

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
IR_PATH = ROOT / "data" / "raw" / "IR_0mm_24ch.wav"

requires_ir = pytest.mark.skipif(not IR_PATH.is_file(), reason="measured IR (gitignored) not present")


def test_default_name_sanitises_file_stem():
    assert default_name(Path("My Song (live).mp3")) == "My_Song_live"
    assert default_name(Path("beat-01.wav")) == "beat-01"
    assert default_name(Path("日本語.wav")) == "track"


@pytest.mark.parametrize("bad", ["", "a/b", "../x", "with space", "_lead"])
def test_validate_name_rejects_unsafe_names(bad):
    with pytest.raises(ValueError):
        validate_name(bad)


def test_td_relative_is_relative_to_td_folder(tmp_path):
    p = tmp_path / "data" / "processed" / "x_stereo.wav"
    assert td_relative(p, tmp_path) == "../data/processed/x_stereo.wav"


def _write_clip(path: Path, fs: int, seconds: float = 2.0, fmt: str | None = None) -> None:
    t = np.arange(int(fs * seconds)) / fs
    beat = (np.sin(2 * np.pi * 2.0 * t) > 0.95).astype(float)
    tone = np.sin(2 * np.pi * 2000.0 * t) * beat
    sf.write(str(path), 0.5 * np.stack([tone, 0.8 * tone], axis=1), fs, format=fmt)


@requires_ir
@pytest.mark.parametrize("ext,fmt", [("wav", None), ("mp3", "MP3")])
def test_prepare_track_outputs_td_pair(tmp_path, capsys, ext, fmt):
    src = tmp_path / f"in.{ext}"
    _write_clip(src, 44100, fmt=fmt)
    rc = main(
        [str(src), "--out-name", "clip", "--ir", str(IR_PATH), "--config-dir", str(CONFIG_DIR)]
        + ["--project-dir", str(tmp_path)]
    )
    assert rc == 0

    music = tmp_path / "data" / "raw" / "music" / "clip.wav"
    stereo = tmp_path / "data" / "processed" / "clip_stereo.wav"
    csv = tmp_path / "output" / "td_timeline" / "clip_td_60fps.csv"
    for p in (music, stereo, csv):
        assert p.is_file(), p
    assert sf.info(str(music)).samplerate == 48000 and sf.info(str(music)).channels == 1
    info = sf.info(str(stereo))
    assert info.samplerate == 48000 and info.channels == 2

    df = pd.read_csv(csv)
    assert list(df.columns) == csv_columns()
    assert len(df) == int(np.ceil(info.frames / 800))  # audio length <-> frame count

    out = capsys.readouterr().out
    assert "Audiofile = ../data/processed/clip_stereo.wav" in out
    assert "Csvfile   = ../output/td_timeline/clip_td_60fps.csv" in out


def test_prepare_track_reports_missing_input(tmp_path, capsys):
    assert main([str(tmp_path / "nope.mp3")]) == 2
    assert "not found" in capsys.readouterr().err
