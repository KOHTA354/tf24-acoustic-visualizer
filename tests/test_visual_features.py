import numpy as np

from tf24_td.visual_features import (
    BANDS,
    DIR_MAX_STEP_DEG,
    band_features,
    curl_strength,
    direction_change,
    exaggerate_deviation,
    onset_envelope,
    peak_hold_decay,
    slerp_follow,
)


def _angles_deg(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.degrees(np.arccos(np.clip(np.sum(a * b, axis=1), -1.0, 1.0)))


def test_band_parameters():
    assert {b.name: b.exaggeration for b in BANDS} == {"1k": 3.0, "2k": 4.0, "4k": 3.0}


def test_exaggerate_deviation_amplifies_without_flipping():
    rng = np.random.default_rng(1)
    base = np.array([-1.0, 0.0, 0.0])
    u = base + 0.15 * rng.standard_normal((600, 3))
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    out = exaggerate_deviation(u, k=4.0)
    np.testing.assert_allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-12)
    dev_in = _angles_deg(u, np.tile(base, (len(u), 1)))
    dev_out = _angles_deg(out, np.tile(base, (len(u), 1)))
    assert np.median(dev_out) > 2.0 * np.median(dev_in)
    assert np.all(out[:, 0] < 0.0)  # 伝搬方向（-x 側）は反転しない


def test_slerp_follow_limits_rotation_and_holds():
    target = np.tile([1.0, 0.0, 0.0], (100, 1))  # 初期 [-1,0,0] の真逆
    active = np.ones(100, dtype=bool)
    active[:10] = False
    out = slerp_follow(target, active)
    np.testing.assert_allclose(out[:10], np.tile([-1.0, 0, 0], (10, 1)))
    steps = _angles_deg(out[1:], out[:-1])
    assert steps.max() <= DIR_MAX_STEP_DEG + 1e-6
    np.testing.assert_allclose(np.linalg.norm(out, axis=1), 1.0, atol=1e-12)
    assert out[-1, 0] > 0.99  # 最終的に追従する


def test_direction_change_full_scale_is_max_step():
    angles = np.radians([0.0, 3.0, 9.0])  # 累積角: 0°, 3°, 9° → 差分 3°, 6°
    dirs = np.stack([np.cos(angles), np.sin(angles), np.zeros(3)], axis=1)
    np.testing.assert_allclose(direction_change(dirs), [0.0, 0.5, 1.0], atol=1e-9)
    big = np.array([[1.0, 0, 0], [0, 1.0, 0]])  # 90° → clip
    np.testing.assert_allclose(direction_change(big), [0.0, 1.0])


def test_onset_responds_to_attacks():
    n = 600
    raw = np.full((n, 3), 1e-3)
    for s in range(60, n, 120):  # 2 秒周期のビート
        raw[s : s + 10, 0] = 1.0
    onset, _, _ = onset_envelope(raw, alpha=12.0, fps=60)
    assert onset.max() == 1.0 and onset.min() >= 0.0
    assert onset[61] > 0.5 and onset[50] < 0.1
    np.testing.assert_allclose(peak_hold_decay(np.array([1.0, 0.0, 0.0]), 0.5), [1.0, 0.5, 0.25])


def test_curl_strength_range():
    rng = np.random.default_rng(2)
    n = 400
    curl = curl_strength(rng.uniform(0, 0.05, n), np.ones(n), rng.uniform(0, 1, n), rng.uniform(0, 1, n), 0.86)
    assert curl.min() >= 0.0 and curl.max() <= 1.0 and curl.max() > 0.9


def test_band_features_on_beats():
    """拍ごとに強度が立ち上がる合成 I_xyz で emission が飽和せずビートに追従すること."""
    fps, n = 60, 900
    freqs = np.arange(200) * 23.4375
    rng = np.random.default_rng(3)
    env = np.full(n, 0.05)
    for s in range(30, n, 90):
        env[s : s + 40] += np.exp(-np.arange(40) / 8.0)
    I_xyz = np.zeros((n, len(freqs), 3))
    I_xyz[..., 0] = -env[:, None]
    I_xyz[..., 1:] = 0.05 * env[:, None, None] * rng.standard_normal((n, len(freqs), 2))
    for b in BANDS:
        f = band_features(I_xyz, freqs, b, fps)
        em = f["emission"]
        assert 0.0 <= em.min() and em.max() <= 1.0
        assert np.mean(em >= 0.95 * em.max()) < 0.3
        assert em[30:40].max() > em[80:90].max()  # 拍頭 > 拍の終わり
        d = np.stack([f["dir_x"], f["dir_y"], f["dir_z"]], axis=1)
        np.testing.assert_allclose(np.linalg.norm(d, axis=1), 1.0, atol=1e-9)
        assert np.all(d[:, 0] < 0.0)
