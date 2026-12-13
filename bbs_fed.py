"""Frames between BBS post offices (addons/bbs.py carries them; bbs_core.py
acts on what's in them). Pure: stdlib only, no I/O.

A post office (PO) is one BBS. Mail for WHO@PO goes from this PO to PO over
the network: one frame each way on a short TCP connection to the peer's
listener (its own port, not a station HTTP route, so peer trust never mixes
with the operator login).

    frame  = 4-byte big-endian length || JSON
    JSON   = {"v": 1, "from": PO, "to": PO, "id": 32 hex, "ts": time, "dir": "req"|"rep",
              "sealed": bbs_seal value of the body's JSON}
    AD     = "bbs-fed|v1|dir|from|to|id|ts"

The seal is bbs_seal's encrypt-then-MAC under the 32-byte key that pair of
POs shares, so a frame from anyone without the key, or one edited, replayed
into the other direction, or re-addressed, doesn't open: open() refuses it
before the body is parsed. Freshness: ts within SKEW_S of the receiver's
clock; the receiver remembers ids for SEEN_KEEP_S and acks a repeat without
acting on it again (bbs_core.fed_seen). Design: SPEC.md section 7.
"""

import json
import math
import re
import secrets

import bbs_seal

VERSION = 1
FRAME_MAX = 64 * 1024        # bytes: a mail is under 1 KB; a directory of a few hundred users fits
SKEW_S = 300                 # a frame's time may be this far from ours
SEEN_KEEP_S = 86400          # ids remembered this long (well past SKEW_S)
PO_NAME = re.compile(r"^[A-Za-z0-9_-]{1,16}$")
KINDS = ("mail", "dir", "ping", "poll", "ok", "no")   # ping: post-office check; poll: a check-in


class FedError(Exception):
    """A frame that isn't for us, doesn't open, or is stale."""


def _ad(direction, frm, to, mid, ts):
    return f"bbs-fed|v{VERSION}|{direction}|{frm}|{to}|{mid}|{ts!r}".encode()


def make(sealer, frm, to, body, now, direction="req", mid=None):
    """A frame (bytes, length first) carrying BODY (a dict) from FRM to TO."""
    mid = mid or secrets.token_hex(16)
    ts = float(now) + 0.0
    try:
        sealed = sealer.seal(json.dumps(body, separators=(",", ":"), ensure_ascii=False),
                             _ad(direction, frm, to, mid, ts))
    except bbs_seal.SealError:
        raise FedError("frame too big") from None
    raw = json.dumps({"v": VERSION, "from": frm, "to": to, "id": mid, "ts": ts, "dir": direction,
                      "sealed": sealed}).encode()
    if len(raw) > FRAME_MAX:
        raise FedError("frame too big")
    return len(raw).to_bytes(4, "big") + raw


def head(raw):
    """The plain envelope of a frame's JSON (no length prefix): who it is
    from, so the receiver can pick the key. Nothing in it is trusted until
    open_body() succeeds."""
    if len(raw) > FRAME_MAX:
        raise FedError("frame too big")
    try:
        env = json.loads(raw)
    except ValueError:
        raise FedError("not a frame") from None
    if not isinstance(env, dict) or env.get("v") != VERSION:
        raise FedError("not a v1 frame")
    for k in ("from", "to"):
        if not isinstance(env.get(k), str) or not PO_NAME.match(env[k]):
            raise FedError(f"bad {k}")
    if not isinstance(env.get("id"), str) or not re.fullmatch(r"[0-9a-f]{32}", env["id"]):
        raise FedError("bad id")
    if not isinstance(env.get("ts"), (int, float)) or isinstance(env.get("ts"), bool) \
            or not math.isfinite(env["ts"]):
        raise FedError("bad time")
    if env.get("dir") not in ("req", "rep") or not isinstance(env.get("sealed"), str):
        raise FedError("bad frame")
    return env


def open_body(sealer, env, me, now, direction="req"):
    """The body (a dict) of ENV, a frame for ME in DIRECTION, or FedError."""
    if env["to"].lower() != me.lower():
        raise FedError("not for this post office")
    if env["dir"] != direction:
        raise FedError("wrong direction")
    if abs(float(now) - env["ts"]) > SKEW_S:
        raise FedError("stale: check both clocks")
    try:
        text = sealer.open(env["sealed"], _ad(env["dir"], env["from"], env["to"], env["id"], float(env["ts"]) + 0.0),
                           limit=FRAME_MAX)
    except bbs_seal.SealError:
        raise FedError("doesn't open: wrong key, or changed") from None
    try:
        body = json.loads(text)
    except ValueError:
        raise FedError("bad body") from None
    if not isinstance(body, dict) or body.get("kind") not in KINDS:
        raise FedError("bad body")
    return body
