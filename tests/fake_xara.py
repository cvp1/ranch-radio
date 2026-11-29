#!/usr/bin/env python3
"""A stand-in for xara (VARA HF) for the Winlink VARA tests. It keys the radio
itself through its --ptt rigctld lane, as xara does, and writes xara-shaped
--log lines ("<UTC>Z <secs> <text>").

    fake_xara.py --call N0CALL --hf 500 --ptt rigctld:127.0.0.1:PORT
                 --addr 127.0.0.1 --port CMD --log FILE [other flags ignored]

Like xara v0.1.3: one persistent rigctld connection; T 0 once at start; each
key is T 1 ... T 0 expecting RPRT 0; any other reply is a keyer fault: exit 3,
never redial. Listens on CMD (commands) and CMD+1 (data).

Commands (as Pat-Vara sends them): VERSION -> "VERSION VARA HF v4.9.0";
CONNECT <me> <them> runs a scripted session; DISCONNECT or ABORT, or the
command connection dropping (Pat gone), ends it with our QRT and CW ID;
anything else -> OK.

Environment:
  FAKE_XARA_EVENTS  file: one JSON line per event (start, key, cmd, exit, ...)
  FAKE_XARA_SCRIPT  "ours" (default): data bursts, then our QRT frame with the
                    CW ID riding its key; "theirs": data bursts, then the CW ID
                    on a fresh key (the other station's QRT)
  FAKE_XARA_BURSTS  data bursts per session (default 2)
  FAKE_XARA_BURST_S seconds each data burst stays keyed (default 0.8)
  FAKE_XARA_CW_S    seconds the CW part stays keyed (default 1.5)
  FAKE_XARA_EARLY_DISC "1": say DISCONNECTED as soon as "tx cw" is logged,
                    before the CW's T 0 (Pat returns mid-ID)
  FAKE_XARA_DIE_S   seconds into a session: exit 3 at once, mid-burst
  FAKE_XARA_SCRIPT  "chat": a VARA chat link (tests/vara_chat_test.py): a
                    CONNECT keys once and answers CONNECTED, or DISCONNECTED
                    when the call is FAKE_XARA_NOANSWER; each line on the data
                    port is keyed out and echoed back as "<them>: <line>";
                    DISCONNECT ends with our QRT and CW ID; LISTEN ON with
                    FAKE_XARA_INBOUND_S set: FAKE_XARA_CALLER (N0CALL) calls after that long
"""
import json
import os
import socket
import sys
import threading
import time

argv = sys.argv[1:]


def flag(name, default=None):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default


CALL = flag("--call", "N0CALL")
BW = flag("--hf", "2300")
PTT = flag("--ptt", "")
ADDR = flag("--addr", "127.0.0.1")
PORT = int(flag("--port", "8300"))
LOG = flag("--log")
EVENTS = os.environ.get("FAKE_XARA_EVENTS")
SCRIPT = os.environ.get("FAKE_XARA_SCRIPT", "ours")
BURSTS = int(os.environ.get("FAKE_XARA_BURSTS", "2"))
BURST_S = float(os.environ.get("FAKE_XARA_BURST_S", "0.8"))
CW_S = float(os.environ.get("FAKE_XARA_CW_S", "1.5"))
EARLY_DISC = os.environ.get("FAKE_XARA_EARLY_DISC") == "1"
DIE_S = float(os.environ.get("FAKE_XARA_DIE_S", "0") or 0)
LEVEL = 3                        # speed level in BITRATE lines
T0 = time.monotonic()
lock = threading.Lock()


def event(**kw):
    if EVENTS:
        with lock, open(EVENTS, "a") as f:
            f.write(json.dumps({**kw, "pid": os.getpid(), "t": time.time()}) + "\n")


def logline(text):
    if not LOG:
        return
    now = time.time()
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + f".{int(now * 1000) % 1000:03d}Z"
    with lock, open(LOG, "a") as f:
        f.write(f"{stamp} {time.monotonic() - T0:10.3f} {text}\n")


def die(code, why):
    event(route="exit", code=code, why=why)
    logline(f"xara: {why}")
    os._exit(code)


class Rig:
    """xara's Rigctld keyer: one connection, T 1 / T 0, RPRT 0 or a fault."""

    def __init__(self, spec):
        if not spec.startswith("rigctld"):
            die(2, f"--ptt {spec}: this fake knows rigctld only")
        parts = spec.split(":")
        host, port = (parts[1], int(parts[2])) if len(parts) == 3 else ("127.0.0.1", 4532)
        try:
            self.s = socket.create_connection((host, port), timeout=2)
        except OSError as e:
            die(3, f"rigctld at {host}:{port}: {e}")
        self.f = self.s.makefile("r")
        self.keyed = False
        self.set(False)

    def set(self, on):
        try:
            self.s.sendall(b"T 1\n" if on else b"T 0\n")
            r = self.f.readline().strip()
        except OSError as e:
            die(3, f"PTT rigctld failed: {e}")
        event(route="key", on=on, reply=r)
        if r != "RPRT 0":
            die(3, f"PTT rigctld at {PTT}: {r}; released")
        self.keyed = on


rig = Rig(PTT)
logline(f"xara: rigctld at {PTT.partition(':')[2] or '127.0.0.1:4532'}")
event(route="start", argv=argv)


class Session:
    def __init__(self, conn, me, them):
        self.conn, self.me, self.them = conn, me, them
        self.stop = None                 # None | "disconnect" | "abort" | "dropped"
        self.t0 = time.monotonic()

    def say(self, line):
        try:
            self.conn.sendall((line + "\r").encode())
        except OSError:
            pass

    def check_die(self):
        if DIE_S and time.monotonic() - self.t0 >= DIE_S:
            die(3, "killed mid-session")

    def burst(self, what, secs):
        rig.set(True)
        logline(f"  {what}")
        end = time.monotonic() + secs
        while time.monotonic() < end:
            self.check_die()
            time.sleep(0.05)
        rig.set(False)

    def close_ours(self):
        """Our QRT frame, the CW ID queued behind it in the same key."""
        rig.set(True)
        logline("  tx c9 f0 Qrt")
        time.sleep(1.4)
        logline("  tx cw Closing")
        if EARLY_DISC:
            self.say("DISCONNECTED")
        time.sleep(CW_S)
        rig.set(False)

    def close_theirs(self):
        """Their QRT heard: the CW ID queued, keyed on the next audio block."""
        logline("  tx cw Closing")
        time.sleep(0.05)
        rig.set(True)
        if EARLY_DISC:
            self.say("DISCONNECTED")
        time.sleep(CW_S)
        rig.set(False)

    def run_chat(self, inbound=False):
        event(route="chat", them=self.them, inbound=inbound)
        if not inbound:
            self.burst("tx c1 f1 Calling", 0.3)
            if self.them == os.environ.get("FAKE_XARA_NOANSWER"):
                self.stop = "noanswer"
                self.say("DISCONNECTED")
                return
        self.say(f"CONNECTED {self.them if inbound else self.me} {self.me if inbound else self.them} {BW}")
        while not self.stop:
            time.sleep(0.05)
        if self.stop in ("disconnect", "dropped"):
            self.close_ours()
        self.say("DISCONNECTED")
        event(route="session_end", stop=self.stop)

    def echo(self, line):
        """A line from our data port: keyed out, then the other side's answer."""
        self.burst("tx L3x1 Chat", 0.2)
        if data_conn is not None:
            try:
                data_conn.sendall(f"{self.them}: {line}\r".encode())
            except OSError:
                pass

    def run(self):
        if SCRIPT == "chat":
            return self.run_chat()
        event(route="session", them=self.them)
        self.burst("tx c1 f1 Calling", 0.6)
        self.say(f"CONNECTED {self.me} {self.them} {BW}")
        for i in range(BURSTS):
            if self.stop:
                break
            logline(f"< BITRATE ({LEVEL})  {LEVEL * 100} bps TX")
            self.burst(f"tx L{LEVEL}x2 Sending", BURST_S)
            time.sleep(0.3)
        if SCRIPT == "theirs" and not self.stop:
            self.close_theirs()
        else:
            self.close_ours()
        if not EARLY_DISC:
            self.say("DISCONNECTED")
        event(route="session_end", stop=self.stop)


current = None
data_conn = None
mycall = CALL


def inbound(conn, after):
    global current
    time.sleep(after)
    if listening and (current is None or current.stop):
        current = Session(conn, mycall, os.environ.get("FAKE_XARA_CALLER", "N0CALL"))
        current.run_chat(inbound=True)


listening = False


def serve_cmd(conn):
    global current, mycall, listening
    buf = b""
    while True:
        try:
            data = conn.recv(4096)
        except OSError:
            data = b""
        if not data:
            # Only the connection that started the session can drop it: a
            # readiness probe or an earlier Pat closing late (a loaded CI
            # runner) must not cut the next session (ci 44386463903).
            if current is not None and current.conn is conn and current.stop is None:
                current.stop = "dropped"     # xara's host_dropped -> drop_link
            event(route="cmd_closed")
            return
        buf += data
        while b"\r" in buf or b"\n" in buf:
            i = min(x for x in (buf.find(b"\r"), buf.find(b"\n")) if x >= 0)
            line, buf = buf[:i].decode().strip(), buf[i + 1:]
            if not line:
                continue
            event(route="cmd", line=line)
            word = line.split()[0].upper()
            if word == "VERSION":
                conn.sendall(b"VERSION VARA HF v4.9.0\r")
            elif word == "CONNECT":
                parts = line.split()
                current = Session(conn, parts[1] if len(parts) > 1 else CALL, parts[2] if len(parts) > 2 else "?")
                conn.sendall(b"OK\r")
                threading.Thread(target=current.run, daemon=True).start()
            elif word == "MYCALL":
                mycall = line.split()[1] if len(line.split()) > 1 else CALL
                conn.sendall(b"OK\r")
            elif word == "LISTEN":
                listening = line.upper().endswith("ON")
                conn.sendall(b"OK\r")
                if listening and os.environ.get("FAKE_XARA_INBOUND_S"):
                    threading.Thread(target=inbound, args=(conn, float(os.environ["FAKE_XARA_INBOUND_S"])),
                                     daemon=True).start()
            elif word in ("DISCONNECT", "ABORT"):
                if current is not None and current.stop is None:
                    current.stop = "abort" if word == "ABORT" else "disconnect"
                conn.sendall(b"OK\r")
            else:
                conn.sendall(b"OK\r")


def listen(port, handler):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((ADDR, port))
    s.listen()
    while True:
        c, _ = s.accept()
        threading.Thread(target=handler, args=(c,), daemon=True).start()


def serve_data(conn):
    global data_conn
    data_conn = conn
    buf = b""
    while True:
        try:
            chunk = conn.recv(4096)
        except OSError:
            return
        if not chunk:
            return
        buf += chunk
        while b"\r" in buf:
            line, buf = buf.split(b"\r", 1)
            event(route="data", line=line.decode(errors="replace"))
            if SCRIPT == "chat" and current is not None and not current.stop:
                threading.Thread(target=current.echo, args=(line.decode(errors="replace"),), daemon=True).start()


threading.Thread(target=listen, args=(PORT + 1, serve_data), daemon=True).start()
listen(PORT, serve_cmd)
