"""The hub model (SPEC 7.1 of the mesh post office): one post office with a
public listener (the hub, which relays), the others dial out only and check
in with it. Three add-ons on loopback, each with its own fake bridge and
mailbox; nothing on air.

  - a spoke's mail to the hub's user goes when the spoke dials
  - the hub's mail to a spoke waits for that spoke's check-in, lands there
    from "!id@hub", and leaves the hub's outbox only once the spoke acks it
  - spoke to spoke through the hub: lands from "!id@ranch" (where it
    started, not the hub); the reply goes back the same way
  - a check-in whose acks were lost: the hub hands the mail over again, the
    spoke keeps it once
  - directories: after both spokes trade theirs with the hub, a short name
    at the other spoke resolves
  - refused for good, said at once (not after 3 days): an unknown post
    office, a hub that doesn't relay, a non-member at the hub
  - relayed mail is never relayed twice (hops)
  - a spoke that hasn't checked in, with mail waiting: degraded() says so
  - the help line names the hub
  - review 2026-12-13: a peer that isn't our hub can't speak for another
    post office (origin_po, directories); negative hops refused; mail the
    hub took but couldn't deliver goes back to where it started; mail
    refused while the receiver's mail is offline is taken on the retry,
    not acked as a repeat; one address can't hold every listener slot; a
    federation loop's unexpected error is shown, and the loop goes on

    python3 tests/bbs_hub_test.py
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import bbs_seal  # noqa: E402
import testkit  # noqa: E402
from addons import Addons  # noqa: E402
from addons import bbs as bbs_mod  # noqa: E402

import logging; logging.basicConfig(level=logging.INFO) if os.environ.get("HUB_DEBUG") else None
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


tmp = tempfile.mkdtemp()
os.environ["FAKE_BBS_LOG"] = os.path.join(tmp, "bridge.jsonl")
bbs_mod.SEND_GAP_S = 0.02
bbs_mod.FWD_EVERY_S = 0.2
bbs_mod.POLL_S = 3600            # check-ins are driven by the test (check_in), not the clock
bbs_mod.FWD_IO_S = 3.0
K_R, K_T = os.path.join(tmp, "k", "hub-ranch.key"), os.path.join(tmp, "k", "hub-town.key")
bbs_seal.load_key(K_R, create=True)
bbs_seal.load_key(K_T, create=True)
HUB = testkit.free_port()


class Host:
    def __init__(self):
        self.addons = None

    def notice(self, msg, level="info", ws=None):
        pass

    def _broadcast(self, payload):
        pass

    async def _send(self, ws, payload):
        pass


def block(me, po, **extra):
    return {"enabled": True, "port": f"usb:{me.upper()}", "python": sys.executable,
            "bridge": str(ROOT / "tests" / "fake_bbs_bridge.py"), "db": os.path.join(tmp, f"{me}.sqlite"),
            "key": os.path.join(tmp, me, "mail.key"), "name": f"{me} BBS", "sysops": ["!0000beef"],
            "post_office": {"name": me, **po}, **extra}


def hub_block(relay=True, members=None):
    return block("hub", {"listen": f"127.0.0.1:{HUB}", "relay": relay,
                         "peers": [{"name": "ranch", "key": K_R}, {"name": "town", "key": K_T}]},
                 **({"members": members} if members else {}))


def spoke(me, key):
    return block(me, {"route": "hub", "peers": [{"name": "hub", "addr": f"127.0.0.1:{HUB}", "key": key}]})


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
    check(f"{blk['post_office']['name']}: loads", reg.items["bbs"]["error"], None)
    await reg.start()
    a = reg.get("bbs")
    await until(lambda: a.core is not None and bool(a.me)
                and a.core.db.execute("SELECT COUNT(*) FROM users").fetchone()[0])
    return reg, a


def mail_in(a, to):
    return [r[0] for r in a.core.db.execute("SELECT frm FROM mail WHERE to_id = ? ORDER BY id", (to,))]


def bounces(a):
    """The bounces' texts, read as BASE would (subjects are sealed in the file)."""
    lst = a.core.handle("!0000beef", "L", time.time())[0] or ""
    ns = [ln.split()[0].lstrip("*") for ln in lst.splitlines()[1:] if "postmaster" in ln]
    return [a.core.handle("!0000beef", f"R {n}", time.time())[0] for n in ns]


async def run():
    rh, hub = await up(hub_block())
    rr, ranch = await up(spoke("ranch", K_R))
    rt, town = await up(spoke("town", K_T))
    check("spoke: the help line names the hub", "through hub" in ranch.core.handle("!0000beef", "?", time.time())[0],
          True)
    check("spoke: polls the hub (it has no listener)", ranch._peer("hub")["poll"], True)

    ranch.core.handle("!0000beef", "S !0000cafe@hub Feed / zebrafinch", time.time())
    ranch._fwd_wake.set()
    check("spoke to hub: delivered when the spoke dials", await until(
        lambda: "!0000beef@ranch" in mail_in(hub, "!0000cafe")), True)

    hub.core.handle("!0000beef", "S !0000cafe@ranch Gate / quokkalantern", time.time())
    check("hub to spoke: waits in the hub's outbox", hub.core.outbox_count(), 1)
    await ranch.check_in("hub")
    check("hub to spoke: lands at the spoke's check-in, from !0000beef@hub", "!0000beef@hub" in mail_in(ranch, "!0000cafe"),
          True)
    check("hub to spoke: out of the hub's outbox once acked", hub.core.outbox_count(), 0)

    ranch.core.handle("!0000beef", "S !0000cafe@town Hay / pangolinbell", time.time())
    ranch._fwd_wake.set()
    check("spoke to spoke: the hub takes it for town", await until(lambda: hub.core.outbox_count() == 1), True)
    await town.check_in("hub")
    check("spoke to spoke: lands at town from where it started", "!0000beef@ranch" in mail_in(town, "!0000cafe"), True)
    check("spoke to spoke: words intact", any("pangolinbell" in town.core.handle("!0000cafe", f"R {n}", time.time())[0]
                                              for n in range(1, 4)), True)
    town.core.handle("!0000cafe", "S !0000beef@ranch Re: Hay / got it", time.time())
    town._fwd_wake.set()
    await until(lambda: hub.core.outbox_count() == 1)
    await ranch.check_in("hub")
    check("the reply goes back the same way", "!0000cafe@town" in mail_in(ranch, "!0000beef"), True)

    # acks lost: the hub hands it over again, the spoke keeps it once
    hub.core.handle("!0000beef", "S !0000cafe@town Twice / once only", time.time())
    before = len(mail_in(town, "!0000cafe"))
    reply = await town._exchange("hub", {"kind": "poll", "acks": []}, time.time())
    town._take_reply("hub", reply, time.time())
    town._acks.clear()                               # the acks never reach the hub
    check("lost acks: the hub still holds it", hub.core.outbox_count(), 1)
    await town.check_in("hub")
    await town.check_in("hub")
    check("lost acks: handed over again, kept once", (len(mail_in(town, "!0000cafe")) - before, hub.core.outbox_count()),
          (1, 0))

    # directories
    await town._exchange("hub", {"kind": "dir", "users": town.core.directory_out()}, time.time())
    reply = await ranch._exchange("hub", {"kind": "dir", "users": ranch.core.directory_out()}, time.time())
    ranch._take_reply("hub", reply, time.time())
    out, _ = ranch.core.handle("!0000beef", "S base@town Name / by short name", time.time())
    check("directories through the hub: a short name at town resolves", "queued" in out, True)

    # refused for good: said at once
    ranch.core.handle("!0000beef", "S !0000cafe@nowhere Lost / nobody", time.time())
    ranch._fwd_wake.set()
    check("an unknown post office: back to the sender at once, saying why",
          await until(lambda: any("no post office nowhere" in b for b in bounces(ranch))), True)
    check("relayed mail is never relayed twice", hub.core.receive(
        "ranch", {"kind": "mail", "frm": "!0000beef", "to": "!0000cafe", "subject": "x", "body": "y",
                  "dest_po": "town", "hops": 1}, time.time(), mid="e" * 32), ("no", "relayed once already"))

    # review 2026-12-13
    now = time.time()
    m = {"kind": "mail", "frm": "!0000beef", "to": "!0000cafe", "subject": "x", "body": "y", "t": now}
    check("only our hub speaks for another post office: origin_po from a plain peer refused",
          hub.core.receive("ranch", {**m, "origin_po": "town"}, now, mid="1" * 32),
          ("no", "only our hub passes on other post offices' mail"))
    check("negative hops refused", hub.core.receive("ranch", {**m, "dest_po": "town", "hops": -3}, now, mid="2" * 32),
          ("no", "bad mail"))
    hub._take_reply("ranch", {"dirs": {"farm": [{"id": "!0000aaaa", "short": "EVIL"}]}}, now)
    check("directories from a peer that isn't our hub: ignored",
          hub.core.db.execute("SELECT COUNT(*) FROM directory WHERE po = 'farm'").fetchone()[0], 0)
    check("relayed for town", hub.core.receive("ranch", {**m, "dest_po": "town"}, now, mid="3" * 32), ("ok", None))
    oid, payload = next(x for x in hub.core.outbox_for("town", 50) if x[0] == "3" * 32)
    hub.core.outbox_bounce(oid, payload, "town", now, "town is gone")
    await ranch.check_in("hub")
    check("mail the hub couldn't deliver goes back to where it started",
          f"{hub.core.me}@hub" in mail_in(ranch, "!0000beef"), True)
    check("the relayed one is out of the hub's outbox", "3" * 32 in [x[0] for x in hub.core.outbox_for("town", 50)], False)
    n0 = len(mail_in(hub, "!0000cafe"))
    hub.core.offline = "a test"
    r1 = await ranch._exchange("hub", m, time.time(), mid="4" * 32)
    hub.core.offline = None
    r2 = await ranch._exchange("hub", m, time.time(), mid="4" * 32)
    check("refused while offline, then taken on the retry (not acked as a repeat)",
          (r1["kind"], r1.get("final"), r2["kind"], r2.get("again"), len(mail_in(hub, "!0000cafe")) - n0),
          ("no", False, "ok", None, 1))
    hogs = [await asyncio.open_connection("127.0.0.1", HUB) for _ in range(bbs_mod.FED_CONNS_PER_IP)]
    await asyncio.sleep(0.1)
    rd, wr = await asyncio.open_connection("127.0.0.1", HUB)
    check("one address can't take more than its share of the listener",
          await asyncio.wait_for(rd.read(1), 2), b"")
    wr.close()
    for _, w in hogs:
        w.close()
    await until(lambda: not hub._conn_ip)
    check("... and its slots come back", (await ranch.check_in("hub"), hub._conn_ip), (True, {}))
    real = hub.core.outbox_due
    hub.core.outbox_due = lambda *a, **k: 1 / 0
    hub._fwd_wake.set()
    check("a forward loop error is shown", await until(lambda: any("forward failing" in x for x in hub.degraded())),
          True)
    hub.core.outbox_due = real
    hub._fwd_wake.set()
    check("... and the loop goes on", await until(lambda: not hub.loop_errors), True)

    # a spoke silent with mail waiting
    bbs_mod.DIALIN_LATE_S = 0
    hub.core.handle("!0000beef", "S !0000cafe@town Wait / for you", time.time())
    check("a spoke that hasn't checked in: degraded says so",
          any("town hasn't checked in" in x for x in hub.degraded()), True)
    bbs_mod.DIALIN_LATE_S = 600
    for r in (rh, rr, rt):
        await r.stop()

    # a hub that doesn't relay; a non-member at the hub
    rh, hub = await up({**hub_block(relay=False, members=["!0000beef"]), "db": os.path.join(tmp, "hub2.sqlite"),
                        "key": os.path.join(tmp, "hub2", "mail.key")})
    rr, ranch = await up({**spoke("ranch", K_R), "db": os.path.join(tmp, "ranch2.sqlite"),
                          "key": os.path.join(tmp, "ranch2", "mail.key")})
    ranch.core.handle("!0000beef", "S !0000cafe@town Hay / no relay", time.time())
    ranch._fwd_wake.set()
    check("a hub that doesn't relay: back at once", await until(lambda: len(bounces(ranch)) == 1), True)
    ranch.core.handle("!0000beef", "S !0000cafe@hub Hi / not a member there", time.time())
    ranch._fwd_wake.set()
    check("a non-member at the hub: back at once", await until(lambda: len(bounces(ranch)) == 2), True)
    check("nothing left queued", ranch.core.outbox_count(), 0)
    await rh.stop()
    await rr.stop()


asyncio.run(run())
print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
