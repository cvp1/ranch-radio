"""VARA chat: keyboard-to-keyboard over VARA HF (xara), on the station.

xara serves one client at a time (and Pat holds its command socket once it
has dialed VARA), so chat is a mode, not a second user:

- **Chat mode on** (`start_mode`): only while Pat is idle (no session,
  connect, inbound call or listen window) and no VARA backend switch runs,
  on a radio whose VARA HF backend is xara. From that moment the station
  refuses every VARA HF connect and HF listen window (station.lane_for ->
  holds_vara), Pat is restarted so it lets go of xara, and chat opens xara's
  command and data ports and sets MYCALL to Pat's call and LISTEN OFF.
- **Chat mode off** (`stop_mode`): any link is ended first, LISTEN OFF, the
  sockets are closed and VARA HF is Pat's again (it reconnects to xara on
  its next VARA dial; nothing is restarted).

Transmitting goes through the radio's own VARA lane, armed exactly as a
Winlink session arms it (station.RemoteLane.open): the radio holds every
gate (STOP TX, the codec level, the mode, the cutover fence, refused
retunes while armed) and sends xara's CW station ID before it disarms. The
lane is armed only while chat is calling, listening or connected; between
links xara can't key (the radio refuses it). The frequency is the radio's
own, checked against the HF data sub-bands of Pat's MyCall's license class
(winlink.check_url) before anything is armed.

Every link has a time limit: a call is aborted after CONNECT_WAIT_S, a
listen window lasts at most LISTEN_MAX_MIN, a session at most session_max_s
and ends after idle_max_s with nothing typed here. The radio disarming
(STOP TX, its server gone) aborts the link at once.

The wire: VARA's TNC protocol (commands and replies ending in CR on the
command port; the link's bytes as they are on port + 1). Chat sends each
line of text with a CR; text heard is split on CR or LF. This talks to
another station running the same (a Ranch Radio station, or any VARA
keyboard client that sends plain lines); VarAC's own framing is not spoken.
"""
import asyncio
import logging
import re
import time
from collections import deque

log = logging.getLogger("vara_chat")

CMD_WAIT_S = 5.0              # a setup command's OK (VERSION, MYCALL, LISTEN)
CONNECT_WAIT_S = 120.0        # a call that hears nothing back this long is aborted
DISCONNECT_WAIT_S = 30.0      # DISCONNECT, then ABORT if xara has not said DISCONNECTED
LISTEN_MAX_MIN = 30
SESSION_MAX_S = 900.0         # as a Winlink session (winlink.session_max)
SESSION_MAX_CAP_S = 3600.0    # the host file may raise it to this, no further
IDLE_MAX_S = 600.0            # a session with nothing typed here this long is ended
IDLE_MAX_CAP_S = 1800.0
TEXT_MAX = 1000               # characters per send
LINES_KEPT = 500
TICK_S = 1.0
CALL = re.compile(r"^[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}[A-Z](-[0-9]{1,2})?$")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class ChatError(Exception):
    pass


def clean(text):
    """Text from the air or a page, without control characters (CR/LF split it)."""
    return CONTROL.sub("", text)


def options(opts):
    """(session_max_s, idle_max_s) from the add-on's options; raises ValueError naming the field."""
    out = []
    for key, default, cap in (("session_max_min", SESSION_MAX_S, SESSION_MAX_CAP_S),
                              ("idle_max_min", IDLE_MAX_S, IDLE_MAX_CAP_S)):
        v = (opts or {}).get(key)
        if v is None:
            out.append(default)
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 1 <= v <= cap / 60:
            raise ValueError(f"varachat.{key} = {v!r}: a number of minutes, 1 to {cap / 60:g}")
        out.append(float(v) * 60)
    return tuple(out)


class Tnc:
    """xara's command and data sockets: lines from the command port go to
    on_line, the link's bytes to on_data; either socket closing calls
    on_closed once."""

    def __init__(self, on_line, on_data, on_closed):
        self.on_line, self.on_data, self.on_closed = on_line, on_data, on_closed
        self.cmd_r = self.cmd_w = self.data_r = self.data_w = None
        self._tasks = []
        self._replies = asyncio.Queue()
        self._closed = False

    async def open(self, port, host="127.0.0.1"):
        self.cmd_r, self.cmd_w = await asyncio.wait_for(asyncio.open_connection(host, port), CMD_WAIT_S)
        self.data_r, self.data_w = await asyncio.wait_for(asyncio.open_connection(host, port + 1), CMD_WAIT_S)
        self._tasks = [asyncio.ensure_future(self._read_cmd()), asyncio.ensure_future(self._read_data())]

    async def _read_cmd(self):
        buf = b""
        try:
            while True:
                chunk = await self.cmd_r.read(4096)
                if not chunk:
                    break
                buf += chunk
                while True:
                    i = min((x for x in (buf.find(b"\r"), buf.find(b"\n")) if x >= 0), default=-1)
                    if i < 0:
                        break
                    line, buf = buf[:i].decode(errors="replace").strip(), buf[i + 1:]
                    if not line:
                        continue
                    if line.split()[0] in ("OK", "WRONG") or line.startswith("VERSION"):
                        self._replies.put_nowait(line)
                    self.on_line(line)
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            self._lost()

    async def _read_data(self):
        try:
            while True:
                chunk = await self.data_r.read(4096)
                if not chunk:
                    break
                self.on_data(chunk)
        except OSError:
            pass
        finally:
            self._lost()

    def _lost(self):
        if not self._closed:
            self._closed = True
            self.on_closed()

    def send(self, cmd):
        if self.cmd_w is None or self._closed:
            raise ChatError("xara is not connected")
        log.info("vara chat: > %s", cmd)
        self.cmd_w.write((cmd + "\r").encode())

    async def ask(self, cmd, want="OK"):
        """Send a command and wait for its reply (OK, WRONG or VERSION ...)."""
        while not self._replies.empty():
            self._replies.get_nowait()
        self.send(cmd)
        try:
            r = await asyncio.wait_for(self._replies.get(), CMD_WAIT_S)
        except TimeoutError:
            raise ChatError(f"xara did not answer {cmd.split()[0]}") from None
        if not r.startswith(want):
            raise ChatError(f"xara answered {cmd.split()[0]} with {r!r}")
        return r

    async def write(self, data):
        if self.data_w is None or self._closed:
            raise ChatError("xara is not connected")
        self.data_w.write(data)
        await self.data_w.drain()

    async def close(self):
        self._closed = True
        for w in (self.cmd_w, self.data_w):
            if w is not None:
                w.close()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self.cmd_w = self.data_w = None


class Chat:
    """The station's VARA chat. host: station.Station (radios, watches,
    winlink, chat_lane, band_of, notice, cutover_fence_path). emit(d):
    tell every page (the add-on adds its name)."""

    def __init__(self, host, emit, session_max_s=SESSION_MAX_S, idle_max_s=IDLE_MAX_S, clock=time.time):
        self.host, self.emit = host, emit
        self.session_max_s, self.idle_max_s = session_max_s, idle_max_s
        self.clock = clock
        self.mode = "off"          # off | starting | on | stopping
        self.link = None           # None | calling | listening | connected | ending
        self.radio = None
        self.mycall = None
        self.peer = None
        self.since = None          # when the link (call, window or session) began
        self.until = None          # a listen window's end
        self.last_typed = None
        self.buffer = 0            # bytes xara still has to send (BUFFER)
        self.ptt = False
        self.lines = deque(maxlen=LINES_KEPT)
        self.tnc = None
        self.lane = None
        self._rx = b""
        self._ticker = None
        self._disc = None          # the asyncio.Event set when xara says DISCONNECTED
        self._lock = asyncio.Lock()

    # --- what the pages see

    def snapshot(self):
        return {"mode": self.mode, "link": self.link, "radio": self.radio.name if self.radio else None,
                "mycall": self.mycall, "peer": self.peer, "since": self.since, "until": self.until,
                "buffer": self.buffer, "ptt": self.ptt, "lines": list(self.lines),
                "session_max_s": self.session_max_s, "idle_max_s": self.idle_max_s,
                "ready": self.ready_why()}

    def _state(self):
        s = self.snapshot()
        s.pop("lines")
        self.emit({"event": "state", **s})

    def _line(self, kind, text):
        rec = {"ts": self.clock(), "kind": kind, "text": text,
               **({"from": self.peer} if kind == "rx" else {})}
        self.lines.append(rec)
        self.emit({"event": "line", "line": rec})

    def holds_vara(self):
        """station.lane_for: why Pat may not use VARA HF now, or None."""
        if self.mode == "off":
            return None
        return "VARA chat has xara now; turn chat mode off on the VARA Chat tab first."

    # --- the radio

    def _radios(self):
        return [r for r in getattr(self.host, "radios", []) if "varahf" in (r.modems or [])
                and (r.vara_backend or "xara") == "xara" and r.vara_port]

    def ready_why(self):
        """Why chat mode can't be turned on here at all (None: it can be tried)."""
        if not self._radios():
            return "no radio here has VARA HF through xara (ranch-radio add vara)"
        if getattr(self.host, "winlink", None) is None:
            return "the Winlink module is off (chat uses Pat's call and its license class)"
        return None

    def _watch(self):
        return self.host.watches.get(self.radio.id) if self.radio else None

    def _tx_stopped(self):
        w = self._watch()
        return bool(w and w.tx.get("tx_stopped"))

    # --- chat mode

    async def start_mode(self, ws=None):
        async with self._lock:
            if self.mode != "off":
                raise ChatError(f"chat mode is already {self.mode}")
            why = self.ready_why()
            if why:
                raise ChatError(why)
            wl = self.host.winlink
            radios = [r for r in self._radios() if r.present]
            if not radios:
                raise ChatError(f"the {self._radios()[0].name} is not connected")
            r = radios[0]
            import vara_fence
            import os
            path = (getattr(self.host, "cutover_fence_path", None)
                    or os.path.expanduser(vara_fence.CUTOVER_FENCE))
            fenced = vara_fence.cutover_fenced(path, "varahf")
            if fenced:
                raise ChatError(f"not now: {fenced}")
            why = wl.chat_refusal()
            if why:
                raise ChatError(f"{why}; chat waits until Pat is idle")
            call = (wl.mycall or "").upper()
            if not call:
                raise ChatError("Pat has not said this station's call yet")
            # Reserved from here (no await above): Pat's VARA connects and HF
            # listen windows are refused while the mode is anything but off.
            self.mode, self.radio, self.mycall = "starting", r, call
            self._state()
            try:
                # Pat keeps xara's command socket once it has dialed VARA, and
                # xara serves one client: a fresh Pat holds nothing until its
                # next VARA dial, which lane_for now refuses.
                await wl.restart_pat("VARA chat takes xara")
                why = wl.chat_refusal()
                if why:
                    raise ChatError(f"{why}; not taking xara")
                self.tnc = Tnc(self._on_line, self._on_data, self._on_closed)
                try:
                    await self.tnc.open(r.vara_port)
                except (OSError, TimeoutError) as e:
                    raise ChatError(f"xara is not answering on port {r.vara_port} ({e})") from None
                await self.tnc.ask("VERSION", want="VERSION")
                await self.tnc.ask(f"MYCALL {call}")
                await self.tnc.ask("LISTEN OFF")
            except Exception as e:
                await self._close_tnc()
                self.mode, self.radio, self.mycall = "off", None, None
                self._state()
                if isinstance(e, ChatError):
                    raise
                raise ChatError(f"{type(e).__name__}: {e}") from None
            self.mode = "on"
            self._ticker = asyncio.ensure_future(self._tick())
            log.info("vara chat: on (%s, xara port %s, %s)", r.name, r.vara_port, call)
            self._line("sys", f"Chat mode on: {r.name}, {call}. Pat's VARA HF is paused.")
            self._state()

    async def stop_mode(self, ws=None, why=None):
        if self.mode in ("off", "stopping"):
            return
        if self.link:
            await self.disconnect(ws, why or "chat mode off")
        async with self._lock:
            if self.mode == "off":
                return
            self.mode = "stopping"
            self._state()
            if self.tnc is not None:
                try:
                    self.tnc.send("LISTEN OFF")
                except ChatError:
                    pass
            await self._close_tnc()
            if self._ticker is not None and self._ticker is not asyncio.current_task():
                self._ticker.cancel()
            self._ticker = None
            self.mode, self.link, self.peer = "off", None, None
            log.info("vara chat: off%s", f" ({why})" if why else "")
            self._line("sys", f"Chat mode off{f' ({why})' if why else ''}. VARA HF is Pat's again.")
            self._state()

    async def _close_tnc(self):
        t, self.tnc = self.tnc, None
        if t is not None:
            await t.close()

    # --- links

    async def _arm(self, ws, what):
        """Checks shared by a call and a listen window, then the radio's lane."""
        if self.mode != "on":
            raise ChatError("turn chat mode on first")
        if self.link:
            raise ChatError(f"chat is already {self.link}")
        if self._tx_stopped():
            raise ChatError("transmit is stopped (STOP TX); press Resume first")
        w = self._watch()
        hz = (w.rig or {}).get("freq") if w else None
        if not hz:
            raise ChatError(f"the {self.radio.name}'s frequency is not known")
        import winlink
        wl = self.host.winlink
        cls = await wl.license_class("varahf") if wl is not None else "general"
        why = winlink.check_url(f"varahf:///{what}?freq={hz / 1000:g}", self.host.band_of, cls)
        if why:
            raise ChatError(why.rstrip("."))
        self.link = "arming"
        self._state()
        lane = self.host.chat_lane(self.radio, self._lane_lost)
        try:
            ok = await lane.open(ws, "varahf", hz, None, f"VARA chat ({what})")
        except Exception as e:                  # noqa: BLE001 - never call on a half-armed lane
            log.exception("vara chat: arming the %s", self.radio.name)
            ok = False
            self.host.notice(f"VARA chat: arming the {self.radio.name} failed ({type(e).__name__}).", "warn", ws)
        if not ok or self.mode != "on":
            await lane.end(self.clock(), False, "not started", lambda: False, lambda d: None)
            self.link = None
            self._state()
            raise ChatError("the radio did not arm" if ok else "the radio refused to arm (see its notice)")
        self.lane = lane
        return hz

    async def connect(self, ws, call):
        call = str(call or "").strip().upper()
        if not CALL.match(call):
            raise ChatError(f"{call or '(nothing)'!r} is not a callsign")
        if call.split("-")[0] == (self.mycall or "").split("-")[0]:
            raise ChatError("that is this station's own call")
        async with self._lock:
            hz = await self._arm(ws, call)
            self.link, self.peer, self.since = "calling", call, self.clock()
            self._disc = asyncio.Event()
            try:
                self.tnc.send(f"CONNECT {self.mycall} {call}")
            except ChatError as e:
                await self._end_link(False, str(e))
                raise
            self._line("sys", f"Calling {call} on {hz / 1e6:.4f} MHz dial.")
            self._state()

    async def listen(self, ws, minutes=10):
        try:
            minutes = float(minutes)
        except (TypeError, ValueError):
            raise ChatError(f"{minutes!r} is not a number of minutes") from None
        if not 1 <= minutes <= LISTEN_MAX_MIN:
            raise ChatError(f"a listen window is 1 to {LISTEN_MAX_MIN} minutes")
        async with self._lock:
            hz = await self._arm(ws, self.mycall)
            now = self.clock()
            self.link, self.peer, self.since, self.until = "listening", None, now, now + minutes * 60
            self._disc = asyncio.Event()
            try:
                self.tnc.send("LISTEN ON")
            except ChatError as e:
                await self._end_link(False, str(e))
                raise
            self._line("sys", f"Listening for a call on {hz / 1e6:.4f} MHz dial for {minutes:g} min.")
            self._state()

    async def send(self, ws, text):
        if self.link != "connected":
            raise ChatError("no chat session is connected")
        text = clean(str(text or ""))
        if not text.strip():
            raise ChatError("nothing to send")
        if len(text) > TEXT_MAX:
            raise ChatError(f"a message is at most {TEXT_MAX} characters")
        if self._tx_stopped():
            raise ChatError("transmit is stopped (STOP TX)")
        self.last_typed = self.clock()
        await self.tnc.write(text.encode() + b"\r")
        self._line("tx", text)

    async def disconnect(self, ws=None, why=None):
        """End the link: a call is aborted, a session disconnected (ABORT if
        xara has not said DISCONNECTED in DISCONNECT_WAIT_S), a listen window closed."""
        link = self.link
        if link in (None, "ending", "arming"):
            return
        self.link = "ending"
        self._state()
        try:
            if link == "listening":
                self.tnc.send("LISTEN OFF")
            elif link == "calling":
                self.tnc.send("ABORT")
            else:
                self.tnc.send("DISCONNECT")
                try:
                    await asyncio.wait_for(self._disc.wait(), DISCONNECT_WAIT_S)
                except TimeoutError:
                    log.warning("vara chat: no DISCONNECTED in %gs; aborting", DISCONNECT_WAIT_S)
                    self.tnc.send("ABORT")
        except ChatError:
            pass                                # xara gone: the lane ends below either way
        await self._end_link(link == "connected", why or "ended here")

    async def _end_link(self, ok, why):
        """The link is over: LISTEN OFF, the radio's lane ended (it sends
        xara's CW ID, then disarms), back to idle."""
        if self.tnc is not None:
            try:
                self.tnc.send("LISTEN OFF")
            except ChatError:
                pass
        self._flush_rx()
        lane, self.lane = self.lane, None
        peer, self.link = self.peer, "ending"
        self._state()
        if lane is not None:
            try:
                await lane.end(self.since or self.clock(), ok, why, lambda: False, lambda d: None)
            except Exception:                   # noqa: BLE001 - closing its socket disarms anyway
                log.exception("vara chat: ending the lane")
        self.link, self.peer, self.until = None, None, None
        log.info("vara chat: link ended (%s)", why)
        self._line("sys", f"{'Session with ' + peer if peer else 'Link'} ended: {why}.")
        self._state()

    async def _lane_lost(self, why):
        """The radio disarmed mid-link (STOP TX, its server gone): stop at once."""
        if self.link in (None, "ending"):
            return
        log.warning("vara chat: %s; aborting the link", why)
        self.host.notice(f"VARA chat: {why}; the link was aborted.", "warn")
        if self.tnc is not None:
            try:
                self.tnc.send("ABORT")
            except ChatError:
                pass
        # Its own task: this may run inside the lane's reader, which ending
        # the lane waits for.
        self.link = "ending"
        asyncio.ensure_future(self._end_link(False, why))

    # --- xara

    def _on_line(self, line):
        words = line.split()
        word = words[0].upper()
        if word == "CONNECTED" and len(words) >= 3:
            a, b = words[1].upper(), words[2].upper()
            peer = b if a.split("-")[0] == (self.mycall or "").split("-")[0] else a
            if self.link not in ("calling", "listening"):
                # A connect chat did not ask for (the lane is not armed, so
                # xara could not answer on the air): end it.
                log.warning("vara chat: unexpected CONNECTED %s; aborting", peer)
                try:
                    self.tnc.send("ABORT")
                except ChatError:
                    pass
                return
            if self.link == "listening":
                try:
                    self.tnc.send("LISTEN OFF")     # one caller per window
                except ChatError:
                    pass
            self.link, self.peer, self.since, self.until = "connected", peer, self.clock(), None
            self.last_typed = self.since
            self._line("sys", f"Connected to {peer}.")
            self._state()
        elif word == "DISCONNECTED":
            if self._disc is not None:
                self._disc.set()
            if self.link in ("connected", "calling"):
                was = self.link
                asyncio.ensure_future(self._end_link(was == "connected",
                                                     "disconnected" if was == "connected" else "no answer"))
        elif word == "BUFFER" and len(words) > 1 and words[1].isdigit():
            self.buffer = int(words[1])
            self._state()
        elif word == "PTT" and len(words) > 1:
            self.ptt = words[1].upper() == "ON"
            self._state()

    def _on_data(self, chunk):
        self._rx += chunk
        while True:
            i = min((x for x in (self._rx.find(b"\r"), self._rx.find(b"\n")) if x >= 0), default=-1)
            if i < 0:
                break
            line, self._rx = self._rx[:i], self._rx[i + 1:]
            text = clean(line.decode(errors="replace"))
            if text:
                self._line("rx", text)
        if len(self._rx) > TEXT_MAX * 4:
            self._flush_rx()

    def _flush_rx(self):
        if self._rx:
            text, self._rx = clean(self._rx.decode(errors="replace")), b""
            if text:
                self._line("rx", text)

    def _on_closed(self):
        if self.mode in ("on", "starting"):
            log.warning("vara chat: xara closed the connection")
            self.host.notice("VARA chat: xara closed its connection; chat mode is off.", "warn")
            asyncio.ensure_future(self._xara_gone())

    async def _xara_gone(self):
        if self.link not in (None, "ending"):
            await self._end_link(False, "xara closed its connection")
        await self.stop_mode(None, "xara closed its connection")

    # --- limits

    async def _tick(self):
        while self.mode in ("on", "starting"):
            await asyncio.sleep(TICK_S)
            try:
                await self.check_limits()
            except Exception:                   # noqa: BLE001 - the next tick tries again
                log.exception("vara chat: checking limits")

    async def check_limits(self):
        now = self.clock()
        if self.link and self.link not in ("ending", "arming") and self._tx_stopped():
            await self._lane_lost("transmit is stopped (STOP TX)")
        elif self.link == "calling" and now - self.since > CONNECT_WAIT_S:
            await self.disconnect(None, f"no answer in {CONNECT_WAIT_S:g}s")
        elif self.link == "listening" and now >= self.until:
            await self.disconnect(None, "the listen window ended")
        elif self.link == "connected" and now - self.since > self.session_max_s:
            await self.disconnect(None, f"the {self.session_max_s / 60:g}-minute session limit")
        elif self.link == "connected" and now - (self.last_typed or self.since) > self.idle_max_s:
            await self.disconnect(None, f"nothing typed here for {self.idle_max_s / 60:g} minutes")
