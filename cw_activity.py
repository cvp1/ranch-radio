"""CW activity on the band, from the radio's scope: where Morse is being
keyed right now, as opposed to carriers, voice and digital modes. Pure,
stdlib only. The CW add-on feeds it the radio server's scope lines (the
IC-7300's waveform over CI-V: ~475 points, levels 0..160, 30 a second at
most) and labels what it returns on the scope; a click there tunes to it.

How it tells CW from the rest
- Each line's noise floor is its median and its spread the median absolute
  deviation; a point is "on" while it stands `on_over` above the floor
  (and at least 3 spreads).
- Points are binned on an absolute frequency grid (`res_hz`), so a moving
  dial (centre mode) does not smear what was heard where.
- Over the last `window_s`, a keyed signal goes on and off many times
  (`min_toggles_per_s`) and is on for part of the time (`duty`). A carrier
  or an FT8/PSK signal stays on (few changes); noise flickers on now and
  then (low duty); voice and RTTY are wide: a signal wider than `max_width_hz`
  of neighbouring "on" bins is not CW.
- Bins next to each other are one signal: the strongest names it, its
  frequency the level-weighted centre.

An entry also says how long that frequency has been keyed over the last
`busy_s` and in how many spells (keying with 3 s or more of quiet between).
It does not say whether that is a contact or a CQ: on the scope two
stations taking turns differ only in level, and real turnarounds are often
under 3 s. The decoded text says that (the add-on reads "CQ" there).
"""
from collections import deque

LEVEL_MAX = 160              # the IC-7300's scope scale (0xA0)
# Where CW is sent: the CW end of each band (the US band plan's CW and data
# portions, approximately). CW is allowed anywhere a licence allows it; this
# only says where to look. Outside these, at the wide spans (250 kHz: 527 Hz
# a point) a phone signal is a few points and reads as keyed (2026-11-29,
# live on 40 m: 7.197, 7.255, 7.265 MHz listed as CW). segments="all" looks
# everywhere.
CW_SEGMENTS = (
    (1_800_000, 1_840_000), (3_500_000, 3_600_000), (7_000_000, 7_125_000), (10_100_000, 10_150_000),
    (14_000_000, 14_150_000), (18_068_000, 18_110_000), (21_000_000, 21_200_000), (24_890_000, 24_930_000),
    (28_000_000, 28_300_000), (50_000_000, 50_100_000), (144_000_000, 144_100_000),
)


def in_cw_segment(hz):
    return any(a <= hz <= b for a, b in CW_SEGMENTS)
EVAL_S = 0.5                 # how often cells are judged (and spells counted)


class Activity:
    def __init__(self, res_hz=50.0, window_s=4.0, min_toggles_per_s=1.0, duty=(0.12, 0.92),
                 on_over=8.0, max_width_hz=400.0, busy_s=60.0, forget_s=90.0, max_entries=60,
                 segments="cw"):
        if not 5 <= res_hz <= 500:
            raise ValueError("res_hz: 5..500")
        if not 1 <= window_s <= 30:
            raise ValueError("window_s: 1..30")
        if not (isinstance(duty, (tuple, list)) and len(duty) == 2 and 0 <= duty[0] < duty[1] <= 1):
            raise ValueError("duty: (low, high) within 0..1")
        if segments not in ("cw", "all"):
            raise ValueError('segments: "cw" (the CW end of each band) or "all"')
        self.segments = segments
        self.res = float(res_hz)
        self.window = float(window_s)
        self.min_toggles = float(min_toggles_per_s)
        self.duty = tuple(duty)
        self.on_over = float(on_over)
        self.max_width = float(max_width_hz)
        self.busy_s = float(busy_s)
        self.forget = float(forget_s)
        self.max_entries = int(max_entries)
        self.cells = {}          # grid index -> Cell
        self.t = None
        self._eval_t = None
        self._entries = []
        self.step = res_hz

    # --- lines in

    def feed(self, start_hz, end_hz, levels, t):
        """One scope line: points evenly from start_hz to end_hz, at time t
        (seconds, monotonic). levels: bytes or a sequence of 0..LEVEL_MAX."""
        v = list(levels)
        n = len(v)
        if n < 16 or not end_hz > start_hz:
            return
        self.t = t
        srt = sorted(v)
        floor = srt[n // 2]
        spread = sorted(abs(x - floor) for x in v)[n // 2] or 1
        thr = floor + max(self.on_over, 3 * spread)
        step = (end_hz - start_hz) / (n - 1)
        # Each grid cell takes its loudest point this line.
        seen = {}
        for i, x in enumerate(v):
            c = int(round((start_hz + i * step) / self.res))
            if x > seen.get(c, -1):
                seen[c] = x
        lo_c, hi_c = int(round(start_hz / self.res)), int(round(end_hz / self.res))
        on = {c for c, x in seen.items() if x >= thr}
        # Wide signals (voice, RTTY, a broadband hash) are not CW: a point is
        # wide when over half the points within max_width_hz around it are
        # on, and a cell is wide when its loudest point is. Counted on the
        # scope's own points: a voice signal is ragged across its width, and
        # on a 50 kHz span the points (105 Hz) are wider than the cells
        # (2026-11-29, synthetic SSB read as six CW signals).
        pon = [x >= thr for x in v]
        # At least 3 points either side: a CW signal itself covers up to 3.
        h = max(3, -int(-self.max_width / 2 // step))
        csum = [0]
        for b in pon:
            csum.append(csum[-1] + b)
        wide = set()
        for i, x in enumerate(v):
            if pon[i] and csum[min(n, i + h + 1)] - csum[max(0, i - h)] > h:
                wide.add(int(round((start_hz + i * step) / self.res)))
        self.step = step
        for c in range(lo_c, hi_c + 1):
            cell = self.cells.get(c)
            is_on = c in on
            if cell is None:
                if not is_on or (self.segments == "cw" and not in_cw_segment(c * self.res)):
                    continue
                cell = self.cells[c] = Cell()
            cell.add(t, is_on, seen.get(c, floor) - floor, c in wide)
        for c in [c for c, cell in self.cells.items() if t - cell.last_on > self.forget]:
            del self.cells[c]
        if self._eval_t is None or t - self._eval_t >= EVAL_S:
            self._eval_t = t
            self._entries = self._evaluate(t)

    # --- what is keyed now

    def entries(self):
        """[{hz, db, toggles_per_s, duty, keyed, busy_s, spells, last_s}]: keyed
        ones first, then strongest; at most max_entries. keyed: CW in the
        last window_s; the rest were keyed within forget_s (shown fading on
        the scope). As of the last evaluation (every EVAL_S of lines)."""
        return list(self._entries)

    def _evaluate(self, now):
        scored = {}
        for c, cell in self.cells.items():
            st = cell.stats(now, self.window)
            if st is None:
                continue
            # Noise flickers on for a single line now and then; keying holds
            # for several lines at a time (characters run together at any
            # scope rate), so the typical key-down run must be 2+ lines.
            keyed = (st["toggles"] / self.window >= self.min_toggles and st["run"] >= 2
                     and self.duty[0] <= st["duty"] <= self.duty[1] and not st["wide"])
            cell.update_spells(now, keyed)
            if keyed or (cell.keyed_at is not None and now - cell.keyed_at <= self.forget):
                scored[c] = (keyed, st)
        # Neighbouring cells are one signal.
        out = []
        used = set()
        for c in sorted(scored, key=lambda c: -scored[c][1]["db"]):
            if c in used:
                continue
            r = max(2, int(-(-1.5 * self.step // self.res)))     # a scope point can span several cells
            group = [d for d in range(c - r, c + r + 1) if d in scored and d not in used]
            used.update(group)
            keyed = any(scored[d][0] for d in group)
            wsum = sum(max(scored[d][1]["db"], 0.1) for d in group)
            hz = sum(d * self.res * max(scored[d][1]["db"], 0.1) for d in group) / wsum
            cell = self.cells[c]
            st = scored[c][1]
            if not keyed and cell.keyed_at is None:
                continue                    # a quiet neighbour's flicker, not something that was keyed
            out.append({"hz": round(hz), "db": round(st["db"], 1),
                        "toggles_per_s": round(st["toggles"] / self.window, 2), "duty": round(st["duty"], 2),
                        "keyed": keyed, "busy_s": round(cell.busy(now, self.busy_s), 1),
                        "spells": cell.spells_since(now - self.busy_s),
                        "last_s": round(now - (cell.keyed_at or cell.last_on), 1)})
        out.sort(key=lambda e: (not e["keyed"], -e["db"]))
        return out[:self.max_entries]


class Cell:
    """One grid frequency: its recent on/off samples, its keyed spells."""

    def __init__(self):
        self.samples = deque()      # (t, on, level over floor, wide)
        self.last_on = float("-inf")
        self.keyed_at = None        # last time it read as keyed CW
        self.spells = deque()       # (start, end) of keyed spells
        self._spell = None

    def add(self, t, on, db, wide):
        self.samples.append((t, on, db, wide))
        if on:
            self.last_on = t
        while self.samples and t - self.samples[0][0] > 30:
            self.samples.popleft()

    def stats(self, now, window):
        s = [x for x in self.samples if now - x[0] <= window]
        if len(s) < 4:
            return None
        ons = [x for x in s if x[1]]
        if not ons:
            return None
        # One-line blips either way are noise (a flicker in a gap, a dropout
        # in a carrier); CW's gaps between characters last 2+ lines even at
        # 35 WPM. Counted without them, an FT8 tone's quiet 2.4 s with one
        # flicker no longer reads as keying (2026-11-29).
        on = [x[1] for x in s]
        for i in range(1, len(on) - 1):
            if on[i - 1] == on[i + 1] != on[i]:
                on[i] = on[i - 1]
        toggles = sum(1 for a, b in zip(on, on[1:]) if a != b)
        runs, n = [], 0
        for x in on:
            if x:
                n += 1
            elif n:
                runs.append(n)
                n = 0
        if n:
            runs.append(n)
        if not runs:
            return None
        return {"duty": len(ons) / len(s), "toggles": toggles, "run": sorted(runs)[len(runs) // 2],
                "db": sorted(x[2] for x in ons)[len(ons) // 2],
                "wide": sum(1 for x in ons if x[3]) > len(ons) / 2}

    def update_spells(self, now, keyed):
        """A keyed spell starts when it reads keyed and ends after 3 s without."""
        if keyed:
            self.keyed_at = now
            if self._spell is None:
                self._spell = [now, now]
            self._spell[1] = now
        elif self._spell is not None and now - self._spell[1] > 3.0:
            self.spells.append(tuple(self._spell))
            self._spell = None
        while self.spells and now - self.spells[0][1] > 600:
            self.spells.popleft()

    def _all_spells(self):
        return list(self.spells) + ([tuple(self._spell)] if self._spell else [])

    def busy(self, now, span):
        return sum(max(0.0, e - max(s, now - span)) for s, e in self._all_spells() if e >= now - span)

    def spells_since(self, t0):
        return sum(1 for s, e in self._all_spells() if e >= t0)
