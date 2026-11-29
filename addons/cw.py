"""CW add-on: Morse on the air, read for you. Every CW signal in one radio's
receive audio decoded at once (a skimmer), and where CW is keyed across the
radio's scope; a click on either tunes the focus radio to it in CW mode.

It listens to the radio's /audio and its control socket's scope lines
exactly as a page does (127.0.0.1, the station's token and credential).
Sending is the radio server's (cw_keyer.py: every transmit gate, the
license class's privileges, the time limit, STOP TX): the panel's Send goes
to it as {"t": "cw_send"} over that control socket, and this add-on only
keeps what waits its turn (typed ahead, at most QUEUE_MAX) and a repeated
CQ (at most REPEAT_MAX, listening REPEAT_GAP between, stopped when someone
is decoded within ANSWER_HZ of us). A refusal or a stop from the radio, a
Stop on the page, or the socket closing clears both. Tuning is the page's
(api.tune -> the station's tuneFocus, which refuses as the page does:
locked, Winlink armed, not the focus radio). While the radio transmits,
nothing is decoded and the decoders start over after (our own signal and
the muted receiver are nobody's CW).

Decoding is cw_skimmer.py (numpy) on the audio and cw_activity.py on the
scope, both pure. A channel reaches the page only once its keying has CW's
shape (dits and dahs of steady lengths, keyed independently of the signals
beside it: cw_skimmer's quality gate), so SSB phone in the passband shows
nothing. What a channel
heard is read by cw_heard.heard(): the callsigns and how often each was
heard, who is sending (after DE), whether that is a CQ, and a name.

A channel's radio frequency comes from its audio pitch and the dial: USB
dial + pitch, LSB dial - pitch, CW dial + (pitch - cw_pitch), CW-R dial -
(pitch - cw_pitch); cw_pitch is the radio's CW pitch setting (the
IC-7300's default, 600 Hz). Tuning a channel in CW puts it on that pitch:
zero-beat. A retune moves every pitch, so the channels start over; what
they had said goes to the log first.

What each frequency has said is kept across all of that (cw_received.py):
one thread per frequency, every over heard there with when it started, so
the panel's Received text stays put while the stations take turns. Clear
on the panel empties it (and starts the decoders over).

The panel's log keeps each finished channel (gone quiet, or cleared by a
retune or our own transmission): its frequency, speed, callsigns and text,
the newest `log_keep`.

Needs numpy in the station's Python (`ranch-radio doctor --fix` installs
it). Without it the add-on shows "not loaded" with that reason, and the
station runs on.

Options (the host file's addons block):

    "cw": {"enabled": true,
           "radio": "ic7300",        # which radio to listen to (default: the first)
           "cw_pitch": 600,          # the radio's CW pitch, Hz (300..900)
           "lo_hz": 200, "hi_hz": 3000,   # the audio searched for signals
           "max_channels": 12,       # decoded at once
           "scope": true,            # also find CW on the scope
           "segments": "cw",         # ... at the CW end of each band ("all": everywhere)
           "log_keep": 200}          # finished channels kept in the log
"""
import asyncio
import collections
import json
import logging
import struct
import time

import aiohttp

from . import Addon

log = logging.getLogger("addons.cw")

RETRY_S = 5
EMIT_S = 0.25                   # text goes to the pages at most this often
LIST_S = 1.0                    # channels and activity at most this often
RETUNE_HZ = 50                  # a dial move bigger than this starts the channels over
SCOPE_FRAME = 0x01              # server.py: <B kind, <d start, <d end, levels
SCOPE_HEAD = struct.calcsize("<Bdd")
MIN_TEXT = 3                    # a finished channel with less than this said is not logged
QUEUE_MAX = 10                  # messages typed ahead
REPEAT_MAX = 10                 # a repeated CQ goes out at most this many times
REPEAT_GAP = (3, 60)            # seconds listened between repeats
ANSWER_HZ = 200                 # a decoded signal this close to our frequency answered the CQ
ASK_S = 8.0                     # a cw_send with no word back in this long: given up on, and Stop sent


class Cw(Addon):
    name = "cw"
    label = "CW"
    title = "Morse on the air: every CW signal decoded at once, and where CW is keyed on the scope"
    group = "tools"
    css = True

    def __init__(self, host, opts):
        super().__init__(host, opts)
        try:
            import cw_activity
            import cw_heard
            import cw_received
            import cw_skimmer
        except ImportError as e:
            raise ValueError(f"needs numpy in the station's Python ({e}); ranch-radio doctor --fix installs it") from e
        self._skimmer_mod, self._activity_mod, self._heard = cw_skimmer, cw_activity, cw_heard
        o = dict(opts)
        self.radio_id = o.pop("radio", None)
        if self.radio_id is not None and not isinstance(self.radio_id, str):
            raise ValueError("radio: a radio's id, as a string")
        ids = [r.id for r in getattr(host, "radios", [])]
        if self.radio_id is not None and ids and self.radio_id not in ids:
            raise ValueError(f"radio: {self.radio_id!r} is not one of this station's radios ({', '.join(ids)})")
        self.cw_pitch = _int(o.pop("cw_pitch", 600), "cw_pitch", 300, 900)
        self.lo_hz = _int(o.pop("lo_hz", 200), "lo_hz", 100, 3000)
        self.hi_hz = _int(o.pop("hi_hz", 3000), "hi_hz", 300, 7900)
        if self.lo_hz >= self.hi_hz:
            raise ValueError("lo_hz, hi_hz: lo_hz must be below hi_hz")
        self.max_channels = _int(o.pop("max_channels", 12), "max_channels", 1, 32)
        self.use_scope = o.pop("scope", True)
        if not isinstance(self.use_scope, bool):
            raise ValueError("scope: true or false")
        self.log_keep = _int(o.pop("log_keep", 200), "log_keep", 1, 5000)
        self.segments = o.pop("segments", "cw")
        if self.segments not in ("cw", "all"):
            raise ValueError('segments: "cw" (the scope looks at the CW end of each band) or "all"')
        if o:
            raise ValueError(f"{', '.join(sorted(o))}: not a CW option")
        self._tasks = []
        self.error = None
        self.scope_error = None
        self.listening = False
        self.log = []                  # finished channels, newest first
        self.received = cw_received.Received(tidy=cw_heard.split_text)   # what each frequency has said, over by over
        self._dirty_rx = []            # thread updates not yet sent to the pages
        self._new_skimmer()
        self.activity = self._activity_mod.Activity(segments=self.segments)
        self._dial = None              # (freq, mode) the channels' pitches were heard at
        self._pending = bytearray()
        self._dirty_text = {}          # channel id -> text not yet sent to the pages
        self._ctl = None               # the radio's control socket (scope lines in, cw_send out)
        self.radio_cw = {}             # the radio server's cw snapshot (its hello): wired, license class
        self.radio_set = {}            # the radio's own power and break-in (hello and state)
        self.watts = None              # the power the page asked for with its last send
        self.tx = None                 # {"state", "text", "wpm", "secs", "why"}: the last word from the radio's keyer
        self.queue = collections.deque()   # [(text, wpm)] typed ahead
        self.repeat = None             # {"text", "wpm", "left", "gap", "since", "task"}
        self._last_emit = self._last_list = 0.0

    def _new_skimmer(self):
        self.sk = self._skimmer_mod.Skimmer(lo_hz=self.lo_hz, hi_hz=self.hi_hz, max_channels=self.max_channels)
        self.meta = {}                 # channel id -> {"first": t, "dial": (freq, mode)}
        self.received.forget_channels()   # a new skimmer's ids start over: its channels are new overs

    # --- where things are

    def _radio(self):
        radios = list(getattr(self.host, "radios", []))
        if self.radio_id:
            return next((r for r in radios if r.id == self.radio_id), None)
        return radios[0] if radios else None

    def _rig(self, r):
        w = getattr(self.host, "watches", {}).get(r.id) if r is not None else None
        return getattr(w, "rig", {}) or {}

    def rf(self, pitch, dial, mode):
        """The radio frequency a tone at `pitch` Hz comes from, or None when
        the dial or mode is unknown (a mode with no single answer: AM, FM)."""
        if not isinstance(dial, (int, float)) or dial <= 0:
            return None
        if mode == "USB":
            return round(dial + pitch)
        if mode == "LSB":
            return round(dial - pitch)
        if mode == "CW":
            return round(dial + pitch - self.cw_pitch)
        if mode == "CW-R":
            return round(dial - (pitch - self.cw_pitch))
        return None

    # --- on / off

    async def start(self):
        self._new_skimmer()
        self.activity = self._activity_mod.Activity(segments=self.segments)
        self._dial = None
        self._tasks = [asyncio.ensure_future(self._audio_loop()), asyncio.ensure_future(self._scope_loop())]

    async def stop(self):
        tasks, self._tasks = self._tasks, []
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):     # noqa: BLE001 (stopping must not raise)
                pass
        self._finish_all("switched off")
        self._stop_auto("switched off")
        self.listening = False

    def degraded(self):
        return [f"cw: {e}" for e in (self.error, self.scope_error) if e]

    # --- audio in, text out

    def _url(self, r, path):
        url = f"http://127.0.0.1:{r.web}/{path}"
        if getattr(self.host, "token", None):
            url += f"?token={self.host.token}"
        return url

    def _headers(self):
        auth = getattr(self.host, "auth", None)
        return auth.bearer_headers() if auth is not None else {}

    async def _audio_loop(self):
        while True:
            r = self._radio()
            try:
                if r is None:
                    raise ConnectionError("this station has no radio to listen to")
                if not r.present:
                    raise ConnectionError(f"{r.name} isn't up")
                async with aiohttp.ClientSession() as s, \
                        s.ws_connect(self._url(r, "audio"), heartbeat=5, headers=self._headers(),
                                     max_msg_size=1 << 16) as ws:
                    self._set(None, True)
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.BINARY:
                            self._audio(msg.data, r)
                        elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                            break
                raise ConnectionError(f"{r.name}'s audio closed")
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, ConnectionError, OSError, asyncio.TimeoutError) as e:
                self._set(str(e) or type(e).__name__, False)
            except Exception as e:                               # noqa: BLE001 (a decoder bug must not kill the loop silently)
                log.exception("cw: %s", e)
                self._set(f"decoder error: {type(e).__name__}: {e}", False)
                self._new_skimmer()
            await asyncio.sleep(RETRY_S)

    def _set(self, error, listening):
        if (error, listening) != (self.error, self.listening):
            self.error, self.listening = error, listening
            self.emit({"event": "status", "error": error, "listening": listening, "scope_error": self.scope_error})

    def _audio(self, data, r, now=None):
        now = time.time() if now is None else now
        rig = self._rig(r)
        if rig.get("tx"):
            # Our own transmission: drop what the decoders hold and start over after.
            if self.sk.channels:
                self._finish_all("we transmitted")
            self._pending.clear()
            return
        dial = (rig.get("freq"), rig.get("mode"))
        if self._dial is None or dial[1] != self._dial[1] or not _near(dial[0], self._dial[0], RETUNE_HZ):
            if self.sk.channels:
                self._finish_all("retuned")
            self._dial = dial
        self._pending += data
        if len(self._pending) < 3200:              # 100 ms
            return
        n = len(self._pending) // 2 * 2
        chunk = bytes(self._pending[:n])
        del self._pending[:n]
        for ev in self.sk.feed(chunk):
            e = ev["event"]
            if e == "new":
                self.meta[ev["id"]] = {"first": now, "dial": self._dial}
            elif e == "text":
                self._dirty_text[ev["id"]] = self._dirty_text.get(ev["id"], "") + ev["text"]
                self._received(ev, now)
            elif e == "gone":
                self._dirty_text.pop(ev["id"], None)
                self.received.end(ev["id"])
                self._finish(ev["id"], "went quiet", now, ended=ev)
        self._flush(now)

    def _received(self, ev, now):
        """A channel's text onto its frequency's thread; coalesced until the
        next text event (one update per thread and over)."""
        dial = (self.meta.get(ev["id"]) or {}).get("dial") or self._dial or (None, None)
        up = self.received.add(ev["id"], self.rf(ev["hz"], *dial), ev["hz"], ev["text"],
                               wpm=ev.get("wpm"), snr_db=ev.get("snr_db"), now=now)
        last = self._dirty_rx[-1] if self._dirty_rx else None
        if last is not None and (last["id"], last["n"]) == (up["id"], up["n"]):
            up["text"] = last["text"] + up["text"]
            self._dirty_rx[-1] = up
        else:
            self._dirty_rx.append(up)

    def _heard_in(self, t):
        """What a thread's callers are: calls and DE over its recent overs,
        CQ and name from the latest."""
        h = self._heard.heard(t.text(1500), tail=1500)
        last = self._heard.heard(t.overs[-1]["text"] if t.overs else "", tail=1500)
        return {"calls": h["calls"], "counts": h["counts"], "de": last["de"] or h["de"],
                "cq": last["cq"], "name": h["name"]}

    def _received_view(self):
        out = []
        for v in self.received.snapshot():
            out.append({**v, **self._heard_in(self.received.threads[v["id"]])})
        return out

    def _flush(self, now):
        self._check_answer()
        if (self._dirty_text or self._dirty_rx) and now - self._last_emit >= EMIT_S:
            self._last_emit = now
            texts, self._dirty_text = self._dirty_text, {}
            ups, self._dirty_rx = self._dirty_rx, []
            for u in ups:
                t = self.received.threads.get(u["id"])
                if t is not None:
                    u.update(self._heard_in(t))
            chans = {c["id"]: c for c in self._channels()}
            self.emit({"event": "text", "text": {str(k): v for k, v in texts.items()},
                       "channels": [chans[k] for k in texts if k in chans], "received": ups})
        if now - self._last_list >= LIST_S:
            self._last_list = now
            self.emit({"event": "list", "channels": self._channels(), "activity": self._activity(),
                       "dial": self._dial_now(), "received_live": self.received.live()})

    def _dial_now(self):
        """The radio's frequency, mode and whether it's on the air, for the page."""
        rig = self._rig(self._radio())
        return {"freq": rig.get("freq"), "mode": rig.get("mode"), "tx": bool(rig.get("tx"))}

    # --- channels and the log

    def _channels(self):
        out = []
        for st in self.sk.status(credible_only=True):     # voice and noise never reach the page
            meta = self.meta.get(st["id"]) or {}
            dial = meta.get("dial") or self._dial or (None, None)
            h = self._heard.heard(st["text"])
            out.append({**st, "rf": self.rf(st["hz"], *dial), "calls": h["calls"], "counts": h["counts"],
                        "de": h["de"], "cq": h["cq"], "name": h["name"]})
        return out

    def _finish(self, cid, why, now=None, ended=None):
        """A channel is done: into the log if it said anything. ended: the
        skimmer's "gone" event (the channel is already out of sk.channels)."""
        now = time.time() if now is None else now
        meta = self.meta.pop(cid, {})
        if ended is not None:
            if not ended.get("credible"):
                return                          # never read as CW: voice or noise, not logged
            hz, wpm, text = ended["hz"], ended.get("wpm"), ended.get("text") or ""
        else:
            ch = self.sk.channels.get(cid)
            if ch is None or not ch.ever_credible:
                return
            hz, wpm, text = ch.hz, (ch.wpm if ch.locked else None), ch.text
        text = self._heard.split_text(text.strip())
        if len(text.replace(" ", "")) < MIN_TEXT:
            return
        dial = meta.get("dial") or self._dial or (None, None)
        h = self._heard.heard(text)
        self.log.insert(0, {"at": round(meta.get("first", now)), "end": round(now), "why": why,
                            "rf": self.rf(hz, *dial), "wpm": wpm,
                            "calls": h["calls"], "de": h["de"], "cq": h["cq"], "text": text[-2000:]})
        del self.log[self.log_keep:]
        self.emit({"event": "logged", "entry": self.log[0]})

    def _finish_all(self, why):
        for cid in list(self.sk.channels):
            self._finish(cid, why)
        self._new_skimmer()
        self._dirty_text = {}
        self.emit({"event": "list", "channels": [], "activity": self._activity()})

    # --- the scope

    async def _scope_loop(self):
        while True:
            r = self._radio()
            try:
                if r is None or not r.present:
                    raise ConnectionError("no radio up to read the scope of (or send CW through)")
                async with aiohttp.ClientSession() as s, \
                        s.ws_connect(self._url(r, "ws"), heartbeat=5, headers=self._headers(),
                                     max_msg_size=1 << 20) as ws:
                    self._scope_set(None)
                    self._ctl = ws
                    try:
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.BINARY:
                                if self.use_scope:
                                    self._scope(msg.data, r)
                            elif msg.type == aiohttp.WSMsgType.TEXT:
                                self._radio_text(msg.data)
                            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.ERROR):
                                break
                    finally:
                        self._ctl = None
                        self.radio_cw = {}             # the next server says for itself (it may be older)
                        self.emit({"event": "radio_cw", "radio_cw": {}})
                        self._stop_auto("lost the radio's control socket")
                        if self._busy():
                            self.tx = {"state": "unknown", "why": "lost the radio's control socket mid-message"}
                            self._emit_tx()
                raise ConnectionError(f"{r.name}'s control socket closed")
            except asyncio.CancelledError:
                raise
            except (aiohttp.ClientError, ConnectionError, OSError, asyncio.TimeoutError) as e:
                self._scope_set(str(e) or type(e).__name__)
            except Exception as e:                               # noqa: BLE001
                log.exception("cw scope: %s", e)
                self._scope_set(f"scope error: {type(e).__name__}: {e}")
                self.activity = self._activity_mod.Activity(segments=self.segments)
            await asyncio.sleep(RETRY_S)

    def _scope_set(self, error):
        if error != self.scope_error:
            self.scope_error = error
            self.emit({"event": "status", "error": self.error, "listening": self.listening, "scope_error": error})

    def _scope(self, data, r, now=None):
        if len(data) <= SCOPE_HEAD or data[0] != SCOPE_FRAME:
            return
        if self._rig(r).get("tx"):
            return                          # the scope shows our own signal while we transmit
        _kind, start, end = struct.unpack_from("<Bdd", data)
        self.activity.feed(start, end, data[SCOPE_HEAD:], time.monotonic() if now is None else now)

    def _activity(self):
        return self.activity.entries() if self.use_scope else []

    # --- the page

    def snapshot(self):
        r = self._radio()
        return {"radio": r.name if r is not None else None, "radio_id": r.id if r is not None else None,
                "listening": self.listening, "error": self.error, "scope_error": self.scope_error,
                "scope": self.use_scope, "cw_pitch": self.cw_pitch, "dial": self._dial_now(),
                "channels": self._channels(), "activity": self._activity(), "log": self.log[:100],
                "received": self._received_view(),
                "tx": self.tx, "queue": [t for t, _ in self.queue], "radio_cw": self.radio_cw,
                "radio_set": self.radio_set,
                "repeat": None if self.repeat is None else {k: self.repeat[k] for k in ("text", "wpm", "left", "gap")}}

    async def command(self, ws, verb, m):
        if verb == "clear":
            self._finish_all("cleared")
            self.received.clear()
            self._dirty_rx = []
            self.emit({"event": "received", "received": []})
            self.notice("CW: decoders and received text cleared; listening again.", "info", ws)
            return
        if verb == "log_clear":
            self.log = []
            self.emit({"event": "log", "log": []})
            return
        if verb == "send":
            await self._page_send(ws, m.get("text"), m.get("wpm"), repeat=m.get("repeat"), gap=m.get("gap"),
                                  watts=m.get("watts"))
            return
        if verb == "bkin":
            v = m.get("v")
            if v not in (0, 1, 2) or isinstance(v, bool):
                self.notice("CW: break-in is 0 (off), 1 (semi) or 2 (full).", "warn", ws)
                return
            await self._radio_send({"t": "set", "k": "bkin", "v": v})
            return
        if verb == "abort":
            self._stop_auto("Stop pressed")
            await self._radio_send({"t": "cw_abort"})
            return
        await super().command(ws, verb, m)

    # --- sending: everything is the radio server's to allow (cw_keyer.py);
    # this keeps the typed-ahead queue and a repeated CQ, and stops both the
    # moment the radio refuses or stops anything.

    def send_refusal(self):
        """Why this radio can't take a CW message now, or None. A radio
        server older than CW sending says nothing about cw in its hello and
        would ignore cw_send, leaving the page on "Asking the radio"."""
        if self._ctl is None or self._ctl.closed:
            return "not connected to the radio's server; nothing sent."
        if "wired" not in self.radio_cw:
            return ("this radio's server is older than CW sending; nothing sent. "
                    "Run ranch-radio update while the radio is idle.")
        if not self.radio_cw.get("wired"):
            return "this radio can't send CW through its server; nothing sent."
        return None

    async def _page_send(self, ws, text, wpm, repeat=None, gap=None, watts=None):
        text = " ".join(str(text or "").split())
        if not text:
            return
        if watts is not None and (not isinstance(watts, int) or isinstance(watts, bool)):
            self.notice("CW: the power must be a whole number of watts.", "warn", ws)
            return
        self.watts = watts             # the radio server checks it against the radio's range
        why = self.send_refusal()
        if why:
            self.notice(f"CW: {why}", "warn", ws)
            return
        if not isinstance(wpm, int) or isinstance(wpm, bool):
            self.notice("CW: the speed must be a whole number of WPM.", "warn", ws)
            return
        if repeat is not None:
            if not isinstance(repeat, int) or isinstance(repeat, bool) or not 1 <= repeat <= REPEAT_MAX:
                self.notice(f"CW: repeat 1..{REPEAT_MAX} times.", "warn", ws)
                return
            if not isinstance(gap, int) or isinstance(gap, bool) or not REPEAT_GAP[0] <= gap <= REPEAT_GAP[1]:
                self.notice(f"CW: listen {REPEAT_GAP[0]}..{REPEAT_GAP[1]} s between repeats.", "warn", ws)
                return
            self._stop_auto("a new repeat")
            self.repeat = {"text": text, "wpm": wpm, "left": repeat - 1, "gap": gap, "since": None, "task": None}
        if self._busy():
            if repeat is not None or len(self.queue) >= QUEUE_MAX:
                self.notice("CW: still sending; " + ("Stop first to start a repeat." if repeat is not None
                                                     else f"at most {QUEUE_MAX} messages wait."), "warn", ws)
                if repeat is not None:
                    self.repeat = None
                return
            self.queue.append((text, wpm))
            self._emit_tx()
            return
        await self._radio_send({"t": "cw_send", "text": text, "wpm": wpm})

    def _busy(self):
        return self.tx is not None and self.tx.get("state") in ("asked", "sending")

    async def _radio_send(self, m):
        ws = self._ctl
        if ws is None or ws.closed:
            self._stop_auto("not connected")
            self.notice("CW: not connected to the radio's server; nothing sent.", "warn")
            return False
        if m.get("t") == "cw_send":
            if self.watts is not None:
                m = {**m, "watts": self.watts}     # queued and repeated messages too
            self.tx = {"state": "asked", "text": m["text"], "wpm": m["wpm"]}
            self._emit_tx()
            asyncio.ensure_future(self._ask_expires(self.tx))
        await ws.send_str(json.dumps(m))
        return True

    async def _ask_expires(self, asked):
        """No word from the radio about a message: say so, forget what waits,
        and send Stop (the safe direction if it did start)."""
        await asyncio.sleep(ASK_S)
        if self.tx is not asked:
            return
        self.tx = {"state": "stopped", "text": asked["text"], "wpm": asked["wpm"], "secs": None,
                   "why": f"no answer from the radio's server in {ASK_S:.0f} s; Stop sent, nothing more goes out"}
        self._stop_auto("no answer")
        self._emit_tx()
        ws = self._ctl
        if ws is not None and not ws.closed:
            await ws.send_str(json.dumps({"t": "cw_abort"}))

    def _radio_text(self, data):
        try:
            m = json.loads(data)
        except ValueError:
            return
        if m.get("t") == "hello":
            self.radio_cw = m.get("cw") or {}
            self.emit({"event": "radio_cw", "radio_cw": self.radio_cw})
            self._radio_state(m.get("state") or {})
            return
        if m.get("t") == "state":
            self._radio_state(m.get("d") or {})
            return
        if m.get("t") != "cw":
            return
        state = m.get("state")
        self.tx = {k: m.get(k) for k in ("state", "text", "wpm", "secs", "why")}
        if state in ("refused", "stopped"):
            self._stop_auto(m.get("why") or state)      # the radio said no, or stopped: nothing more goes out
        elif state == "done":
            self._after_done()
        self._emit_tx()

    def _radio_state(self, d):
        new = {k: d[k] for k in ("power", "bkin") if k in d and d[k] != self.radio_set.get(k)}
        if new:
            self.radio_set.update(new)
            self.emit({"event": "radio_set", "radio_set": self.radio_set})

    def _after_done(self):
        if self.queue:
            text, wpm = self.queue.popleft()
            asyncio.ensure_future(self._radio_send({"t": "cw_send", "text": text, "wpm": wpm}))
        elif self.repeat is not None:
            if self.repeat["left"] <= 0:
                self.repeat = None
                return
            self.repeat["since"] = time.time()
            self.repeat["task"] = asyncio.ensure_future(self._repeat_after(self.repeat))

    async def _repeat_after(self, rep):
        await asyncio.sleep(rep["gap"])
        if self.repeat is rep and not self._busy():
            rep["left"] -= 1
            rep["since"] = None
            await self._radio_send({"t": "cw_send", "text": rep["text"], "wpm": rep["wpm"]})

    def _stop_auto(self, why):
        """Forget the queue and any repeat (a refusal, a stop, a lost socket)."""
        had = bool(self.queue) or self.repeat is not None
        self.queue.clear()
        if self.repeat is not None and self.repeat.get("task") is not None:
            self.repeat["task"].cancel()
        self.repeat = None
        if had:
            log.info("cw: queue and repeat cleared: %s", why)
            self._emit_tx()

    def _check_answer(self):
        """A repeated CQ stops when a station is decoded near our frequency
        while we listen between repeats: someone came back."""
        rep = self.repeat
        if rep is None or rep["since"] is None:
            return
        dial = self._dial[0] if self._dial else None
        for c in self._channels():
            if c["rf"] is not None and _near(c["rf"], dial, ANSWER_HZ) and c["text"].strip():
                meta = self.meta.get(c["id"]) or {}
                if meta.get("first", 0) >= rep["since"] - 1:
                    self._stop_auto("answered")
                    self.notice(f"CW: answered on {c['rf'] / 1000:.2f} kHz; the repeat stopped.", "info")
                    return

    def _emit_tx(self):
        self.emit({"event": "tx", "tx": self.tx, "queue": [t for t, _ in self.queue],
                   "repeat": None if self.repeat is None else {k: self.repeat[k] for k in ("text", "wpm", "left", "gap")}})


def _int(v, name, lo, hi):
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise ValueError(f"{name}: a whole number, {lo}..{hi}")
    return v


def _near(a, b, tol):
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= tol


ADDON = Cw

