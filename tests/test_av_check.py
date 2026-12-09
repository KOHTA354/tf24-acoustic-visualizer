import shutil
import subprocess

import numpy as np
import pytest

from tf24_td.av_check import TARGETS, evaluate, flicker, frame_stats, judge, lagged_corr, main

FPS = 30
FS = 48000


def _synthetic(n=300, react=True, lag=0, background=0.0, seed=0, rise=1.6, floor=15):
    """Audio with beats; video whose lit area / brightness follows the beat envelope (or not).

    The lit area grows by at most `rise` x per frame above a dim `floor` (below the lit threshold), like particles
    bursting out of the source; rise=None, floor=0 is a whole-frame strobe (the full jump in one frame).
    """
    rng = np.random.default_rng(seed)
    hop = FS // FPS
    env = np.full(n, 0.02)
    for k in range(10, n, 30):  # one beat per second, decaying over ~0.2 s
        env[k : k + 12] += 0.6 * np.exp(-np.arange(min(12, n - k)) / 3.0)
    audio = np.repeat(env, hop) * rng.standard_normal(n * hop)
    vis = env.copy()
    if rise is not None:  # rate-limited attack, free release
        for t in range(1, n):
            vis[t] = min(env[t], vis[t - 1] * rise)
    vis = np.roll(vis, lag) if react else np.full(n, env.mean())
    frac = np.clip(background + 0.8 * vis / vis.max(), 0, 1)  # share of lit pixels
    gray = np.where(rng.random((n, 18, 32)) < frac[:, None, None], 200, floor).astype(np.uint8)
    return gray, audio.astype(np.float32)


def test_reactive_video_passes_and_static_fog_fails():
    m = evaluate(frame_stats(*_synthetic(react=True), FPS))
    ok = judge(m)
    assert all(ok.values()), m
    assert m["contrast_ratio"] > 3 and m["loudness_corr"] > 0.8

    fog = evaluate(frame_stats(*_synthetic(react=False, background=0.4), FPS))
    ok = judge(fog)
    assert not ok["lit_median_pct"] and not ok["contrast_ratio"] and not ok["loudness_corr"]


def test_lag_is_reported_in_ms_with_video_late_positive():
    m0 = evaluate(frame_stats(*_synthetic(lag=0), FPS))
    m = evaluate(frame_stats(*_synthetic(lag=3), FPS))
    assert m["loudness_lag_ms"] - m0["loudness_lag_ms"] == pytest.approx(3 / FPS * 1000)


def test_whole_frame_strobe_fails_flicker_but_burst_passes():
    strobe = evaluate(frame_stats(*_synthetic(rise=None, floor=0), FPS))
    assert strobe["flicker_p99"] > TARGETS["flicker_p99"][1] and not judge(strobe)["flicker_p99"]
    burst = evaluate(frame_stats(*_synthetic(), FPS))
    assert judge(burst)["flicker_p99"] and judge(burst)["onset_corr"]


def test_flicker_window_is_fps_independent():
    l30 = np.array([2.0, 2.0, 20.0, 20.0])
    l60 = np.array([2.0, 2.0, 2.0, 2.0, 11.0, 20.0, 20.0, 20.0])  # the same jump spread over two 60 fps frames
    assert flicker(l30, 30).max() == pytest.approx(7.0)
    assert flicker(l60, 60).max() == pytest.approx(7.0)


def test_lagged_corr_finds_shift():
    x = np.sin(np.linspace(0, 20, 200)) + np.random.default_rng(1).normal(0, 0.1, 200)
    c, lag = lagged_corr(x, np.roll(x, 2), 5)
    assert lag == 2 and c > 0.95


def test_targets_cover_reported_metrics():
    m = evaluate(frame_stats(*_synthetic(), FPS))
    assert set(TARGETS) <= set(m)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_cli_on_encoded_movie(tmp_path, capsys):
    gray, audio = _synthetic(n=90)
    raw, wav, mov = tmp_path / "v.raw", tmp_path / "a.f32", tmp_path / "m.mov"
    raw.write_bytes(np.ascontiguousarray(gray).tobytes())
    wav.write_bytes(audio.tobytes())
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "32x18", "-r", str(FPS)]
        + ["-i", str(raw), "-f", "f32le", "-ar", str(FS), "-ac", "1", "-i", str(wav)]
        + ["-c:v", "ffv1", "-c:a", "pcm_s16le", "-shortest", str(mov)],
        check=True,
    )
    rc = main([str(mov), "--json", str(tmp_path / "r.json")])
    out = capsys.readouterr().out
    assert "発光率" in out and (tmp_path / "r.json").is_file()
    assert rc in (0, 1)


def test_cli_missing_file(tmp_path, capsys):
    assert main([str(tmp_path / "nope.mov")]) == 2
