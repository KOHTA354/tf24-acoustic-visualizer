from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import soundfile as sf

from tf24_td import acoustics as ac
from tf24_td.cli import main
from tf24_td.geometry import load_geometry, tight_frame_error, verify_tight_frame
from tf24_td.visual_features import BANDS, csv_columns, exp_smooth, unit_directions

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"
IR_PATH = ROOT / "data" / "raw" / "IR_0mm_24ch.wav"

requires_ir = pytest.mark.skipif(not IR_PATH.is_file(), reason="measured IR (gitignored) not present")


# --- geometry ---------------------------------------------------------------


def test_tight_frame_RtR_equals_4I():
    geom = load_geometry(CONFIG_DIR)
    R = geom.R
    assert R.shape == (12, 3)
    assert np.max(np.abs(R.T @ R - 4.0 * np.eye(3))) < 1e-12
    assert tight_frame_error(R) < 1e-12
    assert verify_tight_frame(R)
    np.testing.assert_allclose(geom.R_pinv, R.T / 4.0)
    # タイトフレーム疑似逆は左逆行列
    np.testing.assert_allclose(geom.R_pinv @ R, np.eye(3), atol=1e-12)


# --- physics / sign convention --------------------------------------------------


def test_intensity_points_along_propagation():
    """+x 方向へ伝搬する平面波（前方マイクに後方より遅れて到達）で I_x > 0 となること."""
    geom = load_geometry(CONFIG_DIR)
    fs, n = ac.FS, ac.FS // 2
    t = np.arange(n) / fs
    f0 = 2000.0
    # C-C 規約: u = -(Y+ - Y-)/rho c。+x へ伝搬 => 後方(-x)向きマイクが強い（カーディオイド）
    x24 = np.zeros((n, 24))
    s = np.sin(2 * np.pi * f0 * t)
    for ch, d in enumerate(geom.channel_dirs):
        x24[:, ch] = 0.5 * (1.0 - d[0]) * s  # 音源は -x 側（後ろ向きのマイクほど大）
    I_xyz, freqs = ac.intensity_xyz(x24, geom, hop_length=800)
    k = int(round(f0 / (fs / ac.N_FFT)))
    v = I_xyz[5:-5, k, :].mean(axis=0)
    assert v[0] > 0
    assert abs(v[1]) < 1e-6 * abs(v[0]) and abs(v[2]) < 1e-6 * abs(v[0])


def test_exp_smooth_and_hold():
    v = np.array([[1.0, 0, 0], [0, 0, 0], [0, 1.0, 0]])
    s = exp_smooth(v, 0.5)
    np.testing.assert_allclose(s[0], [1, 0, 0])
    np.testing.assert_allclose(s[1], [0.5, 0, 0])
    dirs = unit_directions(np.zeros((3, 3)), active=np.array([True, True, True]))
    np.testing.assert_allclose(dirs, np.tile([-1.0, 0, 0], (3, 1)))


# --- IR direct-sound delay -------------------------------------------------------


def test_direct_delay_finds_energy_peak_across_channels():
    ir = np.zeros((1000, 24))
    ir[123, :] = 0.8  # direct sound on every channel
    ir[400, :5] = 1.0  # louder single reflection on a few channels only
    assert ac.direct_delay(ir) == 123


def test_compensate_delay_shifts_direct_sound_to_source_time():
    music = np.zeros(2000)
    music[500] = 1.0
    ir = np.zeros((300, 24))
    ir[120, :] = 1.0
    y = ac.compensate_delay(ac.convolve_24ch(music, ir), ac.direct_delay(ir))
    assert int(np.argmax(np.abs(y[:, 0]))) == 500
    assert y.shape[0] == music.size + ir.shape[0] - 1 - 120
    with pytest.raises(ValueError):
        ac.compensate_delay(y, -1)


@requires_ir
def test_measured_ir_delay_is_about_20ms():
    delay = ac.direct_delay(ac.load_ir(IR_PATH))
    assert 0.015 * ac.FS <= delay <= 0.025 * ac.FS


# --- end-to-end -------------------------------------------------------------------


@pytest.fixture(scope="module")
def dummy_run(tmp_path_factory):
    proj = tmp_path_factory.mktemp("proj")
    rc = main(
        [
            "--generate-dummy",
            "--ir",
            str(IR_PATH),
            "--config-dir",
            str(CONFIG_DIR),
            "--project-dir",
            str(proj),
        ]
    )
    assert rc == 0
    return proj


@requires_ir
def test_end_to_end_outputs_exist(dummy_run):
    proj = dummy_run
    wav24 = proj / "data" / "processed" / "dummy_24ch.wav"
    stereo = proj / "data" / "processed" / "dummy_stereo.wav"
    csv = proj / "output" / "td_timeline" / "dummy_td_60fps.csv"
    for p in (proj / "data" / "raw" / "music" / "dummy.wav", wav24, stereo, csv):
        assert p.is_file() and p.stat().st_size > 0, p

    info24, info2 = sf.info(str(wav24)), sf.info(str(stereo))
    assert info24.samplerate == 48000 and info24.channels == 24
    assert info2.samplerate == 48000 and info2.channels == 2

    df = pd.read_csv(csv)
    assert list(df.columns) == csv_columns()
    # 音声長とフレーム数の一致（hop=800）
    assert len(df) == int(np.ceil(info24.frames / 800))
    np.testing.assert_allclose(df["time_s"].to_numpy(), df["frame"].to_numpy() / 60.0, atol=1e-8)


@requires_ir
def test_csv_has_no_nan_or_inf(dummy_run):
    df = pd.read_csv(dummy_run / "output" / "td_timeline" / "dummy_td_60fps.csv")
    values = df.to_numpy(dtype=np.float64)
    assert not np.isnan(values).any()
    assert np.isfinite(values).all()


@requires_ir
def test_direction_vectors_unit_norm(dummy_run):
    df = pd.read_csv(dummy_run / "output" / "td_timeline" / "dummy_td_60fps.csv")
    for b in BANDS:
        d = df[[f"dir_x_{b.name}", f"dir_y_{b.name}", f"dir_z_{b.name}"]].to_numpy()
        norms = np.linalg.norm(d, axis=1)
        assert np.all(np.abs(norms - 1.0) < 1e-6), b.name
        steps = np.degrees(np.arccos(np.clip(np.sum(d[1:] * d[:-1], axis=1) / (norms[1:] * norms[:-1]), -1, 1)))
        assert steps.max() <= 6.0 + 1e-3, b.name  # 1フレーム最大回転 6°
        for col in ("magnitude_visual", "emission", "direction_change", "curl_strength"):
            v = df[f"{col}_{b.name}"].to_numpy()
            assert v.min() >= 0.0 and v.max() <= 1.0, (col, b.name)
