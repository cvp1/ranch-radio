"""Winlink email through Pat, driven from the Radio Remote page.

Pat (github.com/la5nta/pat) does the protocol: secure login, B2F, compression,
the gateway list. It runs here as a child process, `pat http` bound to
127.0.0.1 (its API has no authentication), and its own web UI is never used.

Radio Remote owns everything around it:
  - the page's mailbox, compose and gateway list go through an allow-list of
    Pat's API (/winlink/api/...); config, connect and the rest are not exposed
  - a session is started from the page's control WebSocket (winlink_connect):
    the URL is checked, the Winlink rigctl lane is armed for that page, Pat's
    blocking /api/connect runs, and when it returns (or is stopped, capped,
    or the page goes away) the lane is disarmed and the radio unkeyed
  - Pat's WebSocket events (log, status, progress, new mail, prompts such as
    a busy channel) are relayed to the pages as {"t": "winlink", ...}
  - station ID (47 CFR 97.119(a), an ID at the end of each communication):
    ardopcf sends it at the end of an attempt, through Pat and the lane like
    any frame. A session that transmitted is disarmed only once that ID is
    out (or a bounded wait passes), never mid-ID; the page closing still
    disarms at once (operator gone). See station_id.py.

Pat keys the radio only through the lane (--winlink-rigctl-port); point Pat's
hamlib rig at it (config hamlib_rigs.<name>.address = localhost:<port>).

One owner for Pat's life (PatEngine._life): start, stop, restart_pat and
the inbound-session cap all go through it. The argv is built from `want` at
spawn time, each child is stamped with a generation, and restart_pat returns
only once a child of the new generation runs and its first Status is in (or
raises PatRestartError). Before every spawn, Pat's config file is read for
four keys only (listen, schedule, ax25.beacon.every, agwpe.addr; the file
holds the Winlink password, nothing else is read or logged): a config that
would make Pat listen, beacon or run scheduled connects on its own keeps Pat
from being launched at all, with the reason on the page (preflight()).

Listen windows (plan winlink-listen, listen_start/_end_listen): with a
host-file plan (listen_plan.ListenPlan, VHF/UHF packet only), the page can
open a bounded window in which Pat answers stations that call this one:
the radio tuned (TunedLane), Pat relaunched with --listen, the hub's
inbound window opened, all read back; ended in the order hub window,
session, Pat, radio. A record beside --addons-state lets the next start
undo a window a crash left, before any Pat runs.
"""

import asyncio
import json
import logging
import os
import re
import shlex
import signal
import subprocess
import time
from collections import deque
from datetime import UTC, datetime
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlsplit

import aiohttp
from aiohttp import web

import license_class as license_class_mod
import p2p_directory
import p2p_directory_config
import p2p_intake
from listen_plan import (APRS_GUARD_HZ, APRS_HZ, HF_DATA_KHZ, HF_DIAL_OFFSET_KHZ,  # noqa: F401
                         HF_HALF_WIDTH_KHZ, MIN_HOURS, PACKET_BANDS, HfListenPlan, ListenError,
                         ListenPlan, hf_data_band_of, packet_band_of)
from pat_config import pat_config_path, preflight, read_pat_config  # noqa: F401 - re-exported for callers

log = logging.getLogger("winlink")

BOXES = ("in", "out", "sent", "archive")
# HF modem schemes the code knows (VARA HF through xara, plan winlink-vara);
# which of them a host has is its own list (PatEngine.hf_modems, published as
# `modems`). VARA FM ("varafm") and a bare "vara" stay refused.
HF_MODEMS = ("ardop", "varahf")
DEFAULT_HF_MODEMS = ("ardop",)   # a host that passes nothing: ARDOP only, as before
MODEM_NAMES = {"ardop": "ARDOP", "varahf": "VARA HF"}
RADIO_TRANSPORTS = HF_MODEMS + ("ax25", "ax25+agwpe", "ax25+linux", "ax25+serial-tnc")
# Where a packet (ax25*) URL may put us: the VHF/UHF data sub-bands of 47 CFR
# 97.305(c), never the APRS channel; the table lives in listen_plan.py, which
# the listen window's validator (and render.py) share. Only for packet URLs:
# the HF band list in server.py also drives auto-tune and codec levels, and an
# HF rig never tunes these. (Without the VHF list every packet gateway was
# refused as off-band, linux-station 2026-10-17, N7RCC-10 on 145.010.)
VHF_HZ = 100e6               # at and above this, a packet URL is checked against PACKET_BANDS
TRANSPORTS = RADIO_TRANSPORTS + ("telnet",)
LOG_KEEP = 300               # log lines kept for a page that opens later
REPLAY_S = 1.0               # Pat replays its log on every WebSocket connect
RESTART_S = 2.0              # wait before starting Pat again after it exits
PING_S = 60.0                # Pat drops a WebSocket silent for 4m10s
ABORT_GRACE_S = 10.0         # after a dirty abort, wait this long for Pat to return
# ardopcf failing to open its sound card: each such frame never reaches the
# air (a Mac station 2026-11-17: 36 of these, two calls "timed out" unheard).
ARDOP_NO_AUDIO_RE = re.compile(r"\bcannot open (playback|capture) device\b.*")
ARDOP_LOG_POLL_S = 0.5
ARDOP_LOG_READ_MAX = 256 * 1024   # bytes read per poll, at most
LICENSE_TIMEOUT_S = 5.0      # a license lookup that takes longer is unknown (General)
READY_WAIT_S = 5.0           # a session waits this long for the event link to Pat
# After Pat's /api/connect returns: how long a session that transmitted stays
# armed for ardopcf's end-of-session ID. ardopcf starts it within a few
# seconds of an abort (the frame in flight, then its 2 s repeat timer); an
# IDFrame + CW ID takes ~9 s.
from winlink_tail import ID_GRACE_S, ID_START_S, TAIL_QUIET_S, id_tail  # noqa: F401,E402 (re-exported)
BOX_READ_S = 3.0             # reading a mailbox listing for the session's sent count
OUTBOX_BUSY = "A Winlink session is running; the outbox can't be changed until it ends."
LIFE_WAIT_S = 15.0           # restart_pat: how long a new Pat has to run and send its first Status
PREFLIGHT_RETRY_S = 30.0     # Pat's config refused: look at it again this often (or on restart_pat)
STOP_WAIT_S = 5.0            # stop(): how long Pat has to exit on SIGTERM before SIGKILL
CONNECT_LINE_S = 10.0        # a "Got connect" log line names the caller of an edge this recent
GOT_CONNECT = re.compile(r"Got connect \(([^:()]+):([^()]+)\)")
# Listen windows (plan winlink-listen B2-B5).
LISTEN_FILE = "winlink-listen.json"   # the window's record, beside --addons-state
READBACK_S = 5.0             # a listen start's read-back: Pat's listener, the hub's registration and window
HUB_UNTIL_SLACK_S = 5.0      # the hub's window must end within this of ours
HF_ASK_GRACE_S = 120.0       # attended HF: how long "still there?" waits for the operator
LISTEN_POLL_S = 1.0          # the window's watcher looks this often (until, the hub, the add-ons)
HUB_POLL_S = 5.0             # ...and asks the hub this often
HUB_MISSES = 3               # the hub not answering this many times in a row ends the window
LINK_WAIT_S = 600.0          # a hub link that outlives a window's end: the radio waits this long for it


def remote_call(remote_addr):
    """The caller in Pat's Status remote_addr ("AX.25:N0XYZ via DIGI" ->
    "N0XYZ"), else the address as Pat gave it (telnet's "tcp:ip:port")."""
    r = (remote_addr or "").strip()
    if r.upper().startswith("AX.25:"):
        return r[6:].split(" via ")[0].strip().upper() or r
    return r or "?"


class PatRestartError(RuntimeError):
    """restart_pat could not get a new Pat running (the reason is the message)."""




def mid_ok(mid, bad=web.HTTPNotFound):
    """The canonical (percent-decoded) MID, or raise bad: empty, a path
    separator, or a leading dot. Pat unescapes and cleans a path itself, so an
    encoded in/X%2F..%2F..%2Fout%2FOUT0 would reach out/OUT0 past every check
    on the box; forward quote(mid, safe="") of what this returns."""
    mid = unquote(mid or "")
    if not mid or "/" in mid or "\\" in mid or mid.startswith("."):
        raise bad()
    return mid


def url_hz(url):
    """The dial frequency (Hz) a connect URL's freq= (kHz) names, or None."""
    try:
        freq = parse_qs(urlsplit(url).query).get("freq")
        return int(round(float(freq[0]) * 1000)) if freq else None
    except ValueError:
        return None


def check_url(url, band_of, license_class="general"):
    """Why this connect URL is refused (None = fine). license_class: the
    privileges an HF data connect is checked against (license_class.py looks
    it up for Pat's MyCall; General when unknown)."""
    try:
        u = urlsplit(url)
    except ValueError:
        return "Not a connect URL."
    if u.scheme not in TRANSPORTS:
        return f"Unsupported transport {u.scheme or '(none)'!r}; use one of {', '.join(TRANSPORTS)}."
    if not u.path.strip("/") and u.scheme != "telnet":
        return "The URL names no gateway."
    freq = parse_qs(u.query).get("freq")
    if freq:
        if u.scheme not in RADIO_TRANSPORTS:
            return "A frequency only makes sense for a radio transport."
        try:
            hz = float(freq[0]) * 1000
        except ValueError:
            return "The frequency is not a number (kHz)."
        if u.scheme.startswith("ax25") and hz >= VHF_HZ:
            # VHF/UHF packet: only the data sub-bands, never the APRS channel.
            # (HF packet keeps the HF band check below, as before.)
            if abs(hz - APRS_HZ) <= APRS_GUARD_HZ:
                return (f"{float(freq[0]):g} kHz is the APRS channel (144.390 MHz); "
                        "Winlink packet never goes out there.")
            if not packet_band_of(hz) and band_of(hz) is None:
                return (f"{float(freq[0]):g} kHz is outside the packet data sub-bands "
                        "(2 m 144.1-148, 1.25 m 222-225, 70 cm 420-450 MHz; 47 CFR 97.305(c)); "
                        "not transmitting there.")
        elif band_of(hz) is None:
            return f"{float(freq[0]):g} kHz is outside the amateur bands; not transmitting there."
        elif (u.scheme in HF_MODEMS
              and hf_data_band_of(hz / 1000 - HF_DIAL_OFFSET_KHZ, license_class) is None):
            # HF ARDOP / VARA HF (and Mercury behind varahf): freq= is the dial;
            # the signal is centred 1.5 kHz above it, and the whole of it must sit
            # in an RTTY/data sub-band (97.305(c)) of the license class of the
            # call that logs in (Pat's MyCall; General when unknown). In-band
            # was not enough: a gateway or peer typed on 14.200 (phone) was dialled.
            centre = hz / 1000 - HF_DIAL_OFFSET_KHZ
            who = license_class_mod.NAMES.get(license_class, "General")
            return (f"{float(freq[0]):g} kHz (dial; signal centred on {centre:g}, "
                    f"+-{HF_HALF_WIDTH_KHZ:g} kHz) is outside the HF data sub-bands at {who} "
                    "privileges (47 CFR 97.301, 97.305(c)); not transmitting there.")
    return None


def check_peer(url, mycall):
    """Why this URL can't be a peer-to-peer (P2P) session (None = fine):
    it names exactly one valid callsign, not this station's own call (an
    SSID of ours is another station: N9ABC-5 is fine for N9ABC), and a radio
    transport says its frequency, so the radio is on a known channel."""
    import ax25
    u = urlsplit(url)
    path = u.path.strip("/")
    if not path or "/" in path:
        return "A peer session names one callsign (no digipeaters)."
    try:
        call = ax25.call_str(*ax25.parse_call(path))
    except ax25.FrameError as e:
        return f"Not a callsign: {e}."
    if path.upper().endswith("*") or path.upper() != call and path.upper() != call + "-0":
        return f"Not a callsign: {path!r}."
    if mycall and call == ax25.call_str(*ax25.parse_call(mycall)):
        return f"{call} is this station's own call; a peer is another station."
    if not mycall:
        return "Pat has not said this station's call yet; try again in a moment."
    if u.scheme in RADIO_TRANSPORTS and url_hz(url) is None:
        return "A peer session on the radio needs its frequency (freq=, kHz)."
    return None


def msg_bytes(m):
    """A message's size from Pat's mailbox listing: its body plus its files'
    sizes, or None when the listing doesn't carry them."""
    body, files = m.get("Body"), m.get("Files")
    if not isinstance(body, str) and not files:
        return None
    try:
        return len((body or "").encode()) + sum(int(f.get("Size") or 0) for f in (files or []))
    except (TypeError, ValueError, AttributeError):
        return None


def redact(url):
    """The URL with any password in it (telnet://CALL:PASS@...) masked, for logs and pages."""
    try:
        u = urlsplit(url)
    except ValueError:
        return url
    if u.password is None:
        return url
    return url.replace(f":{u.password}@", ":***@", 1)


def without_freq(url):
    """The connect URL with its freq= dropped (other parameters kept)."""
    # By string: urlunsplit turns Pat's empty-host "ax25:///CALL" into "ax25:/CALL".
    base, _, query = url.partition("?")
    q = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k != "freq"]
    return base + ("?" + urlencode(q) if q else "")


def url_freq_hz(url):
    """The connect URL's freq= (kHz) in Hz, or None."""
    try:
        freq = parse_qs(urlsplit(url).query).get("freq")
        return float(freq[0]) * 1000 if freq else None
    except ValueError:
        return None


class NoLane:
    """A session that keys no radio of ours: telnet, or packet through the
    hub (whose own transmit gate applies). notice: the host's
    notice(msg, level, ws), for telling the page what to do about tuning."""

    armed = False
    extra_grace_s = 0.0             # PatEngine.stop: more time for end() (a lane that restores)

    def __init__(self, name, notice=None):
        self.name = name
        self.notice = notice

    def state(self):
        return {"armed": False, "codec_db": None, "id": None}

    async def arm(self, ws, url):
        hz = url_freq_hz(url)
        if hz and urlsplit(url).scheme.startswith("ax25") and self.notice:
            # Nothing here can retune the hub's radio: the operator does.
            self.notice(f"Packet via the {self.name}: Pat can't retune it, so it must already be on "
                        f"{hz / 1e6:.3f} MHz (its panel's VFO or channel, on the active side).", "info", ws)
        return True

    async def end(self, started, ok, reason, closing, notify):
        return


class TunedLane(NoLane):
    """Packet through the hub whose radio a tuner (the UV-PRO add-on,
    addons/uvpro.py: qsy(hz), restore(closing)) puts on the gateway's
    frequency before Pat dials and back afterwards. Keys nothing itself.

    If the tuner can't tune, the connect is refused: dialing on whatever
    channel the radio is on would put a Winlink call out on the wrong
    frequency (the APRS channel, as like as not)."""

    def __init__(self, name, tuner, notice, listening=False):
        super().__init__(name, notice)
        self.tuner = tuner
        self.tuned = None               # the tuner's result while the radio is off its channel
        self.listening = listening      # a listen window's lane (B2), not a session's

    async def arm(self, ws, url):
        hz = url_hz(url)
        if not hz:
            return True                 # no frequency asked for: nothing to tune
        r = await self.tuner.qsy(hz)
        if not r.ok:
            log.warning("winlink: packet via %s: not tuned to %.4f MHz (%s); not connecting",
                        self.name, hz / 1e6, r.why)
            if self.listening:
                self.notice(f"Not listening: the {self.name} could not be tuned to {hz / 1e6:.3f} MHz "
                            f"({r.why}).", "warn", ws)
            else:
                self.notice(f"Not connecting: the {self.name} could not be tuned to {hz / 1e6:.3f} MHz "
                            f"({r.why}). Tune it by hand and connect without freq=, or fix the cause.", "warn", ws)
            return False
        self.tuned = r
        self.extra_grace_s = getattr(self.tuner, "restore_closing_s", 0.0)
        log.info("winlink: packet via %s: tuned to %.4f MHz (%s)", self.name, hz / 1e6, r.how)
        self.notice(f"{self.name} tuned to {hz / 1e6:.3f} MHz ({r.how}); back to {r.back} after the "
                    f"{'window' if self.listening else 'session'}.", "info", ws)
        return True

    async def end(self, started, ok, reason, closing, notify):
        r, self.tuned = self.tuned, None
        if r is None:
            return
        done, why = await self.tuner.restore(closing=closing)
        if done:
            log.info("winlink: %s back on %s", self.name, r.back)
            notify({"notify": {"title": f"{self.name} back on {r.back}"}})
        else:
            log.warning("winlink: %s NOT put back on %s: %s", self.name, r.back, why)
            self.notice(f"{self.name} NOT put back on {r.back}: {why}. The add-on keeps trying; "
                        "check the radio.", "warn", None)


def _cutover_why(st, scheme=None):
    """Why no session or listen window may start now because a VARA backend
    switch is running (vara_fence.py), or None."""
    import vara_fence
    path = getattr(st, "cutover_fence_path", None) or os.path.expanduser(vara_fence.CUTOVER_FENCE)
    return vara_fence.cutover_fenced(path, scheme)


class PatEngine:
    def __init__(self, station, args, lane_for=None, hf_modems=None):
        """station: what pages are reached through (notice, _send,
        _broadcast, band_of). lane_for(url, via) -> (lane, None) or (None,
        why): which radio a session keys. Default: this process's radio.
        hf_modems: the HF modems this host has (published as `modems`);
        default ARDOP only, so no caller advertises VARA unless its host
        passes it."""
        self.station = station
        self.args = args
        # lane_for: the station's (which radio a session keys). Without one no
        # HF session can start; packet and telnet still can (NoLane).
        self.lane_for = lane_for or (lambda url, via: (None, "No radio lane here: this Pat runs without a station."))
        self.idle_lane = None           # whose state the page shows between sessions (station.IdleLane)
        self.lane = None                # the running session's lane
        self.port = args.winlink_pat_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.pat_cmd = shlex.split(args.winlink_pat)
        self.config_path = pat_config_path(args, self.pat_cmd)
        self.hf_modems = tuple(m for m in (hf_modems or DEFAULT_HF_MODEMS) if m in HF_MODEMS)
        self.session_max = args.winlink_session_max
        # ardopcf's --logdir (a callable: the folder can follow the radio), or
        # None: an ARDOP session then can't see the modem's sound-card errors.
        self.ardop_logdir = getattr(args, "winlink_ardop_logdir", None)
        self._pat_call = None            # the session's /api/connect, while it runs
        self._end_reason = None          # why the station ended the session itself
        self._end_guard = None           # after an abort: ends the session if Pat doesn't return
        # The lifecycle owner (A5). want: what Pat should be, read when a
        # child is spawned; gen counts restarts. proc_gen is the running
        # child's generation, status_gen the one whose first Status is in.
        self.want = {"listen": None, "gen": 0}
        self._life = asyncio.Lock()
        self._wake = asyncio.Event()
        self._expect_exit = None        # the child restart_pat asked to exit (not a crash)
        self._restart_req = 0           # restart_pat calls so far
        self._spawn_req = 0             # of those, how many the running child's argv covers
        self.blocked = None             # preflight's refusal: Pat is not launched
        self._blocked_gen = None
        self.proc = None
        self.proc_argv = None           # the running child's argv (built from `want` at its spawn)
        self.proc_gen = None
        self.status_gen = None
        # Pat's occupancy (A4), whoever started its exchange. _status_live:
        # a Status has come on the current WebSocket (else Pat's state is
        # unknown, which counts as busy). inbound: an exchange we did not
        # start, {"call", "since", "remote"}.
        self._status_live = False
        self.inbound = None
        self._connect_line = (None, 0.0)   # (call, monotonic) from Pat's "Got connect" line
        self._capping = None
        self.http = None
        self.pat_ws = None
        self.live_at = None          # monotonic time Pat's replayed log is behind us
        self.mycall = None
        self.status = {}
        self.lines = deque(maxlen=LOG_KEEP)
        self.session = None          # running session task
        self.session_url = None
        self.session_peer = False
        self.session_owner = None       # the page that started the running session
        self._stop_asked = False
        self._closing = False
        self._admitting = False          # a connect is arming its lane (no session task yet)
        self._admit_stop = False         # Stop pressed meanwhile: don't start it
        # The outbox is Pat's from admission (its outbox snapshot) to the
        # session's end: a delete or move out of it holds this lock across its
        # check and its call to Pat, and connect() takes it once before _admit.
        self._outbox_lock = asyncio.Lock()
        self._tasks = []
        self.running = False         # between start() and stop(): the Winlink add-on's switch
        # Listen windows (B2-B5). listen_plan: the host's winlink.listen (None:
        # not offered, hidden). listening: the open window. _listen_busy:
        # "starting"/"ending" while one is being opened or closed (it excludes
        # connects and outbox changes like a window does). The record on disk
        # (listen_path) lets the next start undo a window a crash left.
        try:
            self.listen_plan = ListenPlan.from_args(args)
        except ListenError as e:
            log.error("winlink: listening not offered: %s", e)
            self.listen_plan = None
        # Attended HF listening (winlink.listen_hf): the same window slot,
        # record and end path; the radio is an HF radio's lane (RemoteLane),
        # and the page that opened the window must stay open and answer.
        try:
            self.listen_hf_plan = HfListenPlan.from_args(args)
        except ListenError as e:
            log.error("winlink: attended HF listening not offered: %s", e)
            self.listen_hf_plan = None
        self._listen_page = None         # attended HF: the page that opened the window
        self._listen_ack = 0.0           # ...and when its operator last said they are there
        state = getattr(args, "addons_state", None)
        self.listen_path = (os.path.join(os.path.dirname(os.path.expanduser(state)), LISTEN_FILE)
                            if state else None)
        self.listening = None
        self._listen_busy = None
        self._listen_lane = None
        self._listen_task = None
        self._listen_end_task = None
        self._listen_restore = None
        self._listen_abort = False      # Stop listening (or stop()) while a window is still starting
        # The P2P directory (plan winlink-directory, phase 1): read-only, for
        # the Peer picker. A pick fills the Peer fields; it never connects.
        self.p2pdir = None
        try:
            dcfg = p2p_directory.config(getattr(args, "winlink_directory", None))
        except p2p_directory.DirectoryError as e:
            log.error("winlink: P2P directory off: %s", e)
            dcfg = None
        if dcfg:
            cache = (os.path.join(os.path.dirname(os.path.expanduser(state)), p2p_directory.CACHE_FILE)
                     if state else None)
            self.p2pdir = p2p_directory.Directory(*dcfg, cache_path=cache)
        # The license class of Pat's MyCall (license_class.py): the HF data
        # sub-bands a connect may use. Off (or unknown) is General, as before.
        # A caller that names nothing gets no lookup; the station passes the
        # host file's winlink.license_lookup (absent there means on).
        # winlink.license_class, when set, is the operator's own word: no lookup.
        self.license = None
        self._license_seen = None
        try:
            self.license_fixed = license_class_mod.fixed(getattr(args, "winlink_license_class", None))
        except license_class_mod.LicenseConfigError as e:
            log.error("winlink: license class ignored (General privileges): %s", e)
            self.license_fixed = None
        try:
            lurl = (None if self.license_fixed else
                    license_class_mod.config(getattr(args, "winlink_license_lookup", False)))
        except license_class_mod.LicenseConfigError as e:
            log.error("winlink: license lookup off (General privileges): %s", e)
            lurl = None
        if lurl:
            self.license = license_class_mod.LicenseLookup(lurl, self._license_get)
        # The maintainer's station only: listing requests in Pat's inbox,
        # published to the directory repo by a click (p2p_intake).
        self.p2p_intake = None
        try:
            repo = p2p_directory_config.maintain(getattr(args, "winlink_directory", None)) if dcfg else None
        except p2p_directory.DirectoryError as e:
            log.error("winlink: P2P directory intake off: %s", e)
            repo = None
        self._p2pdir_follow = None     # after a publish: refetch until the change is in
        if repo:
            self.p2p_intake = p2p_intake.Intake(repo)
            why = self.p2p_intake.why_not()
            if why:
                log.error("winlink: P2P directory intake: %s", why)

    # --- lifecycle ---

    @property
    def cmd(self):
        """The argv the next Pat gets, from `want` (never a stale copy)."""
        a = list(self.pat_cmd)
        if self.want["listen"]:
            a += ["--listen", self.want["listen"]]       # a global flag: before the command
        return a + ["http", "--addr", f"127.0.0.1:{self.port}"]

    def preflight(self):
        return preflight(self.config_path, self.pat_cmd)

    async def _license_get(self, url):
        if self.http is None:
            raise RuntimeError("no HTTP session")
        async with self.http.get(url, headers={"User-Agent": "ranch-radio"},
                                 timeout=aiohttp.ClientTimeout(total=LICENSE_TIMEOUT_S)) as r:
            return r.status, await r.text()

    async def license_class(self, scheme):
        """The license class an HF data connect on this scheme is checked
        against: Pat's MyCall's, looked up; "general" when unknown or not HF."""
        if scheme not in HF_MODEMS:
            return "general"
        fixed, lookup = getattr(self, "license_fixed", None), getattr(self, "license", None)
        if fixed:
            cls, why = fixed, "the host file's winlink.license_class"
        elif lookup is None or not getattr(self, "mycall", None):
            return "general"
        else:
            cls, why = await lookup.lookup(self.mycall)
        call = getattr(self, "mycall", None)
        if (call, cls, why) != getattr(self, "_license_seen", None):
            self._license_seen = (call, cls, why)
            log.info("winlink: %s is %s (%s); HF data at %s privileges", call,
                     license_class_mod.NAMES.get(cls, "of unknown class"), why,
                     license_class_mod.NAMES.get(cls or "general", "General"))
        return cls or "general"

    async def start(self):
        # Startable again after stop() (the add-on's off/on): a new run.
        async with self._life:
            self._closing = self._stop_asked = False
            self._wake.clear()
            self._expect_exit = self.blocked = None
            self.http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
            # A window a crash left: closed, and no listening Pat left, before
            # any Pat is launched (B5). Never resumed.
            await self._recover_listen()
            self._tasks = [asyncio.create_task(self._supervise()), asyncio.create_task(self._events()),
                           asyncio.create_task(self._inbound_watch())]
            self.running = True

    async def stop(self):
        self.running = False
        self._closing = True
        self._wake.set()                   # a supervisor napping (crashed Pat, refused config) returns
        self._listen_abort = True          # a window still starting undoes itself (it sees _closing too)
        if self._listen_busy == "starting":
            end = time.monotonic() + LIFE_WAIT_S + ABORT_GRACE_S
            while self._listen_busy == "starting" and time.monotonic() < end:
                await asyncio.sleep(0.05)
        if self._listen_end_task and not self._listen_end_task.done():
            await asyncio.wait({self._listen_end_task}, timeout=3 * ABORT_GRACE_S + 2 * STOP_WAIT_S)
        if self.listening or self._listen_busy or self._listen_lane:
            # B4 from stop(): the hub window, Pat and the radio, in that order.
            try:
                await asyncio.wait_for(self._end_listen("the server is stopping", stopping=True),
                                       3 * ABORT_GRACE_S + 2 * STOP_WAIT_S)
            except (TimeoutError, asyncio.CancelledError):
                log.warning("winlink: ending the listen window was cut short (stopping); the next start "
                            "finishes it from its record")
        end = time.monotonic() + ABORT_GRACE_S
        while self._admitting and time.monotonic() < end:
            await asyncio.sleep(0.05)      # a connect arming its lane: it sees _closing and undoes it
        if self.session and not self.session.done():
            await self.abort("server stopping")
            # A lane that puts the radio back (TunedLane) gets a bounded extra
            # wait for that, so a restart doesn't strand the radio off its channel.
            grace = ABORT_GRACE_S + (getattr(self.lane, "extra_grace_s", 0.0) or 0.0)
            try:
                await asyncio.wait_for(asyncio.shield(self.session), grace)
            except (TimeoutError, asyncio.CancelledError):
                self.session.cancel()
        async with self._life:             # a restart_pat in flight sees _closing and gives up
            await self._end_child(self.proc)
            sup = self._tasks[0] if self._tasks else None
            if sup is not None:
                # The supervisor ends its own child: one it was spawning
                # when stop came is terminated there, never orphaned.
                try:
                    await asyncio.wait_for(asyncio.shield(sup), STOP_WAIT_S + 1)
                except (TimeoutError, asyncio.CancelledError):
                    pass
            for t in self._tasks:
                t.cancel()
            if self._p2pdir_follow and not self._p2pdir_follow.done():
                self._p2pdir_follow.cancel()
            await self._end_child(self.proc)
        if self.http:
            await self.http.close()

    async def _end_child(self, proc):
        if proc is None or proc.returncode is not None:
            return
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), STOP_WAIT_S)
        except TimeoutError:
            log.warning("winlink: Pat (pid %d) did not exit on SIGTERM; killing it", proc.pid)
            proc.kill()
            try:
                await asyncio.wait_for(proc.wait(), STOP_WAIT_S)
            except TimeoutError:
                log.error("winlink: Pat (pid %d) did not exit on SIGKILL", proc.pid)

    async def _nap(self, seconds):
        """Sleep, or less if restart_pat or stop wakes the supervisor."""
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except TimeoutError:
            pass
        self._wake.clear()

    async def _supervise(self):
        while not self._closing:
            gen = self.want["gen"]
            why = self.preflight()
            if why:
                if why != self.blocked:
                    log.warning("winlink: not starting Pat: %s", why)
                    self.station.notice(f"Winlink is off: {why}.", "warn")
                self.blocked, self._blocked_gen = why, gen
                self._send({"blocked": why})
                await self._nap(PREFLIGHT_RETRY_S)
                continue
            if self.blocked:
                log.info("winlink: Pat's config is clear again; starting Pat")
                self.blocked = self._blocked_gen = None
                self._send({"blocked": None})
            argv, covers = self.cmd, self._restart_req
            try:
                proc = await asyncio.create_subprocess_exec(
                    *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            except OSError as e:
                log.error("cannot start Pat (%s): %s", " ".join(argv), e)
                await self._nap(30)
                continue
            self.proc, self.proc_gen, self._spawn_req = proc, gen, covers
            self.proc_argv = argv
            if "--listen" in argv:
                self._note_listen_child(proc.pid, argv)
            if self._closing:              # stopped while it was being started
                await self._end_child(proc)
                return
            log.info("Pat started (pid %d, generation %d) on 127.0.0.1:%d%s", proc.pid, gen, self.port,
                     f" listening on {self.want['listen']}" if "--listen" in argv else "")
            async for raw in proc.stdout:
                log.debug("pat: %s", raw.decode(errors="replace").rstrip())
            code = await proc.wait()
            if self._closing:
                return
            if self._expect_exit is proc:
                self._expect_exit = None
                continue                   # restart_pat(): asked for, start it again now
            log.warning("Pat exited (code %s); starting it again in %gs", code, RESTART_S)
            self.station.notice("Winlink engine (Pat) stopped; restarting it.", "warn")
            await self._nap(RESTART_S)

    async def _events(self):
        """Follow Pat's WebSocket and relay it to the pages."""
        while not self._closing:
            try:
                gen, proc = self.proc_gen, self.proc
                async with self.http.ws_connect(f"{self.base}/ws", heartbeat=None,
                                                timeout=aiohttp.ClientWSTimeout(ws_close=5)) as ws:
                    self.pat_ws = ws
                    self._ws_child = (gen, proc)
                    self.lines.clear()
                    joined = time.monotonic()
                    self.live_at = joined + REPLAY_S
                    pinger = asyncio.create_task(self._ping(ws))
                    try:
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                await self._on_pat(json.loads(msg.data), time.monotonic() - joined < REPLAY_S)
                    finally:
                        pinger.cancel()
                        self.pat_ws = self.live_at = None
                        self._status_live = False   # unknown now: busy until a new Status says not
            except (aiohttp.ClientError, OSError, ValueError):
                pass
            await asyncio.sleep(0.2)

    async def _ping(self, ws):
        while True:
            await asyncio.sleep(PING_S)
            await ws.send_str(json.dumps({"Pong": True}))

    async def _on_pat(self, m, replay):
        if "Ping" in m and self.pat_ws:
            await self.pat_ws.send_str(json.dumps({"Pong": True}))
        elif "MyCall" in m:
            self.mycall = m["MyCall"]
        elif "LogLine" in m:
            line = m["LogLine"].rstrip()
            self.lines.append(line)
            if not replay:
                self._send({"log": line})
                got = GOT_CONNECT.search(line)
                if got:
                    call = got.group(2).strip().upper()
                    self._connect_line = (call, time.monotonic())
                    if self.inbound and self.inbound.get("from") == "remote_addr":
                        self.inbound.update(call=call, **{"from": "log"})
                        self._send({"inbound": self.inbound})
        elif "Status" in m:
            self.status = m["Status"]
            self._status_live = True
            gen, proc = getattr(self, "_ws_child", (None, None))
            if proc is not None and proc is self.proc and proc.returncode is None:
                self.status_gen = gen      # this child's Status is in (restart_pat waits for it)
            await self._track_inbound()
            self._send({"status": self.status})
        elif "Progress" in m:
            self._send({"progress": m["Progress"]})
        elif "Notification" in m:
            self._send({"notify": m["Notification"]})
        elif "UpdateMailbox" in m:
            self._send({"mailbox": True})
        elif "Prompt" in m:
            self._send({"prompt": m["Prompt"]})
        elif "PromptAbort" in m:
            self._send({"prompt_abort": m["PromptAbort"]})

    # --- Pat's occupancy (A4) ---

    @property
    def pat_busy(self):
        """Pat is in an exchange or dialing, or we can't tell (no Status on
        the current WebSocket): only a newer Status saying otherwise clears it."""
        if self.pat_ws is None or not self._status_live:
            return True
        return bool(self.status.get("connected") or self.status.get("dialing"))

    def _our_session(self):
        return bool(self.session and not self.session.done())

    async def _track_inbound(self):
        up = bool(self.status.get("connected"))
        if up and self.inbound is None and not self._our_session():
            call, at = self._connect_line
            how = "log"
            if not call or time.monotonic() - at > CONNECT_LINE_S:
                call, how = remote_call(self.status.get("remote_addr")), "remote_addr"
            # As connect() does: a mailbox change already past its check
            # finishes first; any later one sees inbound and gets a 409.
            async with self._outbox_lock:
                self.inbound = {"call": call, "since": time.time(),
                                "remote": self.status.get("remote_addr") or "", "from": how}
            log.info("winlink: Pat is in a session with %s that was not started here (%s)",
                     call, self.inbound["remote"])
            self._send({"inbound": self.inbound})
        elif not up and self.inbound is not None:
            log.info("winlink: the session with %s ended", self.inbound["call"])
            self.inbound = None
            self._send({"inbound": None})

    def chat_refusal(self):
        """Why VARA chat (vara_chat.py) may not take xara from Pat now, or
        None: no session, connect, inbound call or listen window."""
        if self._admitting or self._our_session():
            return "a Winlink session is running"
        if self.inbound:
            return f"Pat is in a session with {self.inbound['call']}"
        if self.pat_busy:
            return ("Pat is busy (connected or dialing)" if self._status_live
                    else "Pat's state is not known (no status from it)")
        if self.listening or self._listen_busy:
            return "a Winlink listen window is open"
        return None

    def _busy_why(self):
        """Why a connect must not dial now (None = Pat is free)."""
        if self.inbound:
            return f"Pat is in a session with {self.inbound['call']}; not connecting."
        if self.pat_busy:
            return ("Pat is busy (connected or dialing)" if self._status_live
                    else "Pat's state is not known (no status from it)") + "; not connecting."
        return None

    async def _inbound_watch(self):
        """The session cap for exchanges we did not start."""
        while not self._closing:
            await asyncio.sleep(0.25)
            ib = self.inbound
            if (ib and self.session_max and not ib.get("capped")
                    and time.time() - ib["since"] > self.session_max):
                ib["capped"] = True
                self._capping = asyncio.create_task(self._cap_inbound(ib))

    async def _exchange_gone(self, ib, proc):
        """Is the capped exchange really over? On packet, only the hub's link
        leaving its list says so (Pat's dirty disconnect does nothing on
        AX.25, F9); elsewhere Pat's Status, or Pat being dead."""
        if ib.get("remote", "").upper().startswith("AX.25:"):
            probe = getattr(self.station, "winlink_hub_links", None)
            links = await probe() if probe else None
            if links is not None:
                return not any(str(l.get("remote", "")).upper() == ib["call"].upper() for l in links)
        return self.inbound is not ib or (proc is not None and proc.returncode is not None)

    async def _wait_gone(self, ib, proc, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self._closing:
            if await self._exchange_gone(ib, proc):
                return True
            await asyncio.sleep(0.2)
        return await self._exchange_gone(ib, proc)

    async def _cap_inbound(self, ib):
        call = ib["call"]
        log.warning("winlink: the session with %s ran past the %gs limit; disconnecting it", call, self.session_max)
        self.station.notice(f"Winlink: the session with {call} ran past {self.session_max:g}s; ending it.", "warn")
        await self._disconnect(dirty=False)
        if await self._wait_gone(ib, self.proc, ABORT_GRACE_S):
            log.info("winlink: the session with %s ended on a disconnect", call)
            return
        await self._escalate(ib)

    async def _escalate(self, ib, gone=None):
        """A graceful disconnect did not end the exchange: SIGTERM Pat (its
        first one aborts the exchange and keeps running, F9), then SIGKILL;
        the hub drops a dead client's links (F12). The owner respawns Pat
        from `want`. gone(proc, seconds): the end test (default: _wait_gone)."""
        call = ib["call"]
        gone = gone or (lambda proc, seconds: self._wait_gone(ib, proc, seconds))
        async with self._life:             # the owner signals Pat, and respawns it
            proc = self.proc
            if self._closing or proc is None or proc.returncode is not None:
                return
            log.warning("winlink: %s still connected %gs after a disconnect; stopping Pat (SIGTERM)",
                        call, ABORT_GRACE_S)
            self.want["gen"] += 1
            gen = self.want["gen"]
            self._expect_exit = proc
            proc.terminate()
            if not await gone(proc, ABORT_GRACE_S):
                log.warning("winlink: %s still connected after SIGTERM; killing Pat (SIGKILL)", call)
                proc.kill()
            try:
                await asyncio.wait_for(proc.wait(), STOP_WAIT_S)
            except TimeoutError:
                # Pat survived SIGTERM but the exchange is gone: it runs on.
                self._expect_exit = None
                log.info("winlink: the session with %s ended; Pat kept running", call)
                return
            self._wake.set()
            end = time.monotonic() + LIFE_WAIT_S
            while time.monotonic() < end and not self._closing:
                if self.proc_gen == gen and self.status_gen == gen:
                    log.info("winlink: Pat started again after ending the session with %s", call)
                    return
                await asyncio.sleep(0.05)
            log.error("winlink: Pat did not come back after ending the session with %s", call)

    def _send(self, d, ws=None):
        payload = json.dumps({"t": "winlink", **d})
        if ws is not None:
            asyncio.ensure_future(self.station._send(ws, payload))
        else:
            self.station._broadcast(payload)

    def lane_state(self):
        lane = self.lane or self.idle_lane
        return lane.state() if lane else {"armed": False, "codec_db": None, "id": None}

    def modem_state(self):
        """The panel radio's modems (modem_status, relayed by its RadioWatch),
        during a session too: the session's own lane state does not carry it."""
        return self.idle_lane.state().get("modem") if self.idle_lane else None

    def pat_ready(self):
        """Pat is up now, not just once: the current child runs, its own
        Status is in (this generation's), and its WebSocket is live. A
        retained status from a child that has exited is not ready (M1 r3 R4)."""
        p = getattr(self, "proc", None)
        return bool(getattr(self, "running", True) and p is not None and p.returncode is None
                    and getattr(self, "status_gen", None) == getattr(self, "proc_gen", None)
                    and getattr(self, "pat_ws", None) is not None and getattr(self, "_status_live", False))

    def snapshot(self):
        return {**self.lane_state(), "modem": self.modem_state(), "session": self.session_url, "peer": self.session_peer,
                "pat_ready": self.pat_ready(), "admitting": bool(self._admitting),
                "via": self.lane.name if self.lane else None,
                "modems": list(self.hf_modems), "blocked": self.blocked,
                "inbound": self.inbound, "pat_busy": self.pat_busy, "listen": self.listen_state(),
                "mycall": self.mycall, "status": self.status, "log": list(self.lines)[-100:]}

    # --- sessions ---

    async def connect(self, ws, url, via=None, peer=False):
        st = self.station
        if self._admitting or (self.session and not self.session.done()):
            st.notice("A Winlink session is already running.", "warn", ws)
            return
        if self.listening or self._listen_busy:
            st.notice(self._listen_busy_text() + "; stop listening to connect.", "warn", ws)
            return
        # Reserved from here until the session task exists (or the connect is
        # refused): arming may take seconds (a tuner writing the radio), and a
        # second connect must not slip in meanwhile.
        self._admitting, self._admit_stop = True, False
        try:
            # A mailbox change already past its check finishes before the
            # outbox snapshot; any later one sees _admitting and gets a 409.
            async with self._outbox_lock:
                pass
            await self._admit(ws, url, via, peer)
        finally:
            self._admitting = False

    async def _admit(self, ws, url, via, peer=False):
        st = self.station
        why = check_url(url, st.band_of, await self.license_class(urlsplit(url).scheme))
        if not why and peer:
            why = check_peer(url, self.mycall)
        lane = None
        if not why and getattr(st, "tx_stopped", None) and urlsplit(url).scheme != "telnet":
            # STOP TX: no session that keys a radio until the operator resumes.
            why = "Not connecting: transmit is stopped (STOP TX); press Resume first."
        if not why:
            lane, why = self.lane_for(url, via)
        if why or self.inbound:
            st.notice(why or self._busy_why(), "warn", ws)
            return
        if not await self._ready():
            st.notice("The Winlink engine (Pat) is not answering; not connecting.", "warn", ws)
            return
        # Pat may take an inbound call at any await below: re-checked after
        # each one, and the lane is undone if it was already armed (A4).
        if self._busy_why():
            st.notice(self._busy_why(), "warn", ws)
            return
        queued = await self._outbox()      # read before arming: what this session may send
        self._inbox_before = await self._sizes("in")   # for the session record's bytes received
        if self.session and not self.session.done():
            st.notice("A Winlink session is already running.", "warn", ws)
            return
        if self._busy_why():
            st.notice(self._busy_why(), "warn", ws)
            return
        # A VARA backend switch that began during the awaits above (it may
        # restart this station and Pat) wins: checked last, no await between
        # this and arming (M1 r4 Q5). The radios check the same fence.
        why = _cutover_why(st, "varahf" if urlsplit(url).scheme == "varahf" else None)
        if why:
            st.notice(f"Not connecting: {why}.", "warn", ws)
            return
        try:
            armed = await lane.arm(ws, url)
        except Exception as e:             # never dial on a half-armed lane
            log.exception("winlink: arming %s", lane.name)
            st.notice(f"Not connecting: arming {lane.name} failed ({type(e).__name__}: {e}).", "warn", ws)
            await self._end_unstarted(lane, f"arming failed: {e}")
            return
        if not armed:
            return                         # refused; the reason was sent to the page
        if self._closing or self._admit_stop:
            st.notice("Stopped before connecting.", "info", ws)
            await self._end_unstarted(lane, "stopped before it started")
            return
        busy = self._busy_why()
        if busy:                           # nothing is dialed: the lane is undone
            log.info("winlink: connect undone after arming: %s", busy)
            st.notice(busy, "warn", ws)
            await self._end_unstarted(lane, busy)
            return
        self.lane = lane
        self._send({**lane.state(), "armed": True, "via": lane.name})     # the lane's state: armed, scheme, codec, ID
        self.session_owner = ws
        self._stop_asked = False
        self.session_url = redact(url)
        self.session_peer = bool(peer)
        pat_url = url
        hz = url_freq_hz(url)
        if isinstance(lane, NoLane) and urlsplit(url).scheme.startswith("ax25") and hz:
            # Pat would QSY first and fail ("Unable to QSY: missing rig
            # reference ... ax25+agwpe", linux-station 2026-10-17): no rig control
            # reaches the hub's radio through Pat. The radio is tuned on its own
            # panel, or by the lane's tuner (TunedLane) in arm() above, which
            # saw the full URL; Pat gets it without freq=.
            pat_url = without_freq(url)
            log.info("winlink: packet via %s: freq dropped for Pat (no QSY); the radio must be on %.4f MHz",
                     lane.name, hz / 1e6)
        self.session = asyncio.create_task(self._session(url, queued, pat_url, peer))

    async def _end_unstarted(self, lane, reason):
        """A lane armed (or half-armed) for a session that never started: undo it."""
        try:
            await lane.end(time.time(), False, reason, lambda: self._closing, self._send)
        except Exception:                  # noqa: BLE001 - logged; the connect is refused either way
            log.exception("winlink: undoing %s", lane.name)

    async def restart_pat(self, why):
        """Start Pat again (its modem moved to another radio, a listen
        window began or ended) with the argv `want` gives now, whether the
        old Pat is alive or not. Returns once a child of the new generation
        runs and its first Status (and the live log) are in; raises
        PatRestartError otherwise. Concurrent calls share one respawn: a
        child whose argv was built after a call asked (the supervisor
        stamps each spawn with the calls it covers) satisfies that call. A
        no-op while Winlink is switched off (its next start reads `want`)."""
        if not self.running:
            return
        self._restart_req += 1
        mine = self._restart_req
        async with self._life:
            p = self.proc
            if (self._spawn_req >= mine and p is not None and p.returncode is None
                    and self.status_gen == self.proc_gen and self.pat_ws is not None):
                log.info("winlink: restart (%s) already done by the Pat started for an earlier one", why)
                return
            await self._respawn(why)

    async def _respawn(self, why):
        if self._closing:
            raise PatRestartError("Winlink is stopping")
        self.want["gen"] += 1
        gen = self.want["gen"]
        log.info("winlink: restarting Pat (%s), generation %d", why, gen)
        old = self.proc
        if old is not None and old.returncode is None:
            self._expect_exit = old
            await self._end_child(old)
        self._wake.set()                   # a supervisor napping after a crash starts it now
        end = time.monotonic() + LIFE_WAIT_S
        while time.monotonic() < end:
            if self._closing:
                raise PatRestartError("Winlink is stopping")
            if self.blocked and self._blocked_gen == gen:
                raise PatRestartError(self.blocked)
            p = self.proc
            if (self.proc_gen == gen and p is not None and p.returncode is None
                    and self.status_gen == gen and self.pat_ws is not None):
                if await self._ready():
                    return
            await asyncio.sleep(0.05)
        raise PatRestartError(f"Pat did not come back within {LIFE_WAIT_S:g}s")

    async def _ready(self):
        """Wait until Pat's events reach the pages live (not its log replay),
        so a page sees every line and prompt of the session."""
        end = time.monotonic() + READY_WAIT_S
        while time.monotonic() < end:
            if self.pat_ws is not None and self.live_at and time.monotonic() >= self.live_at:
                return True
            await asyncio.sleep(0.05)
        return False

    async def _call(self, url):
        async with self.http.get(f"{self.base}/api/connect", params={"url": url},
                                 timeout=aiohttp.ClientTimeout(total=None)) as r:
            return r.status, await r.text()

    async def _listing(self, box):
        """One of Pat's mailbox listings, or None if it can't be read."""
        try:
            async with self.http.get(f"{self.base}/api/mailbox/{box}",
                                     timeout=aiohttp.ClientTimeout(total=BOX_READ_S)) as r:
                if r.status != 200:
                    log.warning("winlink: mailbox %s answered %s", box, r.status)
                    return None
                return [m for m in json.loads(await r.text()) if m.get("MID")]
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            log.warning("winlink: could not read mailbox %s: %s", box, e)
            return None

    async def _mids(self, box):
        """The MIDs in one of Pat's mailboxes, or None if it can't be read."""
        msgs = await self._listing(box)
        return None if msgs is None else {m["MID"] for m in msgs}

    async def _outbox(self):
        """{MID: P2P only?} for the outbox now, or None if it can't be read.
        Each message's size is kept for the session record (_queued_sizes)."""
        msgs = await self._listing("out")
        self._queued_sizes = {} if msgs is None else {m["MID"]: msg_bytes(m) for m in msgs}
        return None if msgs is None else {m["MID"]: bool(m.get("P2POnly")) for m in msgs}

    async def _sizes(self, box):
        """{MID: bytes or None} for a mailbox now, or None if it can't be read."""
        msgs = await self._listing(box)
        return None if msgs is None else {m["MID"]: msg_bytes(m) for m in msgs}

    async def _record(self, url, started, ok, reason, queued, sent_mids, received, peer, lane=None):
        """The session's one structured line (plan winlink-vara A8): the trial's
        keep-or-drop data, appended to the server log. No password: the
        gateway is the URL's path, never its netloc."""
        u = urlsplit(url)
        q = parse_qs(u.query)
        end = time.time()
        sizes = getattr(self, "_queued_sizes", {}) or {}
        bytes_sent = None
        if sent_mids is not None:
            got = [sizes.get(m) for m in sent_mids]
            bytes_sent = None if any(b is None for b in got) else sum(got)
        bytes_received = None
        before = getattr(self, "_inbox_before", None)
        if before is not None:
            after = await self._sizes("in")
            if after is not None:
                new = [b for m, b in after.items() if m not in before]
                bytes_received = None if any(b is None for b in new) else sum(new)
        # xara's highest speed level: the lane knows where its log is (a
        # station's RemoteLane reads the radio's), else this process's tail.
        tail = getattr(self.station, "vara_tail", None)
        lane_level = getattr(lane, "max_level", None)      # the session's lane (self.lane is cleared by now)
        level = None
        if u.scheme == "varahf":
            level = lane_level(started, end) if lane_level is not None else (
                tail.max_level(started, end) if tail is not None else None)
        if ok:
            outcome = "ok"
        elif reason and str(reason).startswith("stopped after the"):
            outcome = "capped"
        elif self._stop_asked:
            outcome = "stopped"
        else:
            outcome = "failed"
        rec = {"scheme": u.scheme, "bw": (q.get("bw") or [None])[0], "gateway": u.path.strip("/") or None,
               "freq_khz": (url_hz(url) or 0) / 1000 or None, "peer": bool(peer),
               "start": round(started, 3), "end": round(end, 3), "seconds": round(end - started, 1),
               "outcome": outcome, "reason": None if ok else (str(reason) if reason else None),
               "sent": None if sent_mids is None else len(sent_mids), "received": received,
               "bytes_sent": bytes_sent, "bytes_received": bytes_received, "max_level": level}
        log.info("winlink session: %s", json.dumps(rec, sort_keys=True))
        return rec

    async def _sent_count(self, queued):
        """(sent, left, unsent) for a session: of the messages in the outbox
        when it started (queued, {MID: P2P only?}), how many Pat moved to
        sent/ (measured, whatever the remote took: a peer takes what is
        addressed to the forwarders it advertised, F6), how many are still
        out, and of those how many a gateway should have taken (not P2P
        only). Pat's /api/connect reports only NumReceived, so this is read
        from the mailboxes. None where a listing could not be read (unknown,
        not 0)."""
        self._sent_mids = None
        if queued is None:
            return None, None, None
        if not queued:
            self._sent_mids = set()
            return 0, 0, 0
        if not isinstance(queued, dict):
            queued = dict.fromkeys(queued, False)
        sent, out = await self._mids("sent"), await self._mids("out")
        self._sent_mids = None if sent is None else set(queued) & sent
        left = None if out is None else {m for m in queued if m in out}
        return (None if sent is None else len(set(queued) & sent),
                None if left is None else len(left),
                None if left is None else sum(1 for m in left if not queued[m]))

    async def _session(self, url, queued=None, pat_url=None, peer=False):
        ok, received, reason = False, 0, None
        sent = left = unsent = None
        started = time.time()
        shown = redact(url)
        log.info("winlink: %ssession to %s", "peer (P2P) " if peer else "", shown)
        self._send({"session": "started", "url": shown, "peer": bool(peer)})
        # Pat's call runs as its own task, so that after a cap or an abort we
        # can still see when Pat returns (with ardopcf's ID sent by then).
        self._end_reason = None
        call = asyncio.ensure_future(self._call(pat_url or url))
        self._pat_call = call
        watch = None
        if urlsplit(url).scheme == "ardop" and self.ardop_logdir is not None:
            watch = asyncio.ensure_future(self._ardop_audio_watch())
        try:
            done, _ = await asyncio.wait({call}, timeout=self.session_max)
            if call in done and call.cancelled():
                # The station ended it (_end_guard): Pat never returned.
                reason = self._end_reason or "ended here: Pat did not return"
            elif call in done:
                status, body = call.result()
                tail = body[body.find("{"):] if "{" in body else "{}"
                received = json.loads(tail).get("NumReceived", 0)
                ok = status == 200
                if not ok:
                    reason = self._end_reason or self._last_failure() or "session failed"
            else:
                reason = f"stopped after the {self.session_max:g}s session limit"
                log.warning("winlink: %s", reason)
                await self._disconnect(dirty=True)
                await asyncio.wait({call}, timeout=ABORT_GRACE_S)
        except asyncio.CancelledError:
            reason = reason or "cancelled"
            await self._disconnect(dirty=True)
        except (aiohttp.ClientError, OSError, ValueError) as e:
            reason = f"lost the Winlink engine: {e}"
            log.warning("winlink: %s", reason)
        finally:
            if not call.done():
                call.cancel()
            if watch is not None and not watch.done():
                watch.cancel()
            self._pat_call = None
            self.session_url = None
            lane = self.lane
            try:
                await lane.end(started, ok, reason, lambda: self._closing, self._send)
            except asyncio.CancelledError:
                log.warning("winlink: ending the session on %s was cut short (stopping)%s", lane.name,
                            "; the radio may not be back on its channel" if isinstance(lane, TunedLane) else "")
            except Exception:              # never leave the session looking alive
                log.exception("winlink: ending the session on %s", lane.name)
            self.lane = self.session_owner = None
            self._send({"armed": False, "via": None})
            try:                            # after disarm: never holds the radio armed
                sent, left, unsent = await self._sent_count(queued)
            except asyncio.CancelledError:
                pass
            self.session_peer = False
            log.info("winlink: session ended ok=%s sent=%s received=%s left=%s%s", ok, sent, received, left,
                     f" ({reason})" if reason else "")
            try:
                await self._record(url, started, ok, reason, queued, getattr(self, "_sent_mids", None),
                                   received, peer, lane=lane)
            except asyncio.CancelledError:
                pass
            except Exception:              # the record is for the trial; never breaks a session
                log.exception("winlink: session record")
            # A gateway takes everything but P2P-only messages; a peer only
            # what is addressed to it (its forwarder list isn't visible
            # here), so "left in the outbox" is a warning for gateways only.
            if peer:
                unsent = None
            elif ok and unsent:
                log.warning("winlink: %d message(s) still in the outbox after a good session",
                            unsent)
            self._send({"session": "ended", "ok": ok, "sent": sent, "left": left, "unsent": unsent,
                        "peer": bool(peer), "received": received, "reason": reason,
                        "id": lane.state()["id"]})

    def _last_failure(self):
        for line in reversed(self.lines):
            if "Unable to establish" in line or "failed" in line.lower() or "cancel" in line.lower():
                return line.split(": ", 1)[-1] if line.startswith("20") else line
        return None

    async def stop_session(self, ws=None):
        if self._admitting and not (self.session and not self.session.done()):
            self._admit_stop = True        # still arming: it is undone instead of started
            return
        if not (self.session and not self.session.done()):
            return
        dirty = self._stop_asked           # a second Stop aborts the modem hard
        self._stop_asked = True
        await self._disconnect(dirty=dirty)
        if dirty:
            self._guard_end("Stop pressed twice")

    async def abort(self, why):
        """Operator gone / server stopping: end the session now."""
        if self.session and not self.session.done():
            log.warning("winlink: aborting session (%s)", why)
            await self._disconnect(dirty=True)
            self._guard_end(why)

    def _guard_end(self, why):
        """After a dirty disconnect: if Pat hasn't returned within
        ABORT_GRACE_S, end the session here. Pat can be stuck before it
        dials (a wedged modem), where a disconnect has nothing to stop
        (a Mac station 2026-11-17: the page showed a session for minutes)."""
        if self._end_guard is not None and not self._end_guard.done():
            return
        session = self.session
        if session is None or session.done():
            return

        async def guard():
            done, _ = await asyncio.wait({session}, timeout=ABORT_GRACE_S)
            if done:
                return
            call = self._pat_call
            if call is None or call.done():
                return
            log.warning("winlink: Pat did not return %gs after the disconnect (%s); ending the session here",
                        ABORT_GRACE_S, why)
            self._end_reason = self._end_reason or (
                f"ended here: Pat did not return {ABORT_GRACE_S:g} s after the disconnect ({why}); "
                "the modem may be stuck: restart it before the next call")
            call.cancel()

        self._end_guard = asyncio.ensure_future(guard())

    def _ardop_log_dir(self):
        d = self.ardop_logdir
        try:
            d = d() if callable(d) else d
        except Exception:                  # noqa: BLE001 - a folder we can't name is no folder
            return None
        return os.fspath(d) if d else None

    async def _ardop_audio_watch(self):
        """During an ARDOP session: follow ardopcf's newest debug log from
        the session's start. A "cannot open ... device" line means that frame
        never reached the air: end the session and say so, instead of a
        connect timeout that reads as "no answer"."""
        d = self._ardop_log_dir()
        if not d:
            return
        pos = {}

        def newest():
            try:
                names = [n for n in os.listdir(d) if n.startswith("ARDOPDebug") and n.endswith(".log")]
            except OSError:
                return None
            return os.path.join(d, max(names)) if names else None   # ARDOPDebug<port>_<YYYYMMDD>.log

        start = newest()
        if start:
            try:
                pos[start] = os.path.getsize(start)
            except OSError:
                pass
        while True:
            await asyncio.sleep(ARDOP_LOG_POLL_S)
            path = newest()
            if not path:
                continue
            try:
                with open(path, "rb") as f:
                    f.seek(pos.get(path, 0))
                    chunk = f.read(ARDOP_LOG_READ_MAX)
            except OSError:
                continue
            end = chunk.rfind(b"\n") + 1           # whole lines only
            pos[path] = pos.get(path, 0) + end
            for line in chunk[:end].decode(errors="replace").splitlines():
                m = ARDOP_NO_AUDIO_RE.search(line)
                if m:
                    self._end_reason = (f"ARDOP is not on the air: ardopcf {m.group(0)}. Another program "
                                        "may be holding the sound card; nothing was heard from this call")
                    log.warning("winlink: %s", self._end_reason)
                    await self._disconnect(dirty=True)
                    self._guard_end("ardopcf can't open its sound card")
                    return

    async def _disconnect(self, dirty):
        try:
            async with self.http.get(f"{self.base}/api/disconnect",
                                     params={"dirty": "true" if dirty else "false"},
                                     timeout=aiohttp.ClientTimeout(total=5)) as r:
                await r.read()
        except (TimeoutError, aiohttp.ClientError, OSError) as e:
            log.warning("winlink: disconnect request failed: %s", e)

    async def answer_prompt(self, pid, value):
        if self.pat_ws is not None:
            await self.pat_ws.send_str(json.dumps(
                {"prompt_response": {"id": str(pid), "value": str(value), "error": None}}))

    # --- listen windows (plan winlink-listen B2-B5) ---
    #
    # A window answers stations that call this one, on the plan's VHF/UHF
    # packet frequency, for a bounded time: unattended, so automatic control
    # of a data emission (47 CFR 97.221(b): 6 m and shorter, here only in the
    # 97.305(c) data sub-bands). Three things are changed and each is undone:
    # the radio's channel (the UV-PRO tuner, which keeps its own record), Pat
    # (relaunched with --listen) and the hub's inbound window (A0, which runs
    # out by itself at `until`, whatever happens here). A page closing does
    # not end a window: the hub's expiry is the independent bound.

    WINDOW_KEYS = ("method", "hz", "since", "until", "call", "name", "kind", "centre_hz", "ask_until", "segment")

    def listen_state(self):
        """What a page needs: None when no listening is set up (hidden).
        plan: the VHF/UHF packet window's (or None); hf: attended HF's (or None)."""
        if self.listen_plan is None and self.listen_hf_plan is None:
            return None
        w = self.listening
        return {"plan": self.listen_plan.describe() if self.listen_plan else None,
                "hf": self.listen_hf_plan.describe() if self.listen_hf_plan else None,
                "busy": self._listen_busy,
                "window": None if w is None else {k: w[k] for k in self.WINDOW_KEYS if k in w}}

    def _listen_busy_text(self):
        w = self.listening or {}
        plan = self.listen_plan
        on = (f" on {w['hz'] / 1e6:.4f} MHz" if w.get("hz")
              else f" on {plan.mhz_text()} MHz" if plan else "")
        if self._listen_busy == "starting":
            return f"A listen window is starting{on}"
        if self._listen_busy == "ending":
            return "A listen window is ending"
        return f"Listening for calls{on}"

    def _send_listen(self):
        self._send({"listen": self.listen_state()})

    # the record (B5)

    def _read_listen(self):
        if not self.listen_path:
            return None
        try:
            with open(self.listen_path) as f:
                rec = json.load(f)
            return rec if isinstance(rec, dict) else None
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            log.warning("winlink: listen record %s not readable (%s); treating it as a window to end",
                        self.listen_path, e)
            return {"stage": "unreadable"}

    def _save_listen(self, rec):
        os.makedirs(os.path.dirname(self.listen_path), exist_ok=True)
        tmp = self.listen_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(rec, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.listen_path)

    def _set_listen_stage(self, rec, stage):
        """The record on disk at a new stage (keeping the pid the supervisor noted)."""
        rec["stage"] = stage
        self._save_listen({**rec, **{k: v for k, v in (self._read_listen() or {}).items()
                                     if k in ("pid", "argv")}})

    def _drop_listen(self):
        if self.listen_path and os.path.exists(self.listen_path):
            try:
                os.remove(self.listen_path)
            except OSError as e:
                log.warning("winlink: listen record %s not removed: %s", self.listen_path, e)

    def _note_listen_child(self, pid, argv):
        """The supervisor started a listening Pat: its pid goes in the record
        (a crash recovery ends it, and only it)."""
        if not self.listen_path:
            return                      # no state kept here (and no window can be opened)
        rec = self._read_listen()
        if rec is None:
            log.warning("winlink: a listening Pat (pid %d) started with no window record", pid)
            rec = {"stage": "orphan", "server_pid": os.getpid()}
        rec.update(pid=pid, argv=list(argv), pat_port=self.port)
        try:
            self._save_listen(rec)
        except OSError as e:
            log.warning("winlink: listen record not written: %s", e)

    # the hub

    async def _hub_status(self, hub):
        try:
            async with self.http.get(f"{hub}/api/status", timeout=aiohttp.ClientTimeout(total=5)) as r:
                d = await r.json(content_type=None)
            return d if isinstance(d, dict) else None
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError, AttributeError):
            return None

    async def _hub_post(self, hub, path, body):
        """(HTTP status, JSON body) or (None, why)."""
        try:
            async with self.http.post(f"{hub}{path}", json=body, headers={"X-Ranch-Radio": "1"},
                                      timeout=aiohttp.ClientTimeout(total=5)) as r:
                return r.status, await r.json(content_type=None)
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError, AttributeError) as e:
            return None, str(e) or type(e).__name__

    async def _hub_close(self, hub):
        """Close the hub's inbound window (a few tries). True once it says so."""
        if not hub:
            return False
        for i in range(3):
            code, body = await self._hub_post(hub, "/api/inbound/close", {})
            if code == 200:
                log.info("winlink: the hub's inbound window is closed")
                return True
            log.warning("winlink: closing the hub's inbound window: %s %s", code, body)
            await asyncio.sleep(0.5 * (i + 1))
        log.warning("winlink: the hub's inbound window could not be closed; it runs out by itself at its end")
        return False

    async def _hub_links(self, hub, call):
        """The hub's links whose local end is `call`, or None (hub not answering)."""
        st = await self._hub_status(hub)
        if st is None or not isinstance(st.get("links"), list):
            return None
        return [l for l in st["links"] if str(l.get("local", "")).upper() == call.upper()]

    async def _links_clear(self, hub, call, seconds):
        end = time.monotonic() + seconds
        while True:
            links = await self._hub_links(hub, call)
            if links == []:
                return True
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(0.2)

    # start (B2)

    async def listen_start(self, ws, hours=None):
        st, plan = self.station, self.listen_plan

        def refuse(why):
            log.info("winlink: not listening: %s", why)
            st.notice(f"Not listening: {why}.", "warn", ws)

        if plan is None:
            return refuse("listening is not set up on this station (the host file's winlink.listen)")
        if not self.running:
            return refuse("Winlink is switched off")
        try:
            hours = plan.max_hours if hours is None else float(hours)
        except (TypeError, ValueError):
            return refuse(f"{hours!r} is not a number of hours")
        if not MIN_HOURS <= hours <= plan.max_hours:
            return refuse(f"a window is {MIN_HOURS:g} to {plan.max_hours:g} hours")
        if getattr(st, "tx_stopped", None):
            return refuse("transmit is stopped (STOP TX); press Resume first")
        if self.listening or self._listen_busy:
            return refuse("a listen window is already open" if self.listening and not self._listen_busy
                          else self._listen_busy_text()[:1].lower() + self._listen_busy_text()[1:])
        if self._admitting or self._our_session():
            return refuse("a Winlink session is running")
        if self.inbound:
            return refuse(f"Pat is in a session with {self.inbound['call']}")
        if self.pat_busy:
            return refuse("Pat is busy (connected or dialing)" if self._status_live
                          else "Pat's state is not known (no status from it)")
        if self.blocked:
            return refuse(self.blocked)
        why = _cutover_why(st)
        if why:
            return refuse(why)
        if not self.listen_path:
            return refuse("this server keeps no state (--addons-state), so a window could not be undone "
                          "after a crash")
        # Reserved from here (no await above): a connect or a second window waits.
        self._listen_busy = "starting"
        self._listen_abort = False
        self._send_listen()
        handed = False
        try:
            target_for = getattr(st, "winlink_listen_target", None)
            target, why = target_for() if target_for else (None, "no packet hub on this station")
            if why:
                return refuse(why[:1].lower() + why[1:].rstrip("."))
            name, hub, tuner = target["name"], target["hub"], target["tuner"]
            if tuner is None:
                return refuse(f"the UV-PRO add-on is off, so nothing can put the {name} on "
                              f"{plan.mhz_text()} MHz and back")
            hs = await self._hub_status(hub)
            if self._closing or self._listen_abort:
                return refuse("stopped before it started")
            if hs is None:
                return refuse(f"the {name} packet hub is not answering")
            if not (hs.get("tx") or {}).get("enabled"):
                return refuse(f"the {name} hub's transmit is off, so every call would be ignored; "
                              "turn it on first")
            call = (self.mycall or "").upper()
            if not call:
                return refuse("Pat has not said this station's call yet")
            why = self.preflight()
            if why:
                return refuse(why)
            now = time.time()
            rec = {"method": plan.method, "hz": plan.hz, "since": now, "until": now + hours * 3600,
                   "server_pid": os.getpid(),
                   "stage": "tuning", "hub": hub, "name": name, "call": call, "pat_port": self.port}
            try:
                self._save_listen(rec)    # before the radio is touched: a crash from here is undone
            except OSError as e:
                return refuse(f"the window's record could not be written ({e})")
            lane = TunedLane(name, tuner, st.notice, listening=True)
            try:
                tuned = await lane.arm(ws, f"{plan.method}:///{call}?freq={plan.hz / 1000:g}")
            except Exception as e:         # noqa: BLE001 - refused, nothing left changed
                log.exception("winlink: tuning %s for listening", name)
                tuned, lane.tuned = False, None
                st.notice(f"Not listening: tuning the {name} failed ({type(e).__name__}: {e}).", "warn", ws)
            if not tuned:
                self._drop_listen()       # the tuner put back whatever it had changed
                log.info("winlink: not listening: the %s was not tuned", name)
                return
            self._listen_lane = lane
            self.listening = {**rec, "stage": "starting"}
            handed = True
            await self._listen_open(ws, rec, hours)
        finally:
            if not handed:
                self._listen_busy = None
                self._send_listen()

    async def _listen_open(self, ws, rec, hours):
        """Tuned: Pat with --listen, the hub's window, then read it all back.
        Anything missing runs the end path (B4)."""
        st = self.station

        def still_wanted():
            if self._closing:
                raise PatRestartError("the server is stopping")
            if self._listen_abort:
                raise PatRestartError("stopped from the page")
        try:
            still_wanted()
            busy = (self._closing and "the server is stopping") or (
                self.inbound and f"Pat is in a session with {self.inbound['call']}") or (
                self._our_session() and "a Winlink session started")
            if busy:
                raise PatRestartError(busy)
            self._set_listen_stage(rec, "starting")
            self.want["listen"] = rec["method"]
            await self.restart_pat("a listen window")
            still_wanted()
            code, body = await self._hub_post(rec["hub"], "/api/inbound",
                                              {"calls": [rec["call"]], "seconds": max(1, rec["until"] - time.time())})
            if code != 200:
                raise PatRestartError(f"the hub did not open its inbound window ({code}: {body})")
            why = await self._listen_readback(rec)
            still_wanted()
            if why:
                raise PatRestartError(why)
        except (PatRestartError, OSError) as e:
            log.warning("winlink: listen window not opened: %s; undoing it", e)
            st.notice(f"Not listening: {e}. Everything is being put back.", "warn", ws)
            await self._end_listen(f"not opened: {e}")
            return
        self._set_listen_stage(rec, "listening")
        self.listening = dict(rec)
        self._listen_busy = None
        log.warning("winlink: listening for calls to %s on %.4f MHz (%s) until %s", rec["call"], rec["hz"] / 1e6,
                    rec["method"], time.strftime("%H:%M", time.localtime(rec["until"])))
        st.notice(f"Listening for calls to {rec['call']} on {rec['hz'] / 1e6:.3f} MHz for {hours:g} h. APRS and "
                  "the iGate are off-frequency meanwhile.", "info")
        self._send_listen()
        self._listen_task = asyncio.create_task(self._listen_watch())

    async def _listen_readback(self, rec):
        """Why the window isn't really open (None = it is): Pat's Status lists
        exactly the method, the hub has MyCall registered and its inbound
        window for MyCall ends within HUB_UNTIL_SLACK_S of ours."""
        end = time.monotonic() + READBACK_S
        why = "no read-back yet"
        while True:
            listeners = self.status.get("active_listeners") if self._status_live else None
            hs = await self._hub_status(rec["hub"])
            if listeners != [rec["method"]]:
                why = f"Pat is listening on {listeners!r}, not [{rec['method']!r}]"
            elif hs is None:
                why = "the hub is not answering"
            elif not any(rec["call"] in [str(c).upper() for c in a.get("calls", [])]
                         for a in (hs.get("clients") or {}).get("agw", [])):
                why = f"Pat has not registered {rec['call']} with the hub"
            elif not (hs.get("inbound") and rec["call"] in hs["inbound"].get("calls", [])
                      and abs(hs["inbound"].get("until", 0) - rec["until"]) <= HUB_UNTIL_SLACK_S):
                why = f"the hub's inbound window is {hs.get('inbound')!r}"
            else:
                return None
            if time.monotonic() >= end:
                return why
            await asyncio.sleep(0.2)

    async def _listen_watch(self):
        """End the window at `until`, or when what it stands on goes away."""
        misses, asked = 0, 0.0
        while True:
            await asyncio.sleep(LISTEN_POLL_S)
            w = self.listening
            if w is None or self._listen_busy:
                return
            reason = None
            if time.time() >= w["until"]:
                reason = "the window ran out"
            else:
                target_for = getattr(self.station, "winlink_listen_target", None)
                # The add-ons switched off end it at once; the hub itself is
                # asked here, and must fail HUB_MISSES times in a row (a radio
                # link that drops for a moment comes back by itself).
                target, why = target_for(need_up=False) if target_for else (None, "no packet hub")
                if why:
                    reason = why.rstrip(".")
                elif target["tuner"] is None:
                    reason = "the UV-PRO add-on was switched off"
                elif time.monotonic() - asked >= HUB_POLL_S:
                    asked = time.monotonic()
                    hs = await self._hub_status(w["hub"])
                    if hs is None or not (hs.get("radio") or {}).get("up"):
                        misses += 1
                        if misses >= HUB_MISSES:
                            reason = ("the packet hub stopped answering" if hs is None
                                      else "the packet hub's radio is down")
                    else:
                        misses = 0
                        if not (hs.get("inbound") and w["call"] in hs["inbound"].get("calls", [])):
                            reason = "the hub's inbound window is gone (the hub restarted?)"
            if reason:
                asyncio.ensure_future(self._end_listen(reason))
                return

    # attended HF (winlink.listen_hf)
    #
    # Answer HF peer calls while the operator is at the page: local control,
    # so it is held to the operator being there. The engine enforces it, the
    # page only reports it: the window ends when the page that opened it
    # closes, when "still there?" (every presence_minutes) goes unanswered for
    # HF_ASK_GRACE_S, at max_minutes, on STOP TX, and if the radio's lane is
    # disarmed. The radio is armed the way a session arms it (RemoteLane, its
    # gates, QSY to the dial and settled before Pat listens) and stays armed
    # only for the window; the radio disarms by itself if this server dies
    # (its socket closes), and the record makes the next start end a Pat that
    # outlived it.

    async def listen_hf_start(self, ws, index):
        st, plan = self.station, self.listen_hf_plan

        def refuse(why):
            log.info("winlink: not listening on HF: %s", why)
            st.notice(f"Not listening: {why}.", "warn", ws)

        if plan is None:
            return refuse("attended HF listening is not set up on this station (the host file's winlink.listen_hf)")
        if not self.running:
            return refuse("Winlink is switched off")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(plan.channels):
            return refuse(f"{index!r} is not one of this station's HF listen channels")
        ch = plan.channels[index]
        if getattr(st, "tx_stopped", None):
            return refuse("transmit is stopped (STOP TX); press Resume first")
        if self.listening or self._listen_busy:
            return refuse("a listen window is already open" if self.listening and not self._listen_busy
                          else self._listen_busy_text()[:1].lower() + self._listen_busy_text()[1:])
        if self._admitting or self._our_session():
            return refuse("a Winlink session is running")
        if self.inbound:
            return refuse(f"Pat is in a session with {self.inbound['call']}")
        if self.pat_busy:
            return refuse("Pat is busy (connected or dialing)" if self._status_live
                          else "Pat's state is not known (no status from it)")
        if self.blocked:
            return refuse(self.blocked)
        if not self.listen_path:
            return refuse("this server keeps no state (--addons-state), so a window could not be undone "
                          "after a crash")
        call = (self.mycall or "").upper()
        if not call:
            return refuse("Pat has not said this station's call yet")
        url = f"{ch.modem}:///{call}?freq={ch.dial_khz:g}"
        why = check_url(url, st.band_of, await self.license_class(ch.modem))
        if why:
            return refuse(why.rstrip("."))
        self._listen_busy = "starting"
        self._listen_abort = False
        self._send_listen()
        handed = False
        try:
            lane, why = self.lane_for(url, None)
            if why or lane is None:
                return refuse((why or "no HF radio for it").rstrip("."))
            why = self.preflight()
            if why:
                return refuse(why)
            now = time.time()
            rec = {"kind": "hf", "method": ch.modem, "hz": int(round(ch.dial_khz * 1000)),
                   "centre_hz": int(round(ch.khz * 1000)), "segment": ch.describe()["segment"],
                   "since": now, "until": now + plan.max_minutes * 60, "server_pid": os.getpid(),
                   "stage": "arming", "hub": None, "name": lane.name, "call": call, "pat_port": self.port}
            try:
                self._save_listen(rec)
            except OSError as e:
                return refuse(f"the window's record could not be written ({e})")
            try:
                armed = await lane.arm(ws, url)
            except Exception as e:         # noqa: BLE001 - refused, the lane's socket is closed
                log.exception("winlink: arming the %s for listening", lane.name)
                armed = False
                st.notice(f"Not listening: arming the {lane.name} failed ({type(e).__name__}: {e}).", "warn", ws)
            if not armed:
                try:
                    await lane.end(now, False, "not armed", lambda: True, self._send)
                except Exception:          # noqa: BLE001 - closing its socket disarms in any case
                    log.exception("winlink: closing the %s's lane", lane.name)
                self._drop_listen()
                log.info("winlink: not listening on HF: the %s was not armed", lane.name)
                return
            self._listen_lane = lane
            self._listen_page = ws
            self._listen_ack = time.monotonic()
            self.listening = {**rec, "stage": "starting"}
            handed = True
            await self._listen_hf_open(ws, rec)
        finally:
            if not handed:
                self._listen_busy = None
                self._send_listen()

    async def _listen_hf_open(self, ws, rec):
        st = self.station
        try:
            if self._closing:
                raise PatRestartError("the server is stopping")
            if self._listen_abort:
                raise PatRestartError("stopped from the page")
            self._set_listen_stage(rec, "starting")
            self.want["listen"] = rec["method"]
            await self.restart_pat("an attended HF listen window")
            end = time.monotonic() + READBACK_S
            while True:
                if self._closing or self._listen_abort:
                    raise PatRestartError("stopped before it started")
                listeners = self.status.get("active_listeners") if self._status_live else None
                lane = self._listen_lane
                if listeners == [rec["method"]] and lane is not None and lane.armed:
                    break
                if time.monotonic() >= end:
                    raise PatRestartError(f"Pat is listening on {listeners!r}, not [{rec['method']!r}]"
                                          if listeners != [rec["method"]] else f"the {rec['name']} is not armed")
                await asyncio.sleep(0.2)
        except (PatRestartError, OSError) as e:
            log.warning("winlink: attended HF window not opened: %s; undoing it", e)
            st.notice(f"Not listening: {e}. Everything is being put back.", "warn", ws)
            await self._end_listen(f"not opened: {e}")
            return
        self._set_listen_stage(rec, "listening")
        self.listening = dict(rec)
        self._listen_busy = None
        mins = (rec["until"] - rec["since"]) / 60
        where = "inside a 97.221(b) segment" if rec.get("segment") else "outside the 97.221(b) segments"
        log.warning("winlink: attended HF listening for calls to %s on %.4f MHz centre (%s, dial %.4f) until %s",
                    rec["call"], rec["centre_hz"] / 1e6, rec["method"], rec["hz"] / 1e6,
                    time.strftime("%H:%M", time.localtime(rec["until"])))
        st.notice(f"Listening (attended) for calls to {rec['call']} on {rec['centre_hz'] / 1e6:.4f} MHz "
                  f"({MODEM_NAMES.get(rec['method'], rec['method'])}, {where}) for {mins:g} min. Keep this page "
                  "open: closing it ends the window.", "info")
        self._send_listen()
        self._listen_task = asyncio.create_task(self._listen_hf_watch())

    def listen_here(self, ws=None):
        """The operator answered "still there?" (any open page may)."""
        w = self.listening
        if not w or w.get("kind") != "hf":
            return
        self._listen_ack = time.monotonic()
        if w.pop("ask_until", None) is not None:
            log.info("winlink: attended HF window: the operator is there")
            self._send_listen()

    async def _listen_hf_watch(self):
        plan = self.listen_hf_plan
        presence_s = plan.presence_minutes * 60 if plan else 15 * 60
        while True:
            await asyncio.sleep(LISTEN_POLL_S)
            w = self.listening
            if w is None or self._listen_busy or w.get("kind") != "hf":
                return
            reason = None
            page, lane = self._listen_page, self._listen_lane
            now = time.time()
            if now >= w["until"]:
                reason = "the window ran out"
            elif page is None or page.closed:
                reason = "the page that opened it closed (attended listening needs it open)"
            elif getattr(self.station, "tx_stopped", None):
                reason = "transmit was stopped (STOP TX)"
            elif lane is None or not lane.armed:
                reason = f"the {w.get('name', 'radio')}'s Winlink lane was disarmed"
            elif w.get("ask_until") is not None:
                if now >= w["ask_until"]:
                    reason = "nobody answered \"still there?\""
            elif time.monotonic() - self._listen_ack >= presence_s:
                w["ask_until"] = now + HF_ASK_GRACE_S
                log.info("winlink: attended HF window: asking the operator if they are still there")
                self.station.notice("Still there? Answer within 2 minutes or HF listening ends.", "warn")
                self._send_listen()
            if reason:
                asyncio.ensure_future(self._end_listen(reason))
                return

    # end (B4)

    async def listen_stop(self, ws=None):
        if self._listen_busy == "starting":
            # Still being set up: it is undone at its next step (one end path).
            self._listen_abort = True
            self.station.notice("Stopping: the window is undone as soon as its current step is done.", "info", ws)
            return
        if not self.listening:
            if self._listen_busy != "ending":
                self.station.notice("Not listening.", "info", ws)
            return
        await self._end_listen("stopped from the page")

    async def _end_listen(self, reason, stopping=False):
        """One end at a time; a second caller waits for the first."""
        t = self._listen_end_task
        if t is None or t.done():
            t = self._listen_end_task = asyncio.ensure_future(self._do_end_listen(reason, stopping))
        await asyncio.shield(t)

    async def _do_end_listen(self, reason, stopping):
        st = self.station
        rec = {**(self._read_listen() or {}), **(self.listening or {})}
        hub, call = rec.get("hub"), (rec.get("call") or self.mycall or "").upper()
        lane, started = self._listen_lane, rec.get("since") or time.time()
        self._listen_busy = "ending"
        self._send_listen()
        log.warning("winlink: listen window ending: %s", reason)
        t = self._listen_task
        if t and not t.done() and t is not asyncio.current_task():
            t.cancel()
        # 1. Revoke first: nothing new may start answering.
        self.want["listen"] = None
        if self.listen_path and rec:
            try:
                self._save_listen({**rec, "stage": "ending"})
            except OSError as e:
                log.warning("winlink: listen record not written: %s", e)
        await self._hub_close(hub)
        # 2. An exchange still up: graceful, then the owner's signals (A4).
        if hub and call:
            links = await self._hub_links(hub, call)
            if self.inbound or links:
                who = self.inbound["call"] if self.inbound else links[0].get("remote", "?")
                log.info("winlink: %s is still connected; disconnecting", who)
                await self._disconnect(dirty=False)
                if not await self._links_clear(hub, call, ABORT_GRACE_S) and not stopping:
                    ib = self.inbound or {"call": who, "remote": f"AX.25:{who}"}
                    await self._escalate(ib, gone=lambda proc, s: self._links_clear(hub, call, s))
        elif self.inbound:
            # Attended HF: no hub; Pat's own state says an exchange is up.
            who = self.inbound["call"]
            log.info("winlink: %s is still connected; disconnecting", who)
            await self._disconnect(dirty=False)
            end = time.monotonic() + ABORT_GRACE_S
            while self.inbound and time.monotonic() < end:
                await asyncio.sleep(0.2)
            if self.inbound and not stopping:
                await self._escalate(self.inbound)
        # 3. Pat without the flag, read back.
        proc = self.proc
        if stopping:
            async with self._life:
                await self._end_child(self.proc)
        elif proc is not None and proc.returncode is None and "--listen" in (self.proc_argv or ["--listen"]):
            try:
                await self.restart_pat("the listen window ended")
            except PatRestartError as e:
                log.warning("winlink: Pat not restarted after the window (%s); it is not running", e)
        listeners = await self._listeners_cleared()
        if listeners:
            log.error("winlink: Pat still lists listeners %r after the window ended", listeners)
        # 4. The radio back, only once no link is left on it.
        clear = (not hub or not call
                 or await self._links_clear(hub, call, ABORT_GRACE_S if not stopping else STOP_WAIT_S))
        self.listening = None
        if lane is not None and clear:
            await self._listen_restore_radio(lane, started, reason, stopping)
        elif lane is not None:
            log.warning("winlink: a packet link on the %s outlived the window; the radio goes back once it "
                        "drops", lane.name)
            st.notice(f"A packet link on the {lane.name} is still up; the radio goes back once it drops.", "warn")
            if not stopping:
                self._listen_restore = asyncio.ensure_future(self._restore_when_clear(lane, hub, call, started, reason))
                self._listen_lane = None
                self._listen_busy = None
                self._send_listen()
                return
        self._listen_lane = None
        self._listen_page = None
        self._drop_listen()
        self._listen_busy = None
        self._send_listen()
        st.notice(f"Listening ended: {reason}.", "info")
        log.warning("winlink: listen window ended (%s)", reason)

    async def _listeners_cleared(self):
        """Pat's listeners after the window: [] (or Pat not running) is clear."""
        end = time.monotonic() + READBACK_S
        while True:
            p = self.proc
            if p is None or p.returncode is not None or self.blocked:
                return []
            got = self.status.get("active_listeners") if self._status_live else None
            if got == []:
                return []
            if time.monotonic() >= end:
                return got
            await asyncio.sleep(0.1)

    async def _listen_restore_radio(self, lane, started, reason, stopping):
        try:
            await lane.end(started, True, reason, (lambda: True) if stopping else (lambda: self._closing), self._send)
        except Exception:                  # noqa: BLE001 - the tuner keeps its own record and retries
            log.exception("winlink: putting the %s back after listening", lane.name)

    async def _restore_when_clear(self, lane, hub, call, started, reason):
        if await self._links_clear(hub, call, LINK_WAIT_S):
            await self._listen_restore_radio(lane, started, reason, False)
            self._drop_listen()
            return
        log.error("winlink: a packet link outlived the listen window by %gs; the %s was NOT put back",
                  LINK_WAIT_S, lane.name)
        self.station.notice(f"The {lane.name} was NOT put back after listening: a packet link stayed up. "
                            "Check the radio.", "warn")

    # crash recovery (B5)

    async def _recover_listen(self):
        """A record left by a server that stopped mid-window: close the hub's
        window, end a listening Pat that outlived it, put the radio back. Never
        resumed. Runs at start, before any Pat is launched."""
        rec = self._read_listen()
        if rec is None:
            return
        owner = rec.get("server_pid")
        if isinstance(owner, int) and owner != os.getpid() and self._is_server(owner):
            # Another server that is still running wrote it (a second server on
            # the same state, as every test server once was): its window, its
            # Pat and the hub's inbound window are its own, never ended here.
            log.warning("winlink: the listen record %s belongs to a running server (pid %d); left alone",
                        self.listen_path, owner)
            return
        log.warning("winlink: a listen window (stage %s) was left by a server that did not end it; ending it",
                    rec.get("stage"))
        await self._hub_close(rec.get("hub"))
        pid = rec.get("pid")
        if isinstance(pid, int) and pid > 0:
            await self._end_stale_pat(pid, rec)
        if rec.get("kind") == "hf":
            # The radio's lane belonged to the old station's socket: the radio
            # disarmed when that socket closed (server.py), so nothing keys.
            log.warning("winlink: the old attended HF window is ended; its radio disarmed when the old "
                        "station's connection closed")
            self._drop_listen()
            return
        target_for = getattr(self.station, "winlink_listen_target", None)
        target, _ = target_for(need_hub=False) if target_for else (None, None)
        tuner = (target or {}).get("tuner")
        if tuner is None:
            log.warning("winlink: no UV-PRO add-on to put the radio back after the old window; its own record "
                        "does that when it starts")
            self._drop_listen()
            return
        self._listen_restore = asyncio.ensure_future(self._recover_radio(tuner, rec))

    async def _recover_radio(self, tuner, rec):
        done, why = await tuner.restore()
        if done:
            log.info("winlink: the radio is back after the old listen window")
            self.station.notice("Winlink: a listen window a restart interrupted is ended; the radio is back on "
                                "its channel.", "info")
        else:
            log.warning("winlink: the radio is not back after the old listen window yet (%s); the UV-PRO "
                        "add-on keeps trying", why)
        self._drop_listen()

    @classmethod
    def _is_server(cls, pid):
        """Is pid a running Ranch Radio server (server.py, or station.py, which runs Pat on Linux)?"""
        cmd = cls._command_of(pid) or ""
        return any(os.path.basename(w) in ("server.py", "station.py") for w in cmd.split())

    @staticmethod
    def _command_of(pid):
        try:
            r = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True,
                               timeout=5)
            return r.stdout.strip() if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None

    async def _end_stale_pat(self, pid, rec):
        """SIGTERM, then SIGKILL, the recorded pid, but only if it still runs
        a listening Pat on our port (a pid can be reused)."""
        cmd = self._command_of(pid)
        port = rec.get("pat_port") or self.port
        if not cmd:
            log.info("winlink: the old listening Pat (pid %d) is gone", pid)
            return
        if "--listen" not in cmd.split() or f"127.0.0.1:{port}" not in cmd or " http" not in f" {cmd}":
            log.warning("winlink: pid %d is not the old listening Pat (%r); left alone", pid, cmd[:200])
            return
        log.warning("winlink: the old listening Pat (pid %d) outlived its server; stopping it", pid)
        for sig, wait in ((signal.SIGTERM, STOP_WAIT_S), (signal.SIGKILL, STOP_WAIT_S)):
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                return
            end = time.monotonic() + wait
            while time.monotonic() < end:
                await asyncio.sleep(0.1)
                if self._command_of(pid) != cmd:
                    return
        log.error("winlink: the old listening Pat (pid %d) did not exit", pid)

    # --- HTTP: the allow-list of Pat's API ---

    def outbox_busy(self):
        """The outbox is Pat's: a session of ours arming (admission) or
        running, or Pat in any exchange (one we did not start too) or its
        state unknown."""
        return (self._admitting or self._our_session() or self.pat_busy or self.inbound is not None
                or self.listening is not None or bool(self._listen_busy))

    # --- for in-process callers: the BBS add-on's post-office skeds (addons/bbs.py,
    # SPEC section 8 of the mesh post office). Mailbox only: a sked's session goes
    # through connect() and its window through listen_start(), the same gates a
    # page's do; nothing here touches the radio.

    async def post_message(self, to, subject, body, p2p_only=True):
        """Compose one plain-text message into Pat's outbox: (MID, None), or
        (None, why). Refused while the outbox is Pat's (outbox_busy)."""
        async with self._outbox_lock:
            if self.outbox_busy():
                return None, OUTBOX_BUSY
            before = await self._mids("out")
            if before is None:
                return None, "Pat's outbox can't be read"
            form = aiohttp.FormData()
            for k, v in (("to", to), ("subject", subject), ("body", body),
                         ("date", datetime.now(UTC).isoformat(timespec="seconds"))):
                form.add_field(k, v)
            if p2p_only:
                form.add_field("p2ponly", "true")
            try:
                async with self.http.post(f"{self.base}/api/mailbox/out", data=form,
                                          timeout=aiohttp.ClientTimeout(total=BOX_READ_S)) as r:
                    if r.status not in (200, 201):
                        return None, f"Pat refused the message ({r.status})"
            except (TimeoutError, aiohttp.ClientError, OSError) as e:
                return None, f"Pat didn't take the message ({type(e).__name__})"
            new = (await self._mids("out") or set()) - before
            if len(new) != 1:
                return None, "posted, but Pat's outbox doesn't show it"
            return new.pop(), None

    async def read_box(self, box):
        """A mailbox listing (Pat's JSON), or None."""
        return await self._listing(box)

    async def read_message(self, box, mid):
        """One message (Pat's JSON, with Body), or None."""
        try:
            async with self.http.get(f"{self.base}/api/mailbox/{box}/{quote(mid_ok(mid, ValueError), safe='')}",
                                     timeout=aiohttp.ClientTimeout(total=BOX_READ_S)) as r:
                return json.loads(await r.text()) if r.status == 200 else None
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError) as e:
            log.warning("winlink: could not read %s/%s: %s", box, mid, e)
            return None

    async def archive(self, box, mid):
        """Move a message to the archive; True if Pat says done."""
        try:
            src = f"/api/mailbox/{box}/{quote(mid_ok(mid, ValueError), safe='')}"
            async with self.http.post(f"{self.base}/api/mailbox/archive", headers={"X-Pat-SourcePath": src},
                                      timeout=aiohttp.ClientTimeout(total=BOX_READ_S)) as r:
                return r.status in (200, 201, 204)
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError):
            return False

    async def _outbox_change(self, call):
        async with self._outbox_lock:
            if self.outbox_busy():
                if (self.listening or self._listen_busy) and not self.inbound:
                    text = (self._listen_busy_text() + " (a station that calls may take the outbox); "
                            "it can't be changed until listening ends.")
                elif self.inbound and not self._our_session():
                    text = (f"Pat is in a session with {self.inbound['call']}; the outbox can't be "
                            "changed until it ends.")
                elif not (self._admitting or self._our_session()) and not self._status_live:
                    text = "Pat's state is not known (it isn't answering); the outbox can't be changed now."
                else:
                    text = OUTBOX_BUSY
                return web.Response(status=409, text=text)
            return await call()

    def routes(self, app, authorised):
        def guard(handler):
            async def h(request):
                if not authorised(request):
                    return web.Response(status=401, text="token required")
                if not self.running:      # the Winlink add-on is switched off: Pat isn't running
                    return web.json_response({"error": "Winlink is switched off"}, status=503)
                return await handler(request)
            return h

        def box_ok(request, allowed=BOXES):
            if request.match_info["box"] not in allowed:
                raise web.HTTPNotFound()

        async def mailbox(request):
            box_ok(request)
            return await self._pass("GET", f"/api/mailbox/{request.match_info['box']}", json_out=True)

        def msg_path(request):
            """/api/mailbox/<box>/<mid> for Pat, the MID canonical and re-encoded."""
            box_ok(request)
            mi = request.match_info
            return mi["box"], f"/api/mailbox/{mi['box']}/{quote(mid_ok(mi['mid']), safe='')}"

        async def message(request):
            _, path = msg_path(request)
            return await self._pass("GET", path, json_out=True)

        async def attachment(request):
            _, path = msg_path(request)
            return await self._pass("GET", f"{path}/{quote(request.match_info['file'], safe='')}")

        async def delete(request):
            box, path = msg_path(request)
            if box == "out":
                return await self._outbox_change(lambda: self._pass("DELETE", path))
            return await self._pass("DELETE", path)

        async def mark_read(request):
            _, path = msg_path(request)
            return await self._pass("POST", f"{path}/read", data=await request.read(),
                                    headers={"Content-Type": "application/json"})

        async def move(request):
            box_ok(request, ("in", "sent", "archive"))
            src = request.headers.get("X-Pat-SourcePath", "")
            parts = src.strip("/").split("/")
            if len(parts) != 4 or parts[:2] != ["api", "mailbox"] or parts[2] not in BOXES:
                raise web.HTTPBadRequest(text="bad X-Pat-SourcePath")
            src_box = parts[2]
            mid = mid_ok(parts[3], lambda: web.HTTPBadRequest(text="bad X-Pat-SourcePath"))
            source = f"/api/mailbox/{src_box}/{quote(mid, safe='')}"

            def call():
                return self._pass("POST", f"/api/mailbox/{request.match_info['box']}",
                                  headers={"X-Pat-SourcePath": source})
            if src_box == "out":
                return await self._outbox_change(call)
            return await call()

        async def compose(request):
            # POST to out is always compose (registered before the move route):
            # a move aimed at it must not turn silently into a new message.
            if "X-Pat-SourcePath" in request.headers:
                return web.Response(status=400, text="use the move route")
            form = await request.post()
            out = aiohttp.FormData()
            for k, v in form.items():
                if isinstance(v, web.FileField):
                    out.add_field(k, v.file.read(), filename=v.filename,
                                  content_type=v.content_type)
                else:
                    out.add_field(k, v)
            if not form.get("date"):
                # Pat refuses a message without a date (400).
                out.add_field("date", datetime.now(UTC).isoformat(timespec="seconds"))
            return await self._pass("POST", "/api/mailbox/out", data=out)

        async def rmslist(request):
            q = {k: request.query[k] for k in ("mode", "band") if k in request.query}
            return await self._pass("GET", "/api/rmslist", params=q, json_out=True)

        async def status(request):
            return web.json_response(self.snapshot())

        async def p2pdir(request):
            # Read-only: the directory's rows for the Peer picker. Nothing here
            # connects; the page fills the Peer fields and Connect does the rest.
            d = self.p2pdir
            if d is None:
                return web.json_response({"enabled": False})
            await d.refresh(self.http, force=request.query.get("refresh") == "1")
            fields, _ = read_pat_config(self.config_path) if self.config_path else (None, None)
            grid = (fields or {}).get("locator")
            view = d.view(grid if isinstance(grid, str) else None, self.mycall)
            if self.p2p_intake is not None:
                view["maintainer"] = True
                view["listed"] = self.p2p_intake.listed()
                try:
                    view["intake"], note = await self.p2p_intake.scan(self.http, self.base)
                    if note:
                        view["intake_error"] = note   # the page's line under the header
                except p2p_intake.IntakeError as e:
                    view["intake_error"] = str(e)
            return web.json_response(view)

        async def p2pdir_intake(request):
            # The maintainer's click on a listing request: publish it to the
            # directory repo, or dismiss it. Both archive the request messages.
            if self.p2p_intake is None:
                raise web.HTTPNotFound()
            try:
                q = await request.json()
                mid, do = str(q.get("mid") or ""), str(q.get("do") or "")
            except (ValueError, AttributeError):
                raise web.HTTPBadRequest(text="expected JSON {mid, do}") from None
            try:
                res = await self.p2p_intake.act(self.http, self.base, mid, do)
            except p2p_intake.IntakeError as e:
                return web.json_response({"ok": False, "error": str(e)}, status=409)
            if res.get("commit"):
                follow()
            return web.json_response(res)

        def follow():
            # A change was pushed: refetch the directory until it's in, so the
            # picker shows it minutes later without anyone asking. One at a time.
            if self.p2pdir is None:
                return
            if self._p2pdir_follow and not self._p2pdir_follow.done():
                self._p2pdir_follow.cancel()
            self._p2pdir_follow = asyncio.create_task(self.p2pdir.follow(self.http, self.p2pdir.generated))

        async def p2pdir_listing(request):
            # The maintainer's station only: read a published listing (GET
            # ?call=) or replace its text (POST {call, text, base}).
            if self.p2p_intake is None:
                raise web.HTTPNotFound()
            try:
                if request.method == "GET":
                    return web.json_response(self.p2p_intake.listing(request.query.get("call")))
                try:
                    q = await request.json()
                    call, text, base = q.get("call"), q.get("text"), q.get("base")
                except (ValueError, AttributeError):
                    raise web.HTTPBadRequest(text="expected JSON {call, text, base}") from None
                res = await self.p2p_intake.edit(call, text, base)
            except p2p_intake.IntakeError as e:
                return web.json_response({"ok": False, "error": str(e)}, status=409)
            follow()
            return web.json_response(res)

        r = app.router
        r.add_get("/winlink/api/mailbox/{box}", guard(mailbox))
        r.add_post("/winlink/api/mailbox/out", guard(compose))
        r.add_post("/winlink/api/mailbox/{box}", guard(move))
        r.add_get("/winlink/api/mailbox/{box}/{mid}", guard(message))
        r.add_delete("/winlink/api/mailbox/{box}/{mid}", guard(delete))
        r.add_post("/winlink/api/mailbox/{box}/{mid}/read", guard(mark_read))
        r.add_get("/winlink/api/mailbox/{box}/{mid}/{file}", guard(attachment))
        r.add_get("/winlink/api/rmslist", guard(rmslist))
        r.add_get("/winlink/api/status", guard(status))
        r.add_get("/winlink/api/p2pdir", guard(p2pdir))
        r.add_post("/winlink/api/p2pdir/intake", guard(p2pdir_intake))
        r.add_get("/winlink/api/p2pdir/listing", guard(p2pdir_listing))
        r.add_post("/winlink/api/p2pdir/listing", guard(p2pdir_listing))

    async def _pass(self, method, path, json_out=False, **kw):
        try:
            async with self.http.request(method, self.base + path, **kw) as r:
                body = await r.read()
                headers = {}
                if not json_out:
                    for h in ("Content-Type", "Content-Disposition", "Content-Security-Policy"):
                        if h in r.headers:
                            headers[h] = r.headers[h]
                elif r.status < 400:
                    headers["Content-Type"] = "application/json"
                return web.Response(status=r.status, body=body, headers=headers)
        except (TimeoutError, aiohttp.ClientError, OSError) as e:
            return web.Response(status=503, text=f"Winlink engine not available: {e}")
