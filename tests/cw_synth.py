"""Test signals for the CW skimmer: text keyed as Morse at 16 kHz the way a
transmitter (or a hand on a straight key) sends it. Not a test itself;
cw_skimmer_test.py imports it.

The keying is written here from PARIS timing, independently of the
skimmer: elements and gaps are placed in seconds from the spec, with an
operator's "fist" (each length off by a random fraction, dahs longer or
shorter than 3 dits), Farnsworth spacing, a soft key (raised-cosine edges),
slow fading (QSB), drift, and white noise at a stated SNR. The character
table is cw_id.MORSE for letters, digits and '/', which predates the
skimmer's own table (cw_morse); the rest come from cw_morse, and a test
checks the two agree where both have the character.
"""
import numpy as np

import cw_id
import cw_morse

RATE = 16_000


def code(token):
    if token in cw_id.MORSE:
        return cw_id.MORSE[token]
    return cw_morse.code_of(token)


def keying(text, wpm=20.0, eff_wpm=None, jitter=0.0, dah=3.0, seed=1):
    """[(on, seconds)] for text: tokens split as cw_morse.tokens does."""
    rng = np.random.default_rng(seed)
    u = 1.2 / wpm
    if eff_wpm is None or eff_wpm >= wpm:
        s = u
    else:   # ARRL Farnsworth: the extra time goes into the 19 units of spacing per PARIS
        s = ((60 * wpm - 37.2 * eff_wpm) / (wpm * eff_wpm)) / 19

    def vary(t):
        return max(t * 0.25, t * (1 + jitter * rng.standard_normal())) if jitter else t

    out = []
    toks = cw_morse.tokens(text)
    for i, t in enumerate(toks):
        if t == " ":
            continue
        if i:
            out.append((False, vary(7 * s if toks[i - 1] == " " else 3 * s)))
        for j, e in enumerate(code(t)):
            if j:
                out.append((False, vary(u)))
            out.append((True, vary(u if e == "." else dah * u)))
    return out


def audio(parts, pitch=700.0, amp=0.3, snr_db=None, noise_bw=500.0, lead_s=2.5, tail_s=3.0,
          qsb_db=0.0, qsb_hz=0.1, drift_hz=0.0, edge_ms=5.0, seed=1):
    """Keyed tone as float samples in -1..1. snr_db: tone power over the
    noise power in noise_bw Hz (white noise across the whole 8 kHz)."""
    rng = np.random.default_rng(seed + 1000)
    total = int((lead_s + sum(d for _, d in parts) + tail_s) * RATE)
    env = np.zeros(total)
    t = lead_s
    edge = max(1, int(edge_ms / 1000 * RATE))
    for on, d in parts:
        a, b = int(round(t * RATE)), int(round((t + d) * RATE))
        t += d
        if on and b > a:
            n = b - a
            e = min(edge, n // 2)
            w = np.ones(n)
            if e:
                r = 0.5 - 0.5 * np.cos(np.pi * np.arange(e) / e)
                w[:e], w[n - e:] = r, r[::-1]
            env[a:b] = w
    time = np.arange(total) / RATE
    if qsb_db:
        env *= 10 ** ((qsb_db / 20) * 0.5 * (np.sin(2 * np.pi * qsb_hz * time) - 1))
    freq = pitch + drift_hz * time / max(time[-1], 1e-9)
    phase = 2 * np.pi * np.cumsum(freq) / RATE
    x = amp * env * np.sin(phase)
    if snr_db is not None:
        tone_power = amp ** 2 / 2
        noise_power_total = tone_power / 10 ** (snr_db / 10) * (RATE / 2) / noise_bw
        x = x + rng.standard_normal(total) * np.sqrt(noise_power_total)
    return x


def mix(*signals):
    n = max(len(s) for s in signals)
    out = np.zeros(n)
    for s in signals:
        out[:len(s)] += s
    return out


def pcm(x):
    return (np.clip(x, -1, 1) * 32767).astype("<i2")


def cer(got, want):
    """Character error rate: edit distance over the wanted text's length
    (spaces count: a word broken in two is an error)."""
    a, b = " ".join(got.split()), " ".join(want.split())
    d = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(b) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] != b[j - 1]))
            prev = cur
    return d[len(b)] / max(1, len(b))


def voice(seconds, f0=140.0, amp=0.3, seed=1, top_hz=3000.0):
    """Voice-like audio (the negative case a skimmer must not read): a
    harmonic series on a wandering pitch, shaped by two moving formants and
    switched on and off in syllables of random length, as SSB phone sounds
    in a receiver's passband (2026-11-29: real 40 m LSB audio read as CW)."""
    rng = np.random.default_rng(seed + 2000)
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    pitch = f0 * (1 + 0.08 * np.sin(2 * np.pi * 0.7 * t) + 0.03 * rng.standard_normal(n).cumsum() / np.sqrt(n))
    phase = 2 * np.pi * np.cumsum(pitch) / RATE
    f1 = 600 + 250 * np.sin(2 * np.pi * 1.3 * t)
    f2 = 1700 + 500 * np.sin(2 * np.pi * 0.9 * t + 1)
    x = np.zeros(n)
    for k in range(1, int(top_hz / f0) + 1):
        fk = k * pitch
        w = np.exp(-((fk - f1) / 300) ** 2) + 0.6 * np.exp(-((fk - f2) / 400) ** 2) + 0.05
        x += w * np.sin(k * phase)
    env = np.zeros(n)
    i = 0
    while i < n:
        on = int(rng.lognormal(np.log(0.18), 0.5) * RATE)
        off = int(rng.lognormal(np.log(0.12), 0.6) * RATE)
        env[i:i + on] = 1.0
        i += on + off
    edge = int(0.01 * RATE)
    env = np.convolve(env, np.ones(edge) / edge, mode="same")
    x *= env
    return amp * x / (np.abs(x).max() or 1)


def random_keying(seconds, pitch=700.0, amp=0.3, seed=1, lo_s=0.02, hi_s=0.40):
    """A tone switched on and off at random lengths: keyed, but not Morse."""
    rng = np.random.default_rng(seed + 3000)
    parts, t = [], 0.0
    while t < seconds:
        on, off = rng.uniform(lo_s, hi_s), rng.uniform(lo_s, hi_s)
        parts += [(True, on), (False, off)]
        t += on + off
    return audio(parts, pitch=pitch, amp=amp, lead_s=0.5, tail_s=0.5, seed=seed)


def fsk(seconds, mark=650.0, shift=170.0, baud=45.45, amp=0.3, snr_db=None, seed=1, lead_s=0.5):
    """RTTY-like FSK (the negative case a skimmer must not read as two CW
    stations): random 5-bit characters, each a start bit (space), five data
    bits and 1.5 stop bits (mark), the tone switching between mark and
    mark - shift with continuous phase and never off (2026-11-29, 14.105 MHz:
    one FSK signal shown as two "32 WPM" channels 150 Hz apart, all E I S T)."""
    rng = np.random.default_rng(seed + 4000)
    bit = RATE / baud
    freqs = []
    while len(freqs) < (seconds - lead_s) * RATE:
        bits = [0] + list(rng.integers(0, 2, 5)) + [1, 1]
        for i, b in enumerate(bits):
            n = int(round(bit * (0.5 if i == 7 else 1)))
            freqs += [mark if b else mark - shift] * n
    lead = int(lead_s * RATE)
    f = np.concatenate([np.full(lead, mark), np.asarray(freqs[:int((seconds - lead_s) * RATE)])])
    x = amp * np.sin(2 * np.pi * np.cumsum(f) / RATE)
    if snr_db is not None:
        noise_power_total = amp ** 2 / 2 / 10 ** (snr_db / 10) * (RATE / 2) / 500.0
        x = x + np.random.default_rng(seed + 5000).standard_normal(len(x)) * np.sqrt(noise_power_total)
    return x
