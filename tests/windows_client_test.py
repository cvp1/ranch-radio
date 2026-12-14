#!/usr/bin/env python3
"""The Windows client (windows/rr_client.py) against a fake station over real TLS.

Covers:
  - config shapes: a usable config passes, each bad field is named
  - device choice: name match in any case, the direction's channels, WASAPI
    before MME before DirectSound
  - RX buffer: silent until primed, capped, primed again after an underrun
  - TX framing: 20 ms frames, silent frames never sent, bounded queue
  - the pin: the fingerprint read is the certificate's; a different pin is
    refused and no audio flows (negative control)
  - receive: frames from /r/<radio>/audio reach the buffer
  - TX off by default: audio fed in is never sent (negative control for TX on)
  - TX on: frames reach the station
  - a kept token signs in through /auth/login; the audio socket carries the
    cookie; a refused token stops (no retry loop at speed)
  - rigctl: 'f' read and parsed, a non-number refused
  - check: certificate, audio and rigctl together say ok
  - Windows only: Credential Manager write, read, delete

    python3 tests/windows_client_test.py
"""
import asyncio
import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "windows"))
sys.path.insert(0, str(ROOT / "tests"))
import rr_client as rc  # noqa: E402
import testkit  # noqa: E402
from aiohttp import web  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      got  {got!r}\n      want {want!r}"))


def skip(name, why):
    print(f"skip  {name}: {why}")


TONE = bytes([0x10, 0x20]) * (rc.FRAME // 2)       # a non-silent 20 ms frame
GOOD = {"station": "linux-station", "port": 7300, "radio": "ic7300", "rigctl_port": 4532,
        "cert_sha256": "a" * 64, "rx_device": "CABLE Input", "tx_device": None}

# --- pure parts -----------------------------------------------------------------

check("a usable config has no problems", rc.check_config(GOOD), [])
bad = dict(GOOD, station="x; rm -rf /", radio="../etc", port=0, cert_sha256="zz", tx_device="  ")
got = rc.check_config(bad)
check("each bad field is named", [g.split(":")[0] for g in got],
      ["station", "radio", "port", "cert_sha256", "tx_device"])
check("a bool is not a port", rc.check_config(dict(GOOD, port=True)), ["port: a port number"])
check("the audio URL is the station's per-radio route", rc.audio_url(GOOD),
      "wss://linux-station:7300/r/ic7300/audio")

APIS = [{"name": "MME"}, {"name": "Windows DirectSound"}, {"name": "Windows WASAPI"}, {"name": "Windows WDM-KS"}]
DEVS = [{"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 0, "max_output_channels": 2, "max_input_channels": 0},
        {"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 1, "max_output_channels": 2, "max_input_channels": 0},
        {"name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 2, "max_output_channels": 2, "max_input_channels": 0},
        {"name": "CABLE Input (VB-Audio Point)", "hostapi": 3, "max_output_channels": 2, "max_input_channels": 0},
        {"name": "CABLE Output (VB-Audio Virtual Cable)", "hostapi": 2, "max_output_channels": 0, "max_input_channels": 2},
        {"name": "Speakers", "hostapi": 2, "max_output_channels": 2, "max_input_channels": 0}]
check("output devices by name, WASAPI then MME then DirectSound then the rest",
      rc.device_candidates(DEVS, APIS, "cable input", "output"), [2, 0, 1, 3])
check("an input name never picks an output-only device",
      rc.device_candidates(DEVS, APIS, "CABLE Input", "input"), [])
check("the recording end is an input", rc.device_candidates(DEVS, APIS, "CABLE Output", "input"), [4])

j = rc.Jitter(cap_ms=100, prefill_ms=40)
check("silent until primed", j.pull(4), bytes(4))
j.push(TONE)                                          # 20 ms: under the 40 ms prefill
check("still silent under the prefill", j.pull(4), bytes(4))
j.push(TONE)
check("plays once primed", j.pull(4), TONE[:4])
j.push(TONE * 10)                                     # 200 ms into a 100 ms cap
check("capped at 100 ms", len(j.buf), 3200)
check("what the cap dropped is counted", j.dropped > 0, True)
j.pull(len(j.buf) + 2)
check("an underrun is counted and unprimes", (j.underruns, j.primed), (1, False))

t = rc.TxFramer(maxlen=3)
t.feed(bytes(rc.FRAME) + TONE[:100])
check("a silent frame is not queued", len(t.frames), 0)
t.feed(TONE[100:])
check("a whole tone frame is queued", list(t.frames), [TONE])
t.feed(TONE * 4)
check("bounded: the oldest go", (len(t.frames), t.dropped), (3, 2))

check("full-scale-ish level", rc.level_dbfs(bytes([0xff, 0x7f]) * 160), -0.0)
check("silence is -120 dBFS", rc.level_dbfs(bytes(320)), -120.0)

# --- a fake station over TLS ------------------------------------------------------


def find_openssl():
    for c in (shutil.which("openssl"), r"C:\Program Files\Git\usr\bin\openssl.exe",
              r"C:\Program Files\Git\mingw64\bin\openssl.exe"):
        if c and os.path.exists(c):
            return c
    return None


class FakeStation:
    """What the client meets: /api/radios, /auth/login, /auth/whoami, and a
    radio's /audio sending a tone frame every 20 ms. With token set it is in
    readonly-lan mode: operator only with the login cookie."""

    def __init__(self, cert, key, token=None):
        self.cert, self.key, self.token = cert, key, token
        self.tx_frames = 0
        self.ws_cookies = []
        self.logins = 0

    def role(self, request):
        if self.token is None:
            return "operator"
        return "operator" if request.cookies.get("rr_session") == "ok" else "readonly"

    async def start(self):
        app = web.Application()

        async def radios(request):
            return web.json_response({"station": "linux-station", "radios": [{"id": "ic7300", "name": "IC-7300", "present": True}]})

        async def login(request):
            self.logins += 1
            body = await request.json()
            if self.token is None:
                return web.json_response({"role": "operator", "mode": "open"})
            if body.get("token") != self.token:
                return web.json_response({"error": "wrong token"}, status=401)
            r = web.json_response({"role": "operator"})
            r.set_cookie("rr_session", "ok", path="/")
            return r

        async def whoami(request):
            return web.json_response({"role": self.role(request)})

        async def audio(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            self.ws_cookies.append(request.cookies.get("rr_session"))

            async def out():
                while not ws.closed:
                    await ws.send_bytes(TONE)
                    await asyncio.sleep(0.02)
            task = asyncio.ensure_future(out())
            try:
                async for m in ws:
                    if m.type == web.WSMsgType.BINARY:
                        self.tx_frames += 1
            finally:
                task.cancel()
            return ws

        app.router.add_get("/api/radios", radios)
        app.router.add_post("/auth/login", login)
        app.router.add_get("/auth/whoami", whoami)
        app.router.add_get("/r/ic7300/audio", audio)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(self.cert, self.key)
        self.port = testkit.free_port()
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port, ssl_context=ctx).start()

    async def stop(self):
        await self.runner.cleanup()


async def fake_rigctl(answer):
    async def handle(r, w):
        if (await r.readline()).strip() == b"f":
            w.write(answer)
            await w.drain()
        w.close()
    port = testkit.free_port()
    server = await asyncio.start_server(handle, "127.0.0.1", port)
    return server, port


class Creds:
    def __init__(self, token=None):
        self.token = token

    def get(self, target):
        return self.token


async def run_for(bridge, seconds):
    stop = asyncio.Event()
    task = asyncio.ensure_future(bridge.run(stop))
    await asyncio.sleep(seconds)
    stop.set()
    if bridge.ws is not None:
        await bridge.ws.close()
    await asyncio.wait([task], timeout=5)


async def network_tests(cert, key, fp):
    st = FakeStation(cert, key)
    await st.start()
    cfg = dict(GOOD, station="127.0.0.1", port=st.port, cert_sha256=fp)
    try:
        got_fp, _ = await asyncio.to_thread(rc.cert_fingerprint, "127.0.0.1", st.port)
        check("the fingerprint read is the certificate's", got_fp, fp)

        b = rc.Bridge(cfg, creds=Creds())
        b_task = asyncio.ensure_future(run_for(b, 0.6))
        await asyncio.sleep(0.3)
        for _ in range(5):                       # as if the cable carried audio
            b._tx_feed(TONE)
        await b_task
        check("receive: frames reach the buffer", b.state["rx_frames"] > 5, True)
        check("TX off by default: nothing sent", st.tx_frames, 0)

        b = rc.Bridge(dict(cfg, tx_device="CABLE-A Output"), creds=Creds())
        b_task = asyncio.ensure_future(run_for(b, 0.6))
        await testkit_wait(lambda: b.ws is not None)
        for _ in range(5):
            b._tx_feed(TONE)
        await asyncio.sleep(0.2)
        await b_task
        check("TX on: frames reach the station", st.tx_frames, 5)

        st.tx_frames = 0
        b = rc.Bridge(dict(cfg, cert_sha256="b" * 64), creds=Creds())
        await run_for(b, 0.4)
        check("a different pin: refused", "does not match the pinned one" in (b.state["last_error"] or ""), True)
        check("a different pin: no audio", b.state["rx_frames"], 0)

        cfg_ok = dict(cfg)
        rig, rig_port = await fake_rigctl(b"14074000\n")
        check("rigctl f read", await asyncio.to_thread(rc.rigctl_freq, "127.0.0.1", rig_port), 14074000)
        check("check: certificate, audio and rigctl all ok",
              await rc._check(dict(cfg_ok, rigctl_port=rig_port), 0.6), True)
        rig.close()
        rig, rig_port = await fake_rigctl(b"RPRT -1\n")
        try:
            await asyncio.to_thread(rc.rigctl_freq, "127.0.0.1", rig_port)
            check("rigctl error refused", "no error", "ValueError")
        except ValueError:
            check("rigctl error refused", True, True)
        rig.close()
    finally:
        await st.stop()
    await status_port_tests(cfg)

    st = FakeStation(cert, key, token="s3cret-token-123")
    await st.start()
    cfg = dict(GOOD, station="127.0.0.1", port=st.port, cert_sha256=fp, tx_device="CABLE-A Output")
    try:
        b = rc.Bridge(cfg, creds=Creds("s3cret-token-123"))
        await run_for(b, 0.4)
        check("a kept token signs in: operator", b.state["role"], "operator")
        check("the audio socket carries the session cookie", st.ws_cookies[-1:], ["ok"])

        b = rc.Bridge(cfg, creds=Creds())
        await run_for(b, 0.4)
        check("no token on a readonly-lan station: readonly", b.state["role"], "readonly")

        st.logins = 0
        b = rc.Bridge(cfg, creds=Creds("wrong-token-xyz"))
        await run_for(b, 0.5)
        check("a refused token is said", "refused the stored token" in (b.state["last_error"] or ""), True)
        check("and not retried at speed", st.logins, 1)
    finally:
        await st.stop()


class FakeSd:
    """No sound devices: _serve's bridge is never run in these checks."""


async def status_port_tests(cfg):
    """The single-instance lock says "already running" only when a client
    answers; a port taken by anything else (WSL mirrored mode's reservation
    on GamePC, 2026-12-13) is a named error."""
    import logging
    import socket as so
    seen = []

    class Grab(logging.Handler):
        def emit(self, r):
            seen.append(r.getMessage())
    rc.log.addHandler(Grab())

    check("the default status port is below every ephemeral range", rc.STATUS_PORT < 32768, True)
    check("status_port: null is the default", rc.check_config(dict(GOOD, status_port=None)), [])
    check("status_port: a port number", rc.check_config(dict(GOOD, status_port=70000)),
          ["status_port: a port number"])

    # A stranger holds the port (a plain listener that is not a client).
    port = testkit.free_port()
    stranger = so.socket()
    stranger.bind(("127.0.0.1", port))
    stranger.listen(1)
    try:
        code = await rc._serve(dict(cfg, status_port=port), sd=FakeSd(), bridge_run=False)
        check("a port held by something else: not 'already running'", code, 4)
        check("the real error is logged, with the WSL hint",
              any("cannot listen on" in m and "mirrored" in m for m in seen), True)
        check("never mistaken for a duplicate client", any("already running" in m for m in seen), False)
    finally:
        stranger.close()

    # A real client holds it: the second one says so.
    port = testkit.free_port()
    first = asyncio.ensure_future(rc._serve(dict(cfg, status_port=port), sd=FakeSd(), bridge_run=False))
    # bridge_run=False returns at once; hold the port with a live status server instead.
    from aiohttp import web as w
    app = w.Application()

    async def status(request):
        return w.json_response({"client": rc.CLIENT_MARK, "radio": "ic7300"})
    app.router.add_get("/status", status)
    runner = w.AppRunner(app)
    await first
    await runner.setup()
    await w.TCPSite(runner, "127.0.0.1", port).start()
    try:
        seen.clear()
        code = await rc._serve(dict(cfg, status_port=port), sd=FakeSd(), bridge_run=False)
        check("a client on the port: 'already running'", (code, any("already running" in m for m in seen)), (3, True))
        check("status reads it", (await asyncio.to_thread(rc.read_status, port) or {}).get("radio"), "ic7300")
    finally:
        await runner.cleanup()
    check("nothing on the port: status is None", await asyncio.to_thread(rc.read_status, testkit.free_port(), 1.0),
          None)


def make_ca_chain(openssl, d):
    """A name-constrained LAN CA and a leaf it issued, as a station has
    (certs/ca): the served file is leaf then CA."""
    def run(*a):
        subprocess.run([openssl, *a], check=True, capture_output=True, cwd=d)
    run("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=test LAN CA",
        "-keyout", "ca.key", "-out", "ca.pem",
        "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-addext", "nameConstraints=critical,permitted;IP:127.0.0.1/255.255.255.255")
    run("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=test station", "-keyout", "leaf.key", "-out", "leaf.csr")
    Path(d, "ext").write_text("basicConstraints=critical,CA:FALSE\nsubjectAltName=IP:127.0.0.1\n")
    run("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial",
        "-days", "1", "-out", "leaf.pem", "-extfile", "ext")
    Path(d, "chain.pem").write_text(Path(d, "leaf.pem").read_text() + Path(d, "ca.pem").read_text())
    der = lambda f: ssl.PEM_cert_to_DER_cert(Path(d, f).read_text())  # noqa: E731
    return os.path.join(d, "chain.pem"), os.path.join(d, "leaf.key"), der("leaf.pem"), der("ca.pem")


async def chain_tests(openssl, self_cert, self_key):
    """pair keeps what -TrustCert needs: the CA after the leaf (Windows anchors
    only at a self-signed certificate: GamePC, 2026-12-13), and no stale CA
    once the station is self-signed."""
    import argparse
    with tempfile.TemporaryDirectory() as d:
        chain, key, leaf_der, ca_der = make_ca_chain(openssl, d)
        st = FakeStation(chain, key)
        await st.start()
        try:
            got = await asyncio.to_thread(rc.server_chain, "127.0.0.1", st.port)
            check("the chain read is leaf then CA", got, [leaf_der, ca_der])
            cfgp = Path(d, "cfg", "client.json")
            fp = hashlib.sha256(leaf_der).hexdigest()
            ns = argparse.Namespace(config=str(cfgp), station="127.0.0.1", port=st.port, radio=None,
                                    rigctl_port=None, rx_device=None, tx_device=None, expect_sha256=fp, yes=False)
            await asyncio.to_thread(rc.cmd_pair, ns)
            check("pair pins the leaf, not the CA", json.loads(cfgp.read_text())["cert_sha256"], fp)
            check("pair keeps the leaf", ssl.PEM_cert_to_DER_cert(Path(cfgp.parent, "station.pem").read_text()), leaf_der)
            check("pair keeps the CA beside it",
                  ssl.PEM_cert_to_DER_cert(Path(cfgp.parent, "station-ca.pem").read_text()), ca_der)
        finally:
            await st.stop()
        st = FakeStation(self_cert, self_key)
        await st.start()
        try:
            fp = hashlib.sha256(ssl.PEM_cert_to_DER_cert(Path(self_cert).read_text())).hexdigest()
            ns = argparse.Namespace(config=str(cfgp), station="127.0.0.1", port=st.port, radio=None,
                                    rigctl_port=None, rx_device=None, tx_device=None, expect_sha256=fp, yes=False)
            await asyncio.to_thread(rc.cmd_pair, ns)
            check("a self-signed station: no stale CA left beside it", Path(cfgp.parent, "station-ca.pem").exists(), False)
        finally:
            await st.stop()


async def testkit_wait(pred, timeout=4.0):
    for _ in range(int(timeout / 0.02)):
        if pred():
            return True
        await asyncio.sleep(0.02)
    return False


openssl = find_openssl()
if openssl is None:
    skip("the network tests", "no openssl to make a test certificate")
else:
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = os.path.join(tmp, "cert.pem"), os.path.join(tmp, "key.pem")
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=client-test", "-keyout", key, "-out", cert],
                       check=True, capture_output=True)
        der = ssl.PEM_cert_to_DER_cert(Path(cert).read_text())
        asyncio.run(network_tests(cert, key, hashlib.sha256(der).hexdigest()))
        asyncio.run(chain_tests(openssl, cert, key))

# --- Windows Credential Manager ---------------------------------------------------

if sys.platform == "win32":
    store = rc.WinCred()
    target = rc.CRED_PREFIX + f"test-{os.getpid()}"
    check("nothing there yet", store.get(target), None)
    store.set(target, "tök€n-123456")
    check("read back what was written", store.get(target), "tök€n-123456")
    store.delete(target)
    check("deleted", store.get(target), None)
else:
    skip("Credential Manager", "Windows only")

print("FAIL" if fails else "ok", f"({fails} failed)" if fails else "")
sys.exit(1 if fails else 0)
