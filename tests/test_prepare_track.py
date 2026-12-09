from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import soundfile as sf

from tf24_td.prepare_track import default_name, import_audio, main, td_relative, validate_name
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
    src_info = sf.info(str(music))
    assert src_info.samplerate == 48000 and src_info.channels == 2  # dry source, played as is in TD
    info = sf.info(str(stereo))
    assert info.samplerate == 48000 and info.channels == 2

    df = pd.read_csv(csv)
    assert list(df.columns) == csv_columns()
    assert len(df) == int(np.ceil(info.frames / 800))  # audio length <-> frame count

    out = capsys.readouterr().out
    assert "Audiofile = ../data/raw/music/clip.wav" in out  # dry source -> speakers
    assert "Csvfile   = ../output/td_timeline/clip_td_60fps.csv" in out  # convolved -> particles
    # the CSV is computed from the convolved signal: dry source + IR tail
    assert len(df) > np.ceil(src_info.frames / 800)


def test_import_audio_keeps_stereo_and_upmixes_mono(tmp_path):
    t = np.arange(4410) / 44100
    left, right = np.sin(2 * np.pi * 440 * t), 0.25 * np.sin(2 * np.pi * 660 * t)
    st = tmp_path / "st.wav"
    sf.write(str(st), 0.5 * np.stack([left, right], axis=1), 44100)
    import_audio(st, tmp_path / "out_st.wav")
    y, fs = sf.read(str(tmp_path / "out_st.wav"))
    assert fs == 48000 and y.shape[1] == 2
    assert np.abs(y[:, 0]).max() == pytest.approx(0.5, abs=0.02)  # L / R kept apart, not mixed
    assert np.abs(y[:, 1]).max() == pytest.approx(0.125, abs=0.02)

    mono = tmp_path / "mono.wav"
    sf.write(str(mono), 0.5 * left, 44100)
    import_audio(mono, tmp_path / "out_mono.wav")
    y, _ = sf.read(str(tmp_path / "out_mono.wav"))
    assert y.shape[1] == 2 and np.allclose(y[:, 0], y[:, 1])  # both speakers


def test_import_audio_leaves_existing_stereo_source_untouched(tmp_path):
    src = tmp_path / "data" / "raw" / "music" / "song.wav"
    src.parent.mkdir(parents=True)
    sf.write(str(src), np.zeros((441, 2)) + 0.1, 44100, subtype="PCM_16")
    before = src.read_bytes()
    import_audio(src, src)
    assert src.read_bytes() == before


ATTACKS = (48000, 96000 + 200)  # source samples -> frames 60 and 120 (round(n / 800))


@requires_ir
def test_emission_starts_on_the_source_attack_frame(tmp_path):
    """Avoffset = 0: the particles fire on the same frame as the attack in the dry source."""
    rng = np.random.default_rng(0)
    x = 1e-4 * rng.standard_normal(3 * 48000)
    for n0 in ATTACKS:
        burst = 4800
        x[n0 : n0 + burst] += 0.5 * rng.standard_normal(burst) * np.exp(-np.arange(burst) / 1200)
    src = tmp_path / "attacks.wav"
    sf.write(str(src), x, 48000, subtype="FLOAT")
    args = [str(src), "--out-name", "attacks", "--ir", str(IR_PATH), "--config-dir", str(CONFIG_DIR)]
    assert main(args + ["--project-dir", str(tmp_path)]) == 0

    df = pd.read_csv(tmp_path / "output" / "td_timeline" / "attacks_td_60fps.csv")
    for n0 in ATTACKS:
        k = round(n0 / 800)
        for band in ("1k", "2k", "4k"):
            e = df[f"emission_{band}"].to_numpy()
            assert e[k - 3 : k].max() < 0.05, (band, n0)  # silent before the attack
            assert e[k] > 0.5, (band, n0)  # fires on the attack frame itself


def test_prepare_track_reports_missing_input(tmp_path, capsys):
    assert main([str(tmp_path / "nope.mp3")]) == 2
    assert "not found" in capsys.readouterr().err
