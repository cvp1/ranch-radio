"""A fake OpenX6X00 TCI server, for tci.py's tests. Nothing here touches a radio.

Behaves as OpenX6X00's src/tci_server.c does (main at 0517ed9bcd, 2026-11-27)
where tci.py depends on it:
  - the greeting (protocol ... vfo_limits ... the client's audio format, vfo,
    modulation, agc_mode, drive, trx) ending `start;` `ready;`, then every
    change broadcast to every client;
  - tune / split_enable answered false (the radio has none over TCI);
  - `trx:0,true,tci;` keys (or is refused, `refuse=True`, as the radio's
    "No" on its screen: answered `trx:0,false;`), then a TX_CHRONO every
    21.3 ms asking for 21.3 ms of audio in the client's format; a TX frame
    of another size than its header says ends the transmission at once; no
    TX audio for 500 ms ends it; the keying client leaving ends it;
  - audio_start: RX audio frames (a 1 kHz tone) in the client's format;
  - rx_smeter every 100 ms receiving, tx_sensors every 200 ms keyed.

Runs its own event loop in a thread: `FakeTci().start()`; `.port`, `.log`
(every text command received), `.keyed`, `.tx_frames_ok`, `.tx_frames_bad`,
`.ended` (why each transmission ended), `.kick()` drops every client.
"""

import asyncio
import math
import struct
import threading
import time

from aiohttp import WSMsgType, web

HDR = struct.Struct("<16I")
AT_RX, AT_TX, AT_CHRONO = 1, 2, 3
FMT_BYTES = {0: 2, 1: 3, 2: 4, 3: 4}
FMT_NAMES = {"int16": 0, "int24": 1, "int32": 2, "float32": 3}
TX_SILENCE_S = 0.5


class FakeTci:
    def __init__(self, refuse=False, limits=(1_800_000, 54_000_000), fixed_drive=False, tx_watts=None):
        self.refuse = refuse
        # fixed_drive: the radio ignores drive sets (as if held at the knob).
        # tx_watts: what tx_sensors reports keyed; None: the drive's share of
        # the X6200's 8 W (50 % = 4.0 W, what it always said before).
        self.fixed_drive, self.tx_watts = fixed_drive, tx_watts
        self.limits = limits
        self.freq, self.mode, self.agc, self.drive = 14_074_000, "usb", "auto", 50
        self.log = []
        self.keyed = False
        self.owner = None
        self.tx_frames_ok = 0
        self.tx_frames_bad = 0
        self.tx_peak = 0
        self.ended = []
        self.clients = {}        # ws -> its format dict
        self.port = None
        self._loop = None
        self._last_audio = 0.0
        self._ready = threading.Event()

    # -- running --

    def start(self):
        threading.Thread(target=self._thread, daemon=True).start()
        self._ready.wait(5)
        return self

    def _thread(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve())
        self._loop.run_forever()

    async def _serve(self):
        app = web.Application()
        app.router.add_get("/", self._ws)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self._loop.create_task(self._ticker())
        self._ready.set()

    def call(self, fn):
        """Run fn on the fake's loop and wait for it."""
        done = threading.Event()
        self._loop.call_soon_threadsafe(lambda: (fn(), done.set()))
        done.wait(3)

    def kick(self):
        async def go():
            for ws in list(self.clients):
                await ws.close()
        asyncio.run_coroutine_threadsafe(go(), self._loop).result(3)

    def drive_knob(self, drive):
        """The drive turned up at the radio itself: the radio says so."""
        def go():
            self.drive = drive
            self._broadcast(f"drive:0,{drive};")
        self.call(go)

    def knob(self, freq):
        """The operator turns the knob: broadcast as the radio does."""
        def go():
            self.freq = freq
            self._broadcast(f"vfo:0,0,{freq};")
        self.call(go)

    # -- wire --

    def _broadcast(self, line):
        for ws in list(self.clients):
            if not ws.closed:
                asyncio.ensure_future(ws.send_str(line))

    async def _ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        fmt = {"rate": 48000, "type": 3, "ch": 2, "samples": 2048, "audio": False,
               "rx": False, "tx": False, "t0": 0.0, "n": 0, "phase": 0.0}
        self.clients[ws] = fmt
        for line in ("protocol:ExpertSDR3,1.9;", "device:OpenX6X00;", "receive_only:false;",
                     "trx_count:1;", "channels_count:1;",
                     f"vfo_limits:{self.limits[0]},{self.limits[1]};", "if_limits:-48000,48000;",
                     "modulations_list:lsb,usb,digl,digu,cw,cwr,am,nfm;",
                     "audio_samplerate:48000;", "audio_stream_sample_type:float32;",
                     "audio_stream_channels:2;", "audio_stream_samples:2048;",
                     f"vfo:0,0,{self.freq};", f"modulation:0,{self.mode};", f"agc_mode:0,{self.agc};",
                     "split_enable:0,false;", f"drive:0,{self.drive};",
                     f"trx:0,{'true' if self.keyed else 'false'};", "start;", "ready;"):
            await ws.send_str(line)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    for part in msg.data.split(";"):
                        if part.strip():
                            await self._command(ws, fmt, part.strip())
                elif msg.type == WSMsgType.BINARY:
                    self._tx_frame(ws, fmt, msg.data)
        finally:
            self.clients.pop(ws, None)
            if self.owner is ws:
                self._end("client left")
        return ws

    async def _command(self, ws, fmt, cmd):
        self.log.append(cmd)
        name, _, args = cmd.partition(":")
        a = args.split(",") if args else []
        if name == "audio_samplerate":
            fmt["rate"] = int(a[0])
        elif name == "audio_stream_sample_type":
            fmt["type"] = FMT_NAMES[a[0]]
        elif name == "audio_stream_channels":
            fmt["ch"] = int(a[0])
        elif name == "audio_start":
            fmt["audio"] = True
            await ws.send_str("audio_start:0;")
        elif name == "audio_stop":
            fmt["audio"] = False
            await ws.send_str("audio_stop:0;")
        elif name == "rx_sensors_enable":
            fmt["rx"] = a[0] == "true"
        elif name == "tx_sensors_enable":
            fmt["tx"] = a[0] == "true"
        elif name == "vfo" and len(a) >= 3:
            self.freq = int(a[2])
            self._broadcast(f"vfo:0,0,{self.freq};")
        elif name == "modulation" and len(a) >= 2:
            self.mode = a[1]
            self._broadcast(f"modulation:0,{self.mode};")
        elif name == "agc_mode" and len(a) >= 2:
            self.agc = a[1]
            self._broadcast(f"agc_mode:0,{self.agc};")
        elif name == "drive" and len(a) >= 2:
            if not self.fixed_drive:
                self.drive = int(a[1])
            self._broadcast(f"drive:0,{self.drive};")
        elif name in ("tune", "split_enable"):
            await ws.send_str(f"{name}:0,false;")
        elif name == "trx" and len(a) >= 2:
            if a[1] == "true":
                # The real radio refuses a client whose audio stream is not started (X6200, 2026-11-30).
                if self.refuse or self.keyed or len(a) < 3 or a[2] != "tci" or not fmt["audio"]:
                    await ws.send_str("trx:0,false;")
                    return
                self.keyed, self.owner = True, ws
                self._last_audio = time.monotonic()
                fmt["t0"], fmt["n"] = time.monotonic(), 0
                self._broadcast("trx:0,true;")
            elif self.owner is ws:
                self._end("unkeyed")

    def _end(self, why):
        if not self.keyed:
            return
        self.keyed, self.owner = False, None
        self.ended.append(why)
        self._broadcast("trx:0,false;")

    def _tx_frame(self, ws, fmt, data):
        if ws is not self.owner or not self.keyed or len(data) < HDR.size:
            return
        h = HDR.unpack_from(data)
        if h[6] != AT_TX:
            return
        n, bps, payload = h[5], FMT_BYTES.get(h[2], 0), len(data) - HDR.size
        if not bps or payload not in (n * bps, 2 * n * bps):
            self.tx_frames_bad += 1
            self._end("bad frame size")
            return
        self.tx_frames_ok += 1
        self._last_audio = time.monotonic()
        if h[2] == 0:
            pcm = struct.unpack_from(f"<{n}h", data, HDR.size)
            self.tx_peak = max(self.tx_peak, max((abs(s) for s in pcm), default=0))

    # -- the radio's clocks --

    async def _ticker(self):
        last_meter = last_sens = 0.0
        while True:
            await asyncio.sleep(0.005)
            now = time.monotonic()
            if self.keyed and now - self._last_audio > TX_SILENCE_S:
                self._end("no TX audio for 500 ms")
            for ws, fmt in list(self.clients.items()):
                if ws.closed:
                    continue
                frames = fmt["rate"] * 512 // 24000
                if self.keyed and ws is self.owner:
                    due = fmt["t0"] + fmt["n"] * frames / fmt["rate"]
                    if now >= due:
                        fmt["n"] += 1
                        await ws.send_bytes(HDR.pack(0, fmt["rate"], fmt["type"], 0, 0,
                                                     frames * fmt["ch"], AT_CHRONO, fmt["ch"], *([0] * 8)))
                if fmt["audio"] and not self.keyed:
                    await ws.send_bytes(self._rx_frame(fmt, frames // 4))
            if now - last_meter >= 0.1 and not self.keyed:
                last_meter = now
                for ws, fmt in list(self.clients.items()):
                    if fmt["rx"] and not ws.closed:
                        await ws.send_str("rx_smeter:0,0,-73;")
            if now - last_sens >= 0.2 and self.keyed:
                last_sens = now
                for ws, fmt in list(self.clients.items()):
                    if fmt["tx"] and not ws.closed:
                        w = self.tx_watts if self.tx_watts is not None else self.drive * 8 / 100
                        await ws.send_str(f"tx_sensors:0,-20.0,{w:.1f},{w:.1f},1.50,0.0;")

    def _rx_frame(self, fmt, frames):
        """frames of a 1 kHz tone, half scale, in the client's format (int16 or float32)."""
        step = 2 * math.pi * 1000 / fmt["rate"]
        vals = []
        for _ in range(frames):
            v = 0.5 * math.sin(fmt["phase"])
            fmt["phase"] = (fmt["phase"] + step) % (2 * math.pi)
            vals += [v] * fmt["ch"]
        if fmt["type"] == 0:
            body = struct.pack(f"<{len(vals)}h", *(int(v * 32767) for v in vals))
        else:
            body = struct.pack(f"<{len(vals)}f", *vals)
        return HDR.pack(0, fmt["rate"], fmt["type"], 0, 0, len(vals), AT_RX, fmt["ch"], *([0] * 8)) + body


PANEL_HDR = struct.Struct("<HHIII")


class FakePanel:
    """A fake of OpenX6X00's browser-remote server (port 50002), the part tci.py
    reads: src/remote_server.c (main at e96d159, 2026-12-05). A client that sent
    `panel 1` gets a state line and spectrum frames, {u16 0xFFFF, u16 bins,
    u32 centre, u32 width, u32 seq} + int8 dB a bin, every `every` s while
    `sending`; every client also gets a screen frame ({u16 w, u16 h, u32 seq} +
    JPEG bytes) until it says `screen 0`. A carrier sits at bin 512.

    `.log` (every text line received), `.screens_sent`, `.sending`, `.kick()`."""

    BINS, CENTRE, WIDTH = 1024, 14_237_000, 100_000

    def __init__(self, every=0.05):
        self.every = every
        self.log = []
        self.sending = True
        self.screens_sent = 0
        self.clients = {}       # ws -> {"panel": bool, "screen": bool}
        self.port = None
        self._loop = None
        self._seq = 0
        self._ready = threading.Event()

    def start(self):
        threading.Thread(target=self._thread, daemon=True).start()
        self._ready.wait(5)
        return self

    def _thread(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve())
        self._loop.run_forever()

    async def _serve(self):
        app = web.Application()
        app.router.add_get("/", self._ws)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self._loop.create_task(self._ticker())
        self._ready.set()

    def kick(self):
        async def go():
            for ws in list(self.clients):
                await ws.close()
        asyncio.run_coroutine_threadsafe(go(), self._loop).result(3)

    def frame(self):
        self._seq += 1
        db = [-110] * self.BINS
        db[512] = -60
        return PANEL_HDR.pack(0xFFFF, self.BINS, self.CENTRE, self.WIDTH, self._seq) + struct.pack(f"<{self.BINS}b", *db)

    async def _ticker(self):
        while True:
            await asyncio.sleep(self.every)
            for ws, c in list(self.clients.items()):
                if ws.closed:
                    continue
                if c["screen"]:
                    self.screens_sent += 1
                    await ws.send_bytes(struct.pack("<HHI", 800, 480, self._seq) + b"\xff\xd8 not really a jpeg")
                if c["panel"] and self.sending:
                    await ws.send_bytes(self.frame())

    async def _ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        c = {"panel": False, "screen": True}
        self.clients[ws] = c
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                line = msg.data.strip()
                self.log.append(line)
                if line == "screen 0":
                    c["screen"] = False
                elif line == "panel 1":
                    c["panel"] = True
                    await ws.send_str('state {"freq":14237000,"mode":2}')
                elif line == "panel 0":
                    c["panel"] = False
        finally:
            self.clients.pop(ws, None)
        return ws
