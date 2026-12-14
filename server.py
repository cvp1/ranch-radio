#!/usr/bin/env python3
"""Radio Remote — serve a browser control panel for a transceiver on the LAN.

    python3 server.py --sim                            # try it without a radio
    python3 server.py --port /dev/ttyUSB0              # IC-7300 over USB (default rig)
    python3 server.py --rig g90 --port /dev/ttyUSB0    # Xiegu G90
    python3 server.py --rig qmx --port /dev/ttyACM0     # QRP Labs QMX / QMX+
    python3 server.py --rig hamlib --hamlib-model 1035 --port /dev/ttyUSB0   # any Hamlib rig
    python3 server.py --list-rigs
    python3 server.py --https                          # needed for the browser mic off-localhost

One process per radio: its page, audio, rigctl port and Winlink lane. Pat,
Mesh, the packet tab and the Modules tab are the station's (station.py),
which arms this radio's lane over its WebSocket for a session. Panel
add-ons may still run on a radio's own page (--addons).

Transmit safety: the transmitter is only keyed while the client holding PTT
keeps sending keep-alives. It unkeys if that client disconnects, goes quiet
for 2 s, or the TX time limit is reached.
"""

import argparse
import asyncio
import ipaddress
import json
import logging
import os
import pathlib
import secrets
import socket
import ssl
import struct
import subprocess
import sys
import time

from aiohttp import WSCloseCode, WSMsgType, web

import codec_level
import cw_keyer
import modem_status
import rigctl_server
import radio as radio_mod
import rigs
import station_id
import logcap
import webguard
from audio import DEFAULT_DEVICE, AudioBridge
from tx_audio import TxAudio

HERE = pathlib.Path(__file__).resolve().parent
log = logging.getLogger("server")

LEVEL_KEYS = {"af", "rf", "sql", "power"}   # every CAT level any rig profile can list

PTT_KEEPALIVE_S = 2.0
STOP_MSG = "Transmit is stopped (STOP TX); press Resume on the radio page first."

# Amateur bands (IARU Region 2 / US) for auto-tune. Off-band = never tune.
HAM_BANDS = [("160 m", 1.8e6, 2.0e6), ("80 m", 3.5e6, 4.0e6), ("60 m", 5.25e6, 5.45e6),
             ("40 m", 7.0e6, 7.3e6), ("30 m", 10.1e6, 10.15e6), ("20 m", 14.0e6, 14.35e6),
             ("17 m", 18.068e6, 18.168e6), ("15 m", 21.0e6, 21.45e6), ("12 m", 24.89e6, 24.99e6),
             ("10 m", 28.0e6, 29.7e6), ("6 m", 50.0e6, 54.0e6)]
AUTO_TUNE_SETTLE_S = 2.0     # wait for the dial to stop before tuning
AUTO_TUNE_RETRY_S = 2.0      # someone is transmitting: try again shortly
AUTO_TUNE_GIVE_UP_S = 60.0
AUTO_TUNE_ARM_S = 3.0        # after connecting, readings only set the band
# A tune is not a band change. While the ATU tunes, and for this long after,
# the radio's frequency reports start no auto-tune; the band is looked at once
# it is quiet. On 2026-11-07 the IC-7300 re-tuned 20 m 15 times in 34 s, one
# tune every settle period, and the operator had to switch the radio off.
AUTO_TUNE_QUIET_S = 1.0
# Belt and braces whatever the trigger: a band auto-tuned this many times
# within AUTO_TUNE_REPEAT_WINDOW_S stops auto-tune for the run, loudly.
AUTO_TUNE_REPEAT_MAX = 2
AUTO_TUNE_REPEAT_WINDOW_S = 60.0
WINLINK_TUNE_WAIT_S = 20.0   # before Pat dials: the most a band change's tune may take
HOLD_SETTLE_S = 1.5          # let a front-panel change finish before undoing it
HOLD_MAX_RESTORES = 3        # per HOLD_WINDOW_S; then stop fighting and warn
HOLD_WINDOW_S = 30.0
TUNE_START_GRACE_S = 5.0     # a tune we asked for must show up (tuner=2) by then
WINLINK_LEAVE_WAIT_S = 3.0   # disarm: how long the mode restore waits for the radio to report RX
# An amplifier behind the radio (host file amp, --amp/--max-drive-watts): a
# keyed radio whose own measured output stays over the drive cap by this
# ratio for AMP_TRIP_READINGS readings in a row is unkeyed. The cap itself is
# enforced on every set (radio.drive_cap); this catches what a set can't:
# the knob turned at the radio, or a drive step that isn't the power it says.
AMP_TRIP_RATIO = 1.4
AMP_TRIP_S = 0.5             # ...over it for this long while keyed: unkeyed
# A backend may write a set into its state before the radio answers (TCI
# does), and a radio that won't take the drive answers with the old one:
# lowering is paced, gives up loudly, and keying waits until no report over
# the cap has come in for AMP_SETTLE_S (2026-12-04: unpaced, a stuck drive
# looped set/echo thousands of times a second, and T 1 keyed between them).
AMP_LOWER_EVERY_S = 2.0
AMP_LOWER_TRIES = 3
AMP_SETTLE_S = 1.0
TX_OFF_CONFIRM_S = 1.0       # "not transmitting" must hold this long to mean an unkey at the radio
# Settings that retune or re-route the transmitter: refused while on the air.
PENDING_FREQ_MAX_S = 30.0    # a queued change waits this long for a tune to end
RETUNE_KEYS = {"freq", "freq_b", "mode", "data", "filter", "vfo", "split", "tuner"}


def band_of(hz):
    return next((name for name, lo, hi in HAM_BANDS if lo <= hz <= hi), None)


def codec_levels(text):
    """argparse type for --winlink-codec-db: a number or a per-band table."""
    try:
        return codec_level.parse_levels(text, [name for name, _, _ in HAM_BANDS])
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


# The VARA backend switch's fence and pending state (vara_fence.py; the
# station reads them too).
from vara_fence import CUTOVER_FENCE, PENDING_SUFFIX, cutover_fenced  # noqa: E402,F401


def mercury_call(text):
    import cw_id
    try:
        return cw_id.check_call(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def winlink_mode(text):
    """argparse type for --winlink-mode: USB, USB+DATA, LSB ..."""
    mode, _, data = text.upper().partition("+")
    if not mode or data not in ("", "DATA"):
        raise argparse.ArgumentTypeError("MODE or MODE+DATA, e.g. USB")
    return mode, data == "DATA"


SCOPE_FRAME = 0x01


class StopState:
    """STOP TX across a restart (2026-11-21): the latch, in a small JSON file
    written atomically (temp, fsync, rename) on every STOP TX and Resume, so a
    crash, a reboot or a service restart comes back still stopped. Rendered
    units pass --stop-state; without it (tests, a hand-run server) the latch
    lives in memory only, as before.

    Loading fails toward stopped: no file means never stopped (a new radio);
    a file that can't be read or parsed starts the server stopped, saying so,
    until a page presses Resume (which writes a good file)."""

    def __init__(self, path):
        self.path = pathlib.Path(os.path.expanduser(path)) if path else None

    def load(self):
        """The latch to start with ({"at", "by"} or None)."""
        if self.path is None:
            return None
        try:
            raw = self.path.read_text()
        except FileNotFoundError:
            return None
        except OSError as e:
            return self._bad(f"unreadable ({e.strerror or e})")
        try:
            d = json.loads(raw)
            latch = d["stopped"]
            if latch is not None and not (isinstance(latch, dict) and isinstance(latch.get("at"), (int, float))
                                          and isinstance(latch.get("by"), str)):
                raise ValueError("bad fields")
        except (ValueError, KeyError, TypeError) as e:
            return self._bad(f"corrupt ({e})")
        if latch:
            log.warning("STOP TX still on from before this start (%s, by %s): nothing keys until Resume",
                        time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(latch["at"])), latch["by"])
        return latch

    def _bad(self, why):
        log.error("STOP TX state %s is %s: starting with STOP TX on", self.path, why)
        return {"at": time.time(), "by": f"this start ({self.path.name} {why})"}

    def save(self, latch):
        """Write it; raises OSError. Nothing to write without a path."""
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        try:
            os.write(fd, json.dumps({"stopped": latch}).encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, self.path)
        dfd = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


class Station(TxAudio):
    """Glue between one radio and any number of browser clients."""

    def __init__(self, radio, audio, args):
        self.radio, self.audio, self.args = radio, audio, args
        self._amp_trip = None        # the task that unkeys if the output stays over the cap
        self._amp_lowered_at = None  # monotonic: the last time we set the power down to the cap
        self._amp_recheck = None     # a paced lowering waiting its turn
        self._amp_tries = 0          # lowerings since the power last held at or under the cap
        self._amp_over_at = None     # monotonic: the last report of a power over the cap
        self.clients = set()
        self.ptt_owner = None
        self._winlink_arming = None  # the page arming a session (mode, codec) right now
        self.ptt_started = 0.0
        self.ptt_seen = 0.0
        self._unkey_check = None     # task confirming an unkey made at the radio (F8)
        # A tune this server started (rigctl G TUNE, browser, auto-tune): the
        # only tune the watchdog may cut (F7; the operator 2026-10-13: never manual).
        self._tune_ours_at = None
        self._tune_seen = False
        self._last_scope = 0.0
        # Auto-tune: tune the ATU on every band change, and the first time an
        # app uses the band the radio was already on.
        self.auto_tune = bool(getattr(args, "auto_tune", False))
        if self.auto_tune and (args.no_tx or "tuner" not in radio.caps["features"]):
            log.warning("--auto-tune ignored: needs transmit allowed and an ATU")
            self.auto_tune = False
        if self.auto_tune and radio_mod.drive_cap(radio.caps) is not None:
            log.warning("--auto-tune ignored: an amplifier is in line (its own ATU tunes)")
            self.auto_tune = False
        self._band = None            # band of the last frequency seen
        self._tune_armed_at = None   # no auto-tune until the radio has reported in
        self._tuned_bands = set()
        self._tune_task = None
        self._tune_why = "band change"
        self._first_use_wait = None  # app freq seen before arming: tune once armed (F11)
        self._tune_quiet_until = 0.0  # monotonic: no auto-tune from freq reports before this
        self._quiet_task = None      # looks at the band once a tune is over
        self._auto_tunes = {}        # band -> monotonic times of its recent auto-tunes
        # STOP TX (2026-11-07): the operator's kill switch. Set, nothing on
        # this server keys or tunes (browser, rigctl apps, Winlink lanes,
        # auto-tune) until a page presses Resume. Held here, not in a page, so
        # a reload or a second page sees it. {"at": epoch, "by": who} or None.
        # Kept on disk too (StopState), so a restart comes back stopped.
        # CW sent from text through the radio's own keyer (cw_keyer.py; 2026-11-29).
        self.cw = cw_keyer.Keyer(self, getattr(args, "license_class", "general") or "general")
        self.stop_state = StopState(getattr(args, "stop_state", None))
        self.tx_stopped = self.stop_state.load()
        # Whether the file says stopped now (2026-11-23, bug bash): what a
        # restart would come back as. A latch load() returned (from the file,
        # or a bad file failing toward stopped) is already there; a shutdown
        # STOP TX or a failed save is in memory only.
        self.stop_on_disk = self.tx_stopped is not None
        # Split emulated for rigctl apps on rigs that can't set VFO B over CAT
        # (G90): the TX frequency is held here and dialled in only while keyed.
        self.emu_split = False
        self.emu_split_tx = None     # Hz
        self.split_restore = None    # RX frequency to return to after unkey
        # An app's frequency change that arrived during an ATU tune: applied
        # when the tune ends (2026-10-14), reported by "f" meanwhile.
        self.pending_freq = None
        self._pending_by = None      # the rigctl session that queued it (None: the browser)
        self._pending_task = None
        # Hold: while a rigctl app (JTDX) is connected, the radio stays on the
        # frequency/mode/data the apps last set. A change made at the radio
        # (band button, front-panel tune, dial) is undone once it is receiving.
        # The G90's band button recalls its band memory in plain USB, which
        # kills line audio and gives 0 W (linux-station, 2026-10-13).
        self.rigctl_clients = 0
        self.hold = {}
        # The rigctl sessions that set the hold (their handover names). Only
        # an app that set something pins the radio: a background engine that
        # only listens (the JS8 engine, connected all day) never does, and a
        # browser change alone never seeds it (2026-11-26: the knob kept
        # snapping back to the page's last frequency with only JS8 connected).
        self.hold_by = set()
        self._hold_shown = False     # the HELD badge state last broadcast
        self._hold_task = None
        self._hold_restores = []     # monotonic times of recent restores
        self._hold_gave_up = 0.0     # monotonic time we stopped fighting
        # Winlink: Pat keys through its own rigctl lane only while a session
        # is armed from a page; the page that armed it must stay open.
        self.winlink_owner = None
        # The dial frequency the armed session's URL asked for (None: no freq=
        # or armed without a session): the only one Pat may set on the lane.
        self.winlink_qsy_hz = None
        # The armed session's modem ("ardop", "varahf"): only that modem's
        # lane may key. The HF modems this server has a lane for: ARDOP, and
        # VARA HF when xara is set up here (--winlink-vara-log and its lane).
        self.winlink_scheme = None
        vara = bool(getattr(args, "winlink_vara_log", None) and getattr(args, "winlink_vara_rigctl_port", 0)
                    and getattr(args, "winlink_rigctl_port", 0))
        # VARA HF's backend (plan winlink-mercury 2.1): Pat's scheme stays
        # varahf; the modem behind it is xara (the default, as before) or
        # Mercury HF, which keys through a lane of its own and whose station
        # ID this server sends (mercury_id.py). The armed session's lane modem
        # ("ardop", "varahf" = xara, "mercury") is what the lane gate, the PTT
        # owner, the ID ledger and the keepalive go by.
        self.vara_backend = getattr(args, "winlink_vara_modem", None) or "xara"
        mercury = bool(self.vara_backend == "mercury" and getattr(args, "winlink_mercury_rigctl_port", 0)
                       and getattr(args, "winlink_mercury_call", None) and getattr(args, "winlink_rigctl_port", 0))
        self.xara_lane = vara            # xara's lane listens whenever xara is set up (it refuses a Mercury session)
        self.mercury = mercury
        self.winlink_lane_modem = None
        self.hf_modems = ("ardop",) + (("varahf",) if (vara and self.vara_backend == "xara") or mercury else ())
        self.vara_tail = None            # station_id.VaraLogTail while xara is set up here
        self._lane_refused_warned = {}   # modem -> monotonic time of its last refusal WARNING
        self.codec = None                # codec_level.CodecProfile when --winlink-codec-db is set
        self.js8_codec_owner = None      # the JS8 bridge's socket holding the codec at the JS8 level
        self._js8_follow_task = None
        self.addons = None               # addons.Addons: --addons (panel add-ons on this radio's page)
        # Station ID (47 CFR 97.119): which of the modems' IDs went on air,
        # and whether one is owed. Tracked per modem from its log:
        # --winlink-ardop-log (ardopcf), --winlink-vara-log (xara).
        tracked = ({"ardop"} if getattr(args, "winlink_ardop_log", None) else set()) | (
            {"varahf"} if vara else set()) | ({"mercury"} if mercury else set())
        self.id_ledger = station_id.IdLedger(tracked, on_change=self._id_changed)
        self.mercury_ident = None        # mercury_id.MercuryIdent: the station's own CW ID on Mercury's lane
        # Mercury's listeners, read before every Mercury arm (plan winlink-mercury
        # 2.4, M1): a coroutine function returning `lsof -F pcn` text. A test swaps it.
        self.mercury_listen_probe = self._mercury_lsof
        self.mercury_lsof_bin = None     # None: mercury_tnc.lsof_bin() (a test points it at a fake)
        self.mercury_armed_snap = None   # the verified instance this Mercury session keys through
        # Arming stops while `ranch-radio vara-backend` switches the modem
        # (plan winlink-mercury 2.6; panel M1 #4): its fence file.
        self.cutover_fence_path = os.path.expanduser(CUTOVER_FENCE)
        if mercury:
            import mercury_id
            self.mercury_ident = mercury_id.MercuryIdent(
                self, args.winlink_mercury_call,
                gate_s=getattr(args, "winlink_mercury_test_gate_s", None) or mercury_id.GATE_S,
                bound_s=getattr(args, "winlink_mercury_test_bound_s", None) or mercury_id.BOUND_S)
        # What each modem is doing, from the logs the ID ledger already reads
        # (modem_status): the Winlink panel's strip. Coalesced: during a
        # session ardopcf changes PTT and S/N on every frame.
        self.modem = modem_status.ModemStatus(on_change=self._modem_changed)
        self._modem_flush = None
        radio.on_state(self._on_state)
        radio.on_scope(self._on_scope)
        if hasattr(radio, "on_caps"):   # Hamlib learns capabilities after connecting
            radio.on_caps(lambda caps: self._broadcast(json.dumps({"t": "config", "config": self.config()})))

    def config(self):
        return {"name": self.radio.name, "tx_allowed": not self.args.no_tx,
                "auto_tune": self.auto_tune, "tx_stopped": self.tx_stopped,
                # This latch survives a restart: the file says stopped. It said
                # only "a path is configured" until 2026-11-23, so a shutdown
                # STOP TX (not saved, by design) or a failed save still read
                # saved, and update/restart cleared a latch the page showed.
                "stop_saved": self.stop_state.path is not None and self.stop_on_disk,
                # No Winlink panel or Modules tab here: both are the station's.
                "winlink": False,
                "mesh": bool(self.addons and self.addons.get("mesh")),
                "addons": self.addons.describe() if self.addons else [],
                "modules": False,
                "tx_timeout": self.args.tx_timeout, "sim": self.args.sim,
                # An amplifier behind the radio: the page's watts and SWR are
                # the radio's own, i.e. the amp's drive and its INPUT match.
                "amp": ({"name": self.radio.caps.get("amp"), "max_drive_watts": self.radio.caps["max_drive_watts"]}
                        if self.amp_cap is not None else None),
                "audio": self.audio is not None, "caps": rigs.caps_for_client(self.radio.caps),
                "codec": ({"uses": [u for u in codec_level.USES if self.codec.has(u)],
                           "min_db": self.codec.min_db, "max_db": self.codec.max_db,
                           "save": self.codec.saver is not None}
                          if self.codec is not None else None)}

    # radio -> clients

    def _broadcast(self, msg):
        for ws in list(self.clients):
            if not ws.closed:
                asyncio.ensure_future(self._send(ws, msg))

    async def _send(self, ws, msg):
        try:
            if isinstance(msg, bytes):
                await ws.send_bytes(msg)
            else:
                await ws.send_str(msg)
        except (ConnectionResetError, RuntimeError):
            pass

    def _on_state(self, diff):
        if ("tx" in diff and not diff["tx"] and self.ptt_owner is not None
                and time.monotonic() - self.ptt_started > 1.0
                and not (self._unkey_check and not self._unkey_check.done())):
            # Maybe unkeyed at the radio (e.g. front panel). One "not
            # transmitting" reply is not proof: a stale poll reply looks the
            # same (F8). Confirm it holds before letting go of the key.
            self._unkey_check = asyncio.ensure_future(self._confirm_unkeyed(self.ptt_owner))
        if diff.get("connected"):
            self._tune_armed_at = time.monotonic() + AUTO_TUNE_ARM_S
            self._band = band_of(self.radio.state["freq"])
        elif diff.get("connected") is False:
            self._tune_armed_at = None
        if "tuner" in diff:
            # Entering or leaving a tune: the readings around it are the tune's.
            self._tune_quiet_until = max(self._tune_quiet_until, time.monotonic() + AUTO_TUNE_QUIET_S)
        if "freq" in diff:
            self._band_watch(diff["freq"])
        if self.amp_cap is not None and diff.keys() & {"power", "connected", "po", "tx"}:
            self._amp_watch(diff)
        if diff.keys() & {"freq", "mode", "data", "split", "tx", "tuner"}:
            self._check_hold()
        if diff.keys() & {"freq", "tx"}:
            self.js8_codec_watch()
        self._broadcast(json.dumps({"t": "state", "d": diff}))

    async def _confirm_unkeyed(self, owner):
        """Release `owner`'s key only if the radio keeps reporting 'not
        transmitting' for TX_OFF_CONFIRM_S. Nothing is written to the radio:
        it already stopped, and an OFF now could cut a new manual TX."""
        try:
            end = time.monotonic() + TX_OFF_CONFIRM_S
            while time.monotonic() < end:
                await asyncio.sleep(0.05)
                if self.radio.state.get("tx") or self.ptt_owner is not owner:
                    return            # stale reply, or released some other way
            log.info("unkeyed at the radio; releasing PTT")
            await self.unkey(write=False)
        except asyncio.CancelledError:
            pass

    # hold: keep the radio where the connected apps put it

    def app_set(self, key, value, hold=True, by=None):
        """Record a frequency/mode/data change made by an app (rigctl or browser).
        hold=False (Pat's Winlink lane): never moves or seeds the hold.
        by: the rigctl session that set it (None: the browser, or a change
        queued behind an ATU tune). Only a rigctl app seeds the hold and
        pins the radio; a browser change moves a hold that exists."""
        if key not in ("freq", "mode", "data"):
            return
        if not hold:
            if key == "freq":
                self._tune_on_app_freq(value)
            return
        if by is not None and self.rigctl_clients:
            if not self.hold:
                # First app setting: seed the rest from the radio. A data-sticky
                # rig (G90) only has line audio in DATA, so an app needs it on.
                s, caps = self.radio.state, self.radio.caps
                self.hold = {"freq": s["freq"], "mode": s["mode"], "data": bool(s.get("data"))}
                if caps.get("data_sticky") and s["mode"] in caps.get("data_modes", []):
                    self.hold["data"] = True
                if "vfo_b" not in caps["features"] and "split" in caps["features"]:
                    # G90: the radio's own split is never wanted (no CAT to VFO B).
                    self.hold["split"] = False
            if by not in self.hold_by:
                log.info("hold: set by rigctl app %s (%s %s)", by, key, value)
                self.hold_by.add(by)
            self.hold[key] = value
        elif self.holding():
            self.hold[key] = value       # the operator moved it on the page: the hold follows
        if key == "freq":
            self._tune_on_app_freq(value)
        self._hold_broadcast()

    def holding(self):
        """True while an app that set the hold is connected: the radio is pinned."""
        return bool(self.rigctl_clients and self.hold and self.hold_by)

    def _hold_broadcast(self, ws=None):
        """The page's HELD badge: sent on change, and to each page at hello."""
        on = self.holding()
        payload = json.dumps({"t": "hold", "on": on, "hold": self.hold if on else {}})
        if ws is not None:
            asyncio.ensure_future(self._send(ws, payload))
        elif on != self._hold_shown:
            self._hold_shown = on
            self._broadcast(payload)

    def _hold_clear(self):
        self.hold = {}
        self.hold_by = set()
        self._hold_restores, self._hold_gave_up = [], 0.0
        if self._hold_task and not self._hold_task.done():
            self._hold_task.cancel()
        self._hold_broadcast()

    def release_hold(self, ws=None):
        """The operator's 'leave the radio alone': it stays where it is until
        an app sets a frequency, mode or DATA again."""
        if not self.holding():
            self.notice("Nothing is holding the radio.", "info", ws)
            self._hold_broadcast(ws)
            return
        log.info("hold: released by the operator%s (was %s, set by %s)",
                 f" {self._who(ws)}" if ws is not None else "", self.hold, sorted(self.hold_by))
        self._hold_clear()
        self.notice("Hold released: the radio stays where you put it until an app sets it again.")

    def rigctl_connected(self, on, who=None):
        self.rigctl_clients += 1 if on else -1
        if not on and who in self.hold_by:
            self.hold_by.discard(who)
            if self.hold and not self.hold_by and self.rigctl_clients > 0:
                log.info("hold: released, the app that set it left (was %s)", self.hold)
                self._hold_clear()
        if self.rigctl_clients <= 0:
            self.rigctl_clients = 0
            self.hold = {}
            self.hold_by = set()
            self._hold_broadcast()
            # F9: an emulated split belongs to the apps that set it. A later
            # client that keys without sending I must not hop to a stale
            # TX frequency (JTDX re-sends S 1 and I when it reconnects).
            if self.emu_split or self.emu_split_tx is not None:
                log.info("split: last rigctl client left; emulated split cleared")
            self.emu_split, self.emu_split_tx = False, None
            self._hold_restores, self._hold_gave_up = [], 0.0
            if self._hold_task and not self._hold_task.done():
                self._hold_task.cancel()

    def _hold_busy(self):
        s = self.radio.state
        # A Winlink session owns the radio while armed: no app's hold may
        # move it between ARDOP frames.
        return (s.get("tx") or self.ptt_owner is not None or self.split_restore is not None
                or s.get("tuner") == 2 or not s.get("connected") or self.winlink_armed)

    def _hold_drift(self):
        s = self.radio.state
        return {k: v for k, v in self.hold.items() if s.get(k) != v}

    def _check_hold(self):
        if not self.holding() or self._hold_busy():
            return
        if time.monotonic() - self._hold_gave_up < HOLD_WINDOW_S:
            return
        if self._hold_drift() and not (self._hold_task and not self._hold_task.done()):
            self._hold_task = asyncio.ensure_future(self._restore_hold())

    async def _restore_hold(self):
        try:
            await asyncio.sleep(HOLD_SETTLE_S)
            while self._hold_busy():                  # e.g. front-panel tune still running
                await asyncio.sleep(0.5)
            drift = self._hold_drift()
            if not drift or not self.holding():
                return
            now = time.monotonic()
            if now - self._hold_gave_up < HOLD_WINDOW_S:
                return
            self._hold_restores = [t for t in self._hold_restores if now - t < HOLD_WINDOW_S]
            if len(self._hold_restores) >= HOLD_MAX_RESTORES:
                self._hold_gave_up = now
                log.warning("hold: radio keeps changing (%s); not restoring again for now", drift)
                self.notice("The radio keeps moving away from the app's settings; "
                            "leaving it alone. Check the radio.", "warn")
                return
            self._hold_restores.append(now)
            s = self.radio.state
            was = {k: s.get(k) for k in drift}
            log.info("hold: radio changed at the radio %s; restoring %s", was, drift)
            self.notice("Radio changed at the front panel; restored "
                        + ", ".join(f"{k} {v}" for k, v in drift.items())
                        + " (an app holds it there; click HELD to release)", "warn")
            # Split off first. Mode before DATA: on the G90 a mode set drops
            # DATA. Each set re-checks that nothing keyed in the meantime.
            steps = []
            if "split" in drift:
                steps.append(("split", False))
            if "mode" in drift:
                steps.append(("mode", drift["mode"]))
            if "data" in drift or ("mode" in drift and self.hold.get("data")):
                steps.append(("data", self.hold["data"]))
            if "freq" in drift:
                steps.append(("freq", drift["freq"]))
            for k, v in steps:
                if self._hold_busy():
                    log.info("hold: transmitter busy; restore of %s deferred", k)
                    return
                await self.radio.set(k, v)
        except asyncio.CancelledError:
            pass

    def _tune_on_app_freq(self, hz):
        """An app put the radio on a band not tuned yet this run: tune it.
        Covers a band reached while the server was off (no change to watch)."""
        band = band_of(hz)
        armed = self._tune_armed_at is not None and time.monotonic() >= self._tune_armed_at
        if not armed and self.auto_tune and band is not None:
            # F11: JTDX reconnects ~0.4 s after a restart, while the radio is
            # still reporting in. Look again once arming is over.
            if not (self._first_use_wait and not self._first_use_wait.done()):
                self._first_use_wait = asyncio.ensure_future(self._first_use_after_arming())
            return
        if (not self.auto_tune or not armed or band is None or band in self._tuned_bands
                or (self._tune_task and not self._tune_task.done())):
            return
        self._schedule_tune(band, "first use this run")

    async def _first_use_after_arming(self):
        """Wait out the arming window, then treat the radio's frequency (where
        the app put it) as the app's first use of that band."""
        try:
            end = time.monotonic() + AUTO_TUNE_ARM_S + 10
            while time.monotonic() < end:
                await asyncio.sleep(0.1)
                if self._tune_armed_at is not None and time.monotonic() >= self._tune_armed_at:
                    if self.rigctl_clients or self.hold:
                        self._tune_on_app_freq(self.radio.state["freq"])
                    return
        except asyncio.CancelledError:
            pass

    # auto-tune on band change

    def _tune_quiet(self):
        return self.radio.state.get("tuner") == 2 or time.monotonic() < self._tune_quiet_until

    async def _band_after_quiet(self):
        """A frequency report arrived during (or just after) a tune: look at
        the band once the tune is over, as one reading. The time waited counts
        toward the settle, so a real band change is not held up twice."""
        try:
            since = time.monotonic()
            while self._tune_quiet():
                await asyncio.sleep(0.1)
            self._band_watch(self.radio.state["freq"], since=since)
        except asyncio.CancelledError:
            pass

    def _band_watch(self, hz, since=None):
        if self._tune_quiet():
            # A tune is not a band change (2026-11-07: a report during each
            # tune started the next one, 15 tunes in 34 s). Decided after.
            if not (self._quiet_task and not self._quiet_task.done()):
                self._quiet_task = asyncio.ensure_future(self._band_after_quiet())
            return
        band = band_of(hz)
        if band == self._band:
            if self._tune_task and not self._tune_task.done():
                self._tune_task.cancel()          # still moving: restart the settle
                self._schedule_tune(band, self._tune_why)
            return
        settling = self._tune_armed_at is None or time.monotonic() < self._tune_armed_at
        self._band = band
        if self._tune_task and not self._tune_task.done():
            self._tune_task.cancel()
            self._tune_task = None
        # Tune on every band change (2026-10-13: going back to a band
        # must retune too). Never while the radio is just reporting in, or
        # off-band.
        if not self.auto_tune or settling or band is None:
            return
        settle = AUTO_TUNE_SETTLE_S if since is None else max(0.0, AUTO_TUNE_SETTLE_S - (time.monotonic() - since))
        self._schedule_tune(band, "band change", settle)

    def _schedule_tune(self, band, why, settle=AUTO_TUNE_SETTLE_S):
        self._tune_why = why
        self._tune_task = asyncio.ensure_future(self._auto_tune(band, why, settle))

    async def _auto_tune(self, band, why="band change", settle=AUTO_TUNE_SETTLE_S):
        try:
            await asyncio.sleep(settle)
            deadline = time.monotonic() + AUTO_TUNE_GIVE_UP_S
            while self.ptt_owner is not None or self.radio.state.get("tx"):
                if time.monotonic() > deadline:
                    log.warning("auto-tune for %s skipped: transmitter busy", band)
                    return
                await asyncio.sleep(AUTO_TUNE_RETRY_S)
            if band_of(self.radio.state["freq"]) != band:
                return
            if why == "first use this run" and band in self._tuned_bands:
                return
            if self.retune_blocked() or not self.radio.state.get("connected") or self.tx_stopped:
                return
            now = time.monotonic()
            recent = [t for t in self._auto_tunes.get(band, []) if now - t < AUTO_TUNE_REPEAT_WINDOW_S]
            if len(recent) >= AUTO_TUNE_REPEAT_MAX:
                # Something keeps asking for the same band: stop, never loop.
                self.auto_tune = False
                log.warning("auto-tune: %s asked for again (%d tunes in %.0f s); auto-tune OFF for this run",
                            band, len(recent), AUTO_TUNE_REPEAT_WINDOW_S)
                self.notice(f"Auto-tune stopped: it kept re-tuning {band} ({len(recent)} tunes in "
                            f"{AUTO_TUNE_REPEAT_WINDOW_S:.0f} s). Tune by hand; auto-tune is off "
                            "until the server restarts.", "warn")
                self._broadcast(json.dumps({"t": "config", "config": self.config()}))
                return
            recent.append(now)
            self._auto_tunes[band] = recent
            self._tuned_bands.add(band)
            log.info("auto-tune: ATU tuning for %s at %.3f MHz", band, self.radio.state["freq"] / 1e6)
            self.notice(f"ATU tuning for {band} ({why})", "info")
            await self.start_tune()
        except asyncio.CancelledError:
            pass

    def _on_scope(self, start, end, data):
        now = time.monotonic()
        if now - self._last_scope < 1 / 30:   # cap at 30 fps
            return
        self._last_scope = now
        self._broadcast(struct.pack("<Bdd", SCOPE_FRAME, start, end) + data)

    def notice(self, msg, level="info", ws=None):
        payload = json.dumps({"t": "notice", "level": level, "msg": msg})
        if ws is not None:
            asyncio.ensure_future(self._send(ws, payload))
        else:
            self._broadcast(payload)

    # Winlink session arming

    band_of = staticmethod(band_of)

    @property
    def winlink_armed(self):
        return self.winlink_owner is not None

    def _winlink_keying(self):
        return getattr(self.ptt_owner, "lane", None) == "winlink"

    def _id_changed(self, snap):
        self._broadcast(json.dumps({"t": "winlink", "id": snap}))

    MODEM_EVERY_S = 0.5              # at most two modem updates a second to the pages

    def _modem_changed(self, _snap):
        if self._modem_flush is not None:
            return
        def flush():
            self._modem_flush = None
            self._broadcast(json.dumps({"t": "winlink", "modem": self.modem.snapshot()}))
        try:
            self._modem_flush = asyncio.get_running_loop().call_later(self.MODEM_EVERY_S, flush)
        except RuntimeError:         # no loop (a unit test feeding lines): nobody to tell
            self._modem_flush = None

    LANE_WARN_EVERY_S = 10.0             # Hamlib retries a refused PTT; one WARNING per burst

    def winlink_lane_gate(self, modem, owner=None):
        """Why a Winlink lane of this modem may not key now (None: it may).
        owner: the lane client asking (Mercury's lane: Mercury, or this
        server's own station ID)."""
        if self.tx_stopped:
            return "transmit is stopped (STOP TX)"
        if not self.winlink_armed:
            return "no Winlink session is armed"
        lane = self.winlink_lane_modem or self.winlink_scheme or "ardop"
        if lane != modem:
            return (f"the armed Winlink session is {rigctl_server.MODEM_NAMES.get(lane, lane)}"
                    f", not {rigctl_server.MODEM_NAMES.get(modem, modem)}")
        if modem == "mercury":
            # Mercury's lane: the station ID's fence and its 10-minute gate.
            return self.mercury_ident.gate(owner) if self.mercury_ident else "Mercury HF is not set up here"
        return None

    def winlink_lane_refused(self, peer, modem="ardop", why="no Winlink session is armed"):
        """A Winlink modem asked to key and may not. Between sessions ardopcf
        keys only to send its station ID (its end-of-session or 10-minute
        ID), xara its CW ID, so this is usually an ID that does not go on air."""
        self.id_ledger.ptt(False, modem=modem)
        now = time.monotonic()
        if now - self._lane_refused_warned.get(modem, 0.0) < self.LANE_WARN_EVERY_S:
            log.info("rigctl %s: PTT refused: %s", peer, "no Winlink session is armed"
                     if why.startswith("no Winlink") else why)
            return
        self._lane_refused_warned[modem] = now
        owed = self.id_ledger.owed()
        tail = ("; an ID is owed for the last session" if owed
                else "" if owed is False else
                f" (ID not tracked: no {'--winlink-vara-log' if modem == 'varahf' else '--winlink-ardop-log'})")
        if not why.startswith("no Winlink"):
            log.warning("rigctl %s (%s lane): PTT refused: %s; this transmission is NOT going on air%s",
                        peer, rigctl_server.MODEM_NAMES.get(modem, modem), why, tail)
        elif modem == "mercury":
            log.warning("rigctl %s: PTT refused: no Winlink session is armed. Between sessions "
                        "Mercury HF keys only for a connect Pat dialed on its own (or a late "
                        "retry): it is NOT going on air%s; nothing sends an ID for it", peer, tail)
        elif modem == "varahf":
            log.warning("rigctl %s: PTT refused: no Winlink session is armed. Between sessions xara "
                        "keys only for its CW station ID (or a connect Pat dialed on its own): "
                        "it is NOT going on air%s; xara exits on a refused key and launchd "
                        "starts it again", peer, tail)
        else:
            log.warning("rigctl %s: PTT refused: no Winlink session is armed. Between sessions "
                        "ardopcf keys only to send its station ID (end-of-session or 10-minute "
                        "ID): this station ID is NOT going on air%s", peer, tail)

    async def winlink_arm(self, ws, on, freq_hz=None, scheme="ardop", qsy_hz=None):
        """freq_hz: the session's target frequency (connect URL), which sets
        the codec's band; without one, the radio's current frequency.
        scheme: the session's HF modem; only its lane may key while armed.
        qsy_hz: the dial frequency Pat will set (the station's RemoteLane
        sends it): the radio goes there and any ATU tune ends BEFORE armed is
        reported, so Pat never dials under a tune (as the local lane did)."""
        if on:
            if scheme not in self.hf_modems:
                self.notice(f"Winlink not armed: {scheme} is not set up on this station.", "warn", ws)
                return
            first = None              # this request's own first probe (panel M1 r2 C4)
            if self.lane_modem_of(scheme) == "mercury":
                why, first = await self.mercury_snapshot()
                if why:
                    # Mercury's control port keys the radio with no login: never
                    # arm while it (or anything in its place) is reachable off
                    # this machine, or not where Pat's varahf.addr points. Read
                    # first: every check below runs after it with no await between.
                    log.warning("winlink: Mercury HF arm refused: %s", why)
                    self.notice(f"Winlink not armed: {why}.", "warn", ws)
                    return
            if self.winlink_lane_modem == "mercury" and self.winlink_armed:
                # Never arm over a Mercury session (panel p59d35d3ea8 #6): the
                # new arm would reset its clocks, its fence latch and its ID.
                log.warning("winlink: arm refused: a Mercury HF session is armed")
                self.notice("Winlink not armed: a Mercury HF session is armed here; disarm it first.",
                            "warn", ws)
                return False
            if self.lane_modem_of(scheme) == "mercury" and (self.mercury_ident is None or (
                    self.audio is None and not self.args.sim)):
                # Mercury sends no ID: no session without this server's own.
                self.notice("Winlink not armed: Mercury HF needs the station's CW ID, which needs "
                            "the radio's audio (this server runs --no-audio).", "warn", ws)
                return
            fenced = cutover_fenced(self.cutover_fence_path, scheme)
            if fenced:
                log.warning("winlink: arm refused: %s", fenced)
                self.notice(f"Winlink not armed: {fenced}.", "warn", ws)
                return
            if self.args.no_tx:
                self.notice("Transmit is disabled on this server (--no-tx); Winlink can't connect.",
                            "warn", ws)
                return
            if not getattr(self.args, "winlink_rigctl_port", 0):
                self.notice("Winlink is not enabled on this server.", "warn", ws)
                return
            # Arming sets the mode and the codec's drive: never under someone
            # else's transmission (bug bash 2026-10-17, Sol #5). can_key
            # refuses new keys until arming is done.
            why = self._winlink_arm_blocked()
            if why:
                log.warning("winlink: arm refused: %s", why)
                self.notice(f"Winlink not armed: {why}", "warn", ws)
                return
            self._winlink_arming = ws
            try:
                await self._winlink_arm_prepare(ws, freq_hz, scheme, qsy_hz, first=first)
            finally:
                self._winlink_arming = None
        else:
            await self.winlink_disarm()

    async def _mercury_lsof(self):
        """`lsof -nP -iTCP -F pcnT` (mercury_tnc), by absolute path, or a
        test's file (--winlink-mercury-test-listeners, --sim only). Raises
        unless the listing is complete (mercury_tnc.lsof_output)."""
        import mercury_tnc
        fake = getattr(self.args, "winlink_mercury_test_listeners", None)
        if fake:
            with open(fake) as f:
                return f.read()
        exe = self.mercury_lsof_bin or mercury_tnc.lsof_bin()
        if exe is None:
            raise OSError(f"lsof not found (looked in {', '.join(mercury_tnc.LSOF_CANDIDATES)})")
        p = await asyncio.create_subprocess_exec(exe, *mercury_tnc.LSOF_ARGS, stdin=asyncio.subprocess.DEVNULL,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(p.communicate(), mercury_tnc.LSOF_TIMEOUT_S)
        except asyncio.TimeoutError:
            p.kill()
            raise
        return mercury_tnc.lsof_output(p.returncode, out.decode(errors="replace"), err.decode(errors="replace"))

    def _mercury_expected(self):
        import mercury_tnc
        return mercury_tnc.ports(getattr(self.args, "winlink_mercury_port", None) or mercury_tnc.PORT,
                                 getattr(self.args, "winlink_mercury_broadcast_port", None)
                                 or mercury_tnc.BROADCAST_PORT)

    async def mercury_snapshot(self):
        """(why, info, rows): Mercury's listeners now. why None: one process
        holds exactly its ports, every one of its listeners on 127.0.0.1;
        info is that instance {"pid", "binds"}. Anything that can't be read
        refuses (fail closed)."""
        import mercury_tnc
        try:
            text = await self.mercury_listen_probe()
        except Exception as e:                     # noqa: BLE001 - any failure refuses
            return f"Mercury HF's listeners could not be read ({type(e).__name__}: {e})", None
        rows = mercury_tnc.parse_lsof(text)
        self._mercury_rows = rows
        return mercury_tnc.snapshot(rows, self._mercury_expected())

    async def mercury_listener_refusal(self):
        return (await self.mercury_snapshot())[0]

    async def mercury_owner_refusal(self, owner):
        """Before a Mercury lane client's first key in an armed session (and
        whenever its verification is from an earlier arm): the listeners
        must still be the instance the arm verified, and this client's
        connection must belong to that process (panel M1 #2). A changed
        instance disarms the session, loudly. None: it may go on to the gate."""
        import mercury_tnc
        ident = self.mercury_ident
        if (ident is None or owner is ident.owner or not self.winlink_armed
                or self.winlink_lane_modem != "mercury"):
            return None
        if getattr(owner, "mercury_ok", None) == ident.token:
            return None
        armed_tok, want = ident.token, self.mercury_armed_snap
        why, info = await self.mercury_snapshot()
        if ident.token != armed_tok or not self.winlink_armed:
            return "the Mercury session ended while its listeners were read"
        if why or info != want:
            msg = (f"Mercury HF's listeners changed during the session ({why or 'another process or bind'}): "
                   f"not keying; disarmed")
            log.warning("winlink: %s", msg)
            self.notice(f"Winlink: {msg}.", "warn")
            asyncio.ensure_future(self.winlink_disarm("Mercury HF's listeners changed"))
            return msg
        _, _, port = str(owner.peer).rpartition(":")
        rows = getattr(self, "_mercury_rows", [])
        if getattr(self.args, "winlink_mercury_test_listeners", None) and not any(r[5] for r in rows):
            pid = info["pid"]     # --sim fixture with no connection rows: the lane's peer is the fixture's
        else:
            pid = mercury_tnc.lane_client_pid(rows, int(port) if port.isdigit() else None,
                                              getattr(self.args, "winlink_mercury_rigctl_port", 0))
        if pid != info["pid"]:
            msg = (f"lane client {owner.peer} is not the verified Mercury HF (pid {info['pid']}; "
                   f"this connection's process: {pid if pid is not None else 'unknown'})")
            log.warning("winlink: PTT refused: %s", msg)
            return msg
        owner.mercury_ok = armed_tok
        return None

    async def mercury_lane_connected(self, owner):
        """A new client on Mercury's lane: while a Mercury session is armed,
        re-read the listeners now (a replaced Mercury disarms the session)."""
        try:
            await self.mercury_owner_refusal(owner)
        except Exception:                          # noqa: BLE001 - its first key re-checks
            log.exception("winlink: checking a new Mercury lane client")

    def lane_modem_of(self, scheme):
        """The lane a session of this scheme keys through (plan winlink-mercury 2.1)."""
        return "mercury" if scheme == "varahf" and self.vara_backend == "mercury" else scheme

    def _winlink_arm_blocked(self):
        s = self.radio.state
        if self.tx_stopped:
            return "transmit is stopped (STOP TX); press Resume first."
        if self.ptt_owner is not None and not self._winlink_keying():
            return "another operator is transmitting."
        if s.get("tx") and not self._winlink_keying():
            return "the radio is transmitting (keyed at the radio)."
        if s.get("tuner") == 2:
            return "the ATU is tuning; try again in a moment."
        if self._winlink_arming is not None:
            return "a session is already being armed."
        return None

    async def _winlink_arm_prepare(self, ws, freq_hz, scheme="ardop", qsy_hz=None, first=None):
        if self.codec is not None:
            hz = freq_hz if freq_hz is not None else self.radio.state.get("freq")
            try:
                await self.codec.enter(band_of(hz) if hz else None)
            except codec_level.CodecError as e:
                log.warning("winlink: codec level not set: %s", e)
                self.notice(f"Could not set the codec's audio level for Winlink ({e}); "
                            "not connecting.", "warn", ws)
                return
        if not await self._winlink_mode_enter(ws):
            if self.codec is not None:
                await self.codec.leave("winlink")
            return
        snap, why = None, None
        if self.lane_modem_of(scheme) == "mercury":
            # The last step before the arm commits (panel M1 #2): the same
            # Mercury, the same binds, as the first probe. No await between
            # this result and the commit below.
            why, snap = await self.mercury_snapshot()
            if why is None and snap != first:
                why = "Mercury HF's listeners changed while the session was being armed"
        # A backend switch that began while this arm was being prepared wins
        # (its idle check could not see an arm that had not committed yet).
        why = why or cutover_fenced(self.cutover_fence_path, scheme)
        if why:
            log.warning("winlink: arm refused: %s", why)
            self.notice(f"Winlink not armed: {why}.", "warn", ws)
            await self._winlink_mode_leave()
            if self.codec is not None:
                await self.codec.leave("winlink")
            return
        self.winlink_scheme = scheme
        self.winlink_lane_modem = self.lane_modem_of(scheme)
        self.id_ledger.new_generation()          # a new session: its keys are its own
        self.winlink_owner = ws
        if self.winlink_lane_modem == "mercury":
            self.mercury_armed_snap = snap
            self.mercury_ident.armed()
        if qsy_hz is not None:
            # A station's session: Pat dials next. The radio goes to the
            # session's frequency now and its tune ends before the station hears
            # "armed" (the local lane did the same after arming).
            self.winlink_qsy_hz = qsy_hz
            why = await self.winlink_qsy_and_settle(qsy_hz)
            if why:
                self.notice(f"Winlink not armed: {why}", "warn", ws)
                await self.winlink_disarm(why)
                return
        lane = self.winlink_lane_modem
        log.info("winlink: session armed (%s)", rigctl_server.MODEM_NAMES.get(lane, lane))
        self._codec_broadcast("winlink")
        self._broadcast(json.dumps({"t": "winlink", "armed": True, "scheme": scheme,
                                    "codec_db": self.codec and self.codec.current,
                                    **({"backend": "mercury", "end_wait_s": self.mercury_ident.end_wait_s}
                                       if lane == "mercury" else {})}))

    async def _winlink_end(self, ws, started, ok, reason):
        import winlink_tail
        await winlink_tail.id_tail(self, started, lambda: self.winlink_owner is not ws,
                              lambda d: self._broadcast(json.dumps({"t": "winlink", **d})),
                              scheme=self.winlink_lane_modem or self.winlink_scheme or "ardop")
        if self.winlink_owner is ws:
            await self.winlink_disarm(None if ok else (str(reason) if reason else "session failed"))

    # The mode a Winlink session needs (--winlink-mode): on the QMX, ARDOP
    # must go out in USB (SSB); its DiGi mode (USB + DATA, for FT8) sends one
    # carrier at the measured audio tone and gave 0 W for ARDOP (linux-station,
    # 2026-10-16). Set while arming, before anything can key; the previous
    # mode is put back after the session is unkeyed.

    async def _winlink_mode_enter(self, ws):
        """False if the radio could not be made ready (the page is told why)."""
        self._winlink_mode_was = None
        self._winlink_ssb = False
        want = getattr(self.args, "winlink_mode", None)
        if not want:
            return True
        s = self.radio.state
        mode, data = want
        if (s.get("mode"), bool(s.get("data"))) != (mode, data):
            self._winlink_mode_was = (s.get("mode"), bool(s.get("data")))
            log.info("winlink: %s%s for the session (was %s%s)", mode, " DATA" if data else "",
                     s.get("mode"), " DATA" if s.get("data") else "")
            await self.radio.set("mode", mode)
            if "data" in self.radio.caps.get("features", []) or self.radio.caps.get("data_modes"):
                await self.radio.set("data", data)
            self.notice(f"Winlink: radio set to {mode}{' DATA' if data else ''} for the session; "
                        "it goes back afterwards.", "info", ws)
        if not data and hasattr(self.radio, "ssb_from_usb"):
            # QMX: plain USB is its SSB mode, whose audio comes from the mic
            # jack unless set otherwise (0 W from the PC, 2026-10-16).
            try:
                await self.radio.ssb_from_usb(True)
                self._winlink_ssb = True
            except ValueError as e:
                await self._winlink_mode_leave()
                self.notice(f"Winlink not armed: {e}.", "warn", ws)
                return False
        return True

    async def _winlink_mode_leave(self):
        was, self._winlink_mode_was = getattr(self, "_winlink_mode_was", None), None
        ssb, self._winlink_ssb = getattr(self, "_winlink_ssb", False), False
        # Never change the mode under a transmission. But right after our own
        # unkey a poll reply computed before it can still say "transmitting"
        # (~300 ms on the QMX): returning then lost the restore for good
        # (2026-10-23). Wait for the radio to report RX; if it still says TX
        # (keyed at the radio), say so rather than skip it silently.
        end = time.monotonic() + WINLINK_LEAVE_WAIT_S
        while self.radio.state.get("tx") and time.monotonic() < end:
            await asyncio.sleep(0.1)
        if self.radio.state.get("tx"):
            if ssb or was:
                log.warning("winlink: radio still transmitting; mode left as the session set it")
                self.notice("The radio is still transmitting, so it was left in the Winlink "
                            "session's mode; set the mode back when it stops.", "warn")
            return
        if ssb:
            await self.radio.ssb_from_usb(False)
        if not was:
            return
        mode, data = was
        log.info("winlink: back to %s%s", mode, " DATA" if data else "")
        await self.radio.set("mode", mode)
        if "data" in self.radio.caps.get("features", []) or self.radio.caps.get("data_modes"):
            await self.radio.set("data", data)

    def _tune_pending(self):
        """A tune is running, or one is scheduled or about to be decided."""
        return (self.radio.state.get("tuner") == 2
                or any(t is not None and not t.done() for t in (self._tune_task, self._quiet_task))
                or (self._tune_ours_at is not None and not self._tune_seen
                    and time.monotonic() - self._tune_ours_at < TUNE_START_GRACE_S))

    async def winlink_qsy_and_settle(self, hz):
        """Before Pat dials an armed local session: the radio on the session's
        dial frequency and any ATU tune that brings over. None when ready,
        else why not (the caller disarms). Pat's own QSY then finds the radio
        already there: no change, no tune under the modem's first key."""
        s = self.radio.state
        if hz is not None and s.get("connected") and abs((s.get("freq") or 0) - hz) > rigctl_server.LANE_QSY_SLOP_HZ:
            if self.retune_blocked():
                return "the radio is busy (transmitting or tuning); try again in a moment."
            log.info("winlink: radio to the session's %d Hz before Pat dials", hz)
            self.app_set("freq", hz, hold=False)
            await self.radio.set("freq", hz)
            await asyncio.sleep(0.1)           # let the change reach the band watch
        end = time.monotonic() + AUTO_TUNE_SETTLE_S + WINLINK_TUNE_WAIT_S
        told = False
        while self._tune_pending():
            if self.tx_stopped:
                return "transmit is stopped (STOP TX)."
            if time.monotonic() > end:
                return "the ATU tune did not finish; tune by hand, then connect."
            if not told and s.get("tuner") == 2:
                told = True
                log.info("winlink: holding Pat until the ATU tune ends")
                self.notice("Winlink: waiting for the ATU tune to finish before connecting.", "info",
                            self.winlink_owner)
            await asyncio.sleep(0.1)
        if self.tx_stopped:
            return "transmit is stopped (STOP TX)."
        return None

    async def winlink_disarm(self, reason=None):
        if self.winlink_owner is None:
            return
        if self.winlink_lane_modem == "mercury":
            self.mercury_ident.disarmed()        # first: its ID stops, no task of this arm keys again
        self.winlink_owner = None
        self.winlink_qsy_hz = None
        self.winlink_scheme = None
        self.winlink_lane_modem = None
        self.id_ledger.new_generation()          # disarmed: no later key belongs to that session
        log.info("winlink: disarmed%s", f" ({reason})" if reason else "")
        if self._winlink_keying():
            await self.unkey(f"Winlink disarmed{f' ({reason})' if reason else ''}")
        await self._winlink_mode_leave()         # after unkeying, as the codec level
        if self.codec is not None:               # after unkeying: never change level mid-frame
            err = await self.codec.leave("winlink")
            if err:
                self.notice(f"Could not put the codec's audio level back ({err}); "
                            "check it before voice transmit.", "warn")
        self._broadcast(json.dumps({"t": "winlink", "armed": False,
                                    "codec_db": self.codec and self.codec.current,
                                    "id": self.id_ledger.snapshot()}))
        self._codec_broadcast("winlink")
        # The radio stays where the session left it (the operator 2026-10-15): pulling
        # it back to an app's band meant a band change and an ATU tune carrier
        # after every session. The app's next setting seeds the hold again.
        if self.hold:
            log.info("hold: cleared after the Winlink session (was %s)", self.hold)
            self._hold_clear()

    # transmit control

    def retune_blocked(self):
        """True while the radio is (or is about to be) on the air: no
        frequency/mode/band change may reach it then."""
        s = self.radio.state
        return bool(s.get("tx") or self.ptt_owner is not None or s.get("tuner") == 2)

    def winlink_retune_refused(self, k, v=None):
        """True when a browser change of `k` (a RETUNE_KEYS key, or "swap")
        must be refused because a Winlink lane is armed. The session owns the
        dial between its transmissions: a browser band change there moved the
        radio under Pat, and the band watch then fired an ATU tune carrier
        (2026-11-19). Mirrors the rigctl lane's rule (rigctl_server.py,
        LANE_QSY_SLOP_HZ): the only change allowed is "freq" within the slop
        of the session's own frequency. It only ever refuses."""
        if not self.winlink_armed:
            return False
        want = self.winlink_qsy_hz
        if k == "freq" and want is not None and v is not None:
            return abs(int(v) - want) > rigctl_server.LANE_QSY_SLOP_HZ
        return True

    @staticmethod
    def split_hop_ok(rx, tx):
        """F9: an emulated split may only hop within the RX frequency's ham band."""
        band = band_of(tx)
        return band is not None and band == band_of(rx)

    def _radio_split_unsafe(self):
        """The radio's own split is on, on a rig whose VFO B we can't set (G90):
        keying would transmit on whatever stale frequency B holds."""
        caps = self.radio.caps
        return ("vfo_b" not in caps["features"] and "split" in caps["features"]
                and bool(self.radio.state.get("split")))

    async def can_key(self, owner):
        """Why `owner` may not key now (None = it may). Checked BEFORE anything
        moves the dial for a split transmission."""
        s = self.radio.state
        if self.args.no_tx:
            return "Transmit is disabled on this server (--no-tx)."
        if self.tx_stopped:
            return STOP_MSG
        fenced = cutover_fenced(self.cutover_fence_path, None)
        if fenced and self.ptt_owner is not owner:
            # A backend switch found this radio idle and will restart it:
            # nothing new keys until it is done (panel M1 r2 C2).
            return f"Not now: {fenced}."
        if self.ptt_owner not in (None, owner):
            return "Another operator is transmitting."
        if self._winlink_arming is not None:
            return "A Winlink session is being armed (setting mode and level); try again in a moment."
        if s.get("tuner") == 2:
            return "The ATU is tuning; try again in a moment."
        if self.pending_freq is not None:
            return "A frequency change is waiting for the ATU tune to finish."
        if self.ptt_owner is None and s.get("tx"):
            return "The radio is already transmitting (keyed at the radio)."
        why = self.amp_drive_refusal()
        if why:
            return why
        if self._radio_split_unsafe():
            log.warning("PTT refused: the radio's own split is on; turning it off")
            await self.radio.set("split", False)
            return "The radio's split was on (it would transmit on VFO B); turned it off. Key again."
        return None

    # an amplifier behind the radio: its drive cap

    @property
    def amp_cap(self):
        """The 0..255 power level the amp may be driven with, or None (no amp)."""
        return radio_mod.drive_cap(self.radio.caps)

    def _amp_text(self):
        c = self.radio.caps
        return f"the {c.get('amp') or 'amplifier'}'s {c['max_drive_watts']:g} W drive cap"

    def amp_drive_refusal(self):
        """Why nothing may key because the radio's power is over the amp's
        drive cap (None: it may). Where the power is read over CAT, a level
        over the cap (turned up at the radio, or not yet reported: the
        default is half power), or one reported in the last AMP_SETTLE_S,
        refuses the key and lowers it; where it can't be read (a G90), only
        the measured-output trip guards."""
        cap = self.amp_cap
        if cap is None or "power" not in self.radio.caps["levels"]:
            return None
        level = self.radio.state.get("power")
        recent = self._amp_over_at is not None and time.monotonic() - self._amp_over_at < AMP_SETTLE_S
        if level is not None and level <= cap and not recent:
            self._amp_tries = 0
            return None
        log.warning("amp: keying refused at power level %s (cap %d%s)", level, cap,
                    ", just reported over it" if recent else "")
        self._amp_lower(f"keying refused at level {level}")
        if self._amp_tries > AMP_LOWER_TRIES:
            return (f"The radio's power is over {self._amp_text()} and won't come down from here; "
                    "turn it down on the radio.")
        return (f"The radio's power was over {self._amp_text()}; lowering it. "
                "Key again once it reads back.")

    def _amp_lower(self, why):
        """Set the power down to the cap: at most once per AMP_LOWER_EVERY_S,
        and AMP_LOWER_TRIES times before giving up loudly. Only ever lowers."""
        now = time.monotonic()
        if self._amp_lowered_at is not None and now - self._amp_lowered_at < AMP_LOWER_EVERY_S:
            # Too soon: look again when the pace allows, not never (a knob
            # turned up just after a lowering must still come down).
            if self._amp_recheck is None or self._amp_recheck.done():
                self._amp_recheck = asyncio.ensure_future(
                    self._amp_lower_later(self._amp_lowered_at + AMP_LOWER_EVERY_S - now))
            return
        if self._amp_tries >= AMP_LOWER_TRIES:
            if self._amp_tries == AMP_LOWER_TRIES:
                self._amp_tries += 1           # say it once
                log.error("amp: the radio kept its power over %s after %d tries; transmit refused "
                          "until it reads at or under it", self._amp_text(), AMP_LOWER_TRIES)
                self.notice(f"The radio won't take a lower power: over {self._amp_text()}. "
                            "Transmit is refused until it's turned down on the radio.", "error")
            return
        self._amp_lowered_at, self._amp_tries = now, self._amp_tries + 1
        log.warning("amp: %s; setting power to %d (%s)", why, self.amp_cap, self._amp_text())

        async def lower():
            try:
                await self.radio.set("power", self.amp_cap)
            except Exception:                    # noqa: BLE001 (logged; keying stays refused)
                log.exception("amp: lowering the power failed")
        asyncio.ensure_future(lower())

    async def _amp_lower_later(self, delay):
        try:
            await asyncio.sleep(delay)
            level = self.radio.state.get("power")
            if self.radio.state.get("connected") and level is not None and level > self.amp_cap:
                self._amp_lower(f"the radio still reports power level {level}")
        except asyncio.CancelledError:
            pass

    def _amp_watts_over(self):
        """The radio's measured output in watts, if it's over the trip line; else None."""
        watts = rigctl_server.po_frac(self.radio.state.get("po") or 0) * self.radio.caps["max_watts"]
        return watts if watts > self.radio.caps["max_drive_watts"] * AMP_TRIP_RATIO else None

    def _amp_watch(self, diff):
        s, cap = self.radio.state, self.amp_cap
        if diff.get("connected"):
            self._amp_tries, self._amp_lowered_at = 0, None   # a fresh connection: try again
        if "power" in self.radio.caps["levels"] and ("power" in diff or diff.get("connected")):
            level = s.get("power")
            if level is not None and level > cap:
                self._amp_over_at = time.monotonic()
                if s.get("connected"):
                    if self._amp_tries == 0:
                        self.notice(f"The radio's power was over {self._amp_text()}; lowering it.", "warn")
                    self._amp_lower(f"the radio reports power level {level}")
        if s.get("tx") and self._amp_watts_over() is not None and (
                self._amp_trip is None or self._amp_trip.done()):
            self._amp_trip = asyncio.ensure_future(self._amp_trip_after())

    async def _amp_trip_after(self):
        """Unkey if the radio is still keyed and still over the line AMP_TRIP_S
        from now. A state that doesn't change sends no further diff, so this
        looks again itself rather than counting readings."""
        try:
            await asyncio.sleep(AMP_TRIP_S)
            watts = self._amp_watts_over()
            if not self.radio.state.get("tx") or watts is None:
                return
            log.warning("amp: measured %.1f W out of the radio, over %s; unkeying", watts, self._amp_text())
            self.notice(f"Unkeyed: the radio measured {watts:.1f} W, over {self._amp_text()}.", "warn")
            await self.unkey(f"{watts:.1f} W over {self._amp_text()}", force=True)
            if "power" in self.radio.caps["levels"]:
                self._amp_lower("measured over the cap")
        except asyncio.CancelledError:
            pass

    def cutover_key_refusal(self):
        """Why nothing new may key now because a backend switch is running
        (None: it may). Checked at every key admission (can_key, start_tune)
        and again at the page voice's own key-down (tx_audio)."""
        fenced = cutover_fenced(self.cutover_fence_path, None)
        return f"Not now: {fenced}." if fenced else None

    def tune_only_blocked(self):
        """Blocked only because an ATU tune is running (nobody holds PTT)."""
        return self.radio.state.get("tuner") == 2 and self.ptt_owner is None

    def freq_after_tune(self, hz, by=None):
        """Queue an app's frequency change until the running tune ends.
        by: the rigctl session that asked (it sets the hold when applied)."""
        self.pending_freq, self._pending_by = hz, by
        log.info("freq %d requested during an ATU tune; applying when it ends", hz)
        if not (self._pending_task and not self._pending_task.done()):
            self._pending_task = asyncio.ensure_future(self._apply_after_tune())

    async def _apply_after_tune(self):
        deadline = time.monotonic() + PENDING_FREQ_MAX_S
        try:
            while self.retune_blocked():
                if time.monotonic() > deadline or not self.radio.state.get("connected"):
                    log.warning("dropped pending freq %s: the tune never finished", self.pending_freq)
                    self.notice("The ATU tune didn't finish; the frequency change was dropped.", "warn")
                    self.pending_freq = None
                    return
                await asyncio.sleep(0.1)
            hz, self.pending_freq = self.pending_freq, None
            if hz is not None:
                log.info("tune finished; moving to %d", hz)
                self.app_set("freq", hz, by=self._pending_by)
                await self.radio.set("freq", hz)
        except asyncio.CancelledError:
            self.pending_freq = None

    async def key(self, ws, on):
        if on:
            if getattr(ws, "ptt_latched", False):
                # F17: this page's PTT was released by the server (time limit,
                # another operator, the radio) while its button was still
                # held. Its keep-alives are the same message as a key-down,
                # so they must not key again: a key-up comes first.
                return
            why = await self.can_key(ws)
            if why:
                self.notice(why, "warn", ws)
                return
            self.ptt_seen = time.monotonic()
            if self.ptt_owner is None:
                self.ptt_owner, self.ptt_started = ws, self.ptt_seen
                await self.radio.set("tx", True)
        else:
            # Anyone may unkey.
            if getattr(ws, "ptt_latched", False):
                ws.ptt_latched = False      # the button was let go: it may key again
            await self.unkey(by=ws)

    async def _confirm(self, ws, *keys):
        """After a refused change: that page gets the radio's real value, which
        it takes even inside its local-edit window. Before, the page kept
        showing the refused value (review 2026-10-18, Sol, Chromium)."""
        d = {k: self.radio.state.get(k) for k in keys}
        await self._send(ws, json.dumps({"t": "state", "d": d, "confirmed": True}))

    async def start_tune(self):
        """Start an ATU tune on behalf of an app. The watchdog cuts it after
        --tune-timeout; a tune started at the radio is never cut. False:
        refused (STOP TX), nothing was sent to the radio."""
        if self.tx_stopped:
            log.warning("ATU tune refused: transmit is stopped (STOP TX)")
            self.tune_refusal = STOP_MSG
            return False
        fenced = cutover_fenced(self.cutover_fence_path, None)
        if fenced:
            log.warning("ATU tune refused: %s", fenced)
            self.tune_refusal = f"Not now: {fenced}."
            return False
        if self.amp_cap is not None:
            # With an amp in line the radio's ATU matches the amp's input, not
            # the antenna, and its tune carrier (about 10 W on an IC-7300) is
            # not under the drive cap. The amp's own ATU tunes (2026-12-04).
            log.warning("ATU tune refused: %s is in line", self._amp_text())
            self.tune_refusal = (f"Not with the {self.radio.caps.get('amp') or 'amplifier'} in line: "
                                 "tune with the amp's own ATU.")
            return False
        self._tune_ours_at, self._tune_seen = time.monotonic(), False
        await self.radio.set("tuner", 2)
        return True

    async def unkey(self, reason=None, write=True, force=False, by=None, own=False, cause=None):
        """Release the key. write=False: the radio already stopped (unkeyed
        at the radio); only release ownership and restore RX. force: write
        OFF even if nobody holds PTT (a tune we started, F7). by: the client
        whose own key-up this is; any other release of a browser's PTT
        latches that browser off until it lets go (F17). own: this is the
        owner's own key-up (a rigctl client's T 0); every other release of a
        Winlink lane's key is "forced" in the station-ID ledger. cause: why a
        lane key ended, for Mercury's station ID ("keepalive", "disconnect";
        default "normal" for its own T 0, else "forced")."""
        owner = self.ptt_owner
        was = force or owner is not None or self.radio.state["tx"]
        if owner is not None and not own and owner is not by:
            # A release the owner did not ask for (a disarm, the owner gone, a
            # limit): a key-down it queued but the backend has not sent must
            # not reach the radio ahead of this unkey, as STOP TX already does
            # (panel p59d35d3ea8 #2: CI-V keeps transmit frames in order).
            # Only the trailing, unpaired key-down: another client's queued
            # ON/OFF pair is its own completed burst (panel pb34973ec68 F6).
            drop = getattr(self.radio, "drop_pending_keys", None)
            dropped = drop(unpaired_only=True) if drop else 0
            if dropped:
                log.warning("unkey: dropped %d queued key command(s) before they were sent", dropped)
        self.ptt_owner = None
        if isinstance(owner, cw_keyer.CwSender):
            # The radio's keyer sends on its own: stop it before the unkey
            # below, whatever ended this (a limit, STOP TX, another release).
            await self.cw.owner_released(owner, reason)
        if owner is not None and getattr(owner, "lane", None) == "winlink":
            # The one place a lane's transmission ends, whatever ended it (its
            # T 0, a disconnect, the keepalive or time limit, a disarm, the
            # radio): the ledger learns of it exactly once, with how.
            self.id_ledger.ptt_released(time.time(), owner.modem, "normal" if own else "forced")
            if owner.modem == "mercury" and self.mercury_ident is not None:
                self.mercury_ident.released(owner, cause or ("normal" if own else "forced"))
        if (owner is not None and owner is not by
                and isinstance(owner, web.WebSocketResponse) and not owner.closed):
            # Only browsers: they repeat the key-down twice a second while the
            # button is held. rigctl apps send one T 1 per transmission.
            owner.ptt_latched = True
            asyncio.ensure_future(self._send(owner, json.dumps({"t": "ptt_released"})))
        if was and write:
            await self.radio.set("tx", False)
            if reason:
                log.warning("unkeyed: %s", reason)
                self.notice(f"Transmitter released: {reason}", "warn")
        if getattr(self, "_voice_since", None) is not None:
            held, self._voice_since = time.monotonic() - self._voice_since, None
            # Diagnosis (mac-shack, 2026-10-18): taps and silent mics both read
            # as "near 0 W"; this says which.
            log.info("voice: page PTT released after %.1f s, %d kB of microphone audio sent "
                     "(%d kB arrived)%s", held, getattr(self, "voice_bytes", 0) // 1024,
                     getattr(self, "voice_rx_bytes", 0) // 1024, self.voice_summary())
        # After the unkey is queued: nothing changes mid-transmission.
        await self._voice_restore()
        if self.split_restore is not None:
            # Emulated split: back to the RX frequency, queued after the unkey
            # so the radio never retunes while transmitting.
            rx, self.split_restore = self.split_restore, None
            log.info("split: back to RX %d", rx)
            await self.radio.set("freq", rx)

    # STOP TX: the operator's kill switch (2026-11-07)

    @staticmethod
    def _who(ws):
        return str(getattr(getattr(ws, "_req", None), "remote", None) or getattr(ws, "peer", None) or "a page")

    def _stop_broadcast(self):
        self._broadcast(json.dumps({"t": "tx_stop", "stopped": self.tx_stopped}))

    async def tx_stop(self, ws=None, why="STOP TX pressed", shutdown=False):
        """Stop every transmission this server started or could start, and
        refuse every new one until tx_resume. Order: latch (nothing new keys),
        unkey (the carrier ends first), then undo what would key again.
        Each step runs whatever the one before it did.

        shutdown: `ranch-radio stop|restart` holding the radio still while it
        goes down. Latched the same, but not saved: what the file held (the
        operator's STOP TX, or none) is what the next start gets, so a
        routine restart doesn't come back stopped."""
        again = self.tx_stopped is not None
        self.tx_stopped = {"at": time.time(), "by": self._who(ws)}
        log.warning("STOP TX by %s%s", self.tx_stopped["by"], " (again)" if again else "")
        # Before the unkey is queued: a key-down still waiting for the port
        # must not reach the radio after the latch (2026-11-23, bug bash).
        dropped = self.radio.drop_pending_keys()
        if dropped:
            log.warning("STOP TX: dropped %d queued key command(s) before they were sent", dropped)
        for t in (self._tune_task, self._quiet_task, self._first_use_wait, self._pending_task):
            if t and not t.done():
                t.cancel()
        self.pending_freq = None
        tuning = self.radio.state.get("tuner") == 2
        steps = [("unkey", lambda: self.unkey(why, force=True)),
                 # A CW message still in the radio's keyer (or its next part
                 # still to go): stopped even if nobody holds the key.
                 ("CW keyer", lambda: self.cw.stop(why))]
        if tuning:
            # The unkey cuts a tune (as the F7 watchdog does); tuner 1 (ATU
            # on, not tuning) says so too, for a radio that ignores the unkey.
            steps.append(("ATU tune", lambda: self.radio.set("tuner", 1)))
        # Pat is the station's: disarming here ends its session through the
        # lane socket (RemoteLane), and the station's watch sees the latch.
        steps.append(("Winlink lanes", lambda: self.winlink_disarm(why)))
        failed = []
        for name, step in steps:
            try:
                await step()
            except Exception:                  # noqa: BLE001 - every step must get its turn
                log.exception("STOP TX: %s", name)
                failed.append(name)
        self._tune_ours_at = None
        unsaved = ""
        try:
            if not shutdown:
                self.stop_state.save(self.tx_stopped)
                self.stop_on_disk = self.stop_state.path is not None
        except OSError as e:
            log.error("STOP TX: could not save %s: %s", self.stop_state.path, e)
            unsaved = f" It could not be saved ({e.strerror or e}): a restart would clear it."
        self._stop_broadcast()
        self.notice("STOP TX: transmitter released, Winlink stopped and disarmed; nothing keys "
                    "until Resume." + (f" Could not stop: {', '.join(failed)}; check the radio."
                                       if failed else "") + unsaved,
                    "warn" if failed or unsaved else "info")

    async def tx_resume(self, ws=None):
        if self.tx_stopped is None:
            return
        log.warning("STOP TX cleared (Resume) by %s", self._who(ws))
        self.tx_stopped = None
        unsaved = ""
        try:
            self.stop_state.save(None)
            self.stop_on_disk = False
        except OSError as e:    # the safe way round: a restart comes back stopped
            log.error("Resume: could not save %s: %s", self.stop_state.path, e)
            unsaved = f" It could not be saved ({e.strerror or e}): after a restart STOP TX is on again."
        self._stop_broadcast()
        self.notice("Transmit resumed. Nothing was re-armed: start Winlink again from its panel." + unsaved,
                    "warn" if unsaved else "info")

    async def _tune_watch(self):
        """F7: a tune we started that runs past --tune-timeout is cut."""
        if self._tune_ours_at is None:
            return
        now, tuning = time.monotonic(), self.radio.state.get("tuner") == 2
        if tuning:
            self._tune_seen = True
            limit = self.args.tune_timeout
            if now - self._tune_ours_at > limit:
                self._tune_ours_at = None
                await self.unkey(f"ATU tune still running after {limit:g}s", force=True)
        elif self._tune_seen or now - self._tune_ours_at > TUNE_START_GRACE_S:
            # Ours ended (or never started): a later tune at the radio isn't ours.
            self._tune_ours_at = None

    async def safety_loop(self):
        while True:
            await asyncio.sleep(0.25)
            await self._tune_watch()
            if self.ptt_owner is None or self.ptt_owner is getattr(self, "_voice_preparing", None):
                continue                      # preparing: not keyed; bounded by VOICE_PREP_S
            now = time.monotonic()
            keepalive = getattr(self.ptt_owner, "keepalive_s", PTT_KEEPALIVE_S)
            cap = getattr(self.ptt_owner, "max_key_s", None)
            if now - self.ptt_seen > keepalive:
                await self.unkey(getattr(self.ptt_owner, "lost_msg",
                                         "lost contact with the operator's browser"), cause="keepalive")
            elif cap is not None and now - self.ptt_started > cap:
                # Mercury's lane: one key lasts at most this long from key-down,
                # whatever the client says meanwhile (panel pb34973ec68 F1: a
                # get_ptt poll refreshed the keepalive and the key ran on).
                await self.unkey(f"{getattr(self.ptt_owner, 'peer', 'the modem')}'s key reached its "
                                 f"{cap:g} s limit", cause="cap")
            elif now - self.ptt_started > self.args.tx_timeout:
                await self.unkey(f"{self.args.tx_timeout}s transmit time limit")

    # client handling

    async def handle(self, ws):
        self.clients.add(ws)
        await ws.send_str(json.dumps({"t": "hello", "state": self.radio.state,
                                      "config": self.config(),
                                      "rigctl_clients": self.rigctl_clients,
                                      # PTT reserved or held (a page's voice key may be
                                      # preparing, not yet keyed): busy for a restart (M1 r3 R2)
                                      "ptt_held": self.ptt_owner is not None,
                                      # the lane's state: the station's RemoteLane and its
                                      # RadioWatch read it (modems: which may arm here)
                                      "winlink": {"armed": self.winlink_armed,
                                                  "codec_db": self.codec and self.codec.current,
                                                  "id": self.id_ledger.snapshot(),
                                                  "modem": self.modem.snapshot(),
                                                  "modems": list(self.hf_modems),
                                                  **({"vara_backend": "mercury"} if self.mercury else {})},
                                      "mesh": self.addons.own_snapshot("mesh") if self.addons else None,
                                      "addons": self.addons.snapshot() if self.addons else {},
                                      "cw": self.cw.snapshot(),
                                      "role": getattr(ws, "rr_role", "operator")}))
        self._hold_broadcast(ws)
        watch = asyncio.ensure_future(self._session_watch(ws)) if getattr(ws, "rr_expiry", None) else None
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    m = json.loads(msg.data)
                    if self._addon_message(m):
                        # A long add-on job (an OpenGD77 codeplug read/write) must
                        # not stop this loop: aiohttp reads the heartbeat's pong
                        # here, and closed the socket after ~7.5 s (review
                        # 2026-10-18, Sol). One chain per page keeps their order.
                        if not await self._readonly_refused(ws, m):
                            self._chain(ws, m)
                    elif not await self._readonly_refused(ws, m):
                        await self._command(ws, m)
                except (ValueError, KeyError, TypeError) as e:
                    self.notice(f"Rejected: {e}", "warn", ws)
        finally:
            if watch is not None:
                watch.cancel()
            self.clients.discard(ws)
            if self.ptt_owner is ws:
                await self.unkey("operator disconnected")
            await self.cw.page_closed(ws)
            if self.winlink_owner is ws:
                await self.winlink_disarm("operator's page closed")
            if self.js8_codec_owner is ws:
                await self.js8_codec_release("the JS8 bridge's socket closed")

    # A read-only page (auth readonly-lan, no operator session) may send only
    # these: STOP TX always works, whoever presses it (review plan PR 4).
    READONLY_OK = frozenset({"tx_stop", "cw_abort", "ping", "page_log", "codec_get"})

    async def _readonly_refused(self, ws, m):
        """True when ws is read-only and m is not allowed: refused, said, and a
        set echoed back so the page shows the radio's real value."""
        if getattr(ws, "rr_expiry", None) and time.time() >= ws.rr_expiry:
            ws.rr_role = "readonly"                     # the session ended while the page stayed open
        if getattr(ws, "rr_role", "operator") != "readonly":
            return False
        t = m.get("t") if isinstance(m, dict) else None
        if t in self.READONLY_OK:
            return False
        log.info("refused %r from a read-only page %s", t, self._who(ws))
        self.notice("Read-only: unlock to operate (only STOP TX works here).", "warn", ws)
        if t == "set" and isinstance(m.get("k"), str):
            await self._confirm(ws, m["k"])
        return True

    async def _session_watch(self, ws):
        """At the operator session's end, a page still open becomes read-only,
        and lets go of what it held: its PTT unkeys, its Winlink lane disarms."""
        await asyncio.sleep(max(0, ws.rr_expiry - time.time()))
        ws.rr_role = "readonly"
        if self.ptt_owner is ws:
            await self.unkey("operator session ended")
        if self.winlink_owner is ws:
            await self.winlink_disarm("operator session ended")
        self.notice("Your operator session ended: read-only until you unlock again.", "warn", ws)

    def _addon_message(self, m):
        t = m.get("t") if isinstance(m, dict) else None
        return bool(self.addons) and (t == "addon" or bool(t and self.addons.route(t)))

    def _chain(self, ws, m):
        """Run an add-on command after this page's previous one, off the receive loop."""
        prev = getattr(ws, "addon_chain", None)

        async def run():
            if prev is not None:
                try:
                    await prev
                except Exception:              # noqa: BLE001 (logged where it happened)
                    pass
            try:
                await self._command(ws, m)
            except (ValueError, KeyError, TypeError) as e:
                self.notice(f"Rejected: {e}", "warn", ws)
            except Exception:                  # noqa: BLE001
                log.exception("add-on command %s failed", m.get("t"))
                self.notice("The add-on command failed; see the server log.", "warn", ws)
        ws.addon_chain = asyncio.ensure_future(run())

    async def _command(self, ws, m):
        t = m["t"]
        if not isinstance(t, str):     # a non-string type closed the page's socket (2026-11-19)
            raise TypeError("the message type must be a string")
        if t == "set":
            k = m["k"]
            v = self.radio.validate(k, m["v"])     # every check below sees the real value
            if k == "tx":
                # mic: the page sends audio (absent from older pages: assume so)
                await self.voice_key(ws, v, mic=m.get("mic", True) is not False)
            elif k in RETUNE_KEYS and self.retune_blocked():
                log.warning("refused browser %s=%r: transmitting", k, v)
                self.notice(f"Not while transmitting: {k} unchanged.", "warn", ws)
                await self._confirm(ws, k)
            elif k in RETUNE_KEYS and self.winlink_retune_refused(k, v):
                # Refused before app_set/radio.set: the dial never moves, so
                # neither _tune_on_app_freq nor the band watch can start an
                # ATU tune from it (2026-11-19).
                log.warning("refused browser %s=%r: Winlink session armed", k, v)
                self.notice(f"Not while a Winlink session is armed: {k} unchanged.", "warn", ws)
                await self._confirm(ws, k)
            elif k == "tuner" and v == 2 and self.args.no_tx:
                self.notice("Tuning transmits; disabled by --no-tx.", "warn", ws)
                await self._confirm(ws, k)
            elif k == "split" and v and "vfo_b" not in self.radio.caps["features"]:
                # No CAT access to VFO B (G90): the radio's own split would
                # transmit on whatever stale frequency B holds. JTDX/WSJT-X
                # split is emulated in the rigctl listener instead.
                log.warning("refused split on: this rig's VFO B is not reachable over CAT")
                self.notice("Split here would transmit on an unknown VFO B. "
                            "Use the app's Split=Rig; it is emulated safely.", "warn", ws)
                await self._confirm(ws, k)
            elif k in LEVEL_KEYS and k not in self.radio.caps["levels"]:
                log.warning("refused %s set: not a CAT level on this rig", k)
                self.notice(f"{k} is set on the radio itself, not here.", "warn", ws)
                await self._confirm(ws, k)
            elif k == "tuner" and v == 2:
                if not await self.start_tune():
                    self.notice(getattr(self, "tune_refusal", None) or STOP_MSG, "warn", ws)
                    await self._confirm(ws, k)
            else:
                if k == "power" and self.amp_cap is not None and v < _as_int(m["v"]):
                    self.notice(f"Power stops at {self._amp_text()}.", "warn", ws)
                self.app_set(k, v)
                await self.radio.set(k, v)
        elif t == "tx_stop":
            await self.tx_stop(ws, shutdown=m.get("shutdown") is True)
        elif t == "cw_send":
            wpm = m.get("wpm")
            await self.cw.send(ws, str(m.get("text") or ""), wpm if wpm is not None else 20, watts=m.get("watts"))
        elif t == "cw_abort":
            await self.cw.stop("Stop pressed")
        elif t == "tx_resume":
            await self.tx_resume(ws)
        elif t == "hold_release":
            self.release_hold(ws)
        elif t == "sim_panel" and self.args.sim:
            # Test hook (simulator only): a change made at the radio's front
            # panel, bypassing every app path.
            self.radio._update(**m["d"])
        elif t == "winlink_arm":
            # From a page (manual arm), or from the station page's Pat
            # (station.py) for a session: freq sets the codec's band, qsy is
            # the one frequency Pat may set on the lane while armed.
            freq, qsy = m.get("freq"), m.get("qsy")
            freq = int(freq) if freq is not None else None
            # scheme: the session's modem (station.py's RemoteLane sends it
            # from PR B on); absent, ARDOP, as before.
            scheme = str(m.get("scheme") or "ardop")
            ok = await self.winlink_arm(ws, bool(m["v"]), freq, scheme, int(qsy) if qsy is not None else None)
            if m["v"] and ok is not False and self.winlink_owner is ws:
                self.winlink_qsy_hz = int(qsy) if qsy is not None else None
        elif t == "winlink_end":
            # A session run by another process's Pat ended: hold the lane for
            # ardopcf's end-of-session ID here, where PTT and the ledger are,
            # then disarm. Only the session's owner may end it.
            if self.winlink_owner is ws:
                asyncio.ensure_future(self._winlink_end(ws, float(m["started"]), bool(m.get("ok")),
                                                        m.get("reason")))
        elif t in ("winlink_connect", "winlink_stop", "winlink_prompt", "winlink_listen", "winlink_listen_stop"):
            self.notice("Winlink sessions are the station's: use the station page.", "warn", ws)
        elif t.startswith("mesh_") and not (self.addons and self.addons.route(t)):
            self.notice("Mesh is not enabled on this server.", "warn", ws)
        elif self.addons and self.addons.route(t):     # an add-on's own page (Mesh)
            await self.addons.command(ws, m)
        elif t == "addon":
            if self.addons is None:
                self.notice("No add-ons on this server.", "warn", ws)
            else:
                await self.addons.command(ws, m)
        elif t == "js8_codec":
            if not isinstance(m.get("on"), bool):
                raise ValueError("js8_codec: on must be true or false")
            await self.js8_codec(ws, m["on"])
        elif t in ("codec_get", "codec_step", "codec_save"):
            await self.codec_command(ws, m)
        elif t in ("modules", "modules_check", "module_plan", "module_apply"):
            self.notice("Modules are the station's: use the station page.", "warn", ws)
        elif t == "page_log":
            # Diagnosis from a page (the LAN is trusted; capped, one line).
            peer = getattr(getattr(ws, "_req", None), "remote", None) or "page"
            log.info("page %s: %s", peer, str(m.get("msg", ""))[:300].replace("\n", " "))
        elif t == "swap":
            if self.retune_blocked():
                # F18: exchanging A and B moves the transmitter to B's frequency.
                log.warning("refused browser VFO swap: transmitting")
                self.notice("Not while transmitting: VFOs not swapped.", "warn", ws)
                await self._confirm(ws, "freq", "freq_b")
            elif self.winlink_retune_refused("swap"):
                # A swap moves the dial to B's frequency under the session (2026-11-19).
                log.warning("refused browser VFO swap: Winlink session armed")
                self.notice("Not while a Winlink session is armed: VFOs not swapped.", "warn", ws)
                await self._confirm(ws, "freq", "freq_b")
            else:
                await self.radio.swap_vfo()
        elif t == "power":
            await self.radio.power(bool(m["v"]))
        elif t == "ping":
            await ws.send_str(json.dumps({"t": "pong", "ts": m.get("ts")}))


# --- HTTP ------------------------------------------------------------------

def make_app(station, args, rigctl_sock=None, rigctl_adopted=()):
    # A page from elsewhere, open in a browser on the LAN, must not reach the
    # radio (PTT, codec Save, add-ons): unknown Host names and cross-site
    # Origins are refused, as on the station (modules plan M0, 2026-10-21).
    auth = webguard.AuthPolicy.from_config(getattr(args, "auth_mode", None), getattr(args, "auth_token_file", None))
    app = web.Application(middlewares=[webguard.cross_site_guard(webguard.allowed_names(args), log),
                                       webguard.auth_guard(auth)])
    webguard.add_security_headers(app)
    webguard.add_auth_routes(app, auth)
    app["auth"] = auth

    def take_role(ws, request):
        ws.rr_role = request.get("rr_role", "operator")
        exp = auth.session_expiry(request)
        ws.rr_expiry = exp if exp else None

    def authorised(request):
        return not args.token or secrets.compare_digest(
            request.query.get("token", ""), args.token)

    async def index(request):
        return web.FileResponse(HERE / "static" / "index.html",
                                headers={"Cache-Control": "no-cache"})

    sockets = set()   # open browser WebSockets, closed first at shutdown (F10)

    async def ws_control(request):
        ws = web.WebSocketResponse(heartbeat=5, max_msg_size=1 << 16)
        await ws.prepare(request)
        if not authorised(request):
            await ws.close(code=4401, message=b"token required")
            return ws
        take_role(ws, request)
        sockets.add(ws)
        try:
            await station.handle(ws)
        finally:
            sockets.discard(ws)
        return ws

    async def ws_audio(request):
        ws = web.WebSocketResponse(heartbeat=5, max_msg_size=1 << 16)
        await ws.prepare(request)
        if not authorised(request):
            await ws.close(code=4401, message=b"token required")
            return ws
        take_role(ws, request)
        q = station.audio.subscribe()
        sockets.add(ws)

        async def pump_out():
            while True:
                await ws.send_bytes(await q.get())

        sender = asyncio.create_task(pump_out())
        try:
            async for msg in ws:
                # Microphone audio: only forwarded while this client holds PTT.
                if msg.type == WSMsgType.BINARY and ws.rr_role == "readonly":
                    continue                    # a read-only page listens; its microphone never reaches the radio
                if msg.type == WSMsgType.BINARY:
                    station.voice_rx_bytes = getattr(station, "voice_rx_bytes", 0) + len(msg.data)
                    station.voice_audio(msg.data)
                if (msg.type == WSMsgType.BINARY and station.ptt_owner is not None
                        and station.radio.state["tx"]):
                    station.voice_bytes = getattr(station, "voice_bytes", 0) + len(msg.data)
                    await station.audio.play(msg.data)
        finally:
            sockets.discard(ws)
            sender.cancel()
            station.audio.unsubscribe(q)
        return ws

    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_control)

    def health():
        st = station.radio.state
        facts = {"rig_connected": bool(st.get("connected")), "tx": bool(st.get("tx")),
                 "tx_stopped": station.tx_stopped is not None, "winlink_armed": bool(station.winlink_armed),
                 "rigctl_clients": int(station.rigctl_clients or 0)}
        for k in ("reopens", "collisions"):   # CI-V: port reopens for silence, collisions seen
            if isinstance(getattr(station.radio, k, None), int):
                facts[f"civ_{k}"] = getattr(station.radio, k)
        return facts, ([] if facts["rig_connected"] else ["rig not connected"])
    app.router.add_get("/healthz", webguard.healthz("radio", health, authorised))
    if station.addons is not None:
        station.addons.add_routes(app, authorised)      # Winlink's mailbox under /winlink/api/
    if station.audio is not None:
        app.router.add_get("/audio", ws_audio)
    app.router.add_static("/static", HERE / "static")

    @web.middleware
    async def no_cache(request, handler):
        resp = await handler(request)
        if request.path.startswith("/static"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp
    app.middlewares.append(no_cache)

    async def on_startup(app):
        await station.radio.start()
        app["safety"] = asyncio.create_task(station.safety_loop())
        app["logcap"] = logcap.start()              # the launchd console log stays bounded
        app["rigctl"] = None
        if args.rigctl_port:
            try:
                app["rigctl"] = await rigctl_server.serve(
                    station, args.rigctl_host, args.rigctl_port, sock=rigctl_sock,
                    adopted=rigctl_adopted)
            except OSError as e:   # e.g. a real rigctld already owns the port
                log.warning("rigctl listener not started on %s:%d: %s",
                            args.rigctl_host, args.rigctl_port, e)
        if station.codec is not None:
            await station.codec.refresh()
        if station.addons is not None:
            await station.addons.start()
        app["ardop_log"] = None
        if getattr(args, "winlink_ardop_log", None):
            app["ardop_log"] = station_id.ArdopLogTail(args.winlink_ardop_log, station.id_ledger,
                                                         modem=station.modem)
            app["ardop_log"].start()
            log.info("station ID: following ardopcf's log in %s", args.winlink_ardop_log)
        app["winlink_rigctl"] = None
        if args.winlink_rigctl_port:
            # Pat's private lane: this machine only, whatever --rigctl-host says.
            app["winlink_rigctl"] = await rigctl_server.serve(
                station, "127.0.0.1", args.winlink_rigctl_port, lane="winlink", modem="ardop")
        app["winlink_vara_rigctl"] = app["vara_log"] = app["winlink_mercury_rigctl"] = None
        if station.mercury:
            # Mercury HF's own lane (its -P hamlib -R 2 -A 127.0.0.1:PORT): keys
            # only while a Mercury session is armed, behind the station ID's
            # fence and 10-minute gate (mercury_id.py).
            app["winlink_mercury_rigctl"] = await rigctl_server.serve(
                station, "127.0.0.1", args.winlink_mercury_rigctl_port, lane="winlink", modem="mercury")
            log.info("station ID: this server sends Mercury HF's CW ID for %s", station.mercury_ident.call)
        elif getattr(args, "winlink_mercury_rigctl_port", 0) or getattr(args, "winlink_mercury_call", None):
            log.warning("Mercury HF is off: it needs --winlink-vara-modem mercury, "
                        "--winlink-mercury-rigctl-port, --winlink-mercury-call and --winlink-rigctl-port")
        if station.xara_lane:
            # xara's own lane (its --ptt rigctld:127.0.0.1:PORT): keys only
            # while a VARA HF session is armed. Without VARA set up here it
            # does not listen, so a leftover xara can't key at all.
            app["winlink_vara_rigctl"] = await rigctl_server.serve(
                station, "127.0.0.1", args.winlink_vara_rigctl_port, lane="winlink", modem="varahf")
            app["vara_log"] = station.vara_tail = station_id.VaraLogTail(args.winlink_vara_log, station.id_ledger,
                                                                                 modem=station.modem)
            station.vara_tail.start()
            log.info("station ID: following xara's log %s", args.winlink_vara_log)
            if args.winlink_vara_label:
                app["xara_restart"] = asyncio.create_task(restart_xara(args.winlink_vara_label))
        elif getattr(args, "winlink_vara_log", None) or getattr(args, "winlink_vara_rigctl_port", 0):
            log.warning("VARA HF is off: it needs --winlink-vara-log, --winlink-vara-rigctl-port and "
                        "--winlink-rigctl-port together")

    async def on_shutdown(app):
        if app.get("xara_restart") and not app["xara_restart"].done():
            app["xara_restart"].cancel()
        # F10: close every client before the web server waits on them (an open
        # browser WebSocket held a restart ~7 s). Each close releases that
        # client's PTT through Station.unkey; apps see an orderly EOF/close.
        if station.addons is not None:
            await station.addons.stop()       # Winlink: ends a session first, then Pat
        if app.get("rigctl"):
            await rigctl_server.shutdown(app["rigctl"])
        if app.get("winlink_rigctl"):
            await rigctl_server.shutdown(app["winlink_rigctl"])
        if app.get("winlink_vara_rigctl"):
            await rigctl_server.shutdown(app["winlink_vara_rigctl"])
        if app.get("winlink_mercury_rigctl"):
            await rigctl_server.shutdown(app["winlink_mercury_rigctl"])
        closes = [ws.close(code=WSCloseCode.GOING_AWAY, message=b"server restarting")
                  for ws in list(sockets) if not ws.closed]
        if closes:
            await asyncio.wait([asyncio.ensure_future(c) for c in closes], timeout=1.0)

    async def on_cleanup(app):
        if app.get("ardop_log"):
            app["ardop_log"].stop()
        if app.get("vara_log"):
            app["vara_log"].stop()
        if app.get("rigctl"):
            app["rigctl"].close()
        if app.get("winlink_rigctl"):
            app["winlink_rigctl"].close()
        if app.get("winlink_vara_rigctl"):
            app["winlink_vara_rigctl"].close()
        if app.get("winlink_mercury_rigctl"):
            app["winlink_mercury_rigctl"].close()
        app["safety"].cancel()
        app["logcap"].cancel()
        # Release only a transmission an app or browser started here; the
        # radio driver's stop() also unkeys anything it keyed. A transmission
        # made at the radio (front panel, mic) is never cut (2026-10-13).
        if station.ptt_owner is not None or station.split_restore is not None:
            await station.unkey()
        if station.codec is not None:
            await station.codec.leave()       # after unkeying; no-op unless a use still holds it
        await station.radio.stop()
        if station.audio:
            await station.audio.stop()

    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    app.on_cleanup.append(on_cleanup)
    return app


def systemd_rigctl_socket():
    """(listening socket, [(name, connection)]) handed to us by systemd.

    The listening socket is the one g90-remote.socket holds across restarts,
    so an app reconnecting mid-restart waits in the backlog (F10b). The
    connections are rigctl sessions a previous run put in the fd store
    (FDNAME rigctl-*), adopted so the app never sees a disconnect (F10c).
    Returns (None, []) when not started by systemd."""
    if os.environ.get("LISTEN_PID") != str(os.getpid()):
        return None, []
    try:
        n = int(os.environ.get("LISTEN_FDS", "0"))
    except ValueError:
        return None, []
    names = os.environ.get("LISTEN_FDNAMES", "").split(":")
    for var in ("LISTEN_PID", "LISTEN_FDS", "LISTEN_FDNAMES"):
        os.environ.pop(var, None)          # not for our children
    listen, adopted = None, []
    for i in range(n):
        fd = 3 + i                         # SD_LISTEN_FDS_START
        name = names[i] if i < len(names) else ""
        try:
            sock = socket.socket(fileno=fd)
        except OSError:
            continue
        if sock.type != socket.SOCK_STREAM:
            log.warning("inherited fd %d (%s) is not a stream socket; ignoring it", fd, name)
            sock.detach()
            continue
        sock.setblocking(False)
        try:
            sock.getpeername()             # a connection has a peer; a listener doesn't
            listening = False
        except OSError:
            listening = True
        if listening:
            if listen is None:
                listen = sock
            else:
                sock.close()
        elif name.startswith("rigctl-"):
            adopted.append((name, sock))
        else:
            log.warning("inherited fd %d (%s) not recognised; closing it", fd, name)
            sock.close()
    return listen, adopted


def _host_names():
    names = {"localhost"}
    for n in (socket.gethostname(), socket.getfqdn()):
        base = n.split(".")[0]
        names |= {n, base, f"{base}.local"}
    return sorted(names)


def _is_ip(s):
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def _host_ips():
    ips = {"127.0.0.1"}
    try:  # the LAN address: no packet is sent for a UDP connect
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("192.0.2.1", 9))
            ips.add(sk.getsockname()[0])
    except OSError:
        pass
    return sorted(ips)


def tls_context(certdir, extra_names=()):
    certdir.mkdir(exist_ok=True)
    cert, key = certdir / "cert.pem", certdir / "key.pem"
    if not cert.exists():
        log.info("generating a self-signed certificate in %s", certdir)
        # Browsers ignore the CN; the names clients use must be in subjectAltName.
        # --tls-name takes names or IP addresses; auto-detection finds only the
        # default-route address, which is a VPN's when one is up.
        extra_ips = {n for n in extra_names if _is_ip(n)}
        names = sorted({*_host_names(), *(set(extra_names) - extra_ips)})
        san = ",".join([*(f"DNS:{n}" for n in names),
                        *(f"IP:{i}" for i in sorted({*_host_ips(), *extra_ips}))])
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-days", "3650",
                        "-subj", f"/CN=Radio Remote {socket.gethostname().split('.')[0]}",
                        "-addext", f"subjectAltName={san}",
                        "-addext", "extendedKeyUsage=serverAuth",
                        # Not a CA: trusting it on a client (Brave install,
                        # macos/install-webapp.sh) can then only vouch for
                        # these names, never mint certificates for other sites.
                        "-addext", "basicConstraints=critical,CA:FALSE",
                        "-addext", "keyUsage=critical,digitalSignature,keyEncipherment",
                        "-keyout", str(key), "-out", str(cert)],
                       check=True, capture_output=True)
        os.chmod(key, 0o600)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(cert, key)
    return ctx


XARA_RESTART_TIMEOUT_S = 15


def xara_restart_argv(label):
    """The service manager's restart of xara's agent: launchd on macOS,
    systemd --user on Linux."""
    if sys.platform == "darwin":
        return ["launchctl", "kickstart", "-k", f"gui/{os.getuid()}/{label}"]
    return ["systemctl", "--user", "restart", label]


async def restart_xara(label):
    """xara keeps one rigctld connection to its lane open across sessions and
    does not reconnect when it breaks: after this server (re)starts, its first
    key fails, xara exits, and that VARA call is lost. Restarting xara once
    the lane listens again means its next key opens a fresh connection.
    Nothing is armed this early, so no session is cut."""
    argv = xara_restart_argv(label)
    try:
        p = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except OSError as e:
        log.warning("VARA HF: could not restart xara (%s): %s; its first call may fail", label, e)
        return
    try:
        out, _ = await asyncio.wait_for(p.communicate(), XARA_RESTART_TIMEOUT_S)
    except TimeoutError:
        p.kill()
        await p.wait()
        log.warning("VARA HF: restarting xara (%s) took over %d s; its first call may fail",
                    label, XARA_RESTART_TIMEOUT_S)
        return
    if p.returncode:
        log.warning("VARA HF: restarting xara (%s) failed (rc %d): %s; its first call may fail",
                    label, p.returncode, out.decode(errors="replace").strip()[-200:])
    else:
        log.info("VARA HF: restarted xara (%s) so its PTT reconnects to this lane", label)


def _as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return -1


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--rig", default="ic7300", help="radio profile (see --list-rigs)")
    p.add_argument("--list-rigs", action="store_true", help="show supported radios and exit")
    p.add_argument("--sim", action="store_true", help="simulate the chosen rig instead of opening it")
    p.add_argument("--port", default="/dev/ttyUSB0", help="serial port of the radio")
    p.add_argument("--baud", type=int, help="serial speed (default: the rig profile's)")
    p.add_argument("--civ-addr", type=lambda s: int(s, 16),
                   help="CI-V address in hex (default: the rig profile's)")
    p.add_argument("--max-watts", type=int, help="override the rig's maximum power for the UI")
    p.add_argument("--amp", metavar="NAME", help="an amplifier this radio drives (e.g. XPA125B): "
                   "names it on the page; needs --max-drive-watts")
    p.add_argument("--max-drive-watts", type=float,
                   help="the most power the radio may put out into the amplifier (every power set stops "
                        "here; keying refuses above it; a keyed radio measured over it is unkeyed)")
    p.add_argument("--hamlib-model", type=int, help="Hamlib model number (rigctl -l) for --rig hamlib")
    p.add_argument("--rigctld", metavar="HOST:PORT", help="use an already-running rigctld")
    p.add_argument("--audio-device", default=DEFAULT_DEVICE,
                   help="the radio's USB audio codec (ALSA device on Linux, device name on macOS)")
    p.add_argument("--no-audio", action="store_true")
    p.add_argument("--host", default=os.environ.get("RANCH_RADIO_DEFAULT_HOST") or "0.0.0.0")
    p.add_argument("--listen", type=int, default=7300, help="HTTP port (default 7300)")
    p.add_argument("--https", action="store_true",
                   help="serve over TLS with a self-signed cert (browsers only allow the mic on https)")
    p.add_argument("--tls-name", action="append", default=[],
                   help="extra hostname for the --https certificate (repeatable)")
    p.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                   help="another host name this page may be opened by (IPs, single-label and "
                        ".local-style names are always allowed)")
    p.add_argument("--token", default=os.environ.get("IC7300_TOKEN"),
                   help="require ?token=... to connect (or set IC7300_TOKEN)")
    p.add_argument("--no-tx", action="store_true", help="receive-only: refuse to key the radio")
    p.add_argument("--auto-tune", action="store_true",
                   help="tune the ATU once per band after a band change (needs transmit allowed; it transmits)")
    p.add_argument("--auth-mode", choices=webguard.AUTH_MODES, default="open",
                   help="open (any LAN page operates) or readonly-lan (watch and STOP TX without the operator's session)")
    p.add_argument("--auth-token-file", help="the operator token, in a file only you can read (readonly-lan)")
    p.add_argument("--rigctl-port", type=int, default=4532,
                   help="rigctld-compatible port for JTDX/WSJT-X/fldigi (Hamlib NET rigctl); 0 = off")
    p.add_argument("--rigctl-trace", action="store_true",
                   help="log every rigctl command and reply (diagnosing an app's Hamlib errors)")
    p.add_argument("--rigctl-host", default="127.0.0.1",
                   help="address for the rigctl listener (default: this machine only)")
    p.add_argument("--winlink-rigctl-port", type=int, default=0,
                   help="rigctl port for Pat (Winlink) on 127.0.0.1; it may key only while a "
                        "Winlink session is armed (by the station for a session, or from the page). 0 = off")
    p.add_argument("--winlink-ardop-log", metavar="DIR",
                   help="ardopcf's log directory (its --logdir), read only: tells which station "
                        "IDs went on air through the lane and whether one is owed; a session "
                        "that transmitted stays armed (bounded) until ardopcf's ID is out")
    p.add_argument("--winlink-vara-log", metavar="FILE",
                   help="VARA HF over xara is set up on this host; this is xara's --log, read only: "
                        "which of xara's CW IDs went on air through its lane. Needs "
                        "--winlink-vara-rigctl-port (and --winlink-rigctl-port for Pat's QSY)")
    p.add_argument("--winlink-vara-rigctl-port", type=int, default=0,
                   help="rigctl port for xara's --ptt on 127.0.0.1; it may key only while a VARA HF "
                        "session is armed. 0 = off")
    p.add_argument("--winlink-vara-label", metavar="LABEL",
                   help="xara's service (launchd label on macOS, systemd --user unit on Linux), restarted "
                        "once xara's lane listens: xara does not reconnect a PTT connection this server's "
                        "restart broke, so without it the first VARA call after a restart fails")
    p.add_argument("--winlink-vara-port", type=int, default=8300,
                   help="xara's command port (data = +1), which Pat's varahf.addr must name on this "
                        "machine before a VARA session is let through (default 8300)")
    p.add_argument("--winlink-vara-modem", choices=("xara", "mercury"), default="xara",
                   help="the modem behind Pat's varahf: xara (default) or Mercury HF (plan "
                        "winlink-mercury); a Mercury session keys only through "
                        "--winlink-mercury-rigctl-port and xara's lane refuses it")
    p.add_argument("--winlink-mercury-rigctl-port", type=int, default=0,
                   help="rigctl port for Mercury HF's -A on 127.0.0.1; it may key only while a Mercury "
                        "session is armed, behind this server's own station ID. 0 = off")
    p.add_argument("--winlink-mercury-call", type=mercury_call, metavar="CALL",
                   help="the callsign this server sends as Mercury HF's CW ID (Mercury sends none)")
    p.add_argument("--winlink-mercury-port", type=int, default=8340,
                   help="Mercury HF's TNC control port (-p; data = +1): before every Mercury arm its "
                        "listeners must be on 127.0.0.1 at exactly these ports (default 8340)")
    p.add_argument("--winlink-mercury-broadcast-port", type=int, default=8342,
                   help="Mercury HF's broadcast port (-b), checked with the others (default 8342)")
    p.add_argument("--winlink-mercury-test-listeners", metavar="FILE", help=argparse.SUPPRESS)
    p.add_argument("--winlink-mercury-test-gate-s", type=float, help=argparse.SUPPRESS)
    p.add_argument("--winlink-mercury-test-bound-s", type=float, help=argparse.SUPPRESS)
    p.add_argument("--winlink-mode", type=winlink_mode, metavar="MODE[+DATA]",
                   help="mode for a Winlink session, set on arming and put back on disarm "
                        "(QMX: USB; its DiGi mode, USB+DATA, can't send ARDOP)")
    p.add_argument("--winlink-codec-db", type=codec_levels, metavar="DB|TABLE",
                   help="codec output level (dB) while a Winlink session is armed: one number "
                        "(-38) or a per-band table for the session's band, "
                        "'default=-38,80m=-38,40m=-44,20m=-50' (unlisted bands: default). The previous "
                        "level is restored on disarm. Unset = codec left alone")
    p.add_argument("--winlink-codec-mixer", metavar="NAME",
                   help="mixer for --winlink-codec-db: ALSA CARD:CONTROL on Linux (default: the "
                        "--audio-device card, control PCM), CoreAudio device name on macOS "
                        "(default --audio-device); with --sim and none, a simulated level")
    p.add_argument("--voice-codec-db", type=codec_levels, metavar="DB|TABLE",
                   help="codec output level (dB) while this page's own PTT transmits voice, same "
                        "form as --winlink-codec-db (same mixer); restored on unkey. Apps keying "
                        "over rigctl never move it. Unset = voice leaves the codec alone")
    p.add_argument("--js8-codec-db", type=codec_levels, metavar="DB|TABLE",
                   help="codec output level (dB) while the station's JS8 bridge holds an arm "
                        "(jf8call has no level of its own), same form as --winlink-codec-db (same "
                        "mixer); follows the band, restored on disarm. Unset = JS8 leaves the codec alone")
    p.add_argument("--codec-max-db", type=float, metavar="DB",
                   help="highest level the page may step the codec to (default 0 dB, the codec's "
                        "top): a radio that overdrives below 0 dB gets a ceiling")
    p.add_argument("--codec-min-db", type=float, metavar="DB",
                   help="lowest level the page may step the codec to (e.g. -36 when the mixer's "
                        "next step down is mute)")
    p.add_argument("--codec-save", metavar="HOST:RADIO",
                   help="let the page save its levels into hosts/HOST.json for RADIO (and install "
                        "that radio's unit); unset = levels can be stepped but not saved")
    p.add_argument("--addons", metavar="FILE",
                   help="JSON file of panel add-ons to run on this radio's page, {\"uvpro\": {\"enabled\": true, ...}} "
                        "(see addons/). On a station host the station runs them instead. Unset = none")
    p.add_argument("--addons-state", default="~/.local/state/radio-remote/addons.json",
                   help="where the page's add-on on/off choices are kept (default: %(default)s)")
    p.add_argument("--tune-timeout", type=float, default=20,
                   help="max seconds for an ATU tune this server started (front-panel tunes are never cut)")
    p.add_argument("--tx-timeout", type=int, default=180, help="max seconds per transmission")
    p.add_argument("--license-class", default="general",
                   choices=("extra", "advanced", "general", "technician", "novice"),
                   help="the control operator's license class: where typed CW may be sent (cw_tx.py)")
    p.add_argument("--stop-state", metavar="FILE",
                   help="keep STOP TX here, so a restart comes back stopped (default: memory only)")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()
    import mercury_id
    for flag, top in (("winlink_mercury_test_gate_s", mercury_id.GATE_S),
                      ("winlink_mercury_test_bound_s", mercury_id.BOUND_S)):
        v = getattr(args, flag)
        if v is None:
            continue
        # Tests only: shorter, never longer, and never on a real radio.
        if not args.sim:
            p.error(f"--{flag.replace('_', '-')} is for tests: it needs --sim")
        if not 0 < v <= top:
            p.error(f"--{flag.replace('_', '-')} must be above 0 and at most {top:g}")
    if args.winlink_mercury_test_listeners and not args.sim:
        p.error("--winlink-mercury-test-listeners is for tests: it needs --sim")
    rigctl_sock, rigctl_adopted = systemd_rigctl_socket()
    if args.list_rigs:
        print(rigs.describe())
        return

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")

    caps = rigs.get(args.rig)
    if args.max_watts:
        caps["max_watts"] = args.max_watts
    if args.amp and not args.max_drive_watts:
        p.error("--amp needs --max-drive-watts: the most the amplifier may be driven with")
    if args.max_drive_watts is not None:
        if not 0 < args.max_drive_watts < caps["max_watts"]:
            p.error(f"--max-drive-watts {args.max_drive_watts}: must be over 0 and under "
                    f"the rig's {caps['max_watts']} W")
        caps["amp"] = args.amp or "amplifier"
        caps["max_drive_watts"] = args.max_drive_watts
    if args.sim:
        from sim import SimRadio
        radio = SimRadio(caps)
    elif caps["backend"] == "qmx":
        from qmx import QmxRadio
        radio = QmxRadio(caps, args.port, args.baud)
    elif caps["backend"] == "hamlib":
        from hamlib_rig import HamlibRadio
        radio = HamlibRadio(caps, args.hamlib_model, args.port, args.baud, args.rigctld)
    elif caps["backend"] == "tci":
        # --port is the radio's TCI server (host[:port] or ws:// URL); its audio comes with it.
        from tci import TciRadio
        radio = TciRadio(caps, args.port)
    else:
        from civ import CivRadio
        radio = CivRadio(caps, args.port, args.baud, args.civ_addr)

    if args.no_audio:
        audio = None
    elif caps["backend"] == "tci" and not args.sim:
        audio = radio.audio
    else:
        audio = AudioBridge(args.audio_device, sim=radio if args.sim else None)
    station = Station(radio, audio, args)
    saver = None
    if args.codec_save:
        host, _, rid = args.codec_save.partition(":")
        if not (host and rid):
            p.error("--codec-save is HOST:RADIO, e.g. linux-station:g90")

        def saver(use, table, host=host, rid=rid):
            from ranch_radio import levels
            # RANCH_RADIO_REPO: tests point the save at a scratch copy of the repo.
            repo = os.environ.get("RANCH_RADIO_REPO") or os.path.dirname(os.path.abspath(__file__))
            written = levels.save(repo, host, rid, use, table)
            log.info("codec: wrote %s", ", ".join(written))
    station.codec = codec_level.make(args, saver)
    addon_cfg = {}
    if args.addons:
        with open(os.path.expanduser(args.addons)) as f:
            addon_cfg = json.load(f)
    if "winlink" in addon_cfg:    # Pat is the station's (station.py runs it, arming this lane for a session)
        log.warning("add-on \"winlink\" is the station's; ignored on a radio's server")
        addon_cfg.pop("winlink")
    if addon_cfg:
        from addons import Addons
        station.addons = Addons(station, addon_cfg, args.addons_state or None)
    ctx = tls_context(HERE / "certs", args.tls_name) if args.https else None
    scheme = "https" if ctx else "http"
    print(f"\n  {caps['name']} Remote on {scheme}://<this-machine>:{args.listen}/"
          + (f"?token={args.token}" if args.token else "") + "\n")
    web.run_app(make_app(station, args, rigctl_sock, rigctl_adopted), host=args.host, port=args.listen,
                ssl_context=ctx, print=None)


if __name__ == "__main__":
    main()
