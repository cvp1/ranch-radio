"""TCI support (OpenX6X00 on a Xiegu X6200): the real TciRadio against tests/fake_tci.py.

Covers:
  - the wire helpers: URL from --port, `name:args;` parsing, int16/float32
    frame decode, the TX reply's exact size (mono and stereo, padded with
    silence) and the 16 -> 48 kHz microphone path;
  - server.py --rig openx6200 on the fake: the audio format and sensors asked
    for at connect, the radio's vfo_limits taken, frequency and modes (DATA
    as digu/digl) set over rigctl the way JTDX does, a knob turn seen;
  - keying: trx:0,true,tci, every TX_CHRONO answered with a frame of the
    right size (the fake ends a transmission on a wrong size or 500 ms
    without audio), unkey on T 0, the server's --tx-timeout unkeying, a
    start the radio refuses reading back as not keyed;
  - the connection dropped while keyed: the radio unkeys (client left), the
    server reconnects and does not key again;
  - receive audio to the page: a 1 kHz tone from the radio arrives as 20 ms
    chunks of 16 kHz audio; audio_stop once the page leaves;
  - the spectrum from the radio's remote server (tests/fake_tci.FakePanel):
    the frame helper (dB -> 0..160, centre +- width/2, screen frames refused),
    then TciRadio on both fakes: it sends `screen 0` and `panel 1` and never
    anything else there, claims a scope only once a frame has come, emits
    the radio's span with the carrier where the radio put it, drops the claim
    when frames stop (connected) or the server goes, takes it back on the
    next frame, and offers no span or centre/fixed setting (scope_fixed).

No transmitting: the fake is all there is.

    .venv/bin/python tests/tci_test.py          (ONLY=<name part> to pick one)
"""
import array
import asyncio
import math
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import aiohttp

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

import tci  # noqa: E402
from fake_tci import FakePanel, FakeTci  # noqa: E402
from testkit import free_port, wait_for  # noqa: E402

TX_TIMEOUT = 4
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))
    return ok


def check_true(name, cond, detail=""):
    global fails
    fails += not cond
    print(f"{'ok  ' if cond else 'FAIL'}  {name:58} {detail}")
    return cond


def expect(label, get, want, timeout=8.0):
    wait_for(lambda: get() == want, timeout)
    return check(label, get(), want)


class Client:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.f = self.s.makefile("r")

    def cmd(self, line, nlines=1):
        self.s.sendall((line + "\n").encode())
        return [self.f.readline().strip() for _ in range(nlines)]

    def close(self):
        self.f.close()
        self.s.close()


class Rig:
    """fake TCI radio + server.py --rig openx6200 on it, for one scenario."""

    def __init__(self, *extra, audio=False, **fake):
        self.fake = FakeTci(**fake).start()
        self.rport, self.web = free_port(), free_port()
        self.out = None
        self.proc = subprocess.Popen(
            [sys.executable, "server.py", "--rig", "openx6200", "--port", f"127.0.0.1:{self.fake.port}",
             *([] if audio else ["--no-audio"]),
             "--listen", str(self.web), "--host", "127.0.0.1", "--rigctl-host", "127.0.0.1",
             "--rigctl-port", str(self.rport), "--tx-timeout", str(TX_TIMEOUT), "-v", *extra],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.lines = []
        threading.Thread(target=self._read_log, daemon=True).start()
        up = (self.wait_log("rigctl listener on", timeout=30) and self.wait_log("ready", timeout=30)
              and wait_for(lambda: "tx_sensors_enable:true" in self.fake.log, 10))
        if not up:
            check_true("server started and greeted the radio", False, "".join(self.lines)[-800:])

    def _read_log(self):
        for line in self.proc.stdout:
            self.lines.append(line)

    def wait_log(self, text, since=0, timeout=10.0):
        return wait_for(lambda: any(text in l for l in self.lines[since:]), timeout)

    def client(self):
        return Client(self.rport)

    def close(self):
        self.proc.send_signal(signal.SIGTERM)
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.out = "".join(self.lines)
        return self.out


# -- the wire helpers, in-process --

def test_helpers():
    check("url: bare host gets 50001", tci.url_of("x6200.local"), "ws://x6200.local:50001")
    check("url: host:port", tci.url_of("192.168.1.50:50001"), "ws://192.168.1.50:50001")
    check("url: ws:// kept", tci.url_of("ws://radio:5"), "ws://radio:5")
    check("parse: two commands in one message", tci.parse("vfo:0,0,7074000;trx:0,false;"),
          [("vfo", ["0", "0", "7074000"]), ("trx", ["0", "false"])])
    check("parse: bare command, upper case", tci.parse("READY;"), [("ready", [])])

    i16 = array.array("h", [100, -100, 200, -200]).tobytes()
    check("decode int16 stereo: first channel", list(tci.decode_first(i16, 2, 2, tci.FMT_INT16)), [100, 200])
    f32 = array.array("f", [0.5, 0.0, -1.5, 0.0]).tobytes()
    check("decode float32 stereo: first channel, clipped", list(tci.decode_first(f32, 2, 2, tci.FMT_FLOAT32)),
          [16383, -32767])

    class R:
        state = {"connected": True}
    a = tci.TciAudio(R())
    asyncio.run(a.play(array.array("h", [3000] * 160).tobytes()))     # 10 ms at 16 kHz
    frame = a.tx_reply(1024, 1, 48_000)
    h = tci.HDR.unpack_from(frame)
    check("tx reply: header length/type/channels/rate", (h[5], h[6], h[7], h[1]), (1024, tci.AT_TX, 1, 48_000))
    check("tx reply: payload exactly length samples", len(frame) - tci.HDR.size, 1024 * 2)
    pcm = array.array("h")
    pcm.frombytes(frame[tci.HDR.size:])
    check("tx reply: 10 ms of audio upsampled to 480 samples", sum(1 for s in pcm[:480] if s), 480)
    check("tx reply: then silence", any(pcm[480:]), False)
    st = a.tx_reply(2048, 2, 48_000)
    check("tx reply stereo: payload 2048 samples", len(st) - tci.HDR.size, 2048 * 2)
    a.tx_clear()
    check("tx reply after clear: silence", any(array.array("h", a.tx_reply(1024, 1, 48_000)[tci.HDR.size:])), False)


# -- server.py on the fake --

def test_connect_and_control():
    r = Rig()
    try:
        log = r.fake.log
        for want in ("audio_samplerate:48000", "audio_stream_sample_type:int16", "audio_stream_channels:1",
                     "rx_sensors_enable:true"):
            check_true(f"asked at connect: {want}", want in log)
        c = r.client()
        check("rigctl f reads the radio's vfo", c.cmd("f"), ["14074000"])
        c.cmd("F 7074000")
        expect("F sets the radio's vfo", lambda: r.fake.freq, 7_074_000)
        c.cmd("M PKTUSB 2400")
        expect("PKTUSB is digu", lambda: r.fake.mode, "digu")
        check("m reads PKTUSB back", c.cmd("m", 2)[0], "PKTUSB")
        c.cmd("M LSB 2400")
        expect("LSB is lsb", lambda: r.fake.mode, "lsb")
        r.fake.knob(14_250_000)
        expect("a knob turn reaches rigctl", lambda: c.cmd("f"), ["14250000"])
        check_true("never keyed", not r.fake.ended and not r.fake.keyed)
        c.close()
    finally:
        r.close()


def test_key_answers_every_chrono_and_unkeys():
    r = Rig()
    try:
        c = r.client()
        c.cmd("T 1")
        expect("T 1 keys the radio with TCI audio", lambda: r.fake.keyed, True)
        check_true("as trx:0,true,tci", "trx:0,true,tci" in r.fake.log)
        expect("t reads keyed", lambda: c.cmd("t"), ["1"])
        time.sleep(1.5)                         # three times the radio's 500 ms silence limit
        check("still keyed after 1.5 s (every TX_CHRONO answered)", r.fake.keyed, True)
        check_true("~70 TX frames answered", r.fake.tx_frames_ok >= 50, f"{r.fake.tx_frames_ok}")
        check("no frame of the wrong size", r.fake.tx_frames_bad, 0)
        c.cmd("T 0")
        expect("T 0 unkeys", lambda: r.fake.keyed, False)
        check("ended by our unkey", r.fake.ended, ["unkeyed"])
        expect("t reads unkeyed", lambda: c.cmd("t"), ["0"])
        c.close()
    finally:
        r.close()


def test_tx_timeout_unkeys():
    r = Rig()
    try:
        c = r.client()
        c.cmd("T 1")
        expect("keyed", lambda: r.fake.keyed, True)
        expect(f"--tx-timeout {TX_TIMEOUT} unkeys it", lambda: r.fake.keyed, False, timeout=TX_TIMEOUT + 6)
        check("by the server's unkey, not the radio's silence limit", r.fake.ended, ["unkeyed"])
        c.close()
    finally:
        r.close()


def test_refused_start_reads_unkeyed():
    r = Rig(refuse=True)
    try:
        c = r.client()
        c.cmd("T 1")
        check_true("asked", wait_for(lambda: "trx:0,true,tci" in r.fake.log, 5))
        time.sleep(0.5)
        check("the radio said No: not keyed", r.fake.keyed, False)
        check("t reads unkeyed", c.cmd("t"), ["0"])
        c.close()
    finally:
        r.close()


def test_drop_while_keyed_does_not_rekey():
    r = Rig()
    try:
        c = r.client()
        c.cmd("T 1")
        expect("keyed", lambda: r.fake.keyed, True)
        r.fake.kick()
        expect("the radio unkeys a client that leaves", lambda: r.fake.ended, ["client left"])
        check_true("server reconnects", wait_for(lambda: len(r.fake.clients) == 1, 15))
        time.sleep(1)
        check("not keyed again after the reconnect", r.fake.keyed, False)
        check("trx true sent once", r.fake.log.count("trx:0,true,tci"), 1)
        c.close()
    finally:
        r.close()


def test_rx_audio_to_page():
    r = Rig(audio=True)
    try:
        async def listen():
            async with aiohttp.ClientSession() as s:
                async with s.ws_connect(f"http://127.0.0.1:{r.web}/audio") as ws:
                    got = []
                    end = time.monotonic() + 5
                    while len(got) < 25 and time.monotonic() < end:
                        msg = await asyncio.wait_for(ws.receive(), 5)
                        if msg.type == aiohttp.WSMsgType.BINARY:
                            got.append(msg.data)
                    # The radio drops the connection while the page listens: audio comes back.
                    await asyncio.get_running_loop().run_in_executor(None, r.fake.kick)
                    after = 0
                    end = time.monotonic() + 15
                    while after < 10 and time.monotonic() < end:
                        try:
                            msg = await asyncio.wait_for(ws.receive(), 2)
                        except TimeoutError:
                            continue
                        if msg.type == aiohttp.WSMsgType.BINARY:
                            after += 1
                    return got, after
        chunks, after = asyncio.run(listen())
        check_true("audio back after the radio dropped the connection", after >= 10, f"{after} chunks")
        check("audio_start asked again on the new connection", r.fake.log.count("audio_start:0"), 2)
        check_true("audio_start asked", "audio_start:0" in r.fake.log)
        check_true("25 chunks arrived", len(chunks) >= 25, f"{len(chunks)}")
        check("each is 20 ms of 16 kHz s16le", {len(c) for c in chunks}, {640})
        pcm = array.array("h")
        for ch in chunks[5:25]:
            pcm.frombytes(ch)
        crossings = sum(1 for a, b in zip(pcm, pcm[1:]) if (a < 0) != (b < 0))
        hz = crossings / 2 / (len(pcm) / 16_000)
        check_true("a 1 kHz tone (+-10 %)", 900 <= hz <= 1100, f"{hz:.0f} Hz")
        rms = math.sqrt(sum(s * s for s in pcm) / len(pcm))
        check_true("at about half scale (rms ~11600)", 9000 < rms < 13500, f"{rms:.0f}")
        check_true("audio_stop once the page left", wait_for(lambda: "audio_stop:0" in r.fake.log, 5))
    finally:
        r.close()


def test_render_network_radio():
    """A radio whose device is host[:port] renders on both OSes, bound to no device unit on Linux."""
    import copy
    import json
    from ranch_radio import render
    for ex in ("linux-laptop.json", "mac-shack.json"):
        with open(os.path.join(ROOT, "examples", "hosts", ex)) as f:
            h = json.load(f)
        r = copy.deepcopy(h["radios"][0])
        for k in ("audio_in", "audio_out", "audio_device", "dropins", "jtdx_profile", "codec_mixer",
                  "codec_db", "voice_codec_db", "codec_min_db", "codec_save", "lane", "winlink_mode", "js8_port",
                  "label", "log", "path", "description"):
            r.pop(k, None)
        r.update(id="x6200", name="X6200", rig="openx6200", device="x6200.local:50001",
                 web=max(x["web"] for x in h["radios"]) + 10, rigctl=max(x.get("rigctl", 0) for x in h["radios"]) + 10)
        if h["os"] != "linux":
            r.update(label="org.ranch-radio.x6200-remote", log="~/ranch-radio/x6200.log",
                     path="/opt/homebrew/bin:/usr/bin:/bin")
        r.pop("auto_tune", None)            # the X6200 has no tune over TCI
        h["radios"].append(r)
        arts = [a for a in render.artifacts(h, home="/Users/you") if a.module == "x6200"]
        text = "\n".join(a.text() for a in arts)
        check_true(f"{ex}: the X6200 renders", bool(arts), f"{[a.path for a in arts]}")
        check_true(f"{ex}: --rig openx6200 --port x6200.local:50001",
                   "openx6200" in text and "x6200.local:50001" in text)
        if h["os"] == "linux":
            check("linux: no device unit bound", ".device" in text, False)
            check_true("linux: wanted by default.target", "WantedBy=default.target" in text)
        others = "\n".join(a.text() for a in render.artifacts(h, home="/Users/you") if a.module != "x6200")
        if h["os"] == "linux":
            check_true(f"{ex}: a USB radio still binds its device", "BindsTo=dev-" in others)


def test_panel_frame():
    fp = FakePanel()
    got = tci.panel_line(fp.frame())
    check("panel frame: the radio's span, centre +- width/2", got[:2], (14_187_000.0, 14_287_000.0))
    check("  1024 values, -110 dB floor at 40, -60 dB carrier at 90", (len(got[2]), got[2][0], got[2][512]),
          (1024, 40, 90))
    check("  -128 dB at 22, +127 dB clipped to 160",
          tci.panel_line(tci.PANEL_HDR.pack(0xFFFF, 2, 100, 10, 1) + bytes([0x80, 0x7F]))[2], bytes([22, 160]))
    check("a screen frame is not a spectrum", tci.panel_line(b"\x20\x03\xe0\x01\x01\x00\x00\x00" + bytes(64)), None)
    check("a short frame is not a spectrum", tci.panel_line(tci.PANEL_HDR.pack(0xFFFF, 1024, 1, 1, 1) + bytes(10)), None)
    check("panel url: the TCI host, port 50002", tci.panel_url_of("x6200.local:50001"), "ws://x6200.local:50002/")
    check("  from a bare host too", tci.panel_url_of("192.168.1.50"), "ws://192.168.1.50:50002/")


def test_spectrum_from_panel():
    import rigs
    fake, fp = FakeTci().start(), FakePanel().start()
    saved = tci.PANEL_LOST_S, tci.PANEL_RETRY_S
    tci.PANEL_LOST_S, tci.PANEL_RETRY_S = 0.6, 0.3
    caps_seen, lines = [False], []          # the scope's turns, from off

    async def scenario():
        r = tci.TciRadio(rigs.get("openx6200"), f"127.0.0.1:{fake.port}",
                         panel_url=f"ws://127.0.0.1:{fp.port}/")
        # on_caps fires for any change (vfo_limits at connect too): keep the scope's turns.
        r.on_caps(lambda c: caps_seen.append(c["scope"]) if not caps_seen or caps_seen[-1] != c["scope"] else None)
        r.on_scope(lambda a, b, d: lines.append((a, b, d)))

        async def until(cond, t=5.0):
            end = time.monotonic() + t
            while not cond() and time.monotonic() < end:
                await asyncio.sleep(0.02)
            return cond()
        check("no scope claimed before a frame", r.caps["scope"], False)
        await r.start()
        try:
            check_true("a frame: scope claimed", await until(lambda: r.caps["scope"]))
            check_true("  and spectrum lines emitted", await until(lambda: len(lines) >= 3))
            a, b, d = lines[-1]
            check("  the radio's span", (a, b), (14_187_000.0, 14_287_000.0))
            check("  the carrier at its bin", (d.index(max(d)), max(d)), (512, 90))
            check("  span and centre/fixed not offered", sorted(k for k in r._settable if k.startswith("scope")), [])
            check("  the client caps say scope_fixed", rigs.caps_for_client(r.caps)["scope_fixed"], True)
            check_true("  no screen frames after screen 0", fp.screens_sent <= 2, f"{fp.screens_sent}")

            fp.sending = False
            check_true("frames stop: the claim goes (still connected)", await until(lambda: not r.caps["scope"]))
            fp.sending = True
            check_true("  frames again: back", await until(lambda: r.caps["scope"]))

            fp.kick()
            check_true("the server drops us: the claim goes", await until(lambda: not r.caps["scope"]))
            check_true("  reconnected: back", await until(lambda: r.caps["scope"]))
            check_true("the control connection is untouched", "audio_samplerate:48000" in ";".join(fake.log))
        finally:
            await r.stop()

    try:
        asyncio.run(scenario())
        check("every line sent to the panel server is screen 0 / panel 1",
              sorted(set(fp.log)), ["panel 1", "screen 0"])
        check("  and in that order on each connection", fp.log[:2], ["screen 0", "panel 1"])
        check("the claim followed the frames: off, on, off, on, off, on", caps_seen[:6],
              [False, True, False, True, False, True])
    finally:
        tci.PANEL_LOST_S, tci.PANEL_RETRY_S = saved


TESTS = [test_helpers, test_panel_frame, test_spectrum_from_panel, test_render_network_radio, test_connect_and_control, test_key_answers_every_chrono_and_unkeys,
         test_tx_timeout_unkeys, test_refused_start_reads_unkeyed, test_drop_while_keyed_does_not_rekey,
         test_rx_audio_to_page]

if __name__ == "__main__":
    only = os.environ.get("ONLY")
    picked = [t for t in TESTS if not only or only in t.__name__]
    if not picked:
        print(f"FAIL  ONLY={only!r} matches no scenario in {[t.__name__ for t in TESTS]}")
        sys.exit(2)
    for t in picked:
        t()
    print("\nPASS" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)
