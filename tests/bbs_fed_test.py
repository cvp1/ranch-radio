"""BBS post offices talking (bbs_fed.py, addons/bbs.py; SPEC section 7 of the
mesh post office design).

  - frames: one opens with the pair's key; another key, an edited frame,
    the wrong direction, another post office's frame, a stale one, junk
    and an oversize one don't
  - the post_office block: a bad name, a bad address, a peer named twice
    or after ourselves don't load, and say why
  - two add-ons on loopback ("ranch" and "town"), each with its own fake
    bridge and mailbox, sharing one peer key:
      - a directory goes across; mail to who@town by short name and by
        !id lands in town's mailbox, from "!id@ranch", and the queue empties
      - the outbox holds no mail words while the mail waits
      - town down: the mail waits, degraded() names town; town back: it goes,
        and its directory (sent after its node list) keeps BASE by name
      - after FWD_GIVE_UP_S it bounces to its sender from postmaster
      - a frame sealed with another key gets no answer and changes nothing
      - the same frame twice: acked twice, delivered once
      - urgent mail to another post office is refused

    python3 tests/bbs_fed_test.py
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import bbs_core  # noqa: E402
import bbs_fed  # noqa: E402
import bbs_seal  # noqa: E402
import testkit  # noqa: E402
from addons import Addons  # noqa: E402
from addons import bbs as bbs_mod  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


def raises(fn):
    try:
        fn()
    except bbs_fed.FedError as e:
        return str(e)
    return None


# --- frames
K1, K2 = bbs_seal.Sealer(os.urandom(32)), bbs_seal.Sealer(os.urandom(32))
now = time.time()
f = bbs_fed.make(K1, "ranch", "town", {"kind": "mail", "x": 1}, now)
env = bbs_fed.head(f[4:])
check("frame: length prefix", int.from_bytes(f[:4], "big"), len(f) - 4)
check("frame: opens with the pair's key", bbs_fed.open_body(K1, env, "town", now), {"kind": "mail", "x": 1})
check("frame: no words in clear", b'"x"' in f, False)
check("frame: another key doesn't open", "doesn't open" in (raises(lambda: bbs_fed.open_body(K2, env, "town", now)) or ""), True)
check("frame: for another post office", raises(lambda: bbs_fed.open_body(K1, env, "ranch", now)), "not for this post office")
check("frame: wrong direction", raises(lambda: bbs_fed.open_body(K1, env, "town", now, "rep")), "wrong direction")
check("frame: stale", (raises(lambda: bbs_fed.open_body(K1, env, "town", now + 301)) or "").startswith("stale"), True)
for what, edit in [("re-addressed from", {"from": "other"}), ("re-timed", {"ts": env["ts"] + 1}),
                   ("new id", {"id": "0" * 32}), ("turned into a reply", {"dir": "rep"})]:
    e2 = {**env, **edit}
    check(f"frame: {what} doesn't open", raises(lambda e2=e2: bbs_fed.open_body(K1, e2, "town", now, e2["dir"])) is not None, True)
check("frame: junk", raises(lambda: bbs_fed.head(b"nope")), "not a frame")
check("frame: bad name", raises(lambda: bbs_fed.head(json.dumps({**env, "from": "a b"}).encode())), "bad from")
check("frame: too big", raises(lambda: bbs_fed.make(K1, "a", "b", {"kind": "dir", "u": "x" * bbs_fed.FRAME_MAX}, now)),
      "frame too big")

worst = {"kind": "dir", "users": [{"id": f"!{i:08x}", "short": "\U0001F434" * 8} for i in range(bbs_core.DIRECTORY_SEND_MAX)]}
check("frame: the largest directory sent still fits", len(bbs_fed.make(K1, "a", "b", worst, now)) <= bbs_fed.FRAME_MAX + 4, True)

# --- config
tmp = tempfile.mkdtemp()
os.environ["FAKE_BBS_LOG"] = os.path.join(tmp, "bridge.jsonl")
bbs_mod.SEND_GAP_S = 0.02
bbs_mod.FWD_EVERY_S = 0.2
bbs_mod.FWD_IO_S = 3.0
KEY = os.path.join(tmp, "peer", "ranch-town.key")
bbs_seal.load_key(KEY, create=True)


class Host:
    def __init__(self):
        self.addons = None

    def notice(self, msg, level="info", ws=None):
        pass

    def _broadcast(self, payload):
        pass

    async def _send(self, ws, payload):
        pass


def block(me, port, peer, peer_port, key=KEY):
    return {"enabled": True, "port": f"usb:{me.upper()}", "python": sys.executable,
            "bridge": str(ROOT / "tests" / "fake_bbs_bridge.py"), "db": os.path.join(tmp, f"{me}.sqlite"),
            "key": os.path.join(tmp, me, "mail.key"), "name": f"{me} BBS", "sysops": ["!0000beef"],
            "post_office": {"name": me, "listen": f"127.0.0.1:{port}",
                            "peers": [{"name": peer, "addr": f"127.0.0.1:{peer_port}", "key": key}]}}


PA, PB = testkit.free_port(), testkit.free_port()
A, B = block("ranch", PA, "town", PB), block("town", PB, "ranch", PA)
for name, po, want in [
        ("bad name", {"name": "has space"}, "name"),
        ("bad peer addr", {"name": "x", "peers": [{"name": "y", "addr": "nohost", "key": KEY}]}, "addr"),
        ("bad listen", {"name": "x", "listen": "h:99999"}, "listen"),
        ("peer named after us", {"name": "x", "peers": [{"name": "X", "addr": "h:1", "key": KEY}]}, "twice"),
        ("peer without a key", {"name": "x", "peers": [{"name": "y", "addr": "h:1"}]}, "key")]:
    reg = Addons(Host(), {"bbs": {**A, "post_office": po}}, state_path=None)
    err = reg.items["bbs"]["error"] or ""
    check(f"post_office does not load: {name}, and says why", (err.startswith("not loaded"), want in err), (True, True))


async def until(pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
    return bool(pred())


async def up(blk):
    host = Host()
    reg = Addons(host, {"bbs": blk}, state_path=None)
    host.addons = reg
    await reg.start()
    a = reg.get("bbs")
    await until(lambda: a.core is not None and bool(a.me))
    return reg, a


def mail_in(a, to):
    return a.core.db.execute("SELECT frm FROM mail WHERE to_id = ? ORDER BY id", (to,)).fetchall()


async def roundtrip(frame):
    r, w = await asyncio.open_connection("127.0.0.1", PB)
    w.write(frame)
    await w.drain()
    try:
        n = int.from_bytes(await asyncio.wait_for(r.readexactly(4), 3), "big")
        return await r.readexactly(n)
    except (asyncio.IncompleteReadError, ConnectionError):
        return None
    finally:
        w.close()


async def run():
    ra, a = await up(A)
    rb, b = await up(B)
    t = time.time()
    # BASE (!0000beef) has DMed both (the fake bridge's script), so both directories name BASE.
    await until(lambda: b.core.db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0)
    reply = await a._exchange("town", {"kind": "dir", "users": a.core.directory_out()}, t)
    check("directory: town acks", reply, {"kind": "ok"})
    reply = await b._exchange("ranch", {"kind": "dir", "users": b.core.directory_out()}, t)
    check("directory: ranch has town's users",
          a.core.db.execute("SELECT node, short FROM directory WHERE po = 'town'").fetchall(), [("!0000beef", "BASE")])

    out, _ = a.core.handle("!0000beef", "S base@town Feed run / zebrafinch at the gate", time.time())
    check("mail by short name: queued", "queued" in out, True)
    a._fwd_wake.set()
    check("mail by short name: lands in town from !0000beef@ranch",
          await until(lambda: mail_in(b, "!0000beef") == [("!0000beef@ranch",)]), True)
    check("mail by short name: ranch's queue empties", await until(lambda: a.core.outbox_count() == 0), True)
    l_out, _ = b.core.handle("!0000beef", "L", time.time())
    n = next(ln.split()[0].lstrip("*") for ln in l_out.splitlines() if "@ranch" in ln)
    l_out, _ = b.core.handle("!0000beef", f"R {n}", time.time())
    check("town reads it, words intact, sender labelled", ("zebrafinch" in l_out, "BASE@ranch" in l_out), (True, True))

    out, _ = a.core.handle("!0000beef", "S! base@town Fire / now", time.time())
    check("urgent to another post office: refused", "queued" in out, False)

    # town down: the mail waits, sealed
    await rb.stop()
    out, _ = a.core.handle("!0000beef", "S !0000cafe@town Hay / quokkalantern", time.time())
    a._fwd_wake.set()
    check("town down: the mail waits, tried", await until(
        lambda: a.core.db.execute("SELECT tries FROM outbox").fetchone() == (1,)), True)
    check("town down: degraded names town", any(x.startswith("bbs: post office town") for x in a.degraded()), True)
    a.core.db.commit()
    check("town down: the outbox file holds no mail words",
          b"quokkalantern" in open(A["db"], "rb").read(), False)
    # town back: it goes at its next try
    rb, b = await up(B)
    with a.core.db:
        a.core.db.execute("UPDATE outbox SET next_t = 0")
    a._fwd_wake.set()
    check("town back: delivered", await until(lambda: ("!0000beef@ranch",) in mail_in(b, "!0000cafe")), True)
    check("town back: degraded clears", await until(lambda: not any("town" in x for x in a.degraded())), True)

    # wrong key: no answer, nothing lands
    # Town's fake node DMs "S rdg Gate" 0.2 s into each start: both starts' mail in before counting (CI 2026-12-13,
    # Windows: it landed after the count, so "delivered once" saw 5 for 4)
    check("town's own startup mail in, both starts'", await until(lambda: mail_in(b, "!0000cafe").count(("!0000beef",)) == 2), True)
    before = b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0]
    bad = bbs_fed.make(K2, "ranch", "town", {"kind": "mail", "frm": "!0000beef", "to": "!0000cafe",
                                             "subject": "x", "body": "y"}, time.time())
    check("another key: no answer", await roundtrip(bad), None)
    check("another key: nothing lands", b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0], before)

    # the same frame twice: delivered once
    key = bbs_seal.Sealer(bbs_seal.load_key(KEY)[0])
    good = bbs_fed.make(key, "ranch", "town", {"kind": "mail", "frm": "!0000beef", "to": "!0000cafe",
                                               "subject": "Once", "body": "only once"}, time.time())
    r1, r2 = await roundtrip(good), await roundtrip(good)
    b1 = bbs_fed.open_body(key, bbs_fed.head(r1), "ranch", time.time(), "rep")
    b2 = bbs_fed.open_body(key, bbs_fed.head(r2), "ranch", time.time(), "rep")
    check("replay: both acked, the second as a repeat", (b1, b2), ({"kind": "ok"}, {"kind": "ok", "again": True}))
    check("replay: delivered once", b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0], before + 1)

    # bounce: town down past FWD_GIVE_UP_S
    await rb.stop()
    out, _ = a.core.handle("!0000beef", "S base@town Gone / never arrives", time.time())
    with a.core.db:
        a.core.db.execute("UPDATE outbox SET t = t - ?", (bbs_core.FWD_GIVE_UP_S + 1,))
    a._fwd_wake.set()
    check("bounce: back to its sender from postmaster", await until(
        lambda: (bbs_core.POSTMASTER,) in mail_in(a, "!0000beef")), True)
    check("bounce: the queue empties", a.core.outbox_count(), 0)
    await ra.stop()


asyncio.run(run())
print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
