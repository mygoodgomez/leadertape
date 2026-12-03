"""Finding a reference clip (an Apple preview or a Bandcamp stream) inside the recording.

Both are reduced to the frame-to-frame change of 32 log-spaced band levels, which ignores overall
gain and EQ. A clip is then slid across the recording, scoring the Pearson correlation per band.
"""

from dataclasses import dataclass

import numpy as np
from scipy.signal import fftconvolve, stft

from .audio import ANALYSIS_SR

HOP = 400                       # 50 ms at 8 kHz
HOP_S = HOP / ANALYSIS_SR
N_BANDS = 32
IDENTIFIED = 0.5                # score at or above which a clip counts as found


def features(x: np.ndarray) -> np.ndarray:
    f, _, z = stft(x, ANALYSIS_SR, nperseg=1024, noverlap=1024 - HOP, boundary=None, padded=False)
    mag = np.abs(z)
    edges = np.searchsorted(f, np.geomspace(40, 3900, N_BANDS + 1))
    bands = np.stack([mag[edges[i]:max(edges[i + 1], edges[i] + 1)].mean(axis=0) for i in range(N_BANDS)])
    return np.diff(np.log(bands + 1e-6), axis=1)


@dataclass
class Match:
    time: float          # where the clip's first frame lines up in the recording (s)
    score: float         # mean per-band correlation, 0..1
    runner_up: float     # best score more than 20 s away from `time`


def locate(recording_feats: np.ndarray, clip: np.ndarray, max_clip_seconds: float = 30.0) -> Match:
    """Where `clip` (mono audio at ANALYSIS_SR) best matches the recording."""
    clip = clip[: int(max_clip_seconds * ANALYSIS_SR)]
    p = features(clip)
    m = p.shape[1]
    x = recording_feats
    if m < 20 or x.shape[1] <= m:
        return Match(0.0, 0.0, 0.0)
    total = np.zeros(x.shape[1] - m + 1)
    kernel = np.ones(m)
    for b in range(N_BANDS):
        pb = p[b] - p[b].mean()
        sd = pb.std()
        if sd == 0:
            continue
        pb /= sd
        xb = x[b].astype(np.float64)
        num = fftconvolve(xb, pb[::-1], mode="valid")
        s1 = fftconvolve(xb, kernel, mode="valid")
        s2 = fftconvolve(xb * xb, kernel, mode="valid")
        var = np.maximum(s2 / m - (s1 / m) ** 2, 1e-12)
        total += num / (m * np.sqrt(var))
    total /= N_BANDS
    best = int(np.argmax(total))
    far = np.abs(np.arange(len(total)) - best) > int(20 / HOP_S)
    runner = float(total[far].max()) if far.any() else 0.0
    return Match(time=best * HOP_S, score=float(total[best]), runner_up=runner)
