"""Which HF antenna each radio is on, when the switch between them is a
mechanical coax switch the computer cannot read (2026-12-16). The operator
says which one is connected, per radio, on the station page; this module
keeps that, the time of every flip, the MY_ANTENNA every JTDX QSO is
stamped with, and the modeled advice the page shows. Standard library only:
render.py checks the block through it (loaded by name, like
logsync_config), and the station loads it by name too.

The host file's block (station-level, optional; absent: nothing here runs):

    "antennas": {
      "list": [{"id": "efhw", "label": "80 m EFHW", "bands": ["80m", "40m", ...]},
               {"id": "fan", "label": "40/20 m fan dipole", "bands": ["40m", "20m"]}],
      "radios": {"ic7300": ["efhw", "fan"]},     # what each radio's switch reaches
      "logsync_radio": "ic7300",                 # the radio JTDX logs from (optional with one radio)
      "by_band": {"ic7300": {"20m": "fan", "*": "efhw"}},  # assumed on a band change (optional)
      "rigs": {"x6200": "OpenX6X00"},            # a QSO whose MY_RIG is this was on that radio (optional);
                                                 # with several radios not named here, the one that keyed during it
      "advice_file": "~/path/antenna-advice.json",  # the model's table (optional)
      "heard_file": "~/path/antenna-heard.json"     # where each antenna was heard (optional)
    }

State, under the legacy state directory (~/.local/state/radio-remote/):
antenna-state.json, {radio: {"antenna", "since"}}, written whole and
renamed; antenna-flips.log, one tab-separated line per flip (UTC time,
radio, from, to; a fifth field, "auto", on one by_band assumed), rotated to
.1 past FLIP_CAP lines. A missing, unreadable
or corrupt state file, or one naming an antenna this radio's switch no
longer reaches, is "unknown": never a guessed antenna.

by_band (2026-12-24) is the operator's own rule, not a reading of the switch:
when the radio settles on another band the station assumes that band's
antenna, says "auto" wherever it shows it, and a set by hand stands until
the next band change (Follow).

    Config(block, radio_ids=None)   raises ValueError naming the field
    State(cfg, state_dir)           current(radio), set(radio, antenna), view()
    Follow(cfg, state)              see(radio, band), by_hand(radio), due(radio)
    stamp(cfg, state, fields, band) -> (label | None, why | None)
    load_advice(path)               -> (advice | None, why | None)
    view(cfg, state, advice)        the pages' view (advice without its patterns)
    load_heard(path)                -> (heard | None, why | None)
    compass(cfg, state, advice, heard=None) -> (the /compass page's data | None, why | None)
"""

import calendar
import json
import os
import re
import tempfile
import time

STATE_DIR = "~/.local/state/radio-remote"
STATE_FILE = "antenna-state.json"
FLIP_LOG = "antenna-flips.log"
FLIP_CAP = 10_000                 # lines in the flip log before it rotates to .1 (one old generation kept)
ADVICE_MAX_BYTES = 1 << 20        # the model's table and the compass's patterns are ~320 kB; past this it is not it
HEARD_MAX_BYTES = 2 << 20         # the measured layer: ~370 kB with three antennas (2026-12-21)
HF_BANDS = ("160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m")
PATH_KINDS = ("dx", "regional")
FOLLOW_SETTLE_S = 5.0             # a band must hold this long to count: turning past one moves nothing
SECTORS = 12                      # 0-360 degrees in 30 degree sectors
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
# MY_ANTENNA is an ADIF String: ASCII 32-126. A label is what lands in the log.
_LABEL = re.compile(r"[ -~]{1,64}")


# ---------------------------------------------------------------- the block

class Config:
    """The host file's antennas block, checked. radio_ids: the host's radios,
    when known (render and the station pass them): a radio named here that
    the host doesn't have is refused."""

    def __init__(self, b, radio_ids=None):
        if not isinstance(b, dict):
            raise ValueError("antennas must be an object")
        unknown = set(b) - {"list", "radios", "logsync_radio", "by_band", "rigs", "advice_file", "heard_file"}
        if unknown:
            raise ValueError(f"antennas: unknown key(s) {', '.join(sorted(unknown))}")
        lst = b.get("list")
        if not isinstance(lst, list) or not lst:
            raise ValueError("antennas.list: a list of {\"id\", \"label\", \"bands\"}, at least one")
        self.list, self.by_id = [], {}
        for i, a in enumerate(lst):
            where = f"antennas.list[{i}]"
            if not isinstance(a, dict):
                raise ValueError(f"{where}: an object {{\"id\", \"label\", \"bands\"}}")
            extra = set(a) - {"id", "label", "bands"}
            if extra:
                raise ValueError(f"{where}: unknown key(s) {', '.join(sorted(extra))}")
            aid = a.get("id")
            if not isinstance(aid, str) or not _ID.fullmatch(aid):
                raise ValueError(f"{where}.id = {aid!r}: lower-case letters, digits, - and _ (up to 32)")
            if aid in self.by_id:
                raise ValueError(f"{where}.id = {aid!r}: named twice")
            label = a.get("label")
            if not isinstance(label, str) or not _LABEL.fullmatch(label) or label != label.strip():
                raise ValueError(f"{where}.label = {label!r}: printable ASCII, 1 to 64 characters "
                                 f"(it is the QSO's MY_ANTENNA)")
            bands = a.get("bands")
            if (not isinstance(bands, list) or not bands
                    or not all(isinstance(x, str) and x in HF_BANDS for x in bands)):
                raise ValueError(f"{where}.bands = {bands!r}: a list of ADIF bands from {', '.join(HF_BANDS)}")
            if len(set(bands)) != len(bands):
                raise ValueError(f"{where}.bands: a band named twice")
            e = {"id": aid, "label": label, "bands": list(bands)}
            self.list.append(e)
            self.by_id[aid] = e
        rs = b.get("radios")
        if not isinstance(rs, dict) or not rs:
            raise ValueError("antennas.radios: {\"<radio>\": [\"<antenna id>\", ...]}, at least one radio")
        self.radios = {}
        for rid, ids in rs.items():
            where = f"antennas.radios.{rid}"
            if radio_ids is not None and rid not in radio_ids:
                raise ValueError(f"{where}: no radio {rid!r} in this host file")
            if not isinstance(ids, list) or not ids or not all(isinstance(x, str) for x in ids):
                raise ValueError(f"{where}: a list of antenna ids, at least one")
            missing = [x for x in ids if x not in self.by_id]
            if missing:
                raise ValueError(f"{where}: {missing} not in antennas.list")
            if len(set(ids)) != len(ids):
                raise ValueError(f"{where}: an antenna named twice")
            self.radios[rid] = list(ids)
        lr = b.get("logsync_radio")
        if lr is None and len(self.radios) == 1:
            lr = next(iter(self.radios))            # one radio: the one JTDX is on
        if lr is not None and lr not in self.radios:
            raise ValueError(f"antennas.logsync_radio = {lr!r}: not one of antennas.radios")
        self.logsync_radio = lr                     # None: several radios and none named: no QSO is stamped
        self.by_band = self._by_band(b.get("by_band"))
        self.rigs = self._rigs(b.get("rigs"), radio_ids)
        self.advice_file = _path(b, "advice_file")
        self.heard_file = _path(b, "heard_file")


    def _by_band(self, v):
        """{radio: {band or "*": antenna}}: the antenna assumed on a band."""
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("antennas.by_band: {\"<radio>\": {\"<band>\" or \"*\": \"<antenna id>\"}}")
        for rid, rule in v.items():
            where = f"antennas.by_band.{rid}"
            if rid not in self.radios:
                raise ValueError(f"{where}: not one of antennas.radios")
            if not isinstance(rule, dict) or not rule:
                raise ValueError(f"{where}: {{\"<band>\" or \"*\": \"<antenna id>\"}}, at least one")
            for band, aid in rule.items():
                if band != "*" and band not in HF_BANDS:
                    raise ValueError(f"{where}.{band}: not \"*\" or a band from {', '.join(HF_BANDS)}")
                if aid not in self.radios[rid]:
                    raise ValueError(f"{where}.{band} = {aid!r}: not an antenna the {rid}'s switch reaches")
                if band != "*" and band not in self.by_id[aid]["bands"]:
                    raise ValueError(f"{where}.{band} = {aid!r}: that antenna isn't listed for {band}")
        return {rid: dict(rule) for rid, rule in v.items()}

    @staticmethod
    def _rigs(v, radio_ids):
        """{radio: the MY_RIG its QSOs carry}."""
        if v is None:
            return {}
        if not isinstance(v, dict) or not all(isinstance(x, str) and x.strip() for x in v.values()):
            raise ValueError("antennas.rigs: {\"<radio>\": \"<the MY_RIG its QSOs carry>\"}")
        for rid in v:
            if radio_ids is not None and rid not in radio_ids:
                raise ValueError(f"antennas.rigs.{rid}: no radio {rid!r} in this host file")
        names = [x.strip().lower() for x in v.values()]
        if len(set(names)) != len(names):
            raise ValueError("antennas.rigs: two radios with one MY_RIG")
        return {rid: x.strip() for rid, x in v.items()}

    def usual(self, radio, band):
        """The antenna by_band assumes for radio on band, or None: no rule,
        or "*" names an antenna not listed for the band."""
        rule = self.by_band.get(radio) or {}
        if band in rule:
            return rule[band]
        aid = rule.get("*")
        return aid if aid and band in self.by_id[aid]["bands"] else None

    def sole(self, radio, band):
        """The one antenna on radio's switch listed for band, or None: none
        is, or several are."""
        ids = [x for x in self.radios.get(radio, ()) if band in self.by_id[x]["bands"]]
        return ids[0] if len(ids) == 1 else None

    def radio_of(self, fields):
        """The radio a QSO's MY_RIG names (rigs), or None: it names none."""
        rig = str(fields.get("MY_RIG") or "").strip().lower()
        return next((r for r, name in self.rigs.items() if rig and name.lower() == rig), None)


def _path(b, key):
    """An optional file path in the block, ~ expanded, or None."""
    v = b.get(key)
    if v is None:
        return None
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"antennas.{key} = {v!r}: a file path")
    p = os.path.expanduser(v)
    if not os.path.isabs(p):
        raise ValueError(f"antennas.{key} = {v!r}: an absolute path (or ~/...)")
    return p


def check_block(block, radio_ids=None):
    """For render.py: raises ValueError naming the field."""
    Config(block, radio_ids)


# ---------------------------------------------------------------- state

def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else None


class State:
    """The antenna each radio is on, as the operator last said (or by_band
    assumed: "auto"). Read once at
    start; written whole (temp file + rename) on every change."""

    def __init__(self, cfg, state_dir=STATE_DIR, clock=time.time, cap=FLIP_CAP):
        self.cfg, self.clock, self.cap = cfg, clock, cap
        self.dir = os.path.expanduser(state_dir)
        self.path = os.path.join(self.dir, STATE_FILE)
        self.flips = os.path.join(self.dir, FLIP_LOG)
        self.note = None                  # why the state could not be read: the page shows it
        self.cur = {}                     # radio -> {"antenna", "since"}; only valid entries
        self._lines = None                # the flip log's line count, counted once
        self._load()

    def _load(self):
        try:
            with open(self.path) as f:
                raw = json.load(f)
        except FileNotFoundError:
            return                        # never set: every radio unknown, nothing to say
        except (OSError, ValueError) as e:
            self.note = f"antenna state unreadable ({type(e).__name__}): every radio shows unknown until set"
            return
        if not isinstance(raw, dict):
            self.note = "antenna state is not an object: every radio shows unknown until set"
            return
        for rid, opts in self.cfg.radios.items():
            e = raw.get(rid)
            if not isinstance(e, dict):
                continue
            a, since = e.get("antenna"), e.get("since")
            if a in opts and isinstance(since, (int, float)) and not isinstance(since, bool) and since > 0:
                self.cur[rid] = {"antenna": a, "since": float(since), **({"auto": True} if e.get("auto") is True else {})}
            elif a is not None:
                self.note = (f"antenna state for {rid} names {a!r}, which its switch doesn't reach now: "
                             f"unknown until set")

    def current(self, radio):
        """(antenna id, since) or (None, None): unknown."""
        e = self.cur.get(radio)
        return (e["antenna"], e["since"]) if e else (None, None)

    def set(self, radio, antenna, auto=False, at=None):
        """The operator flipped radio's switch to antenna (auto: by_band
        assumed it, from the band change at `at`). Raises ValueError
        for a radio or antenna the block doesn't allow. Returns (from, to);
        a set to the antenna already on is no flip and writes nothing."""
        if radio not in self.cfg.radios:
            raise ValueError(f"no antenna switch configured for radio {radio!r}")
        if antenna not in self.cfg.radios[radio]:
            raise ValueError(f"the {radio}'s switch doesn't reach antenna {antenna!r}")
        old, _ = self.current(radio)
        if old == antenna:
            return old, antenna
        now = self.clock() if at is None else at
        new = {r: dict(e) for r, e in self.cur.items()}
        new[radio] = {"antenna": antenna, "since": now, **({"auto": True} if auto else {})}
        os.makedirs(self.dir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".antenna-state.")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(new, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self.cur = new
        self.note = None
        self._flip(now, radio, old, antenna, auto)
        return old, antenna

    def _flip(self, now, radio, old, new, auto=False):
        """One line in the flip log; past cap lines it moves to .1 first."""
        if self._lines is None:
            try:
                with open(self.flips, "rb") as f:
                    self._lines = sum(1 for _ in f)
            except OSError:
                self._lines = 0
        if self._lines >= self.cap:
            os.replace(self.flips, self.flips + ".1")
            self._lines = 0
        with open(self.flips, "a") as f:
            f.write(f"{_iso(now)}\t{radio}\t{old or 'unknown'}\t{new}{chr(9) + 'auto' if auto else ''}\n")
        self._lines += 1

    def view(self):
        """{radio: {"options", "current", "since", "auto", "follows"}} for the
        pages. auto: by_band assumed it; follows: the radio has a by_band rule."""
        out = {}
        for rid, opts in self.cfg.radios.items():
            a, since = self.current(rid)
            out[rid] = {"options": list(opts), "current": a, "since": _iso(since),
                        "auto": bool(a and self.cur[rid].get("auto")), "follows": rid in self.cfg.by_band}
        return out


class Follow:
    """by_band's rule applied: when a radio settles on another band, the
    antenna is assumed to be that band's. The switch itself is not read. The
    first band seen after a start is only where the radio is, not a change;
    a set by hand stands until the band next changes."""

    def __init__(self, cfg, state, clock=time.time, settle=FOLLOW_SETTLE_S):
        self.cfg, self.state, self.clock, self.settle = cfg, state, clock, settle
        self.band = {}                    # radio -> the band it settled on
        self.new = {}                     # radio -> (band, when first seen): not settled yet

    def see(self, radio, band):
        """The radio is on band (None: off the HF bands, or not known, which
        changes nothing). True when a new band began: ask due() after settle."""
        if radio not in self.cfg.by_band or band not in HF_BANDS:
            return False
        if self.band.setdefault(radio, band) == band:
            self.new.pop(radio, None)     # still there, or back before it settled
            return False
        if self.new.get(radio, (None,))[0] == band:
            return False
        self.new[radio] = (band, self.clock())
        return True

    def by_hand(self, radio):
        """The operator just set the antenna: a band change under way is
        theirs, and the rule leaves it alone."""
        band, _ = self.new.pop(radio, (None, None))
        if band:
            self.band[radio] = band

    def due(self, radio):
        """(from, to, band) when a settled band change moved the antenna, else
        None. The flip is timed at the band change, so a QSO begun right after
        it is stamped."""
        band, at = self.new.get(radio, (None, 0))
        if band is None or self.clock() - at < self.settle:
            return None
        del self.new[radio]
        self.band[radio] = band
        to = self.cfg.usual(radio, band)
        if to is None or to == self.state.current(radio)[0]:
            return None
        old, _ = self.state.set(radio, to, auto=True, at=at)
        return old, to, band


# ---------------------------------------------------------------- stamping

def qso_time(fields):
    """The QSO's start (QSO_DATE + TIME_ON) in seconds UTC, or None."""
    d, t = str(fields.get("QSO_DATE") or ""), str(fields.get("TIME_ON") or "")
    if not re.fullmatch(r"\d{8}", d) or not re.fullmatch(r"\d{4}(\d{2})?", t):
        return None
    try:
        return calendar.timegm(time.strptime(d + (t if len(t) == 6 else t + "00"), "%Y%m%d%H%M%S"))
    except ValueError:
        return None


def stamp(cfg, state, fields, band, radio=None):
    """The MY_ANTENNA for a QSO, or (None, why). radio: the QSO's own radio
    when the caller knows it, else the one its MY_RIG names (rigs), else the
    block's logsync_radio. Nothing is
    stamped (a wrong label is worse than none) when: no radio; that radio
    has no switch here; its
    antenna is unknown; the antenna was switched after the QSO started; or
    the QSO's band is not one that antenna is listed for.
    A band only one of the switch's antennas is listed for is that antenna's
    whatever the record says (2027-01-01: 80 m QSOs logged blank because the
    switch was moved and the button, still on the fan, was not). The record
    itself is left alone, so the next band is stamped as before."""
    radio = radio or cfg.radio_of(fields) or cfg.logsync_radio
    if not radio:
        return None, "antennas.logsync_radio is not set (several radios)"
    if radio not in cfg.radios:
        return None, f"it was on the {radio}, which has no antenna switch here"
    a, since = state.current(radio)
    if a is None:
        return None, f"the {radio}'s antenna is unknown"
    t = qso_time(fields)
    if t is None:
        return None, "the QSO has no usable QSO_DATE/TIME_ON"
    only = cfg.sole(radio, band)
    if only:
        return cfg.by_id[only]["label"], None
    if since is not None and t < int(since):
        return None, f"the {radio}'s antenna was switched to {a} after the QSO started"
    ant = cfg.by_id[a]
    if not band or band not in ant["bands"]:
        return None, f"{band or 'no band'} is not one of {a}'s bands ({', '.join(ant['bands'])})"
    return ant["label"], None


# ---------------------------------------------------------------- the model's advice

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def load_advice(path):
    """The advice file, checked and trimmed to what the page shows, or
    (None, why). Never raises: a broken file is the panel's to say, nothing
    else's."""
    if not path:
        return None, "no advice_file in the antennas block"
    try:
        st = os.stat(path)
        if st.st_size > ADVICE_MAX_BYTES:
            return None, f"the advice file is {st.st_size} bytes (more than {ADVICE_MAX_BYTES}): not read"
        with open(path) as f:
            raw = json.load(f)
    except FileNotFoundError:
        return None, "the advice file is not there"
    except (OSError, ValueError) as e:
        return None, f"the advice file can't be read ({type(e).__name__})"
    try:
        out = _advice(raw)
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        return None, f"the advice file is not in the expected shape: {e}"[:200]
    # The compass's whole patterns (optional): a bad block costs the compass,
    # never the advice the rig bar shows.
    out["patterns"], out["patterns_error"] = None, None
    if raw.get("patterns") is not None:
        try:
            out["patterns"] = _patterns(raw["patterns"])
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            out["patterns_error"] = f"the advice file's patterns are not in the expected shape: {e}"[:200]
    return out, None


def _advice(raw):
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ValueError("version is not 1")
    names = raw.get("antennas") or {}
    if not isinstance(names, dict):
        raise ValueError("antennas is not an object")
    kinds = raw.get("path_kinds") or {}
    out = {"generated": str(raw.get("generated") or "")[:40],
           "confidence": str(raw.get("confidence") or "")[:40],
           "confidence_note": str(raw.get("confidence_note") or "")[:400],
           "antennas": {str(k)[:32]: str(v)[:64] for k, v in names.items()},
           "path_kinds": {k: str(kinds.get(k) or "")[:80] for k in PATH_KINDS},
           "min_margin_db": raw.get("min_margin_db") if _num(raw.get("min_margin_db")) else None,
           "bands": {}}
    bands = raw.get("bands")
    if not isinstance(bands, dict):
        raise ValueError("bands is not an object")
    for band, kinds_d in bands.items():
        if band not in HF_BANDS or not isinstance(kinds_d, dict):
            continue
        b = {}
        for k in PATH_KINDS:
            secs = kinds_d.get(k)
            if not isinstance(secs, list) or len(secs) != SECTORS:
                raise ValueError(f"bands.{band}.{k}: {SECTORS} sectors")
            row = []
            for i, s in enumerate(secs):
                lo, hi = s.get("from_deg"), s.get("to_deg")
                if lo != i * 30 or hi != (i + 1) * 30:
                    raise ValueError(f"bands.{band}.{k}[{i}]: from_deg/to_deg are not {i * 30}-{(i + 1) * 30}")
                pick = s.get("pick")
                if not isinstance(pick, str) or not (pick == "either" or _ID.fullmatch(pick)):
                    raise ValueError(f"bands.{band}.{k}[{i}].pick = {pick!r}")
                m = s.get("margin_db")
                gains = s.get("gain_dbi") or {}
                row.append({"from": lo, "to": hi, "pick": pick, "margin_db": m if _num(m) else None,
                            "gain_dbi": {str(a)[:32]: g for a, g in gains.items() if _num(g)}})
            b[k] = row
        out["bands"][band] = b
    return out


PATTERN_STEPS = (1, 2, 3, 4, 5, 6, 10)   # degrees between a pattern's points
PATTERN_ELEVS_MAX = 12
PLACES_MAX = 40


def _patterns(p):
    """The compass's block: {step_deg, elevations_deg, bands: {band: {antenna:
    {elevation: [dBi every step_deg from 0]}}}, places: [{name, bearing_deg,
    km}], feed: {antenna: text}, note}. Gains outside -99..+30 dBi are
    clamped (a deep null is still a null); anything else misshapen raises."""
    if not isinstance(p, dict):
        raise ValueError("patterns is not an object")
    step = p.get("step_deg")
    if step not in PATTERN_STEPS:
        raise ValueError(f"patterns.step_deg = {step!r}: one of {PATTERN_STEPS}")
    n = 360 // step
    elevs = p.get("elevations_deg")
    if (not isinstance(elevs, list) or not elevs or len(elevs) > PATTERN_ELEVS_MAX
            or not all(isinstance(e, int) and not isinstance(e, bool) and 0 <= e <= 90 for e in elevs)
            or len(set(elevs)) != len(elevs)):
        raise ValueError(f"patterns.elevations_deg: 1-{PATTERN_ELEVS_MAX} different whole degrees, 0-90")
    bands = p.get("bands")
    if not isinstance(bands, dict):
        raise ValueError("patterns.bands is not an object")
    out_b = {}
    for band, ants in bands.items():
        if band not in HF_BANDS:
            continue
        if not isinstance(ants, dict) or not ants:
            raise ValueError(f"patterns.bands.{band}: an object of antennas")
        ob = {}
        for aid, by_e in ants.items():
            if not isinstance(aid, str) or not _ID.fullmatch(aid):
                raise ValueError(f"patterns.bands.{band}: antenna id {aid!r}")
            if not isinstance(by_e, dict) or set(by_e) != {str(e) for e in elevs}:
                raise ValueError(f"patterns.bands.{band}.{aid}: one list per elevation in elevations_deg")
            oe = {}
            for e, gains in by_e.items():
                if not isinstance(gains, list) or len(gains) != n or not all(_num(g) for g in gains):
                    raise ValueError(f"patterns.bands.{band}.{aid}.{e}: {n} numbers (every {step} degrees)")
                oe[e] = [round(min(30.0, max(-99.0, float(g))), 1) for g in gains]
            ob[aid] = oe
        out_b[band] = ob
    places = []
    for i, pl in enumerate(p.get("places") or []):
        if i >= PLACES_MAX:
            break
        b, km = pl.get("bearing_deg"), pl.get("km")
        if not isinstance(pl.get("name"), str) or not _num(b) or not 0 <= b < 360:
            raise ValueError(f"patterns.places[{i}]: {{name, bearing_deg 0-359, km}}")
        places.append({"name": pl["name"][:32], "bearing_deg": round(float(b), 1),
                       "km": round(float(km)) if _num(km) else None})
    feed = p.get("feed") or {}
    if not isinstance(feed, dict):
        raise ValueError("patterns.feed is not an object")
    return {"step_deg": step, "elevations_deg": list(elevs), "bands": out_b, "places": places,
            "feed": {str(k)[:32]: str(v)[:200] for k, v in feed.items()},
            "note": str(p.get("note") or "")[:300]}


HEARD_KINDS = ("spotted", "heard", "worked")
HEARD_POINTS_MAX = 600            # grid squares per band and antenna
HEARD_COUNT_MAX = 10_000_000
_GRID4 = re.compile(r"[A-R]{2}[0-9]{2}")


def load_heard(path):
    """The measured layer (radio-reach's antenna_heard.py), checked, or
    (None, why). Never raises: a broken file costs the distance chart's dots,
    nothing else."""
    if not path:
        return None, "no heard_file in the antennas block"
    try:
        st = os.stat(path)
        if st.st_size > HEARD_MAX_BYTES:
            return None, f"the heard file is {st.st_size} bytes (more than {HEARD_MAX_BYTES}): not read"
        with open(path) as f:
            raw = json.load(f)
    except FileNotFoundError:
        return None, "the heard file is not there"
    except (OSError, ValueError) as e:
        return None, f"the heard file can't be read ({type(e).__name__})"
    try:
        return _heard(raw), None
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        return None, f"the heard file is not in the expected shape: {e}"[:200]


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= HEARD_COUNT_MAX


def _heard(raw):
    """{generated, since, note, bands: {band: {antenna: {counts, squares,
    hours, points: [{g, b, km, spotted, heard, worked, snr}]}}}}. Points past
    HEARD_POINTS_MAX are dropped (the file lists the busiest first)."""
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ValueError("version is not 1")
    bands = raw.get("bands")
    if not isinstance(bands, dict):
        raise ValueError("bands is not an object")
    out_b = {}
    for band, ants in bands.items():
        if band not in HF_BANDS:
            continue
        if not isinstance(ants, dict):
            raise ValueError(f"bands.{band}: an object of antennas")
        ob = {}
        for aid, a in ants.items():
            where = f"bands.{band}.{aid}"
            if not isinstance(aid, str) or not _ID.fullmatch(aid) or not isinstance(a, dict):
                raise ValueError(f"{where}: an antenna id and an object")
            counts, squares, hours = (a.get(k) or {} for k in ("counts", "squares", "hours"))
            if not all(isinstance(x, dict) for x in (counts, squares, hours)):
                raise ValueError(f"{where}: counts, squares and hours are objects")
            pts = a.get("points")
            if not isinstance(pts, list):
                raise ValueError(f"{where}.points: a list")
            op = []
            for i, p in enumerate(pts[:HEARD_POINTS_MAX]):
                g, b, km = p.get("g"), p.get("b"), p.get("km")
                if (not isinstance(g, str) or not _GRID4.fullmatch(g) or not _num(b) or not 0 <= b <= 360
                        or not _num(km) or not 0 <= km <= 20040
                        or not all(_count(p.get(k, 0)) for k in HEARD_KINDS)):
                    raise ValueError(f"{where}.points[{i}]: {{g (4-character grid), b 0-360, km 0-20040, counts}}")
                snr = p.get("snr")
                op.append({"g": g, "b": round(float(b), 1), "km": round(float(km)),
                           **{k: p.get(k, 0) for k in HEARD_KINDS},
                           "snr": round(float(snr)) if _num(snr) and -60 <= snr <= 60 else None})
            ob[aid] = {"counts": {k: counts.get(k) if _count(counts.get(k)) else 0 for k in HEARD_KINDS},
                       "squares": {k: squares.get(k) if _count(squares.get(k)) else 0 for k in HEARD_KINDS},
                       "hours": {k: hours[k] for k in HEARD_KINDS if _count(hours.get(k))},
                       "points": op}
        out_b[band] = ob
    # The tests beside the model (optional): a bad block costs only itself, never the dots.
    trial, trial_error = None, None
    if raw.get("trial") is not None:
        try:
            trial = _trial(raw["trial"])
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            trial_error = f"the heard file's trial block is not in the expected shape: {e}"[:200]
    return {"generated": str(raw.get("generated") or "")[:40], "since": str(raw.get("since") or "")[:40],
            "note": str(raw.get("note") or "")[:400], "bands": out_b, "trial": trial, "trial_error": trial_error}


TRIAL_DAYS_MAX = 120              # days per series kept for the page (the newest)
BASES = ("model", "early", "measured")


def _trial(raw):
    """Range and antenna tests beside the model (2026-12-28): {generated, note,
    bands: {band: {range: {antenna: {spotted, heard}}, tests: [{a, b, spotted,
    heard}], history: [{day, n, model, corrected}], correction: {antenna: [12
    sectors]} | None}}}. Every number is checked; a field short of data is None."""
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ValueError("version is not 1")

    def num(d, k, lo, hi):
        v = d.get(k)
        if not _num(v) or not lo <= v <= hi:
            raise ValueError(f"{k} = {v!r}")
        return v

    def day(d):
        v = d.get("day")
        if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", v):
            raise ValueError(f"day = {v!r}")
        return v

    def reach(d):
        return {"n": num(d, "n", 0, HEARD_COUNT_MAX), **{k: num(d, k, 0, 20040) for k in ("typical", "far", "max")}}

    def ranges(d):
        if d is None:
            return None
        secs = d["sectors"]
        if not isinstance(secs, list) or len(secs) != SECTORS:
            raise ValueError(f"range sectors: {SECTORS}")
        return {**reach(d), "hours": num(d, "hours", 0, HEARD_COUNT_MAX), "sectors": [x and reach(x) for x in secs],
                "days": [{"day": day(x), **reach(x)} for x in d["days"][-TRIAL_DAYS_MAX:]]}

    def result(d):
        return {"n": num(d, "n", 0, HEARD_COUNT_MAX), **{k: num(d, k, -100, 100) for k in ("db", "lo", "hi", "model")}}

    def test(d):
        return d and {**result(d), "days": [{"day": day(x), **result(x)} for x in d["days"][-TRIAL_DAYS_MAX:]]}

    def aid(v):
        if not isinstance(v, str) or not _ID.fullmatch(v):
            raise ValueError(f"antenna id {v!r}")
        return v

    def correction(secs):
        if not isinstance(secs, list) or len(secs) != SECTORS:
            raise ValueError(f"correction: {SECTORS} sectors")
        out = []
        for x in secs:
            if x.get("basis") not in BASES:
                raise ValueError(f"basis = {x.get('basis')!r}")
            out.append({"correction_db": num(x, "correction_db", -60, 60), "sd_db": num(x, "sd_db", 0, 60),
                        "receivers": num(x, "receivers", 0, HEARD_COUNT_MAX), "days": num(x, "days", 0, HEARD_COUNT_MAX),
                        "basis": x["basis"]})
        return out

    bands = {}
    for band, b in raw["bands"].items():
        if band not in HF_BANDS:
            continue
        bands[band] = {
            "range": {aid(a): {k: ranges(r.get(k)) for k in ("spotted", "heard")} for a, r in b["range"].items()},
            "tests": [{"a": aid(t["a"]), "b": aid(t["b"]), "spotted": test(t.get("spotted")), "heard": test(t.get("heard"))}
                      for t in b["tests"]],
            "history": [{"day": day(h), "n": num(h, "n", 0, HEARD_COUNT_MAX), "model": num(h, "model", 0, 100),
                         "corrected": num(h, "corrected", 0, 100)} for h in b["history"][-TRIAL_DAYS_MAX:]],
            "correction": {aid(a): correction(v) for a, v in b["correction"].items()} if b.get("correction") else None}
    return {"generated": str(raw.get("generated") or "")[:40], "note": str(raw.get("note") or "")[:400], "bands": bands}


class _Watched:
    """A file, loaded by `loader` and re-read when it changes (by mtime and size)."""
    LOADER, NONE = None, ""

    def __init__(self, path):
        self.path, self._sig, self.data, self.why = path, None, None, None

    def get(self):
        if not self.path:
            return None, self.NONE
        try:
            st = os.stat(self.path)
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None
        if sig is None or sig != self._sig:
            self.data, self.why = type(self).LOADER(self.path)
            self._sig = sig
        return self.data, self.why


class Advice(_Watched):
    """The advice file, re-read when it changes."""
    LOADER, NONE = staticmethod(load_advice), "no advice_file in the antennas block"


class Heard(_Watched):
    """The heard file, re-read when it changes."""
    LOADER, NONE = staticmethod(load_heard), "no heard_file in the antennas block"


def view(cfg, state, advice):
    """What the station's pages get: the antennas, each radio's switch and
    what it's on, any state note, and the advice (or why there is none)."""
    data, why = advice.get() if advice is not None else (None, "no advice_file in the antennas block")
    # The patterns are the compass page's (compass(), its own route): ~100 kB
    # that every page's WebSocket must not carry on each flip. compass: whether
    # there is one, so the panel links it.
    adv = {k: v for k, v in data.items() if k not in ("patterns", "patterns_error")} if data else None
    return {"list": [dict(a) for a in cfg.list], "radios": state.view(), "logsync_radio": cfg.logsync_radio,
            "note": state.note, "advice": adv, "advice_error": why, "compass": bool(data and data.get("patterns"))}


def compass(cfg, state, advice, heard=None):
    """The compass page's data: (dict, None), or (None, why). The patterns,
    the antennas (labels, bands), what each radio's switch is on now, and the
    measured layer when there is one (heard, or heard_error saying why not:
    its absence never costs the compass)."""
    data, why = advice.get() if advice is not None else (None, "no advice_file in the antennas block")
    if data is None:
        return None, why
    if not data.get("patterns"):
        return None, data.get("patterns_error") or "the advice file has no patterns (re-export it from the model)"
    h, hwhy = heard.get() if heard is not None else (None, "no heard_file in the antennas block")
    return {"patterns": data["patterns"], "list": [dict(a) for a in cfg.list], "radios": state.view(),
            "names": data.get("antennas") or {}, "generated": data.get("generated") or "",
            "confidence": data.get("confidence") or "", "confidence_note": data.get("confidence_note") or "",
            "heard": h, "heard_error": hwhy}, None
