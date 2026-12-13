import numpy as np
import make_noise as mn
from tb_common import SR, write_wav


def tone(n=SR * 2):
    t = np.arange(n) / SR
    return (0.3 * np.sin(2 * np.pi * 500 * t) * (1 + np.sin(2 * np.pi * 3 * t)) / 2).astype(np.float32)


def test_snr_exact():
    x = tone()
    n = mn.background(len(x), "k", [])
    for snr in (10.0, 3.0):
        y = mn.mix_snr(x, n, snr)
        got = 10 * np.log10(mn.rms(x) ** 2 / mn.rms(y - x) ** 2)
        assert abs(got - snr) < 0.01


def test_deterministic():
    x = tone()
    for cond in ["quiet", "phone", "phone_tv", "phone_loud"]:
        a = mn.make_condition(x, cond, "clip1", [])
        b = mn.make_condition(x, cond, "clip1", [])
        assert np.array_equal(a, b) and len(a) == len(x)
    assert not np.array_equal(mn.make_condition(x, "phone_tv", "clip1", []),
                              mn.make_condition(x, "phone_tv", "clip2", []))


def test_phone_band_limited_and_dropouts():
    rng = np.random.default_rng(0)
    w = rng.standard_normal(SR * 2)
    p = mn.phone(w)
    spec = np.abs(np.fft.rfft(p)) ** 2
    f = np.fft.rfftfreq(len(p), 1 / SR)
    assert spec[f > 3800].sum() / spec.sum() < 0.01 and spec[f < 200].sum() / spec.sum() < 0.01
    d = mn.dropouts(np.ones(SR * 10), np.random.default_rng(1))
    frac = 1 - d.mean()
    assert 0.05 <= frac <= 0.06


def test_main_writes_four_conditions(tmp_path):
    write_wav(tmp_path / "clean" / "synthetic-x__s01.wav", tone())
    assert mn.main(["--clips", str(tmp_path)]) == 0
    for c in ["quiet", "phone", "phone_tv", "phone_loud"]:
        assert (tmp_path / c / "synthetic-x__s01.wav").exists()
    assert "noise_source" in (tmp_path / "noise_source.json").read_text()
