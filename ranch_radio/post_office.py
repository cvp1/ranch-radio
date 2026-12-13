"""`ranch-radio post-office`: set up a BBS post office and link it to another,
without hand-editing the host file or handling key files.

    post-office setup NAME [--listen HOST:PORT | --dial-only] [--relay]
    post-office invite --addr HOST:PORT           a one-time code for the other operator
    post-office join CODE [--addr HOST:PORT]      take an invite (prints a reply), or a reply
    post-office check                             try every link, live

Production is a hub (SPEC 7.1): one post office with a public address
(--relay) that the others join with --dial-only. A dial-only office opens
no port: it dials the hub every minute, hands over its mail and takes what
waits for it, and sends mail for any other post office through the hub. A
private network (Tailscale, WireGuard) is an option, never a requirement:
its name is just another --addr.

The link between two post offices is a 32-byte key they share (bbs_fed.py
seals every frame with it). `invite` makes it, keeps it in a pending file,
and puts it in the code: so the code is a secret, handed over in person or
by a message app you trust, never by email or on the mesh. `join` writes the
other side's key file and peer entry and prints a reply code, which carries
that operator's name and address and proves they hold the key (an HMAC, no
key in it), so it may go by any channel. `join REPLY` on the inviting side
finishes the pair.

Host-file edits are plans, as `add` makes them: a diff, written only with
--apply, under the host file's lock (modules.apply). Key files live in
~/.config/ranch-radio/post-office/, mode 600, made by bbs_seal.load_key.
SPEC: staged mesh post office, section 7; the BBS block: addons/bbs.py.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import time
from pathlib import Path

import bbs_fed
import bbs_seal

from . import modules

KEY_DIR = "~/.config/ranch-radio/post-office"
CODE_PREFIX = "RRPO1."
CHECK_IO_S = 5.0
HOSTPORT = re.compile(r"^\[?[A-Za-z0-9.:_-]+\]?:\d{1,5}$")


class PoError(ValueError):
    """Something the operator must fix; the message says what."""


def key_dir():
    return Path(os.path.expanduser(KEY_DIR))


def _encode(d):
    return CODE_PREFIX + base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode()).decode().rstrip("=")


def decode(code):
    code = "".join(str(code).split())          # pasted with line breaks: fine
    if not code.startswith(CODE_PREFIX):
        raise PoError("that isn't a post-office code (they start RRPO1.)")
    try:
        raw = code[len(CODE_PREFIX):]
        d = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except ValueError:
        raise PoError("that code is damaged; copy it again, whole") from None
    if not isinstance(d, dict) or d.get("v") != 1 or d.get("kind") not in ("invite", "reply"):
        raise PoError("that code is from a newer or older version; ask for a new one")
    return d


def _reply_tag(key, iid, name, addr):
    return hmac.new(key, f"rrpo-reply|v1|{iid}|{name}|{addr or '-'}".encode(), hashlib.sha256).hexdigest()


def _bbs(h):
    b = (h.get("addons") or {}).get("bbs")
    if not isinstance(b, dict) or not b.get("enabled", True):
        raise PoError("the BBS isn't on in this host file; first: ranch-radio add bbs --set port=... --apply")
    return b


def _addr(v, what):
    if not v or not HOSTPORT.match(v) or not 0 < int(v.rpartition(":")[2]) < 65536:
        raise PoError(f"{what}: HOST:PORT, the address the other post office reaches this one at "
                      "(a name on a private network you share, or a public name with the port forwarded)")
    return v


def _plan(host, old, h):
    new = json.dumps(h, indent=2) + "\n"
    return modules.Plan(module="bbs", do="post-office", host=host, new_text=new,
                        diff=modules._diff(host, old, new), base_sha=modules.sha(old))


def plan_setup(text, name, listen=None, dial_only=False, relay=False):
    """Name this BBS as post office NAME, listening on LISTEN (default all
    addresses, port 7470), or DIAL_ONLY: no listener, it checks in with the
    post offices it joins. RELAY passes mail between the post offices that
    join it (a hub). Peers already set up are kept."""
    h = json.loads(text)
    b = _bbs(h)
    if not bbs_fed.PO_NAME.match(name or ""):
        raise PoError("a post office's name: up to 16 letters, digits, - or _ (e.g. ranch)")
    po = dict(b.get("post_office") or {})
    po["name"] = name
    if dial_only:
        if listen or relay:
            raise PoError("--dial-only opens no port, so it can't --listen or --relay; a hub needs an address")
        po.pop("listen", None)
        po.pop("relay", None)
    else:
        po["listen"] = _addr(listen or "0.0.0.0:7470", "--listen")
        if relay:
            po["relay"] = True
        else:
            po.pop("relay", None)
    po.setdefault("peers", [])
    b["post_office"] = po
    return _plan(h["host"], text, h)


def _po(h):
    po = _bbs(h).get("post_office")
    if not po or not po.get("name"):
        raise PoError("this BBS isn't a post office yet; first: ranch-radio post-office setup NAME --apply")
    return po


def invite(text, addr, apply_it, kdir=None):
    """(None, None) on a dry run; with apply: (code, pending key path). The
    host file isn't changed: the peer entry is made when the reply comes."""
    po = _po(json.loads(text))
    if not po.get("listen"):
        raise PoError("this post office is dial-only: nobody can reach it, so it can't invite; "
                      "ask the hub's operator for an invite")
    addr = _addr(addr, "--addr")
    if not apply_it:
        return None, None
    kdir = kdir or key_dir()
    iid = secrets.token_hex(4)
    path = kdir / f"pending-{iid}.key"
    key, _ = bbs_seal.load_key(str(path), create=True)
    return _encode({"v": 1, "kind": "invite", "id": iid, "po": po["name"], "addr": addr, "relay": bool(po.get("relay")),
                    "key": base64.b64encode(key).decode()}), path


def _add_peer(h, name, addr, key_path):
    po = _po(h)
    if name.lower() == po["name"].lower():
        raise PoError(f"that code is from {name}, which is this post office's own name; one of you renames "
                      "(post-office setup NEWNAME)")
    peers = [p for p in po.get("peers", []) if p.get("name", "").lower() != name.lower()]
    old = next((p for p in po.get("peers", []) if p.get("name", "").lower() == name.lower()), {})
    entry = {**old, "name": name, "key": str(key_path).replace(os.path.expanduser("~"), "~", 1)}
    if addr:
        entry["addr"] = addr
    po["peers"] = peers + [entry]


def join(text, code, addr, apply_it, kdir=None):
    """An invite: (plan, reply code or None on a dry run). A reply: (plan,
    None). The key file is written only with apply."""
    kdir = kdir or key_dir()
    h = json.loads(text)
    po = _po(h)
    d = decode(code)
    if not bbs_fed.PO_NAME.match(str(d.get("po", ""))) or not re.fullmatch(r"[0-9a-f]{8}", str(d.get("id", ""))):
        raise PoError("that code is damaged; copy it again, whole")
    if d["kind"] == "invite":
        try:
            key = base64.b64decode(d["key"], validate=True)
        except (KeyError, ValueError, TypeError):
            raise PoError("that code is damaged; copy it again, whole") from None
        if len(key) != bbs_seal.KEY_BYTES:
            raise PoError("that code is damaged; copy it again, whole")
        if po.get("listen"):
            addr = _addr(addr, "--addr")
        elif addr:
            raise PoError("this post office is dial-only: leave out --addr (the hub never dials it)")
        _addr(d.get("addr"), "the invite's address")
        path = kdir / f"{d['po']}.key"
        _add_peer(h, d["po"], d["addr"], path)
        if (not po.get("listen") or d.get("relay") is True) and not po.get("route"):
            # mail for any other post office goes by the hub; and only the post office we route through
            # may pass on others' mail to us (bbs_core.receive), so a hub's invite sets it
            po["route"] = d["po"]
        plan = _plan(h["host"], text, h)
        if not apply_it:
            return plan, None
        _write_key(path, key)
        return plan, _encode({"v": 1, "kind": "reply", "id": d["id"], "po": po["name"], "addr": addr,
                              "tag": _reply_tag(key, d["id"], po["name"], addr)})
    pending = kdir / f"pending-{d['id']}.key"
    try:
        key, _ = bbs_seal.load_key(str(pending))
    except bbs_seal.SealError:
        raise PoError("no invite of ours matches that reply (made on another machine, or already used)") from None
    if d.get("addr") is not None:          # None: a dial-only post office; it dials us
        _addr(d.get("addr"), "the reply's address")
    if not hmac.compare_digest(str(d.get("tag", "")), _reply_tag(key, d["id"], d["po"], d["addr"])):
        raise PoError("that reply doesn't match our invite; ask them to run join again with the invite as sent")
    path = kdir / f"{d['po']}.key"
    _add_peer(h, d["po"], d["addr"], path)
    plan = _plan(h["host"], text, h)
    if apply_it:
        _write_key(path, key)
        pending.unlink()                       # used: one invite, one pairing
    return plan, None


def _write_key(path, key):
    """The pair's key at PATH, mode 600, whole or not at all. An existing
    file with another key is a different pairing: refused, never replaced."""
    try:
        have, _ = bbs_seal.store_key(str(path), key)
        if bbs_seal.load_key(str(path))[0] != key or have != key:   # read back: the checks the BBS makes
            raise PoError(f"{path} already holds another key (an earlier link with that post office); move it "
                          "aside first if this replaces it")
    except bbs_seal.SealError as e:
        raise PoError(str(e)) from None


def check(text, now=None):
    """[(what, ok, line)] for this post office: its listener, then each peer
    (key file, address, a live sealed ping that the peer must answer)."""
    h = json.loads(text)
    po = _po(h)
    out = []
    host, _, port = po.get("listen", "").rpartition(":")
    if po.get("listen"):
        local = "127.0.0.1" if host.strip("[]") in ("0.0.0.0", "::", "") else host.strip("[]")
        try:
            socket.create_connection((local, int(port)), timeout=CHECK_IO_S).close()
            out.append(("listener", True, f"{po['name']} is listening on {po['listen']}"))
        except OSError as e:
            out.append(("listener", False, f"nothing listening on {po['listen']} ({e.strerror or e}): "
                                           "is the station running with the BBS on?"))
    if not po.get("peers"):
        out.append(("peers", False, "no other post offices yet: post-office invite --addr HOST:PORT"))
    for p in po.get("peers", []):
        out.append(_check_peer(po["name"], p, time.time() if now is None else now))
    return out


def _check_peer(me, p, now):
    name = p.get("name", "?")
    try:
        key, _ = bbs_seal.load_key(os.path.expanduser(p.get("key", "")))
    except bbs_seal.SealError as e:
        return (name, False, f"{name}: the key file can't be used ({e})")
    if not p.get("addr"):
        return (name, True, f"{name}: dials in to us (dial-only; the station shows when it last checked in)")
    host, _, port = p["addr"].rpartition(":")
    sealer = bbs_seal.Sealer(key)
    try:
        with socket.create_connection((host.strip("[]"), int(port)), timeout=CHECK_IO_S) as s:
            s.settimeout(CHECK_IO_S)
            frame = bbs_fed.make(sealer, me, name, {"kind": "ping"}, now)
            mid = bbs_fed.head(frame[4:])["id"]
            s.sendall(frame)
            n = int.from_bytes(_read(s, 4), "big")
            if not 0 < n <= bbs_fed.FRAME_MAX:
                raise bbs_fed.FedError("a bad answer")
            env = bbs_fed.head(_read(s, n))
            if env["id"] != mid:
                raise bbs_fed.FedError("an answer to something else")
            body = bbs_fed.open_body(sealer, env, me, time.time(), "rep")
    except (socket.timeout, TimeoutError):
        return (name, False, f"{name}: {p['addr']} didn't answer in {CHECK_IO_S:g}s (firewall, or the wrong address)")
    except ConnectionError:
        return (name, False, f"{name}: {p['addr']} answered, then hung up: they don't know us by "
                             f"{me!r}, or the key differs (set up again with a new invite)")
    except OSError as e:
        return (name, False, f"{name}: can't reach {p['addr']} ({e.strerror or e})")
    except bbs_fed.FedError as e:
        return (name, False, f"{name}: {e}")
    if body.get("kind") != "ok":
        return (name, False, f"{name}: refused ({body.get('why', 'no reason given')})")
    return (name, True, f"{name}: linked ({p['addr']}, key matches, clocks agree)")


def _read(s, n):
    buf = b""
    while len(buf) < n:
        got = s.recv(n - len(buf))
        if not got:
            raise ConnectionError("closed")
        buf += got
    return buf
