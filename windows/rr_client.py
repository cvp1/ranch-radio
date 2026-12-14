#!/usr/bin/env python3
"""Ranch Radio's Windows client: a station's radio in Windows ham apps.

WSJT-X, JTDX, VarAC or VARA HF on a Windows PC use a radio that a Ranch Radio
station (a Mac or a Linux machine) drives. Nothing radio-side moves here:
  - control is the app's own Hamlib "NET rigctl" to the radio's rigctl port on
    the station (`info` prints what to type);
  - audio is this client: the radio's /audio WebSocket (16 kHz mono s16le,
    20 ms frames) carried to and from virtual audio cables.
      RX  station -> rx_device (a cable's playback end, e.g. "CABLE Input");
          the app listens on that cable's recording end ("CABLE Output").
      TX  tx_device (a second cable's recording end) -> station. Off unless
          tx_device is set: a client set up for receive never sends a byte.
The radio server keeps every transmit gate: it plays this audio only while the
app holds PTT over rigctl, under its time limit, and never while STOP TX is
latched (server.py ws_audio, can_key). The client adds none and loosens none.

The station's certificate is pinned by its SHA-256 fingerprint, shown at
`pair` and checked on every connect; a mismatch is refused, never retried
without the pin. A station in readonly-lan mode needs its operator token for
TX: `set-token` keeps it in Windows Credential Manager (never a file, argv or
the log) and the client signs in through /auth/login, whose cookie the
station passes to the radio (station.py proxy).

    py windows\\rr_client.py pair --station mac-shack
    py windows\\rr_client.py check
    py windows\\rr_client.py run          (the Startup shortcut: pythonw)
"""
import argparse
import asyncio
import collections
import ctypes
import getpass
import hashlib
import json
import logging
import math
import os
import re
import socket
import ssl
import sys
import threading
import time
from array import array
from logging.handlers import RotatingFileHandler
from pathlib import Path

import aiohttp

RATE = 16000                 # the radio server's native rate (audio.py)
FRAME = 640                  # 20 ms of 16 kHz s16le mono, as the server sends
# 127.0.0.1 only: one client per PC, and its status. Below every ephemeral
# range (Windows 49152+, Linux 32768+: WSL's mirrored mode reserves Linux's
# on the Windows side, which took the first default, 47300, on 2026-12-13).
# client.json "status_port" overrides it.
STATUS_PORT = 17300
CLIENT_MARK = "ranch-radio-windows-client"   # what /status says, so a stranger on the port isn't "us"
APP = "RanchRadio"
CRED_PREFIX = "RanchRadio:"  # Credential Manager target: RanchRadio:<station>
TX_QUEUE = 50                # 1 s of TX frames; past it the oldest go (a stalled link)
JITTER_CAP_MS = 500          # RX buffered at most this far behind
JITTER_PREFILL_MS = 80       # and this much before playing (and after an underrun)
BACKOFF_S = (2, 5, 10, 30)
PIN_BACKOFF_S = 60           # a wrong certificate: slow, loud retries
log = logging.getLogger("rr-client")

HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
RADIO_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
FP_RE = re.compile(r"^[0-9a-f]{64}$")


# --- where things live ------------------------------------------------------

def app_dirs():
    """(config dir, state dir): %APPDATA%\\RanchRadio and %LOCALAPPDATA%\\RanchRadio
    on Windows; ~/.config and ~/.local/state elsewhere (a developer's run)."""
    cfg = Path(os.environ.get("APPDATA") or Path.home() / ".config") / APP
    state = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state") / APP
    return cfg, state


DEFAULTS = {"station": None, "port": 7300, "radio": None, "rigctl_port": 4532,
            "cert_sha256": None, "rx_device": "CABLE Input", "tx_device": None, "status_port": None}


def check_config(c):
    """The config's problems, [] when it is usable. Each value reaches a URL or
    a socket, so each is held to its shape."""
    bad = []
    if not isinstance(c.get("station"), str) or not HOST_RE.match(c["station"]):
        bad.append("station: a host name or address")
    if not isinstance(c.get("radio"), str) or not RADIO_RE.match(c["radio"]):
        bad.append("radio: the radio's id on the station (letters, digits, - and _)")
    for k in ("port", "rigctl_port", "status_port"):
        if k == "status_port" and c.get(k) is None:
            continue                                   # the default
        if not isinstance(c.get(k), int) or isinstance(c.get(k), bool) or not 0 < c[k] < 65536:
            bad.append(f"{k}: a port number")
    if not isinstance(c.get("cert_sha256"), str) or not FP_RE.match(c["cert_sha256"]):
        bad.append("cert_sha256: the station certificate's SHA-256 (run pair)")
    for k in ("rx_device", "tx_device"):
        if c.get(k) is not None and (not isinstance(c[k], str) or not c[k].strip()):
            bad.append(f"{k}: a device name, or null")
    return bad


def load_config(path):
    c = dict(DEFAULTS)
    c.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return c


def save_config(path, c):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def audio_url(c):
    return f"wss://{c['station']}:{c['port']}/r/{c['radio']}/audio"


def base_url(c):
    return f"https://{c['station']}:{c['port']}"


# --- the station's certificate ----------------------------------------------

def server_chain(host, port, timeout=5.0):
    """The certificates the station presents, leaf first, as DER, read without
    trusting them. A station's leaf is issued by its own name-constrained LAN
    CA (certs/ca), sent second; -TrustCert needs that CA, because Windows
    anchors trust only at a self-signed certificate (GamePC, 2026-12-13: the
    leaf alone in Root left Edge saying not secure)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=timeout) as s:
        with ctx.wrap_socket(s, server_hostname=host if not _is_ip(host) else None) as t:
            # Public from 3.13; 3.12 has the same call on its _sslobj.
            get = getattr(t, "get_unverified_chain", None) or getattr(t._sslobj, "get_unverified_chain", None)
            if get is None:
                return [t.getpeercert(binary_form=True)]
            return [c if isinstance(c, bytes) else c.public_bytes(ssl._ssl.ENCODING_DER) for c in get()]


def _is_ip(host):
    import ipaddress
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def cert_fingerprint(host, port, timeout=5.0):
    """SHA-256 of the certificate the station presents (hex), and its PEM:
    what `pair` shows, and what every later connect must match."""
    der = server_chain(host, port, timeout)[0]
    return hashlib.sha256(der).hexdigest(), ssl.DER_cert_to_PEM_cert(der)


def pin(c):
    return aiohttp.Fingerprint(bytes.fromhex(c["cert_sha256"]))


# --- the operator token: Windows Credential Manager -------------------------

class WinCred:
    """Generic credentials through advapi32 (no third-party package). The
    token never leaves this object except into the /auth/login body."""

    def __init__(self):
        from ctypes import wintypes as w
        self.w = w

        class CREDENTIAL(ctypes.Structure):
            _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
                        ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
                        ("CredentialBlobSize", w.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                        ("Persist", w.DWORD), ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p),
                        ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR)]
        self.CREDENTIAL = CREDENTIAL
        self.api = ctypes.WinDLL("advapi32", use_last_error=True)
        self.api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
        self.api.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIAL), w.DWORD]
        self.api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
        self.api.CredFree.argtypes = [ctypes.c_void_p]

    GENERIC, PERSIST_LOCAL_MACHINE, NOT_FOUND = 1, 2, 1168

    def get(self, target):
        p = ctypes.POINTER(self.CREDENTIAL)()
        if not self.api.CredReadW(target, self.GENERIC, 0, ctypes.byref(p)):
            if ctypes.get_last_error() == self.NOT_FOUND:
                return None
            raise OSError(f"CredReadW failed ({ctypes.get_last_error()})")
        try:
            c = p.contents
            return bytes(c.CredentialBlob[:c.CredentialBlobSize]).decode("utf-8")
        finally:
            self.api.CredFree(p)

    def set(self, target, secret):
        blob = secret.encode("utf-8")
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        c = self.CREDENTIAL(Type=self.GENERIC, TargetName=target, CredentialBlobSize=len(blob),
                            CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)),
                            Persist=self.PERSIST_LOCAL_MACHINE, UserName="operator")
        if not self.api.CredWriteW(ctypes.byref(c), 0):
            raise OSError(f"CredWriteW failed ({ctypes.get_last_error()})")

    def delete(self, target):
        if not self.api.CredDeleteW(target, self.GENERIC, 0) and ctypes.get_last_error() != self.NOT_FOUND:
            raise OSError(f"CredDeleteW failed ({ctypes.get_last_error()})")


class EnvCred:
    """Off Windows (a developer's run): $RANCH_RADIO_TOKEN, read only."""

    def get(self, target):
        return os.environ.get("RANCH_RADIO_TOKEN") or None

    def set(self, target, secret):
        raise OSError("token storage is Windows Credential Manager; elsewhere set $RANCH_RADIO_TOKEN")

    delete = set


def cred_store():
    return WinCred() if sys.platform == "win32" else EnvCred()


# --- audio: devices, the RX buffer, TX framing ------------------------------

def device_candidates(devices, hostapis, name, kind):
    """Indexes of the devices whose name contains `name` (any case) with
    channels for `kind` ('output' plays RX, 'input' records TX), best host API
    first: WASAPI (converts the rate when asked), then MME and DirectSound
    (they convert anyway), then the rest. Pure: tested off Windows."""
    order = {"Windows WASAPI": 0, "MME": 1, "Windows DirectSound": 2}
    key = "max_output_channels" if kind == "output" else "max_input_channels"
    want = name.lower()
    found = [(order.get(hostapis[d["hostapi"]]["name"], 9), i)
             for i, d in enumerate(devices) if want in d["name"].lower() and d[key] > 0]
    return [i for _, i in sorted(found)]


class Jitter:
    """RX frames from the socket, read by the sound card's thread: capped, and
    primed again after an underrun so playback doesn't stutter frame by frame."""

    def __init__(self, cap_ms=JITTER_CAP_MS, prefill_ms=JITTER_PREFILL_MS):
        self.cap = RATE * 2 * cap_ms // 1000
        self.prefill = RATE * 2 * prefill_ms // 1000
        self.buf = bytearray()
        self.primed = False
        self.lock = threading.Lock()
        self.dropped = self.underruns = 0

    def push(self, data):
        with self.lock:
            self.buf += data
            over = len(self.buf) - self.cap
            if over > 0:
                del self.buf[:over]
                self.dropped += over

    def pull(self, n):
        with self.lock:
            if not self.primed:
                if len(self.buf) < self.prefill:
                    return bytes(n)
                self.primed = True
            out = bytes(self.buf[:n])
            del self.buf[:n]
            if len(out) < n:
                self.primed = False
                self.underruns += 1
                out += bytes(n - len(out))
            return out


class TxFramer:
    """Sound-card blocks -> 20 ms frames for the socket. Silent frames are not
    sent (as linux/remote-audio does): the server would drop them anyway unless
    keyed, and a quiet cable costs the LAN nothing. Bounded: a stalled link
    loses the oldest audio, never memory."""

    def __init__(self, maxlen=TX_QUEUE):
        self.pending = bytearray()
        self.frames = collections.deque(maxlen=maxlen)
        self.dropped = 0

    def feed(self, data):
        self.pending += data
        while len(self.pending) >= FRAME:
            f = bytes(self.pending[:FRAME])
            del self.pending[:FRAME]
            if any(f):
                if len(self.frames) == self.frames.maxlen:
                    self.dropped += 1
                self.frames.append(f)


def level_dbfs(pcm):
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    if not a:
        return None
    rms = math.sqrt(sum(v * v for v in a) / len(a))
    return round(20 * math.log10(rms / 32768), 1) if rms else -120.0


class SoundIO:
    """The two streams, through sounddevice (PortAudio). Opened per device in
    candidate order until one takes 16 kHz mono; which one is logged."""

    def __init__(self, sd, jitter, on_tx):
        self.sd, self.jitter, self.on_tx = sd, jitter, on_tx
        self.streams = []
        self.opened = {}

    def _try(self, kind, name):
        sd = self.sd
        hostapis = sd.query_hostapis()
        cands = device_candidates(sd.query_devices(), hostapis, name, kind)
        if not cands:
            raise RuntimeError(f"no {kind} device named like {name!r} (run: rr_client.py devices)")
        errors = []
        for i in cands:
            api = hostapis[sd.query_devices(i)["hostapi"]]["name"]
            extra = None
            if api == "Windows WASAPI":
                try:
                    extra = sd.WasapiSettings(auto_convert=True)
                except (TypeError, AttributeError):
                    continue
            try:
                if kind == "output":
                    s = sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", device=i,
                                           blocksize=FRAME // 2, callback=self._play, extra_settings=extra)
                else:
                    s = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", device=i,
                                          blocksize=FRAME // 2, callback=self._record, extra_settings=extra)
                s.start()
            except Exception as e:      # PortAudio refuses a rate or a device: try the next API
                errors.append(f"{api}: {e}")
                continue
            self.streams.append(s)
            self.opened[kind] = f"{sd.query_devices(i)['name']} ({api})"
            log.info("%s: %s", "RX to" if kind == "output" else "TX from", self.opened[kind])
            return
        raise RuntimeError(f"{kind} {name!r} would not open at {RATE} Hz: " + "; ".join(errors))

    def _play(self, outdata, frames, t, status):
        outdata[:] = self.jitter.pull(len(outdata))

    def _record(self, indata, frames, t, status):
        self.on_tx(bytes(indata))

    def open(self, rx_device, tx_device):
        if rx_device:
            self._try("output", rx_device)
        if tx_device:
            self._try("input", tx_device)

    def close(self):
        for s in self.streams:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self.streams = []


# --- the bridge ---------------------------------------------------------------

class Bridge:
    def __init__(self, cfg, creds=None, sd=None, transmit=None):
        self.cfg = cfg
        self.creds = creds if creds is not None else cred_store()
        self.jitter = Jitter()
        self.tx = TxFramer()
        # TX needs a device AND a caller that allows it; the default is the config's.
        self.transmit = bool(cfg.get("tx_device")) if transmit is None else transmit
        self.sd = sd
        self.sound = None
        self.ws = None
        self.tx_event = None
        self.state = {"connected": False, "since": None, "role": None, "rx_frames": 0,
                      "tx_frames": 0, "last_error": None, "reconnects": 0}
        self._fails = 0

    # the sound card's thread calls this; the loop does the rest
    def _tx_from_card(self, data):
        self.loop.call_soon_threadsafe(self._tx_feed, data)

    def _tx_feed(self, data):
        self.tx.feed(data)
        if self.tx.frames and self.tx_event is not None:
            self.tx_event.set()

    async def _sender(self, ws):
        while not ws.closed:
            await self.tx_event.wait()
            self.tx_event.clear()
            while self.tx.frames and not ws.closed:
                await ws.send_bytes(self.tx.frames.popleft())
                self.state["tx_frames"] += 1

    async def sign_in(self, s):
        """The operator's cookie when a token is kept for this station; the
        role the station gives this client either way."""
        token = self.creds.get(CRED_PREFIX + self.cfg["station"])
        if token:
            async with s.post(base_url(self.cfg) + "/auth/login", json={"token": token}, ssl=pin(self.cfg)) as r:
                if r.status == 401:
                    raise PermissionError("the station refused the stored token (run set-token again)")
                r.raise_for_status()
        async with s.get(base_url(self.cfg) + "/auth/whoami", ssl=pin(self.cfg)) as r:
            role = (await r.json()).get("role") if r.status == 200 else None
        self.state["role"] = role
        return role

    async def session(self):
        """One connection, until it ends. Raises what ended it."""
        jar = aiohttp.CookieJar(unsafe=True)            # a station named by its IP still gets its cookie
        async with aiohttp.ClientSession(cookie_jar=jar, timeout=aiohttp.ClientTimeout(sock_connect=10)) as s:
            role = await self.sign_in(s)
            if self.transmit and role == "readonly":
                log.warning("the station gives this client read-only: receive works, its TX audio is dropped "
                            "(set-token with the station's operator token)")
            async with s.ws_connect(audio_url(self.cfg), ssl=pin(self.cfg), heartbeat=10,
                                    max_msg_size=1 << 20) as ws:
                self.ws = ws
                self.state.update(connected=True, since=time.time(), last_error=None)
                log.info("connected: %s (role %s, TX %s)", audio_url(self.cfg), role,
                         "on" if self.transmit else "off")
                self._fails = 0
                sender = asyncio.ensure_future(self._sender(ws)) if self.transmit else None
                try:
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.BINARY:
                            self.jitter.push(msg.data)
                            self.state["rx_frames"] += 1
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            break
                finally:
                    self.ws = None
                    if sender is not None:
                        sender.cancel()
                code = ws.close_code
                raise ConnectionError(f"the station closed the audio socket ({code})")

    async def run(self, stop=None):
        self.loop = asyncio.get_running_loop()
        self.tx_event = asyncio.Event()
        if self.sd is not None:
            self.sound = SoundIO(self.sd, self.jitter, self._tx_from_card)
            self.sound.open(self.cfg.get("rx_device"), self.cfg.get("tx_device") if self.transmit else None)
        stop = stop or asyncio.Event()
        try:
            while not stop.is_set():
                wait = BACKOFF_S[min(self._fails, len(BACKOFF_S) - 1)]
                try:
                    await self.session()
                except aiohttp.ServerFingerprintMismatch:
                    wait = PIN_BACKOFF_S
                    self._note("the station's certificate does not match the pinned one; refusing "
                               "(a new certificate there: run pair again)", loud=True)
                except PermissionError as e:
                    wait = PIN_BACKOFF_S
                    self._note(str(e), loud=True)
                except (aiohttp.ClientError, OSError, ConnectionError, asyncio.TimeoutError) as e:
                    if stop.is_set():                  # our own close, not the station's
                        break
                    self._note(f"audio socket: {e}")
                self.state["connected"] = False
                self.state["reconnects"] += 1
                self._fails += 1
                try:
                    await asyncio.wait_for(stop.wait(), wait)
                except asyncio.TimeoutError:
                    pass
        finally:
            if self.sound is not None:
                self.sound.close()

    def _note(self, msg, loud=False):
        """Edge-triggered: a new error is logged, the same one again only every 20th time."""
        same = msg == self.state["last_error"]
        self.state["last_error"] = msg
        if loud or not same or self._fails % 20 == 0:
            (log.error if loud else log.warning)(msg)

    def status(self):
        st = dict(self.state, station=self.cfg["station"], radio=self.cfg["radio"],
                  transmit=self.transmit, rx_underruns=self.jitter.underruns,
                  rx_dropped_bytes=self.jitter.dropped, tx_dropped_frames=self.tx.dropped)
        if self.sound is not None:
            st["devices"] = dict(self.sound.opened)
        return st


# --- rigctl: a read-only probe ----------------------------------------------

def rigctl_freq(host, port, timeout=3.0):
    """The radio's frequency over its rigctl port ('f' reads; it never keys)."""
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(b"f\n")
        data = b""
        while b"\n" not in data and len(data) < 256:
            chunk = s.recv(256)
            if not chunk:
                break
            data += chunk
    line = data.split(b"\n", 1)[0].strip().decode("ascii", "replace")
    if not line.isdigit():
        raise ValueError(f"rigctl answered {line!r}")
    return int(line)


# --- commands -----------------------------------------------------------------

def _setup_logging(state_dir, to_file):
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if to_file:
        state_dir.mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(state_dir / "client.log", maxBytes=1 << 20, backupCount=3, encoding="utf-8")
    else:
        h = logging.StreamHandler()
    h.setFormatter(fmt)
    root.addHandler(h)


def _need_config(path):
    if not Path(path).exists():
        sys.exit(f"no config at {path}: run pair first")
    c = load_config(path)
    bad = check_config(c)
    if bad:
        sys.exit(f"{path}:\n  " + "\n  ".join(bad))
    return c


async def _radios(c):
    async with aiohttp.ClientSession() as s:
        async with s.get(base_url(c) + "/api/radios", ssl=pin(c)) as r:
            r.raise_for_status()
            return (await r.json()).get("radios", [])


def cmd_pair(a):
    host = a.station
    if not HOST_RE.match(host):
        sys.exit(f"{host!r} is not a host name or address")
    try:
        chain = server_chain(host, a.port)
        fp, pem = hashlib.sha256(chain[0]).hexdigest(), ssl.DER_cert_to_PEM_cert(chain[0])
    except OSError as e:
        sys.exit(f"{host}:{a.port} did not answer TLS: {e}")
    print(f"The station at {host}:{a.port} presents a certificate with SHA-256\n  {fp}")
    if a.expect_sha256:
        if a.expect_sha256.replace(":", "").lower() != fp:
            sys.exit("that is NOT the fingerprint you expected; nothing saved")
        print("It matches the fingerprint you gave.")
    elif not a.yes:
        print("On the station: openssl x509 -in certs/cert.pem -noout -fingerprint -sha256")
        if input("Is that the station's? [y/N] ").strip().lower() != "y":
            sys.exit("not paired")
    c = dict(DEFAULTS)
    if Path(a.config).exists():
        c.update(load_config(a.config))
    c.update(station=host, port=a.port, cert_sha256=fp)
    for k in ("radio", "rigctl_port", "rx_device", "tx_device"):
        if getattr(a, k) is not None:
            c[k] = getattr(a, k) or None
    try:
        radios = asyncio.run(_radios(c))
    except (aiohttp.ClientError, OSError) as e:
        sys.exit(f"the station's radio list did not load: {e}")
    ids = [r["id"] for r in radios]
    print("Radios there: " + (", ".join(f"{r['id']} ({r.get('name')})" for r in radios) or "none"))
    if c.get("radio") not in ids:
        if len(ids) != 1:
            sys.exit("name one with --radio")
        c["radio"] = ids[0]
    bad = check_config(c)
    if bad:
        sys.exit("\n".join(bad))
    save_config(a.config, c)
    # The certificates themselves, for install.ps1 -TrustCert (the page as an app
    # in Edge): the pinned leaf, and what the station sent after it (its CA).
    # install.ps1 decides what may be trusted; nothing here trusts anything.
    d = Path(a.config).parent
    (d / "station.pem").write_text(pem, encoding="ascii")
    ca = d / "station-ca.pem"
    if len(chain) > 1:
        ca.write_text(ssl.DER_cert_to_PEM_cert(chain[1]), encoding="ascii")
    elif ca.exists():
        ca.unlink()                                    # a self-signed station now: no stale CA beside it
    print(f"Saved {a.config}: radio {c['radio']}, RX to {c['rx_device']!r}, "
          f"TX {'from ' + repr(c['tx_device']) if c['tx_device'] else 'off'}")


def cmd_set_token(a):
    c = _need_config(a.config)
    store = cred_store()
    t = getpass.getpass(f"Operator token for {c['station']} (not shown): ").strip()
    if len(t) < 12:
        sys.exit("a station token is at least 12 characters; nothing saved")
    store.set(CRED_PREFIX + c["station"], t)
    print(f"Kept in Windows Credential Manager as {CRED_PREFIX}{c['station']}.")


def cmd_clear_token(a):
    c = _need_config(a.config)
    cred_store().delete(CRED_PREFIX + c["station"])
    print("Removed.")


def cmd_devices(a):
    import sounddevice as sd
    hostapis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        io = ("in " if d["max_input_channels"] else "   ") + ("out" if d["max_output_channels"] else "   ")
        print(f"{i:3}  {io}  {hostapis[d['hostapi']]['name']:<20} {d['name']}")


async def _check(c, seconds):
    b = Bridge(c, transmit=False)
    ok = True
    try:
        fp, _ = await asyncio.to_thread(cert_fingerprint, c["station"], c["port"])
        same = fp == c["cert_sha256"]
        print(f"{'ok  ' if same else 'FAIL'}  certificate {'matches the pin' if same else 'is not the pinned one'}")
        ok &= same
    except OSError as e:
        print(f"FAIL  {c['station']}:{c['port']}: {e}")
        return False
    stop = asyncio.Event()
    task = asyncio.ensure_future(b.run(stop))
    await asyncio.sleep(seconds)
    stop.set()
    if b.ws is not None:
        await b.ws.close()
    await asyncio.wait([task], timeout=5)
    n = b.state["rx_frames"]
    rate = n / seconds
    lvl = level_dbfs(bytes(b.jitter.buf[-RATE * 2:])) if b.jitter.buf else None
    good = rate > 25                                   # 50 frames/s nominal
    print(f"{'ok  ' if good else 'FAIL'}  audio: {n} frames in {seconds} s ({rate:.0f}/s), "
          f"level {lvl} dBFS, role {b.state['role']}" + (f" ({b.state['last_error']})" if not good else ""))
    ok &= good
    try:
        hz = await asyncio.to_thread(rigctl_freq, c["station"], c["rigctl_port"])
        print(f"ok    rigctl {c['station']}:{c['rigctl_port']}: {hz / 1e6:.6f} MHz")
    except (OSError, ValueError) as e:
        print(f"FAIL  rigctl {c['station']}:{c['rigctl_port']}: {e}")
        ok = False
    return ok


def cmd_check(a):
    c = _need_config(a.config)
    sys.exit(0 if asyncio.run(_check(c, a.seconds)) else 1)


def cmd_info(a):
    c = _need_config(a.config)
    print(f"""In WSJT-X / JTDX (Settings > Radio):
  Rig:              Hamlib NET rigctl
  Network Server:   {c['station']}:{c['rigctl_port']}
  PTT Method:       CAT
In Settings > Audio:
  Input:            the recording end of {c['rx_device']!r} (VB-CABLE: "CABLE Output")
  Output:           {('the playback end of the cable whose recording end is ' + repr(c['tx_device'])) if c['tx_device'] else 'none: this client is receive-only (tx_device not set)'}
The station's page: {base_url(c)}/""")


def read_status(port, timeout=3.0):
    """The running client's status on 127.0.0.1:port, or None when what
    answers there (if anything) is not a Ranch Radio client."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/status", timeout=timeout) as r:
            st = json.load(r)
    except (OSError, ValueError):
        return None
    return st if isinstance(st, dict) and st.get("client") == CLIENT_MARK else None


async def claim_status_port(runner, port):
    """Bind the status port: the single-instance lock. ('ok', None) when bound;
    ('running', status) only when a Ranch Radio client answers there; else
    ('error', the real OSError). A bind can fail with nothing listening:
    WSL's mirrored networking reserves Linux's ephemeral range on the Windows
    side, where netsh's excludedportrange does not list it (GamePC,
    2026-12-13: 44620-48715, which took the old default 47300)."""
    from aiohttp import web
    try:
        await web.TCPSite(runner, "127.0.0.1", port).start()
        return "ok", None
    except OSError as e:
        st = await asyncio.to_thread(read_status, port)
        return ("running", st) if st is not None else ("error", e)


async def _serve(c, sd=None, bridge_run=True):
    from aiohttp import web
    if sd is None:
        try:
            import sounddevice as sd
        except (ImportError, OSError) as e:
            sys.exit(f"sounddevice: {e}")
    b = Bridge(c, sd=sd)
    port = c.get("status_port") or STATUS_PORT

    async def status(request):
        return web.json_response(dict(b.status(), client=CLIENT_MARK))
    app = web.Application()
    app.router.add_get("/status", status)
    runner = web.AppRunner(app)
    await runner.setup()
    how, what = await claim_status_port(runner, port)
    if how == "running":
        log.error("another client is already running (127.0.0.1:%d, radio %s)", port, what.get("radio"))
        await runner.cleanup()
        return 3
    if how == "error":
        log.error("cannot listen on 127.0.0.1:%d for the client's status: %s (errno %s). Nothing there answers "
                  "as a Ranch Radio client, so the port is reserved, not in use: WSL's mirrored networking "
                  "reserves Linux's ephemeral range (cat /proc/sys/net/ipv4/ip_local_port_range in WSL), and "
                  "`netsh int ipv4 show excludedportrange protocol=tcp` lists Hyper-V's. Set \"status_port\" "
                  "in %s to a free port outside them.", port, what.strerror or what, what.errno,
                  "client.json")
        await runner.cleanup()
        return 4
    try:
        if bridge_run:
            await b.run()
    finally:
        await runner.cleanup()
    return 0


def cmd_run(a):
    c = _need_config(a.config)
    sys.exit(asyncio.run(_serve(c)))


def cmd_status(a):
    c = _need_config(a.config)
    port = c.get("status_port") or STATUS_PORT
    st = read_status(port)
    if st is None:
        sys.exit(f"the client is not running (nothing answers as one on 127.0.0.1:{port}; "
                 f"its log: {app_dirs()[1] / 'client.log'})")
    print(json.dumps(st, indent=2))


def main(argv=None):
    cfg_dir, state_dir = app_dirs()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--config", default=str(cfg_dir / "client.json"))
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("pair", help="pin the station's certificate and pick its radio")
    s.add_argument("--station", required=True)
    s.add_argument("--port", type=int, default=7300)
    s.add_argument("--radio")
    s.add_argument("--rigctl-port", type=int)
    s.add_argument("--rx-device", help='a playback device, e.g. "CABLE Input"')
    s.add_argument("--tx-device", help='a recording device (TX audio); "" turns TX off')
    s.add_argument("--expect-sha256", help="the fingerprint read on the station; must match")
    s.add_argument("--yes", action="store_true", help="accept the fingerprint shown (a trusted LAN)")
    s.set_defaults(fn=cmd_pair)
    for name, fn, h in (("set-token", cmd_set_token, "keep the operator token (Credential Manager)"),
                        ("clear-token", cmd_clear_token, "forget it"),
                        ("devices", cmd_devices, "list sound devices"),
                        ("info", cmd_info, "what to type into WSJT-X / JTDX"),
                        ("run", cmd_run, "carry the audio (the Startup shortcut)"),
                        ("status", cmd_status, "the running client's state")):
        sub.add_parser(name, help=h).set_defaults(fn=fn)
    s = sub.add_parser("check", help="certificate, a few seconds of audio, rigctl: no sound devices opened")
    s.add_argument("--seconds", type=float, default=3.0)
    s.set_defaults(fn=cmd_check)
    a = p.parse_args(argv)
    # Under pythonw (the Startup shortcut) there is no console: run logs to a file.
    windowless = sys.stdout is None or os.path.basename(sys.executable).lower().startswith("pythonw")
    _setup_logging(state_dir, to_file=a.cmd == "run" and windowless)
    a.fn(a)


if __name__ == "__main__":
    main()
