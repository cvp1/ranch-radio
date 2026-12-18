"""RadioFoundry on the MD-UV390: rfoundry.py and the opengd77 add-on's RadioFoundry
backend, against tests/fake_radiofoundry.py.

  - the debug link's framing: CRC-16/CCITT-FALSE (check value 0x29B1), frames,
    replies, error frames, a reply to another request refused
  - the allowlist: PING, VERSION, GET_VIEW, the RGB565 screenshot and the
    receive-side RADIO ops go out; PTT, KEY, the tone burst, the USB/PPP
    switches, REBOOT, CHIP_REG and every other command are refused before
    the port, and so are CPS writes outside the OpenGD77 allowlist
  - tones, the core view as "what the radio is on", the screen as the page's
    big-endian pixels, the USB manufacturer read from ioreg (no byte to the radio)
  - the add-on with "firmware": "radiofoundry": connects, says RadioFoundry,
    reads what the radio is on from GET_VIEW, captures the screen over the
    link, changes zone / channel / VFO live and reads each back; a radio that
    lands elsewhere (another zone index, or a request it ignores) is reported,
    not called done; settings, clock and memory restore are refused with a
    notice and never sent; nothing keys the radio
  - "firmware": "auto" on a port with no USB identity runs as OpenGD77

    python3 tests/rfoundry_test.py
"""
import asyncio
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

import aiohttp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import rfoundry as rf  # noqa: E402
from fake_radiofoundry import FakeRadioFoundry  # noqa: E402
from testkit import free_port  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    if not ok:
        fails += 1
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      got  {got!r}\n      want {want!r}"))


# ------------------------------------------------------------------ framing and decoding
check("crc: CCITT-FALSE check value", rf.crc16(b"123456789"), 0x29B1)
f = rf.frame(rf.GET_VIEW, 7, b"\x00")
check("frame: sync, cmd, seq, length", f[:6], b"\xa5\x5a\x09\x07\x01\x00")
check("frame: own CRC accepted", rf.dl_refusal(f), None)
check("frame: a bad CRC is refused", bool(rf.dl_refusal(f[:-1] + bytes([f[-1] ^ 1]))), True)

refused = {
    "PTT": rf.frame(0x07, 1, b"\x01"),
    "KEY": rf.frame(0x06, 1, b"\x00\x13\x00\x00"),
    "REBOOT": rf.frame(0x0D, 1, b"\x00" * 5),
    "CHIP_REG": rf.frame(0x20, 1, b"\xfe\x00"),
    "STUB": rf.frame(0x1A, 1, b"\x00"),
    "RADIO tone burst (op 23)": rf.frame(rf.RADIO, 1, b"\x17\x01"),
    "RADIO USB personality (op 25)": rf.frame(rf.RADIO, 1, b"\x19\x01"),
    "RADIO PPP (op 28)": rf.frame(rf.RADIO, 1, b"\x1c\x01"),
    "RADIO DTMF (op 34)": rf.frame(rf.RADIO, 1, b"\x22\x31\x01"),
    "RADIO a setting (op 24)": rf.frame(rf.RADIO, 1, b"\x18\x01\x00\x00"),
    "RADIO zone, wrong length": rf.frame(rf.RADIO, 1, b"\x03\x01"),
    "packed screenshot": rf.frame(rf.SCREENSHOT, 1, b"\x00" * 5),
}
check("allowlist: every keying / port-taking / unknown frame is refused",
      [k for k, v in refused.items() if rf.dl_refusal(v) is None], [])
allowed = [rf.frame(rf.PING, 1, b"x"), rf.frame(rf.VERSION, 1), rf.frame(rf.GET_VIEW, 1, b"\x00"),
           rf.frame(rf.SCREENSHOT, 1, struct.pack("<IH", 0, 1000)), rf.frame(rf.RADIO, 1, b"\x03\x01\x00"),
           rf.frame(rf.RADIO, 1, b"\x05" + struct.pack("<I", 146_520_000)), rf.frame(rf.RADIO, 1, b"\x1f\x01\x01\x02")]
check("allowlist: what the page sends goes", [rf.dl_refusal(x) for x in allowed], [None] * len(allowed))

check("tones", [rf.tone_arg(t) for t in ("", "100.0", "67.0", "D023N", "D023I")],
      [(0, 0), (1, 1000), (1, 670), (2, 19), (3, 19)])
for bad in ("100", "D028N", "300.0"):
    try:
        rf.tone_arg(bad)
        check(f"tone {bad!r} refused", "accepted", "ValueError")
    except ValueError:
        check(f"tone {bad!r} refused", True, True)

core = rf.parse_text(b"section=core\nvfo=0\nvfo_index=0\nzone_name=Home\nzone_pos=2\nchannel_number=3\n"
                     b"channel_name=BM 3104\nrx_hz=439400000\npower_name=5W\nrssi_dbm=-97\nmode=dmr\nnew_key=1\n")
now = rf.now_from_view(core)
check("now: channel mode from the view", {k: now[k] for k in ("mode", "zone", "number", "slot", "channel", "power")},
      {"mode": "channel", "zone": "Home", "number": 3, "slot": 3, "channel": "BM 3104", "power": "5W"})
now = rf.now_from_view(rf.parse_text(b"vfo=1\nvfo_index=1\nrx_hz=146520000\nmode=fm\n"))
check("now: VFO mode carries the frequency line the page matches", (now["mode"], now["vfo_index"], now["lines"]),
      ("vfo", 1, ["146.52000 MHz"]))
check("screen: little endian -> big endian", rf.rgb565_le_to_be(b"\x34\x12\x78\x56"), b"\x12\x34\x56\x78")

IOREG = """+-o Root
  +-o OpenMDUV380Plus 10W Transceiver@00110000
  | |   "idProduct" = 148
  | |   "idVendor" = 8137
  | |   "USB Vendor Name" = "www.opengd77.com"
  | +-o IOUSBHostInterface@0
  |   +-o AppleUSBACMData
  |       |   "IOCalloutDevice" = "/dev/cu.usbmodem1101"
  +-o MD-UV380@00120000
  | |   "idProduct" = 148
  | |   "idVendor" = 8137
  | |   "USB Vendor Name" = "RadioFoundry"
  | +-o IOUSBHostInterface@0
  |   +-o AppleUSBACMData
  |       |   "IOCalloutDevice" = "/dev/cu.usbmodem1201"
"""
check("usb: the first radio's maker", rf._mac_maker(IOREG, 0x1FC9, 0x0094), "www.opengd77.com")
check("usb: by path", rf._mac_maker(IOREG, 0x1FC9, 0x0094, "/dev/cu.usbmodem1201"), "RadioFoundry")
check("usb: another ID", rf._mac_maker(IOREG, 0x10C4, 0xEA60), None)
# The shape macOS really gives (mac-shack, 2026-12-18): the interface nodes under the
# device repeat its IDs without the vendor name; the name is only on the device.
IOREG_REAL = """+-o Root
  +-o MD-UV380@01133000  <class IOUSBHostDevice>
  | |   "idProduct" = 148
  | |   "USB Vendor Name" = "RadioFoundry"
  | |   "idVendor" = 8137
  | +-o MD-UV380 serial@0  <class IOUSBHostInterface>
  | | |   "idProduct" = 148
  | | |   "USB Vendor Name" = "RadioFoundry"
  | | |   "idVendor" = 8137
  | +-o IOUSBHostInterface@1  <class IOUSBHostInterface>
  | | |   "idProduct" = 148
  | | |   "idVendor" = 8137
  | | +-o AppleUSBACMData  <class AppleUSBACMData>
  | |   |   "idProduct" = 148
  | |   |   "idVendor" = 8137
  | |   +-o IOSerialBSDClient  <class IOSerialBSDClient>
  | |         "IOCalloutDevice" = "/dev/cu.usbmodem1101"
"""
check("usb: the name is found past interface nodes that repeat the IDs",
      rf._mac_maker(IOREG_REAL, 0x1FC9, 0x0094), "RadioFoundry")

# ------------------------------------------------------------------ the link
fake = FakeRadioFoundry().start()
r = rf.RadioFoundry(fake.path)
r.open()
check("link: CPS radio info still reads", (r.info()["type"], r.info()["revision"]), (6, "2bb59fe"))
check("link: ping", r.ping(), True)
v = r.version()
check("link: version", (v.get("git"), r.display), ("2bb59fe", (160, 128)))
check("link: core view", r.view(rf.VIEW_CORE).get("zone_name"), "Home")
img = r.screen()
check("link: screen comes back whole, as the page's big-endian pixels", img == bytes(fake.screen), True)
r.radio(rf.OP_ZONE, 0)
r.radio(rf.OP_ZONE_POS, 2)
check("link: RADIO zone position lands", r.view(rf.VIEW_CORE).get("zone_pos"), "2")
try:
    r.request(0x07, b"\x01")
    check("link: PTT refused before the port", "sent", "refused")
except rf.RadioFoundryError as e:
    check("link: PTT refused before the port", "refused" in str(e), True)
try:
    r.radio(23, 1)
    check("link: tone burst refused", "sent", "refused")
except rf.RadioFoundryError:
    check("link: tone burst refused", True, True)
check("link: no PTT, KEY or keying op ever reached the radio",
      [c for c, p in fake.dl_requests if c in (0x06, 0x07) or (c == rf.RADIO and p[:1] in (b"\x17", b"\x22"))], [])
r.close()
fake.stop()

# ------------------------------------------------------------------ the add-on
WEB = free_port()
TMP = tempfile.mkdtemp(prefix="rfoundry-")
STATE = os.path.join(TMP, "addons.json")
fake = FakeRadioFoundry().start()
fake.slots = [1, 2, 3, 4]
fake.names = {1: "2m Call", 2: "Rpt 147.000", 3: "BM 3104", 4: "GMRS 1"}
fake.zones = [{"name": "Home", "slots": [1, 2, 3]}, {"name": "GMRS", "slots": [4]}]
CFG = os.path.join(TMP, "addons-cfg.json")
with open(CFG, "w") as fh:
    json.dump({"opengd77": {"port": fake.path, "label": "MD-UV390", "poll": 0.3, "firmware": "radiofoundry",
                            "codeplugs": os.path.join(TMP, "codeplugs"), "restart_wait": 6}}, fh)

LOG = []


def start_server(cfg):
    proc = subprocess.Popen([sys.executable, "server.py", "--sim", "--no-audio", "--listen", str(WEB),
                             "--rigctl-port", "0", "--addons", cfg, "--addons-state", STATE],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    threading.Thread(target=lambda: [LOG.append(x.rstrip("\n")) for x in proc.stdout], daemon=True).start()
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", WEB), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    return proc


def stop_server(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def gd(e):
    return e.get("t") == "addon" and e.get("addon") == "opengd77"


class Page:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.events = []
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        asyncio.run_coroutine_threadsafe(self._open(), self.loop).result(10)

    async def _open(self):
        self.sess = aiohttp.ClientSession()
        self.ws = await self.sess.ws_connect(f"http://127.0.0.1:{WEB}/ws", max_msg_size=0)
        asyncio.ensure_future(self._read())

    async def _read(self):
        async for msg in self.ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                self.events.append(json.loads(msg.data))

    def do(self, verb, **kw):
        n = len(self.events)
        asyncio.run_coroutine_threadsafe(
            self.ws.send_str(json.dumps({"t": "addon", "addon": "opengd77", "do": verb, **kw})), self.loop).result(5)
        return n

    def wait(self, pred, timeout=15, since=0):
        end = time.time() + timeout
        while time.time() < end:
            for e in list(self.events)[since:]:
                if pred(e):
                    return e
            time.sleep(0.05)
        return None

    def notice(self, since, timeout=15):
        e = self.wait(lambda e: e.get("t") == "notice" and e.get("msg", "").startswith("MD-UV390:")
                      and "busy" not in e.get("msg", ""), timeout, since)
        if not e:
            print("      server log:\n" + "\n".join("      | " + x for x in LOG[-30:]))
        return e and e["msg"]

    def close(self):
        asyncio.run_coroutine_threadsafe(self.sess.close(), self.loop).result(5)


def latest(p, key):
    for e in reversed(p.events):
        if gd(e) and e.get(key) is not None:
            return e[key]
        if gd(e) and isinstance(e.get("snapshot"), dict) and e["snapshot"].get(key) is not None:
            return e["snapshot"][key]
    return None


def now_is(p, since, **want):
    return p.wait(lambda e: gd(e) and isinstance(e.get("now"), dict)
                  and all(e["now"].get(k) == v for k, v in want.items()), 10, since)


proc = start_server(CFG)
p = Page()
try:
    info = p.wait(lambda e: gd(e) and isinstance(e.get("info"), dict), 15)
    check("add-on: connects and says RadioFoundry", info and (info["info"].get("firmware"), info["info"].get("type")),
          ("RadioFoundry", 6))
    check("add-on: what the radio is on, from GET_VIEW", bool(now_is(p, 0, mode="channel", zone="Home", number=1)),
          True)
    ctl = p.wait(lambda e: gd(e) and isinstance(e.get("control"), dict), 10)
    check("add-on: control is live, no OpenGD77 settings", ctl and (ctl["control"].get("live"),
                                                                     "settings" in ctl["control"]), (True, False))

    n = p.do("screen")
    shot = p.wait(lambda e: gd(e) and e.get("screen"), 10, n)
    check("add-on: screen over the debug link", shot and shot.get("screen_size"), [160, 128])

    n = p.do("apply", goto={"zone": 1, "index": 0})
    msg = p.notice(n)
    check("add-on: zone change is live and read back", bool(msg and "done, live" in msg and "GMRS" in msg), True)
    check("add-on: ... and the page sees it", bool(now_is(p, n, zone="GMRS", number=1)), True)
    check("add-on: no restart, no flash write", (fake.restarts, fake.flash_writes), (0, []))

    fake.zone_shift = 1                       # the radio's zone 0 is now the page's "GMRS"
    n = p.do("apply", goto={"zone": 0, "index": 1})
    msg = p.notice(n)
    check("add-on: a radio that lands in another zone is reported, not done",
          bool(msg and "after 3 s the radio is on" in msg and "done" not in msg), True)
    fake.zone_shift = 0

    fake.ignore_radio = True
    n = p.do("apply", goto={"zone": 0, "index": 2})
    msg = p.notice(n)
    check("add-on: an acknowledged-but-ignored request is reported", bool(msg and "asked for Home Ch 3" in msg), True)
    fake.ignore_radio = False

    n = p.do("apply", vfos={"0": {"rx_hz": 147_555_000, "mode": "FM", "rx_tone": "100.0"}},
             settings={"mode": "vfo", "vfo": 0})
    msg = p.notice(n)
    check("add-on: VFO tuned live", bool(msg and "done, live" in msg and "147.55500" in msg), True)
    check("add-on: ... the radio is on it", (fake.state["vfo"], fake.state["vfo_hz"][0]), (1, 147_555_000))
    check("add-on: ... the tone went as CTCSS 100.0 Hz on RX",
          [p_ for c, p_ in fake.dl_requests if c == rf.RADIO and p_[:1] == b"\x0a"][-1:],
          [b"\x0a\x02\x01" + struct.pack("<H", 1000)])

    n = p.do("apply", vfos={"0": {"power": 3}})
    msg = p.notice(n)
    check("add-on: a VFO power level is refused by name", bool(msg and "not changed" in msg and "power" in msg), True)
    n = p.do("apply", vfos={"0": {"rx_hz": 146_520_000, "tx_hz": 146_000_000}})
    msg = p.notice(n)
    check("add-on: a split VFO is refused", bool(msg and "not changed" in msg and "split" in msg), True)
    n = p.do("apply", settings={"squelch": 5})
    msg = p.notice(n)
    check("add-on: an OpenGD77 setting is refused", bool(msg and "not changed" in msg), True)

    before = list(fake.requests)
    for verb in ("clock_sync", "memory_refresh", "memory_restore"):
        n = p.do(verb, confirm=True)
        msg = p.notice(n)
        check(f"add-on: {verb} refused on RadioFoundry", bool(msg and "not on RadioFoundry" in msg), True)
    sent = [x for x in fake.requests[len(before):] if x[:1] in (b"C", b"X")]
    check("add-on: ... and nothing of it was sent", sent, [])

    check("add-on: nothing ever keyed the radio",
          [c for c, p_ in fake.dl_requests if c in (0x06, 0x07)], [])
    check("add-on: no CPS write or restart reached the radio",
          [x[:3] for x in fake.requests if x[:1] in (b"X", b"C") and x[:3] != b"C\x06\x02"], [])
finally:
    p.close()
    stop_server(proc)
    fake.stop()

# ------------------------------------------------------------------ "auto" on a port with no USB identity
fake = FakeRadioFoundry().start()
with open(CFG, "w") as fh:
    json.dump({"opengd77": {"port": fake.path, "label": "MD-UV390", "poll": 0.3, "firmware": "auto",
                            "codeplugs": os.path.join(TMP, "codeplugs")}}, fh)
proc = start_server(CFG)
p = Page()
try:
    info = p.wait(lambda e: gd(e) and isinstance(e.get("info"), dict), 15)
    check("auto: no USB maker -> runs as OpenGD77", info and info["info"].get("firmware"), "OpenGD77")
    check("auto: ... and sends no debug-link byte", fake.dl_requests, [])
finally:
    p.close()
    stop_server(proc)
    fake.stop()

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
