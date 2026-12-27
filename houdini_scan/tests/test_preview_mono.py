import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import preview_mono as P  # noqa: E402


def test_fade_is_off_before_and_black_after():
    assert P.fade_out(5.0, None) == 1.0
    values = [P.fade_out(t, (61.6, 64.0)) for t in (0, 61.6, 62.0, 62.8, 63.5, 64.0, 70)]
    assert values[:2] == [1.0, 1.0] and values[-2:] == [0.0, 0.0] and abs(values[3] - 0.5) < 1e-6
    assert values == sorted(values, reverse=True)


def test_ordered_keeps_the_order():
    assert list(P.ordered(lambda x: x * x, range(50), 3)) == [x * x for x in range(50)]


def test_layer_gain_and_grade():
    flow = np.zeros((2, 2, 3), "f4")
    flow[..., 0] = 0.1
    base = P.mono(flow, (0.005, 1.3))
    assert (P.mono(flow, (0.005, 1.3), (1.2, 0.3, 1.6)) > base).all()
    assert (P.mono(flow, (0.005, 1.3), tuple(P.GAIN.values())) == base).all()
