"""A radio that speaks TCI over the network: the OpenX6X00 firmware's server.

OpenX6X00 (open firmware for the Xiegu X6100 and X6200, openx6x00.org) runs a
TCI server on the radio, port 50001: one WebSocket that carries both the
control and the audio, so the radio needs no USB cable, Digirig or sound card
on this host. Its CI-V answers PTT only, so the CI-V backend can't drive it.

Built from OpenX6X00's own src/tci_server.c (main at 0517ed9bcd, 2026-11-27)
and its manual's "TCI server" section; run on a real X6200 on 2026-11-30
(OpenX6X00 0.3.13, base 1.0.7), which is where the audio-before-key rule
came from.

What the wire looks like, from that source:
  - Text messages are `name:args;`, lower case. On connect the radio sends a
    greeting (protocol, vfo_limits, modulations_list, the client's audio
    format, vfo, modulation, agc_mode, drive, trx, ...) ending `start;` then
    `ready;`, and afterwards broadcasts each change (the knob too).
  - It has no tune, split, NB/NR, volume or squelch over TCI (it answers
    false / 0), so this profile claims none of them.
  - Binary frames carry audio behind a 64-byte little-endian header:
    receiver, sample_rate, format, codec, crc, length, type, channels, 8
    reserved words. format 0 int16 ... 3 float32; type 1 RX audio, 2 TX
    audio, 3 TX_CHRONO. length counts the samples of every channel.
  - `trx:0,true,tci;` keys with this client's audio as the microphone. The
    radio then sends a TX_CHRONO every 21.3 ms asking for that much audio,
    and each must be answered with a TX frame of exactly the size its header
    says (another size ends the transmission). No TX audio for 500 ms
    unkeys it; so does this client leaving, and the radio's own 180 s limit.
  - A network client's first transmission is asked about on the radio's
    screen ("Allow once, Always, No"; no answer in 20 s is No), answered
    `trx:0,false;` when refused.

Ranch Radio asks for 48 kHz int16 mono, so both directions are an integer
ratio of the page's 16 kHz: receive keeps one sample in three after a 3-tap
average (the radio's audio is already band-limited by its filter), transmit
interpolates linearly.

The spectrum is not on TCI (OpenX6X00 sends no IQ or spectrum there). It comes
from the radio's browser-remote server on the same host, port 50002 (its
src/remote_server.c, main at e96d159, 2026-12-05; run on a real X6200,
2026-12-06): a client that sends `panel 1` gets the radio's own waterfall FFT
as binary frames, a 16-byte header {u16 0xFFFF, u16 bins, u32 centre Hz,
u32 width Hz, u32 sequence} then one int8 dB per bin (1024 bins over 100 kHz,
up to 15 a second). `screen 0` first, so the radio never JPEG-encodes its screen
for us. Those two lines are all this client ever sends there: never `set`,
`key` or `knob`, which would work the radio around the TCI client. Until a
frame arrives, and again after PANEL_LOST_S with none, the radio claims no
scope and the page draws its audio passband instead.
"""

import array
import asyncio
import logging
import struct

import aiohttp

from hamlib_rig import po_raw, strength_raw, swr_raw
from radio import Radio

log = logging.getLogger("tci")

DEFAULT_PORT = 50001
PANEL_PORT = 50002          # OpenX6X00's browser remote: the spectrum (see above)
PANEL_HDR = struct.Struct("<HHIII")
PANEL_MARK = 0xFFFF
PANEL_HELLO = ("screen 0", "panel 1")
PANEL_LOST_S = 5            # no spectrum this long: back to the page's audio spectrum
PANEL_RETRY_S = 10
# int8 dB -> the page's 0..160 scope values, 1 dB a step: -150 dB is 0. The
# radio's floor reads about -110 (40), S9 signals -73 (77) on 20 m, 2026-12-06.
PANEL_DB_ZERO = -150
HDR = struct.Struct("<16I")
AT_RX, AT_TX, AT_CHRONO = 1, 2, 3
FMT_INT16, FMT_INT24, FMT_INT32, FMT_FLOAT32 = 0, 1, 2, 3
RATE = 48_000
PAGE_RATE = 16_000          # audio.RATE: what the page sends and plays
RATIO = RATE // PAGE_RATE
CHUNK = PAGE_RATE // 50 * 2   # audio.CHUNK: 20 ms of s16le mono
TX_BUFFER_MAX = RATE * 3 // 10   # 300 ms of 48 kHz samples, as the CoreAudio player keeps
# OpenX6X00 refuses `trx:0,true,tci;` (answers trx:0,false at once, no prompt)
# from a client whose audio stream is not started: seen on a real X6200,
# 2026-11-30. A key opens the stream itself and waits this long before asking.
AUDIO_BEFORE_KEY_S = 0.3

# TCI modulation <-> (mode, data). OpenX6X00 also takes fm/wfm (-> nfm) and
# sam/dsb (-> am); it reports only these.
FROM_TCI = {"lsb": ("LSB", False), "usb": ("USB", False), "digl": ("LSB", True),
            "digu": ("USB", True), "cw": ("CW", False), "cwr": ("CW-R", False),
            "am": ("AM", False), "nfm": ("FM", False), "wfm": ("FM", False),
            "sam": ("AM", False)}
TO_TCI = {("LSB", False): "lsb", ("USB", False): "usb", ("LSB", True): "digl",
          ("USB", True): "digu", ("CW", False): "cw", ("CW-R", False): "cwr",
          ("AM", False): "am", ("FM", False): "nfm"}
# agc codes as the profile lists them ([[0, OFF], [1, FAST], [2, SLOW], [3, AUTO]]).
AGC_FROM_TCI = {"off": 0, "fast": 1, "slow": 2, "auto": 3}
AGC_TO_TCI = {v: k for k, v in AGC_FROM_TCI.items()}


def url_of(port):
    """--port as given (`host`, `host:port` or a ws:// URL) -> the WebSocket URL."""
    if port.startswith(("ws://", "wss://")):
        return port
    host, sep, p = port.rpartition(":")
    if not sep or not p.isdigit():
        host, p = port, str(DEFAULT_PORT)
    return f"ws://{host}:{p}"


def panel_url_of(port):
    """--port as given -> the radio's browser-remote WebSocket (same host, PANEL_PORT)."""
    host = url_of(port).split("://", 1)[1].rsplit(":", 1)[0]
    return f"ws://{host}:{PANEL_PORT}/"


def panel_line(data):
    """A remote-server binary frame -> (start Hz, end Hz, scope bytes 0..160), or None
    for anything that is not a whole spectrum frame (its screen and app frames)."""
    if len(data) < PANEL_HDR.size:
        return None
    mark, n, centre, width, _seq = PANEL_HDR.unpack_from(data)
    if mark != PANEL_MARK or not n or not width or len(data) < PANEL_HDR.size + n:
        return None
    db = struct.unpack_from(f"<{n}b", data, PANEL_HDR.size)
    line = bytes(max(0, min(160, v - PANEL_DB_ZERO)) for v in db)
    return centre - width / 2, centre + width / 2, line


def parse(text):
    """'vfo:0,0,7074000;trx:0,false;' -> [('vfo', ['0', '0', '7074000']), ('trx', ['0', 'false'])]."""
    out = []
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        name, _, args = part.partition(":")
        out.append((name.strip().lower(), [a.strip() for a in args.split(",")] if args else []))
    return out


def _true(s):
    return s.lower() in ("true", "1")


def decode_first(payload, frames, channels, fmt):
    """The first channel of a frame as int16 samples (array 'h'), or None for a format TCI lacks."""
    if fmt == FMT_INT16:
        a = array.array("h")
        a.frombytes(payload[:frames * channels * 2])
        return a if channels == 1 else a[::channels]
    if fmt == FMT_FLOAT32:
        f = array.array("f")
        f.frombytes(payload[:frames * channels * 4])
        return array.array("h", (int(max(-1.0, min(1.0, x if x == x else 0.0)) * 32767)
                                 for x in f[::channels]))
    if fmt == FMT_INT32:
        i = array.array("i")
        i.frombytes(payload[:frames * channels * 4])
        return array.array("h", (x >> 16 for x in i[::channels]))
    if fmt == FMT_INT24:
        step = 3 * channels
        return array.array("h", (int.from_bytes(payload[k + 1:k + 3], "little", signed=True)
                                 for k in range(0, frames * step, step)))
    return None


class TciAudio:
    """AudioBridge's interface (subscribe, unsubscribe, play, stop, error) over the radio's TCI stream."""

    def __init__(self, radio):
        self.radio = radio
        self.error = None
        self._listeners = set()
        self._rx = array.array("h")      # 48 kHz samples short of a 16 kHz chunk
        self._out = bytearray()          # 16 kHz bytes short of a CHUNK
        self._tx = array.array("h")      # 48 kHz samples waiting for a TX_CHRONO
        self._tx_last = 0                # the last page sample, for interpolation across writes

    def subscribe(self):
        q = asyncio.Queue(maxsize=25)
        self._listeners.add(q)
        self.radio._want_audio(True)
        return q

    def unsubscribe(self, q):
        self._listeners.discard(q)
        if not self._listeners:
            self.radio._want_audio(False)

    @property
    def listening(self):
        return bool(self._listeners)

    def _fan_out(self, chunk):
        for q in self._listeners:
            if q.full():          # slow client: drop its oldest audio
                q.get_nowait()
            q.put_nowait(chunk)

    def rx_frame(self, rate, samples):
        """RX audio from the radio (int16 samples at rate) -> 20 ms chunks at 16 kHz to listeners."""
        if not self._listeners:
            return
        if rate != RATE:
            # Asked for 48 kHz; a radio that says otherwise isn't one this was built against.
            self.error = f"the radio sends {rate} Hz audio, expected {RATE}"
            return
        self.error = None
        self._rx.extend(samples)
        n = len(self._rx) // RATIO
        src = self._rx
        down = array.array("h", ((src[3 * k] + src[3 * k + 1] + src[3 * k + 2]) // 3 for k in range(n)))
        del self._rx[:n * RATIO]
        self._out += down.tobytes()
        while len(self._out) >= CHUNK:
            self._fan_out(bytes(self._out[:CHUNK]))
            del self._out[:CHUNK]

    async def play(self, pcm: bytes):
        """Page microphone (16 kHz s16le) -> 48 kHz, held for the radio's TX_CHRONO.
        False when the radio is not connected, so a CW ID stops (as AudioBridge's play)."""
        if not self.radio.state["connected"]:
            return False
        a = array.array("h")
        a.frombytes(pcm[:len(pcm) // 2 * 2])
        prev = self._tx_last
        up = array.array("h")
        for s in a:
            up.append(prev + (s - prev) // 3)
            up.append(prev + 2 * (s - prev) // 3)
            up.append(s)
            prev = s
        self._tx_last = prev
        self._tx.extend(up)
        if len(self._tx) > TX_BUFFER_MAX:
            del self._tx[:len(self._tx) - TX_BUFFER_MAX // 2]   # a backlog: keep the delay short
        return True

    def tx_reply(self, length, channels, rate):
        """The TX frame answering a TX_CHRONO asking for `length` samples (of all channels) at
        `rate`: exactly that size, our audio then silence. Mono int16, as asked for at connect."""
        channels = channels if channels in (1, 2) else 1
        frames = length // channels
        if rate != RATE:
            pcm = array.array("h", bytes(frames * 2))     # a rate we didn't ask for: silence, the right size
        else:
            pcm = self._tx[:frames]
            del self._tx[:frames]
            if len(pcm) < frames:
                pcm.extend(array.array("h", bytes((frames - len(pcm)) * 2)))
        if channels == 2:
            st = array.array("h", bytes(frames * 4))
            st[0::2] = pcm
            st[1::2] = pcm
            pcm = st
        head = HDR.pack(0, rate, FMT_INT16, 0, 0, frames * channels, AT_TX, channels, *([0] * 8))
        return head + pcm.tobytes()

    def tx_clear(self):
        del self._tx[:]
        self._tx_last = 0

    async def stop(self):
        self._listeners.clear()


class TciRadio(Radio):
    def __init__(self, caps, port, panel_url=None):
        super().__init__(dict(caps))
        self.url = url_of(port)
        self.panel_url = panel_url or panel_url_of(port)
        self.audio = TciAudio(self)
        self._ws = None
        self._task = None
        self._panel_task = None
        self._panel_said = False    # a failing panel server is logged once, not every retry
        self._caps_cbs = []
        self._audio_on = False
        self._tci_tx = False        # keyed by us with our audio (trx:0,true,tci)
        self._audio_for_tx = False  # the stream was opened by a key, not by a listening page
        self.greeting = {}

    def on_caps(self, cb):
        self._caps_cbs.append(cb)

    async def start(self):
        self._task = asyncio.create_task(self._run(), name="tci")
        self._panel_task = asyncio.create_task(self._panel_run(), name="tci-panel")

    async def stop(self):
        if self._task:
            self._task.cancel()
        if self._panel_task:
            self._panel_task.cancel()
        if self.state["tx"] and self._ws is not None and not self._ws.closed:
            try:
                await asyncio.wait_for(self._ws.send_str("trx:0,false;"), 1)
            except Exception:
                pass
        if self._ws is not None:
            await self._ws.close()

    # -- connection --

    async def _run(self):
        while True:
            try:
                async with aiohttp.ClientSession() as session:
                    # The radio drops a client silent for 60 s; heartbeat pings keep this one talking.
                    async with session.ws_connect(self.url, heartbeat=10, max_msg_size=1 << 20,
                                                  timeout=aiohttp.ClientWSTimeout(ws_close=3)) as ws:
                        self._ws = ws
                        await self._hello()
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                self._text(msg.data)
                            elif msg.type == aiohttp.WSMsgType.BINARY:
                                await self._binary(msg.data)
                            elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSE):
                                break
            except asyncio.CancelledError:
                raise
            except (OSError, aiohttp.ClientError, asyncio.TimeoutError) as e:
                log.warning("TCI %s: %s (retrying)", self.url, e)
            self._ws = None
            self._audio_on = False      # a new connection starts with no audio; _hello asks again
            self._audio_for_tx = False
            # The radio unkeys a client that leaves; nothing of ours is on the air now.
            self._tci_tx = False
            self.audio.tx_clear()
            self._update(connected=False, tx=False, po=0, swr=0, alc=0)
            await asyncio.sleep(3)

    # -- the spectrum, from the radio's browser-remote server (see the module doc) --

    async def _panel_run(self):
        while True:
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(self.panel_url, heartbeat=10, max_msg_size=1 << 20,
                                                  timeout=aiohttp.ClientWSTimeout(ws_close=3)) as ws:
                        for line in PANEL_HELLO:
                            await ws.send_str(line)
                        while True:
                            try:
                                msg = await ws.receive(timeout=PANEL_LOST_S)
                            except asyncio.TimeoutError:
                                self._set_scope(False)      # connected, but no spectrum: say so
                                continue
                            if msg.type == aiohttp.WSMsgType.BINARY:
                                got = panel_line(msg.data)
                                if got:
                                    if not self.caps["scope"]:
                                        log.info("spectrum from %s", self.panel_url)
                                    self._panel_said = False
                                    self._set_scope(True)
                                    self._emit_scope(*got)
                            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                              aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.ERROR):
                                break
                            # Text (its state, meters, spots) is ignored: TCI is this radio's truth.
            except asyncio.CancelledError:
                raise
            except (OSError, aiohttp.ClientError, asyncio.TimeoutError) as e:
                # A radio with its remote server off, or an older firmware: the
                # page keeps its audio spectrum. Said once, then quietly retried.
                if not self._panel_said:
                    log.warning("no spectrum from %s: %s (the page draws its audio; retrying)", self.panel_url, e)
                    self._panel_said = True
            self._set_scope(False)
            await asyncio.sleep(PANEL_RETRY_S)

    def _set_scope(self, on):
        if self.caps["scope"] != on:
            self.caps["scope"] = on
            self._caps_changed()

    async def _send(self, line):
        ws = self._ws
        if ws is None or ws.closed:
            raise ConnectionError("not connected to the radio's TCI server")
        await ws.send_str(line)

    async def _hello(self):
        for line in (f"audio_samplerate:{RATE};", "audio_stream_sample_type:int16;",
                     "audio_stream_channels:1;", "rx_sensors_enable:true;", "tx_sensors_enable:true;"):
            await self._send(line)
        if self.audio.listening:
            self._want_audio(True)

    def _want_audio(self, on):
        if not on and self._tci_tx:
            self._audio_for_tx = True   # the page left mid-transmission: the unkey stops the stream
            return
        if on == self._audio_on or self._ws is None or self._ws.closed:
            return
        self._audio_on = on

        async def send():
            try:
                await self._send(f"{'audio_start' if on else 'audio_stop'}:0;")
            except (ConnectionError, aiohttp.ClientError) as e:
                log.debug("audio %s not sent: %s", "start" if on else "stop", e)   # the reconnect asks again
        asyncio.ensure_future(send())

    # -- what the radio says --

    def _text(self, data):
        for name, a in parse(data):
            try:
                self._one(name, a)
            except (ValueError, IndexError):
                log.debug("could not parse %s:%s", name, ",".join(a))

    def _one(self, name, a):
        if name in ("protocol", "device", "modulations_list"):
            self.greeting[name] = a
        elif name == "vfo_limits" and len(a) >= 2:
            lo, hi = int(a[0]), int(a[1])
            if [lo, hi] != self.caps["freq"] and 0 < lo < hi:
                self.caps["freq"] = [lo, hi]
                self._caps_changed()
        elif name == "ready":
            log.info("TCI %s: %s %s ready", self.url, ",".join(self.greeting.get("device", [])),
                     ",".join(self.greeting.get("protocol", [])))
            self._update(connected=True)
        elif name == "vfo" and len(a) >= 3 and a[0] == "0" and a[1] == "0":
            self._update(freq=int(a[2]))
        elif name == "modulation" and len(a) >= 2:
            mode, data = FROM_TCI.get(a[1].lower(), (None, None))
            if mode:
                self._update(mode=mode, data=data)
        elif name == "trx" and len(a) >= 2:
            on = _true(a[1])
            if not on:
                if self._tci_tx:
                    self.audio.tx_clear()
                self._tci_tx = False
                self._update(tx=False, po=0, swr=0, alc=0)
            else:
                self._update(tx=True)
        elif name == "drive" and a:
            d = int(a[-1])          # drive:0,50; (OpenX6X00) or drive:50; (older TCI)
            self._update(power=round(max(0, min(100, d)) * 255 / 100))
        elif name == "agc_mode" and len(a) >= 2:
            code = AGC_FROM_TCI.get(a[1].lower())
            if code is not None:
                self._update(agc=code)
        elif name == "rx_smeter" and len(a) >= 3:
            # dBm; S9 is -73 dBm on HF.
            self._update(smeter=strength_raw(float(a[2]) + 73))
        elif name == "tx_sensors" and len(a) >= 5:
            # tx_sensors:0,<mic dBm>,<power rms W>,<power peak W>,<swr>[,<alc>];
            watts, swr = float(a[2]), float(a[4])
            self._update(po=po_raw(min(1.0, watts / max(1, self.caps["max_watts"]))), swr=swr_raw(swr))

    async def _binary(self, data):
        if len(data) < HDR.size:
            return
        h = HDR.unpack_from(data)
        rate, fmt, length, kind, channels = h[1], h[2], h[5], h[6], h[7]
        if kind == AT_CHRONO:
            # Answered whatever we hold, silence included: a missing answer unkeys after 500 ms,
            # a wrong-sized one at once. Only while we keyed with our audio.
            if self._tci_tx and self._ws is not None and not self._ws.closed:
                await self._ws.send_bytes(self.audio.tx_reply(length, channels, rate))
        elif kind == AT_RX:
            ch = channels if channels in (1, 2) else 1
            samples = decode_first(data[HDR.size:], length // ch, ch, fmt)
            if samples is not None:
                self.audio.rx_frame(rate, samples)

    def _caps_changed(self):
        from radio import settable
        self._settable = settable(self.caps)
        if self.caps.get("scope_fixed"):
            # The radio keeps its own span and centre/fixed: ours to show, not to set.
            self._settable.pop("scope_mode", None)
            self._settable.pop("scope_span", None)
        for cb in self._caps_cbs:
            cb(self.caps)

    # -- commands --

    async def _apply(self, key, v):
        s = self.state
        if key == "tx":
            if v:
                if not s["connected"]:
                    raise ValueError(f"{self.name}: not connected; nothing keyed")
                self.audio.tx_clear()
                if not self._audio_on:
                    # The radio keys a TCI client only with its audio stream started.
                    self._audio_on = self._audio_for_tx = True
                    await self._send("audio_start:0;")
                    await asyncio.sleep(AUDIO_BEFORE_KEY_S)
                self._tci_tx = True
                await self._send("trx:0,true,tci;")
            else:
                # Always try to unkey, and drop our claim first so no more audio answers a TX_CHRONO.
                self._tci_tx = False
                self.audio.tx_clear()
                try:
                    await self._send("trx:0,false;")
                except ConnectionError:
                    pass        # gone: the radio unkeys a client that leaves
                if self._audio_for_tx:
                    self._audio_for_tx = False
                    if not self.audio.listening:
                        self._want_audio(False)
            # The radio's trx answer is the truth (a refused start comes back false).
            return
        if key == "freq":
            await self._send(f"vfo:0,0,{int(v)};")
        elif key in ("mode", "data"):
            mode = v if key == "mode" else s["mode"]
            data = v if key == "data" else (s["data"] and mode in self.caps["data_modes"])
            name = TO_TCI.get((mode, bool(data) and mode in self.caps["data_modes"]))
            if name is None:
                raise ValueError(f"{self.name}: no TCI modulation for {mode}{' DATA' if data else ''}")
            await self._send(f"modulation:0,{name};")
        elif key == "power":
            await self._send(f"drive:0,{round(v * 100 / 255)};")
        elif key == "agc":
            await self._send(f"agc_mode:0,{AGC_TO_TCI[v]};")
        else:
            raise ValueError(f"{self.name}: {key} isn't available over TCI")
        self._update(**{key: v})

    async def swap_vfo(self):
        raise ValueError(f"{self.name}: there is no VFO B over TCI")

    async def power(self, on: bool):
        raise ValueError(f"{self.name}: TCI can't switch the radio on or off")
