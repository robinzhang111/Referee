import numpy as np
from edge.python_eval.mel_frontend import (
    FRAME_MN10_CONFIG, build_hann_window, build_kaldi_mel_filterbank, compute_log_mel, to_b1ft,
)


def test_contract():
    assert FRAME_MN10_CONFIG.sample_rate == 16000
    w = build_hann_window()
    assert w.shape == (512,) and not w[:56].any()
    np.testing.assert_array_equal(w, w[::-1])
    h = build_kaldi_mel_filterbank()
    assert h.shape == (128, 257) and not h[:, 256].any()
    assert 0 <= h.min() < h.max() <= 1
    x = np.zeros(160000, np.float32)
    mel = compute_log_mel(x)
    assert mel.dtype == np.float32 and mel.flags.c_contiguous
    np.testing.assert_allclose(mel, (np.log(1e-7) + 4.5) / 5, atol=2e-7)
    assert to_b1ft(mel).shape == (1, 1, 128, 1000)
    x[0] = 1
    np.testing.assert_array_equal(compute_log_mel(x), compute_log_mel(x))
