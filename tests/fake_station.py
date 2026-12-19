"""A scripted station for page tests that need the wire itself (2026-12-19,
Companion): the real static/station.html and static/ under webguard.CSP, a
station socket and one socket per radio whose every message the test writes,
and a record of every message the page sends back.

The real station.py with simulated radios (rigbar_page_test and the others)
proves the whole path. This is for what a real server will not do on cue: a
hello without `tx`, an old station that omits `shared_port`, a late frame on
a socket already replaced, a radio socket that stays down. Nothing transmits:
there is no radio, only the messages a page would get from one.

    st = FakeStation(port, hello=lambda: {...}, radio_hello={"a": lambda: {...}})
    st.start()
    st.radio("a", {"t": "state", "d": {"tx": True}})
    st.sent["a"]          # what the page sent radio a (decoded JSON)
    st.stop()

Uses aiohttp in a thread of its own; every call from the test is thread-safe.
"""
import asyncio
import json
import os
import sys
import threading

from aiohttp import WSMsgType, web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import webguard  # noqa: E402

RADIO_PAGE = ("<!doctype html><html><head><meta charset=utf-8><title>radio</title></head>"
              "<body class=fake-radio><p>A fake radio page</p></body></html>")


def scope_frame(start=14_000_000.0, end=14_350_000.0, n=200, peak=None):
    """A radio server's scope frame (type 1: start, end, one byte per bin)."""
    import struct
    vals = bytearray(40 for _ in range(n))
    if peak is not None:
        for i in range(max(0, peak - 2), min(n, peak + 3)):
            vals[i] = 200
    return struct.pack("<Bdd", 1, start, end) + bytes(vals)


class FakeStation:
    def __init__(self, port, hello, radio_hello=None):
        self.port = port
        self.hello = hello                     # () -> dict, the station hello (t added)
        self.radio_hello = dict(radio_hello or {})   # id -> () -> dict or None (no hello)
        self.down = set()                      # radio ids whose socket is refused
        self.station_down = False
        self.sent = {}                         # radio id -> [messages from the page]
        self.station_sent = []                 # messages the page sent the station
        self.radio_connects = {}               # radio id -> sockets opened
        self.station_connects = 0
        # Every open socket, as a server broadcasts to every client: a second
        # window (an iframe in R12) must not take the first window's place.
        self._radio_ws = {}                    # id -> [open sockets]
        self._station_wss = []
        self._loop = None
        self._runner = None
        self._ready = threading.Event()

    # ---------- the server

    async def _index(self, request):
        with open(os.path.join(ROOT, "static", "station.html"), encoding="utf-8") as f:
            return web.Response(text=f.read(), content_type="text/html",
                                headers={"Content-Security-Policy": webguard.CSP, "Cache-Control": "no-store"})

    async def _static(self, request):
        rel = request.match_info["path"]
        full = os.path.realpath(os.path.join(ROOT, "static", rel))
        if not full.startswith(os.path.join(ROOT, "static") + os.sep) or not os.path.isfile(full):
            raise web.HTTPNotFound()
        return web.FileResponse(full, headers={"Cache-Control": "no-store"})

    async def _whoami(self, request):
        return web.json_response({"mode": "open"})

    async def _radio_page(self, request):
        return web.Response(text=RADIO_PAGE, content_type="text/html",
                            headers={"Content-Security-Policy": webguard.CSP})

    async def _station_socket(self, request):
        if self.station_down:
            raise web.HTTPServiceUnavailable()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._station_wss.append(ws)
        self.station_connects += 1
        h = self.hello()
        if h is not None:
            await ws.send_str(json.dumps({"t": "hello", **h}))
        async for m in ws:
            if m.type == WSMsgType.TEXT:
                self.station_sent.append(json.loads(m.data))
        self._station_wss.remove(ws)
        return ws

    async def _radio_socket(self, request):
        rid = request.match_info["rid"]
        if rid in self.down or rid not in self.radio_hello:
            raise web.HTTPServiceUnavailable()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._radio_ws.setdefault(rid, []).append(ws)
        self.radio_connects[rid] = self.radio_connects.get(rid, 0) + 1
        h = self.radio_hello[rid]()
        if h is not None:
            await ws.send_str(json.dumps({"t": "hello", **h}))
        async for m in ws:
            if m.type == WSMsgType.TEXT:
                self.sent.setdefault(rid, []).append(json.loads(m.data))
        self._radio_ws[rid].remove(ws)
        return ws

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        app = web.Application()
        app.router.add_get("/", self._index)
        app.router.add_get("/static/{path:.+}", self._static)
        app.router.add_get("/auth/whoami", self._whoami)
        app.router.add_get("/ws", self._station_socket)
        app.router.add_get("/r/{rid}/ws", self._radio_socket)
        app.router.add_get("/r/{rid}/", self._radio_page)
        self._runner = web.AppRunner(app)
        self._loop.run_until_complete(self._runner.setup())
        self._loop.run_until_complete(web.TCPSite(self._runner, "127.0.0.1", self.port).start())
        self._ready.set()
        self._loop.run_forever()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        if not self._ready.wait(15):
            raise RuntimeError("fake station did not start")
        return self

    def stop(self):
        if not self._loop:
            return

        async def down():
            for ws in [*self._station_wss, *(w for v in self._radio_ws.values() for w in v)]:
                await ws.close()
            await self._runner.cleanup()
        try:
            asyncio.run_coroutine_threadsafe(down(), self._loop).result(10)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)

    # ---------- the test's side

    def _do(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(10)

    def connected(self, rid=None):
        """The station socket (rid None) or radio rid's socket is open now."""
        return bool(self._open(rid))

    def _open(self, rid=None):
        return [w for w in (self._station_wss if rid is None else self._radio_ws.get(rid, [])) if not w.closed]

    def station(self, msg):
        """A message on the station socket; False when none is open."""
        async def go():
            wss = self._open()
            for ws in wss:
                await ws.send_str(json.dumps(msg))
            return bool(wss)
        return self._do(go())

    def radio(self, rid, msg):
        """A message (dict: JSON; bytes: a scope frame) on radio rid's socket."""
        async def go():
            wss = self._open(rid)
            for ws in wss:
                if isinstance(msg, (bytes, bytearray)):
                    await ws.send_bytes(bytes(msg))
                else:
                    await ws.send_str(json.dumps(msg))
            return bool(wss)
        return self._do(go())

    def close_radio(self, rid, refuse=False):
        """Close radio rid's socket; refuse: keep refusing new ones."""
        if refuse:
            self.down.add(rid)

        async def go():
            for ws in self._open(rid):
                await ws.close()
        self._do(go())

    def close_station(self, refuse=False):
        self.station_down = refuse

        async def go():
            for ws in self._open():
                await ws.close()
        self._do(go())

    def commands(self, rid=None):
        """Every message the page sent (one radio, or all), as a flat list."""
        if rid is not None:
            return list(self.sent.get(rid, []))
        return [m for v in self.sent.values() for m in v]
