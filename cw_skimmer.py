"""CW skimmer: every Morse signal in a radio's receive audio, found and
decoded at once. Pure (numpy, no I/O): the CW add-on feeds it the radio's
/audio (16 kHz s16le mono) and shows what it returns.

How it hears
- A short-time spectrum: 256-point Hann frames every 4 ms (62.5 Hz bins),
  so a 40 WPM dit (30 ms) still spans several frames.
- Finding signals (every 0.5 s, over the last 2 s): a bin is a CW signal
  when its loud moments stand well above the band's noise floor
  (`detect_db`) AND well above its own quiet moments (`contrast_db`): a
  keyed signal goes on and off, a carrier or a birdie does not. Each one
  becomes a channel with its own decoder; a channel with nothing keyed for
  `idle_s` is dropped.
- Each channel's level is the power of its bin and both neighbours, so a
  signal between two bins, or drifting, is still whole. Its key-down level
  and noise level are tracked separately (fast on marks, slow on spaces),
  and it keys at 60 % of the way up and unkeys at 40 % (hysteresis): fading
  (QSB) moves both levels and the decision with them.
- A key-down or key-up shorter than a third of a dit (at least 2 frames)
  is a noise spike, folded into what surrounds it.

How it reads
- Speed is measured, not assumed: recent key-downs are split into two
  groups (dits and dahs, whose lengths must differ by 2x..4.5x); with only
  one kind heard, the gaps inside characters (one dit long) set it. Until
  the first measurement, characters are held and then decoded with it, so
  the first letters of a CQ come out right at any speed (5..60 WPM).
- Gaps: under 2 dits is inside a character; longer ends the character
  (shown at once, not when the next one starts). A word gap is over 5
  dits, or over 1.6x the typical character gap once enough have been
  heard, which keeps Farnsworth-spaced code (long gaps between characters)
  from breaking into one-letter words.
- Characters through cw_morse: punctuation, and prosigns as <AR>, <SK>,
  <KN>, <AS>, <HH>; a sound with no meaning shows as a bullet.

Measured with tests/cw_synth.py (independently keyed signals; see
tests/cw_skimmer_test.py for the limits each test holds).
"""
from collections import deque

import numpy as np

import cw_morse

RATE = 16_000
NFFT = 256
HOP = 64
FRAME_S = HOP / RATE                  # 4 ms
BIN_HZ = RATE / NFFT                  # 62.5 Hz
HISTORY = 500                         # frames looked back over to find signals (2 s)
DETECT_EVERY = 125                    # frames between searches (0.5 s)
MIN_DIT, MAX_DIT = 1.2 / 60 / FRAME_S, 1.2 / 5 / FRAME_S   # 60 WPM .. 5 WPM, in frames
START_DIT = 1.2 / 20 / FRAME_S        # before the first measurement: 20 WPM
TEXT_MAX = 4000                       # characters kept per channel
MASK_BINS = 4                         # a stronger signal this close (250 Hz) ...
MASK_DB = 25                          # ... hides anything this far below it: its keying sidebands
RANGE_DB = 50                         # and nothing this far below the strongest is a signal (its clicks)
# Squelch, key-down level over noise level (amplitude). Measured 2026-11-29
# on tests/cw_synth.py: noise alone reads 2.1..2.8 (99th percentile 2.77), a
# 3 dB signal 2.4..2.9, 6 dB 3.2..3.8. Over SQUELCH it always decodes; down
# to SQUELCH_SEEN only while the search still finds a keyed signal there.
SQUELCH = 2.8
SQUELCH_SEEN = 2.3
SEEN_S = 1.0                          # "still found": by a search this recent
# Keying quality: the share of recent key-downs that are a dit or a dah long
# and gaps inside characters a dit long, at the channel's measured speed. CW
# is built of those two lengths; voice harmonics and noise switch on and off
# at every length. A channel's text is shown only while it reads as keyed
# (2026-11-29, live on 40 m LSB phone: twelve voice "channels" of E T I junk).
# Measured on tests/cw_synth.py (2026-11-29), share within the tight windows
# below: CW 0.80+ at its 5th percentile (clean, a 15 % fist, 3 dB SNR,
# fading); voice 0.73 and random keying 0.64 at their 95th. The spread of
# the dit and dah groups (coefficient of variation) is CW's 0.29 at its
# 95th percentile, voice's 0.22..0.50.
QUALITY_ON, QUALITY_OFF, QUALITY_MIN_MARKS, SPREAD_MAX = 0.78, 0.62, 8, 0.32
QUALITY_HOLD = 3                      # judgements in a row over QUALITY_ON before text shows
# Voice: every harmonic of one voice keys on the same syllables; separate CW
# stations key independently. Channels whose key state over the last 2 s
# correlates at SYNC_CORR or more are voice (not shown) for SYNC_HOLD_S.
SYNC_CORR, SYNC_HOLD_S, HIST_STEP = 0.6, 3.0, 4
# FSK (RTTY, packet): one carrier switching between two tones, so its mark
# and space read as two channels whose power moves in opposite step. Judged
# on the raw power of each channel's bins over the last 2 s (log, averaged
# over HIST_STEP frames), not on the decoders' key state, which takes ~3 s
# to settle. Measured on tests/cw_synth.py (2026-11-29): RTTY pairs -0.82 to
# -0.98 from their first search, clean to 6 dB SNR; two independent CW
# stations never under -0.16. Channels FSK_MIN_HZ..FSK_MAX_HZ apart, within
# FSK_LEVEL_DB of each other (mark and space are one carrier: a much weaker
# neighbour ducked by the receiver's AGC on a strong one's key-downs is not
# FSK) and at FSK_CORR or below are not shown (2026-11-29, live on 14.105:
# one FSK signal as two "32 WPM" channels 150 Hz apart, all E I S T).
FSK_CORR, FSK_MIN_HZ, FSK_MAX_HZ, FSK_LEVEL_DB = -0.6, 100.0, 1000.0, 12.0
# Text with no Morse in it: a channel whose recent characters are almost all
# one- to five-dit sounds (E I S H 5), a lone dah (T) or bullets (no
# character) is chopping a data stream or noise into short bits, not CW.
# Real CW uses the whole alphabet: the QSO and CQ texts in the tests read
# 0.06..0.30; FSK leaked as "E EEE EEEE I EI" and "EE IE SE HI HS" (1.0).
# A new channel shows nothing until FIRST_SEARCHES searches have run since
# it was found, so a mark found a search before its space (or the other way
# round) is paired before it says anything; its text is held, not lost.
# 2026-11-29: without it 7 of 32 synthetic RTTY runs leaked 3..7 characters.
FIRST_SEARCHES = 2
JUNK_CHARS = frozenset("EISH5T") | {cw_morse.UNKNOWN}
JUNK_SHARE, JUNK_MIN, JUNK_WINDOW = 0.7, 10, 24
FLOOR_MIN = 1e-8                      # a silent (digital zero) band's floor: about 16-bit quantisation


class Channel:
    """One signal's decoder: levels, key state, speed, and the text so far.

    Until its speed is measured and a few character gaps are heard, a channel
    keeps the raw key-downs and key-ups (`raw`) and shows nothing; then it
    reads them all again with what it measured (where characters and words
    end included) and runs live from there."""

    def __init__(self, cid, k, hz, hi, lo, frame):
        self.id, self.k, self.hz = cid, k, hz
        self.k0 = k                           # where it was found: it may drift one bin either side
        self.hi, self.lo = max(hi, lo * 1.5, 1e-9), max(lo, 1e-9)
        self.on, self.run, self.cand = False, 0, 0
        self.dit, self.locked = START_DIT, False
        self.marks = deque(maxlen=16)
        self.elem_gaps = deque(maxlen=24)
        self.gaps = deque(maxlen=24)          # gaps between characters and words, in dits (a speed change keeps them true)
        self.raw = []                         # ("m"|"g", frames) while holding; None once live
        self.code = []                        # this character's key-down lengths (frames)
        self.char_done = self.word_done = True
        self.text = ""
        self.born = self.seen = self.last_mark = self.found = frame
        self.chars = 0
        self.credible = False                 # reads as keyed CW now (QUALITY_*)
        self.good_run = 0                     # judgements in a row over QUALITY_ON
        self.hist = deque(maxlen=int(2.0 / FRAME_S / HIST_STEP))   # key state, every HIST_STEP frames
        self.sync_until = -1                  # moving in step with another channel (voice) until this frame
        self.ever_credible = False
        self.shown = 0                        # how much of text the pages have been given
        self.box = deque(maxlen=1)
        self.recent = deque(maxlen=250)       # smoothed levels, the last 25 dits (at least 1 s)
        self.frame = frame

    # --- what the panel shows

    @property
    def live(self):
        return self.raw is None

    @property
    def wpm(self):
        return round(1.2 / (self.dit * FRAME_S), 1)

    @property
    def snr_db(self):
        return round(20 * np.log10(self.hi / self.lo), 1)

    def status(self):
        return {"id": self.id, "hz": round(self.hz, 1), "wpm": self.wpm if self.locked else None,
                "snr_db": self.snr_db, "keyed": self.on, "credible": self.credible,
                "quality": round(self.quality(), 2), "text": self.text[-200:]}

    def quality(self):
        """0..1: the share of recent key-downs within 30 % of a dit or 25 %
        of a dah, and gaps inside characters within 35 % of a dit, at the
        measured speed; 0 when the dits and dahs spread wider than CW's
        (SPREAD_MAX) or too few have been heard (QUALITY_*)."""
        if len(self.marks) < QUALITY_MIN_MARKS or not self.locked:
            return 0.0
        d = self.dit
        good = sum(1 for m in self.marks if abs(m / d - 1) <= 0.30 or abs(m / (3 * d) - 1) <= 0.25)
        good += sum(1 for g in self.elem_gaps if abs(g / d - 1) <= 0.35)
        q = good / (len(self.marks) + len(self.elem_gaps))
        split = _two_groups(self.marks, 2.0, 4.5)
        if split:
            a = np.sort(np.asarray(self.marks, dtype=float))
            ns = split[2]
            spread = max(a[:ns].std() / a[:ns].mean(), a[ns:].std() / a[ns:].mean())
            if spread > SPREAD_MAX:
                return 0.0
        return q

    def judge(self):
        """Update credible from quality(), with hysteresis: QUALITY_HOLD
        judgements in a row over QUALITY_ON to show, under QUALITY_OFF (or in
        step with another channel: voice) to stop."""
        q = self.quality()
        voice = (self.frame <= self.sync_until or self.junk()
                 or self.frame < self.found + FIRST_SEARCHES * DETECT_EVERY)
        self.good_run = self.good_run + 1 if q >= QUALITY_ON and not voice else 0
        if not self.credible and self.good_run >= QUALITY_HOLD:
            self.credible = self.ever_credible = True
        elif self.credible and (q < QUALITY_OFF or voice):
            self.credible = False
        return self.credible

    def junk(self):
        """The last JUNK_WINDOW characters are mostly JUNK_CHARS: no Morse in it."""
        s = self.text[-4 * JUNK_WINDOW:].replace(" ", "")[-JUNK_WINDOW:]
        return len(s) >= JUNK_MIN and sum(c in JUNK_CHARS for c in s) >= JUNK_SHARE * len(s)

    def unshown(self):
        """Text the pages have not had, once it reads as CW ('' otherwise)."""
        if not self.judge() or self.shown >= len(self.text):
            # Text trims from the front at TEXT_MAX: keep the mark in range.
            self.shown = min(self.shown, len(self.text))
            return ""
        s, self.shown = self.text[self.shown:], len(self.text)
        return s

    # --- one frame

    def feed(self, x, frame, present=True):
        """x: this frame's level; present: the search still finds a keyed
        signal here. Returns the text it completed ('' mostly)."""
        # Average over a quarter of a dit: noise averages down, a dit does not.
        n = max(1, int(self.dit / 4))
        if self.box.maxlen != n:
            self.box = deque(self.box, maxlen=n)
        self.box.append(x)
        x = sum(self.box) / len(self.box)
        self.frame = frame
        # Levels from the last 25 dits (at least 1 s), every 8 frames: noise
        # is the 20th percentile (CW is keyed under ~70 % of the time); the
        # key-down level is the median of what lies in the top half of the
        # range, which a noise spike hardly moves. A fade (QSB) takes both
        # down with it (2026-11-29: a level set only on key-downs lost 40 %
        # of a 15 dB fade; the loudest moment instead lost noisy signals).
        window = max(250, int(25 * self.dit))
        if self.recent.maxlen != window:
            self.recent = deque(self.recent, maxlen=window)
        self.recent.append(x)
        if frame % 8 == 0 and len(self.recent) >= 50:
            # The key-down level from the last 10 dits only: on a falling
            # fade a longer look back held the threshold above dits that had
            # already gone quieter (2026-11-29, errors every fade's slope).
            self.hi, self.lo = _levels(np.fromiter(self.recent, dtype=np.float32, count=len(self.recent)),
                                       self.dit)
        span = self.hi - self.lo
        open_ = self.hi >= self.lo * (SQUELCH_SEEN if present else SQUELCH)
        raw = open_ and x > (self.lo + (0.4 if self.on else 0.6) * span)
        if frame % HIST_STEP == 0:
            self.hist.append(1.0 if self.on else 0.0)
        out = ""
        glitch = max(2, int(self.dit / 3))
        if raw != self.on:
            self.cand += 1
            if self.cand >= glitch:              # a real change of state
                done, self.run, self.cand = self.run, self.cand, 0
                self.on = raw
                out += self._gap_ended(done) if raw else self._mark_ended(done, frame)
        else:
            self.run += self.cand + 1            # a spike folded back in
            self.cand = 0
        if not self.on:
            out += self._in_gap(self.run + self.cand)
        return out

    def _mark_ended(self, n, frame):
        self.marks.append(n)
        self.last_mark = frame
        self.char_done = self.word_done = False
        self._measure()
        if not self.live:
            self.raw.append(("m", n))
            if sum(1 for k, _ in self.raw if k == "m") >= 40:
                return self._release(char_open=True)      # never hold forever
            return ""
        self.code.append(n)
        if len(self.code) > 9:                   # no character is this long: noise or a stuck key
            self.code = []
            return self._emit([cw_morse.UNKNOWN])
        return ""

    def _gap_ended(self, n):
        if not self.marks:
            return ""                            # the quiet before the first key-down is no gap
        if n < 2 * self.dit:
            self.elem_gaps.append(n)
        elif n < 60 * self.dit:
            self.gaps.append(n / self.dit)
        if not self.live:
            self.raw.append(("g", n))
            if self.locked and sum(1 for k, g in self.raw if k == "g" and g >= 2 * self.dit) >= 3:
                return self._release(char_open=n < 2 * self.dit)
        return ""

    def _in_gap(self, n):
        if not self.live:
            # A long pause ends the hold: the over is done, show what came.
            # 40 dits: Farnsworth code's word gaps run ~35 (25/10 WPM).
            if self.locked and self.raw and n >= 40 * self.dit:
                self.char_done = self.word_done = True
                return self._release(char_open=False) + " "
            return ""
        out = ""
        if not self.char_done and n >= 2 * self.dit:
            self.char_done = True
            if self.code:
                out += self._emit([self._read(self.code)])
                self.code = []
        if self.char_done and not self.word_done and n >= self._word_gap():
            self.word_done = True
            if self.text and not self.text.endswith(" "):
                out += self._emit([" "])
        return out

    def _word_gap(self, gaps=None):
        """Frames past which a gap ends a word. gaps: in dits (default: the
        recent ones). With both kinds of gap heard, between the two groups;
        with one kind, it is taken for character gaps (Farnsworth code makes
        those long) and a word gap is 1.6x."""
        g = [x for x in (self.gaps if gaps is None else gaps) if x >= 2]
        if len(g) >= 3:
            split = _two_groups(g, 1.8, 6.0)
            if split:
                return max(4.0, (split[0] * split[1]) ** 0.5) * self.dit
            return max(5.0, 1.6 * float(np.mean(g))) * self.dit
        return 5 * self.dit

    # --- speed

    def _measure(self):
        est = None
        split = _two_groups(self.marks, 2.0, 4.5) if len(self.marks) >= 3 else None
        if split:
            short, long_, ns, nl = split[0], split[1], split[2], split[3]
            est = (short * ns + long_ / 3 * nl) / (ns + nl)
            if len(self.elem_gaps) >= 3:
                # The keying threshold lengthens key-downs and shortens the
                # gaps inside characters by the same amount: averaging the
                # two cancels it (speed read 5 % fast without, 2026-11-29).
                est = (est + float(np.median(self.elem_gaps))) / 2
        elif len(self.elem_gaps) >= 3 and (self.locked or len(self.marks) >= 10):
            # One kind of element so far: the gaps inside characters are a dit.
            g = float(np.median(self.elem_gaps))
            mk = float(np.median(self.marks))
            est = (mk + g) / 2 if mk < 2 * g else (mk / 3 + g) / 2
        if est is None:
            return
        est = min(max(est, MIN_DIT), MAX_DIT)
        if self.locked:
            # A new operator on the frequency, or a speed change: follow a big
            # difference fast, wobble slowly.
            w = 0.5 if abs(est / self.dit - 1) > 0.3 else 0.2
            self.dit = (1 - w) * self.dit + w * est
        else:
            self.dit, self.locked = est, True

    # --- text

    def _release(self, char_open):
        """Read the held key-downs and key-ups with the measured speed."""
        raw, self.raw = self.raw, None
        self.locked = True
        word = self._word_gap([n / self.dit for k, n in raw if k == "g"])
        out, code = [], []
        for kind, n in raw:
            if kind == "m":
                code.append(n)
            elif n >= 2 * self.dit:
                if code:
                    out.append(self._read(code))
                code = []
                if n >= word:
                    out.append(" ")
        if code and not char_open:
            out.append(self._read(code))
            code = []
        self.code = code
        return self._emit(out)

    def _read(self, durations):
        return cw_morse.decode("".join("-" if d > 2 * self.dit else "." for d in durations))

    def _emit(self, parts):
        s = "".join(parts)
        if not self.text:
            s = s.lstrip(" ")
        s = s.replace("  ", " ")
        self.text = (self.text + s)[-TEXT_MAX:]
        self.chars += len(s.replace(" ", ""))
        return s


def _levels(a, dit):
    """(key-down level, noise level) from recent smoothed levels a: noise is
    the 20th percentile (CW is keyed under ~70 % of the time); the key-down
    level is the median of the top half of the range over the last 10 dits."""
    lo = max(float(np.percentile(a, 20)), 1e-9)
    b = a[-max(40, int(10 * dit)):]
    top = b[b > (lo + float(b.max())) / 2]
    hi = float(np.median(top)) if len(top) else lo
    return max(hi, lo * 1.2), lo


def _two_groups(values, lo_ratio, hi_ratio):
    """Split 1-D lengths into a short and a long group (least squares);
    (short mean, long mean, n short, n long) when their means differ by
    lo_ratio..hi_ratio, else None."""
    a = np.sort(np.asarray(values, dtype=float))
    best = None
    for i in range(1, len(a)):
        s, lg = a[:i], a[i:]
        ratio = lg.mean() / s.mean()
        cost = s.var() * len(s) + lg.var() * len(lg)
        if lo_ratio <= ratio <= hi_ratio and (best is None or cost < best[0]):
            best = (cost, (float(s.mean()), float(lg.mean()), len(s), len(lg)))
    return best[1] if best else None


class Skimmer:
    """Feed it audio; it returns events:
       {"event": "new",  "id", "hz"}      a signal found
       {"event": "text", "id", "hz", "text", "wpm", "snr_db"}   decoded text, once
           the channel reads as keyed CW (Channel.quality: voice and noise don't)
       {"event": "gone", "id", "hz", "wpm", "text", "credible"}   nothing keyed on
           it for idle_s: what it said, and whether it ever read as CW
    """

    def __init__(self, lo_hz=200, hi_hz=3000, max_channels=12, detect_db=10.0,
                 contrast_db=8.0, idle_s=12.0, rate=RATE):
        if rate != RATE:
            raise ValueError(f"rate: the skimmer runs at {RATE} Hz (audio.py's rate)")
        if not 0 < lo_hz < hi_hz <= RATE / 2 - BIN_HZ:
            raise ValueError(f"lo_hz, hi_hz: 0 < lo < hi <= {RATE / 2 - BIN_HZ:g}")
        if not 1 <= int(max_channels) <= 32:
            raise ValueError("max_channels: 1..32")
        self.k_lo = max(2, int(lo_hz / BIN_HZ))
        self.k_hi = min(NFFT // 2 - 2, int(np.ceil(hi_hz / BIN_HZ)))
        self.max_channels = int(max_channels)
        self.detect = 10 ** (detect_db / 10)
        self.contrast = 10 ** (contrast_db / 10)
        self.idle = int(idle_s / FRAME_S)
        self.window = np.hanning(NFFT).astype(np.float32)
        self.buf = np.zeros(0, dtype=np.float32)
        self.ring = np.zeros((HISTORY, NFFT // 2 + 1), dtype=np.float32)
        self.filled = 0
        self.frame = 0
        self.next_detect = DETECT_EVERY
        self.channels = {}
        self._next_id = 1

    # --- audio in

    def feed(self, pcm):
        """pcm: int16 samples (array or bytes). Returns the events it caused."""
        if isinstance(pcm, (bytes, bytearray, memoryview)):
            pcm = np.frombuffer(bytes(pcm), dtype="<i2")
        self.buf = np.concatenate([self.buf, np.asarray(pcm, dtype=np.float32) / 32768.0])
        n = (len(self.buf) - NFFT) // HOP + 1
        if n <= 0:
            return []
        idx = np.arange(NFFT)[None, :] + HOP * np.arange(n)[:, None]
        spec = np.abs(np.fft.rfft(self.buf[idx] * self.window, axis=1)) ** 2
        self.buf = self.buf[n * HOP:]
        events = []
        start = 0
        while start < n:
            # Up to the next search, frames go to the channels as they are now.
            stop = min(n, start + (self.next_detect - self.frame))
            events += self._frames(spec[start:stop].astype(np.float32))
            start = stop
            if self.frame >= self.next_detect:
                self.next_detect += DETECT_EVERY
                events += self._search()
        return events

    def _frames(self, spec):
        m = len(spec)
        for i in range(m):
            self.ring[(self.frame + i) % HISTORY] = spec[i]
        self.filled = min(HISTORY, self.filled + m)
        events = []
        recent = int(SEEN_S / FRAME_S)
        for ch in list(self.channels.values()):
            amps = np.sqrt(spec[:, ch.k - 1:ch.k + 2].sum(axis=1))
            present = self.frame - ch.seen <= recent
            for i, x in enumerate(amps):
                ch.feed(float(x), self.frame + i, present)
            events += self._text(ch)
        self.frame += m
        return events

    @staticmethod
    def _text(ch):
        """A text event for what the channel has said since the last one,
        if it reads as keyed CW (Channel.unshown)."""
        s = ch.unshown()
        if not s:
            return []
        return [{"event": "text", "id": ch.id, "hz": round(ch.hz, 1), "text": s,
                 "wpm": ch.wpm if ch.locked else None, "snr_db": ch.snr_db}]

    # --- finding signals

    def _search(self):
        if self.filled < HISTORY // 2:
            return []
        # Oldest frame first (the ring wraps), so a new channel can replay it.
        p = self.ring[:self.filled] if self.filled < HISTORY else np.roll(self.ring, -(self.frame % HISTORY), axis=0)
        band = p[:, self.k_lo:self.k_hi + 1]
        hi = np.percentile(band, 90, axis=0)
        lo = np.percentile(band, 20, axis=0)
        floor = max(float(np.median(np.percentile(band, 50, axis=0))), FLOOR_MIN)
        events = []
        cands = []
        for j in range(1, len(hi) - 1):
            if (hi[j] >= hi[j - 1] and hi[j] >= hi[j + 1] and hi[j] > floor * self.detect
                    and hi[j] > lo[j] * self.contrast):
                cands.append((float(hi[j]), j + self.k_lo, j))
        cands.sort(reverse=True)
        evicted = 0
        new = []
        kept = []
        mask = 10 ** (MASK_DB / 10)
        for c in cands:
            # A strong signal's keying spreads either side of it; what stands
            # out only that much is the same signal, not another one.
            if kept and kept[0][0] > c[0] * 10 ** (RANGE_DB / 10):
                break                                # sorted: everything after is weaker still
            if not any(abs(c[1] - s[1]) <= MASK_BINS and s[0] > c[0] * mask for s in kept):
                kept.append(c)
        for _p, k, j in kept:
            near = next((c for c in self.channels.values() if abs(c.k - k) <= 1), None)
            hz = self._refine(hi, j)
            if near is not None:
                # Still keyed in the last search's latest 0.5 s, not only
                # somewhere in its 2 s: a signal that has just ended stops
                # counting as present at once (trailing noise read as "EE E").
                if np.percentile(p[-DETECT_EVERY:, k], 90) <= floor * self.detect:
                    continue                       # gone quiet: neither present nor moved by noise
                near.seen = self.frame
                if (abs(near.k - k) == 1 and abs(k - near.k0) <= 1
                        and hi[j] > 1.5 * hi[j + near.k - k]):
                    near.k = k                     # it drifted to the next bin (never more than one from its start)
                if abs(k - near.k0) <= 1:
                    near.hz += 0.3 * (hz - near.hz)   # click-to-tune wants a steady figure
                continue
            if np.percentile(p[-DETECT_EVERY:, k], 90) <= floor * self.detect:
                continue        # loud only earlier: the band went quiet (our own TX mutes it), not a signal
            if len(self.channels) >= self.max_channels:
                # Full: a channel that has never read as CW and is voice (in
                # step with others) or keyed at no CW lengths gives its place
                # up, at most two a search. Voice harmonics filled all twelve
                # and the CW beside them never got one (2026-11-29).
                spare = [c for c in self.channels.values() if not c.ever_credible
                         and self.frame - c.born > HISTORY
                         and (self.frame <= c.sync_until or c.quality() < QUALITY_OFF)]
                if not spare or evicted >= 2:
                    continue
                worst = min(spare, key=lambda c: (self.frame > c.sync_until, c.quality()))
                del self.channels[worst.id]
                events.append({"event": "gone", "id": worst.id, "hz": round(worst.hz, 1), "wpm": None,
                               "text": worst.text, "credible": False})
                evicted += 1
            amp = np.sqrt(p[:, k - 1:k + 2].sum(axis=1))
            first = self.frame - len(p)
            ch = Channel(self._next_id, k, hz, *_levels(amp, START_DIT), first)
            self._next_id += 1
            self.channels[ch.id] = ch
            events.append({"event": "new", "id": ch.id, "hz": round(hz, 1)})
            # Replay the 2 s that found it: the start of a CQ is the part that matters.
            for i, x in enumerate(amp):
                ch.feed(float(x), first + i)
            ch.seen = ch.found = self.frame
            new.append(ch)
        # In step (voice) or opposite step (FSK) is judged before a new
        # channel's replay shows anything.
        self._sync(p)
        for ch in new:
            events += self._text(ch)
        for cid, ch in list(self.channels.items()):
            if self.frame - max(ch.seen, ch.last_mark) > self.idle:
                del self.channels[cid]
                events.append({"event": "gone", "id": cid, "hz": round(ch.hz, 1),
                               "wpm": ch.wpm if ch.locked else None, "text": ch.text,
                               "credible": ch.ever_credible})
        return events

    def _sync(self, p=None):
        """Mark channels whose keying moves in step with another's (voice),
        or whose power moves in opposite step a tone shift away (FSK: mark
        and space). p: the search's last 2 s of spectrum, oldest first."""
        if p is not None:
            self._fsk(p)
        chans = [c for c in self.channels.values() if len(c.hist) >= c.hist.maxlen // 2]
        if len(chans) < 2:
            return
        n = min(len(c.hist) for c in chans)
        h = np.array([list(c.hist)[-n:] for c in chans])
        active = h.std(axis=1) > 0.1
        if active.sum() < 2:
            return
        corr = np.corrcoef(h[active])
        idx = np.flatnonzero(active)
        hold = self.frame + int(SYNC_HOLD_S / FRAME_S)
        for a in range(len(idx)):
            for b in range(a + 1, len(idx)):
                ca, cb = chans[idx[a]], chans[idx[b]]
                if corr[a, b] >= SYNC_CORR and abs(ca.k - cb.k) >= 2:
                    # 20 dB apart, or the strong one keyed at CW's lengths (or
                    # already read as CW and still close: hysteresis, as
                    # judge): the weak one is the strong one's ghost (its
                    # clicks, an image), not a second harmonic; only it goes
                    # dark, however it reads itself (a ghost is noisy: its
                    # own quality fell to 0 and took the CW with it). Voice
                    # harmonics rarely read as CW (QUALITY_ON is over voice's
                    # 95th percentile); 2026-11-29, a CW CQ with a copy 180 Hz
                    # off and 12 dB down was hidden whole as "voice".
                    weak, strong = (ca, cb) if ca.hi < cb.hi else (cb, ca)
                    weak.sync_until = hold
                    qs = strong.quality()
                    keyed = qs >= QUALITY_ON or (strong.ever_credible and qs >= QUALITY_OFF)
                    if strong.hi < 10 * weak.hi and not keyed:
                        strong.sync_until = hold

    def _fsk(self, p):
        """Mark pairs of channels that are one FSK signal's mark and space."""
        chans = list(self.channels.values())
        if len(chans) < 2:
            return
        m = len(p) // HIST_STEP * HIST_STEP
        if m < 2 * DETECT_EVERY:
            return
        lv = np.array([np.log(p[-m:, c.k - 1:c.k + 2].sum(axis=1, dtype=np.float64) + 1e-20)
                       .reshape(-1, HIST_STEP).mean(axis=1) for c in chans])
        live = lv.std(axis=1) > 0.05            # its level moves at all (log units): silence has no correlation
        hold = self.frame + int(SYNC_HOLD_S / FRAME_S)
        level = 10 ** (FSK_LEVEL_DB / 20)
        for a in range(len(chans)):
            for b in range(a + 1, len(chans)):
                ca, cb = chans[a], chans[b]
                if not (live[a] and live[b] and FSK_MIN_HZ <= abs(ca.hz - cb.hz) <= FSK_MAX_HZ
                        and max(ca.hi, cb.hi) <= level * min(ca.hi, cb.hi)):
                    continue
                if float(np.corrcoef(lv[a], lv[b])[0, 1]) <= FSK_CORR:
                    ca.sync_until = max(ca.sync_until, hold)
                    cb.sync_until = max(cb.sync_until, hold)

    def _refine(self, hi, j):
        """The peak's frequency between bins (parabolic, on log power)."""
        a, b, c = (np.log(max(float(hi[i]), 1e-20)) for i in (j - 1, j, j + 1))
        d = a - 2 * b + c
        off = 0.5 * (a - c) / d if d < 0 else 0.0
        return (j + self.k_lo + max(-0.5, min(0.5, off))) * BIN_HZ

    # --- the panel

    def status(self, credible_only=False):
        return [ch.status() for ch in sorted(self.channels.values(), key=lambda c: c.hz)
                if ch.credible or not credible_only]

    def reset(self):
        """Forget every channel (our own transmission, a retune)."""
        self.channels = {}
        self.ring[:] = 0
        self.filled = 0
        self.buf = np.zeros(0, dtype=np.float32)
