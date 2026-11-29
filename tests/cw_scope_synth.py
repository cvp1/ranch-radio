"""Scope lines for the CW activity finder: what an IC-7300's waveform
output looks like (475 points over the span, levels 0..160), with band
noise and signals placed by frequency. Not a test itself;
cw_activity_test.py imports it.

Keyed signals take their key state from tests/cw_synth.keying at each
line's time; a line sees a key-down if the key was down for any of the
line's interval (the radio's scope holds its peak per sweep).
"""
import numpy as np

import cw_synth

POINTS = 475


class Key:
    """A keyed signal's state at any time: text sent from t0, repeating every
    `every` seconds (a CQ loop) or once."""

    def __init__(self, text, wpm, t0=0.0, every=None, seed=1, jitter=0.0):
        self.parts = cw_synth.keying(text, wpm, jitter=jitter, seed=seed)
        self.len = sum(d for _, d in self.parts)
        self.edges = []
        t = 0.0
        for on, d in self.parts:
            if on:
                self.edges.append((t, t + d))
            t += d
        self.t0, self.every = t0, every

    def down(self, a, b):
        """Key down at any moment in [a, b)?"""
        for base in self._bases(a, b):
            for s, e in self.edges:
                if base + s < b and base + e > a:
                    return True
        return False

    def _bases(self, a, b):
        if self.every is None:
            return [self.t0] if self.t0 - 1 < b and a < self.t0 + self.len + 1 else []
        k0 = int(max(0, (a - self.t0) // self.every))
        return [self.t0 + k * self.every for k in range(k0, k0 + 2)]


def lines(seconds, center_hz, span_hz=50_000, fps=20, floor=30, noise=3.0, signals=(), dial=None, seed=1):
    """Yield (start_hz, end_hz, levels bytes, t). signals: dicts with
    kind 'cw' (key: Key, hz, level), 'carrier' (hz, level), 'ssb' (hz low
    edge, width, level), 'ft8' (hz, level, period, on_s). dial(t): the
    centre frequency at t, default fixed."""
    rng = np.random.default_rng(seed)
    dt = 1 / fps
    for i in range(int(seconds * fps)):
        t = i * dt
        c = dial(t) if dial else center_hz
        start, end = c - span_hz / 2, c + span_hz / 2
        f = np.linspace(start, end, POINTS)
        step = f[1] - f[0]
        v = floor + rng.normal(0, noise, POINTS)
        for s in signals:
            k = s["kind"]
            if k == "cw":
                if s["key"].down(t, t + dt):
                    _blip(v, f, step, s["hz"], s["level"])
            elif k == "carrier":
                _blip(v, f, step, s["hz"], s["level"])
            elif k == "ssb":
                m = (f >= s["hz"]) & (f <= s["hz"] + s["width"])
                v[m] += rng.uniform(0.2, 1.0, m.sum()) * s["level"]
            elif k == "ft8":
                if (t % s["period"]) < s["on_s"]:
                    _blip(v, f, step, s["hz"], s["level"])
        yield start, end, bytes(np.clip(v, 0, 160).astype(np.uint8)), t


def _blip(v, f, step, hz, level):
    i = int(round((hz - f[0]) / step))
    for d, g in ((0, 1.0), (-1, 0.5), (1, 0.5)):
        if 0 <= i + d < len(v):
            v[i + d] = max(v[i + d], 30 + level * g)
