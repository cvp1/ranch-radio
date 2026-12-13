"""BBS post offices over Winlink skeds (bbs_rf.py, the sked side of
addons/bbs.py, bbs_core's SR / hold / release; SPEC section 8 of the mesh
post office design). Nothing here touches a radio: each post office gets a
fake Winlink engine, and a P2P "air" moves Pat-outbox messages between them
when one connects to the other.

  - the batch format: readable, in the clear (no sealing), tags check out;
    another key, an edited line, another post office's batch, a lost line
  - the winlink block: a bad call, URL, role, sked time, skeds closer than
    lead+tail, lead+tail under 15 min, and an HF sked outside attended_hours
    don't load, and say why; an HF sked inside them does
  - SR: the sender's yes at the point of sending; held for the operator
    (its words only in the operator's "held" reply, never the snapshot);
    released by the operator, or straight away for an auto_release sender;
    SR to a peer without a radio link is refused; ? lists SR
  - a sked: prep posts the batch (an empty one from the caller too: the
    "still here"), P2P only, to the peer's call; the listener's window opens
    for lead+tail; go connects (peer=True) at the sked time and not before;
    the listener's check takes the batch from Pat's inbox, the mail lands
    from "!id@ranch", the message is archived; mail sent by radio leaves the
    internet outbox
  - kept once: the same batch again, or a mail that came over the internet
  - an edited batch, or one from a callsign that isn't a peer's, isn't taken
  - missed: a refused connect, no session limit, nothing heard by the
    listener: said once each, degraded() names it, the next good sked clears it
  - a step more than SKED_LATE_S late (a restart) is skipped, never run late
  - HF (attended): prep posts the batch and asks the operator; go never
    connects

    python3 tests/bbs_rf_test.py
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
import bbs_rf  # noqa: E402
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


# --- the format
K, K2 = bbs_rf.rf_key(os.urandom(32)), bbs_rf.rf_key(os.urandom(32))
M = {"id": "a" * 32, "frm": "!0000beef", "frm_short": "BASE", "to": "!0000cafe", "subject": "Feed",
     "body": "Truck comes Tuesday", "t": 1765650000.25}
subj, body = bbs_rf.render(K, "ranch", "town", [M], 1765650100)
check("format: subject", subj, "RRBBS v1 ranch>town 1")
check("format: the words are in the clear", ("Truck comes Tuesday" in body, "From BASE (!0000beef) at ranch" in body),
      (True, True))
check("format: says it's in the clear", "anyone listening can read it" in body, True)
check("format: parses back", bbs_rf.parse(K, subj, body, "ranch", "town"), ([{**M, "dest_po": ""}], 0))
Mh = {**M, "dest_po": "farm"}
subj_h, body_h = bbs_rf.render(K, "ranch", "town", [Mh], 1765650100)
check("format: mail for a post office past the hub keeps where it's going (review 2026-12-13)",
      (bbs_rf.parse(K, subj_h, body_h, "ranch", "town")[0][0]["dest_po"], "!0000cafe@farm" in body_h), ("farm", True))
check("format: dest_po is under the tag", bbs_rf.parse(K, subj_h, body_h.replace('"dest_po":"farm"', '"dest_po":""'),
                                                       "ranch", "town")[1], 1)
check("format: another key: not taken", bbs_rf.parse(K2, subj, body, "ranch", "town"), ([], 1))
check("format: an edited body: not taken", bbs_rf.parse(K, subj, body.replace("Tuesday", "Monday"), "ranch", "town"),
      ([], 1))
try:
    bbs_rf.parse(K, subj, body, "mesa", "town")
    other = None
except bbs_rf.RfError:
    other = "refused"
check("format: another post office's batch", other, "refused")
check("format: a line lost on the way is counted", bbs_rf.parse(K, "RRBBS v1 ranch>town 2", body, "ranch", "town")[1], 1)
check("format: empty batch", bbs_rf.parse(K, *bbs_rf.render(K, "ranch", "town", []), "ranch", "town"), ([], 0))

# --- config
tmp = tempfile.mkdtemp()
os.environ["FAKE_BBS_LOG"] = os.path.join(tmp, "bridge.jsonl")
bbs_mod.SEND_GAP_S = 0.02
bbs_mod.FWD_EVERY_S = 3600          # the internet lane stays out of the way; it's bbs_fed_test's
KEY = os.path.join(tmp, "peer", "pair.key")
bbs_seal.load_key(KEY, create=True)
DEAD = testkit.free_port()          # nothing listens: the internet lane is down


def block(me, peer, wl, po_wl=None):
    return {"enabled": True, "port": f"usb:{me.upper()}", "python": sys.executable,
            "bridge": str(ROOT / "tests" / "fake_bbs_bridge.py"), "db": os.path.join(tmp, f"{me}.sqlite"),
            "key": os.path.join(tmp, me, "mail.key"), "name": f"{me} BBS", "sysops": ["!0000beef"],
            "post_office": {"name": me, "winlink": po_wl or {},
                            "peers": [{"name": peer, "addr": f"127.0.0.1:{DEAD}", "key": KEY, "winlink": wl}]}}


A_WL = {"call": "N9ABC", "url": "ax25+agwpe:///N9ABC?freq=145090", "role": "call", "skeds": ["12:00", "17:00"]}
B_WL = {"call": "N0CALL", "url": "ax25+agwpe:///N0CALL", "role": "listen", "skeds": ["12:00", "17:00"]}


def loads(wl, po_wl=None):
    reg = Addons(Host(None), {"bbs": block("ranch", "town", wl, po_wl)}, state_path=None)
    return reg.items["bbs"]["error"] or ""


class Host:
    def __init__(self, engine):
        self.addons, self.winlink = None, engine

    def notice(self, msg, level="info", ws=None):
        self.notices.append(msg) if hasattr(self, "notices") else setattr(self, "notices", [msg])

    def _broadcast(self, payload):
        pass

    async def _send(self, ws, payload):
        pass


for name, wl, po_wl, want in [
        ("bad call", {**A_WL, "call": "x"}, None, "call"),
        ("bad url", {**A_WL, "url": "http://x"}, None, "url"),
        ("bad role", {**A_WL, "role": "both"}, None, "role"),
        ("bad sked time", {**A_WL, "skeds": ["25:00"]}, None, "HH:MM"),
        ("skeds too close", {**A_WL, "skeds": ["12:00", "12:15"]}, None, "closer"),
        ("lead+tail under 15", A_WL, {"lead_min": 5, "tail_min": 5}, "at least 15"),
        ("HF sked outside attended hours", {**A_WL, "url": "varahf:///N9ABC?freq=7101.2", "skeds": ["22:00"]}, None,
         "attended_hours"),
        ("bad auto_release", A_WL, {"auto_release": ["beef"]}, "auto_release")]:
    err = loads(wl, po_wl)
    check(f"winlink block does not load: {name}, and says why", (err.startswith("not loaded"), want in err), (True, True))
check("an HF sked inside attended hours loads", loads({**A_WL, "url": "varahf:///N9ABC?freq=7101.2"}), "")
check("a VHF sked at night loads (unattended)", loads({**A_WL, "skeds": ["02:00"]}), "")
for name, url in (("on 20 m", "ax25:///N9ABC?freq=14105"), ("with no freq", "ax25:///N9ABC"),
                  ("on the APRS channel", "ax25:///N9ABC?freq=144390")):
    check(f"an ax25 caller {name} at night: refused, it isn't unattended (review 2026-12-13)",
          "attended_hours" in loads({**A_WL, "url": url, "skeds": ["03:00"]}), True)


# --- fake engines on a shared "air"
class Air:
    def __init__(self):
        self.stations = {}                     # call -> engine


class FakeEngine:
    def __init__(self, air, call):
        self.air, self.call = air, call
        air.stations[call] = self
        self.out, self.inbox, self.sent, self.archived, self.calls = {}, {}, {}, [], []
        self.session, self.session_max, self.listening = None, 600, None
        self.refuse = False
        self.n = 0

    def _mid(self):
        self.n += 1
        return f"{self.call}{self.n:04d}"

    async def post_message(self, to, subject, body, p2p_only=True):
        mid = self._mid()
        self.out[mid] = {"MID": mid, "To": to, "Subject": subject, "Body": body, "P2POnly": p2p_only}
        self.calls.append(("post", to, subject, p2p_only))
        return mid, None

    def deliver(self, frm_call, subject, body):
        mid = self._mid()
        self.inbox[mid] = {"MID": mid, "From": {"Addr": frm_call}, "Subject": subject, "Body": body}
        return mid

    def _box(self, box):
        return {"out": self.out, "in": self.inbox, "sent": self.sent}[box]

    async def read_box(self, box):
        return [{k: v for k, v in m.items() if k != "Body"} for m in self._box(box).values()]

    async def read_message(self, box, mid):
        return self._box(box).get(mid)

    async def archive(self, box, mid):
        self.archived.append(self.inbox.pop(mid, None) and mid)
        return True

    async def connect(self, ws, url, via=None, peer=False):
        self.calls.append(("connect", url, peer))
        if self.refuse:
            return
        self.session = asyncio.ensure_future(self._exchange(url))

    async def _exchange(self, url):
        await asyncio.sleep(0.02)
        them = self.air.stations.get(url.split("///")[1].split("?")[0])
        if them is None:
            return
        for mid, m in list(self.out.items()):         # P2P: what's addressed to them goes, both ways
            if m["To"] == them.call:
                them.deliver(self.call, m["Subject"], m["Body"])
                self.sent[mid] = self.out.pop(mid)
        for mid, m in list(them.out.items()):
            if m["To"] == self.call:
                self.deliver(them.call, m["Subject"], m["Body"])
                them.sent[mid] = them.out.pop(mid)

    async def listen_start(self, ws, hours=None):
        self.calls.append(("listen", hours))
        self.listening = None if self.refuse else {"hours": hours}


async def until(pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
    return bool(pred())


async def up(blk, engine):
    host = Host(engine)
    reg = Addons(host, {"bbs": blk}, state_path=None)
    host.addons = reg
    await reg.start()
    a = reg.get("bbs")
    await until(lambda: a.core is not None and bool(a.me) and a.core.db.execute("SELECT COUNT(*) FROM users").fetchone()[0])
    return reg, a, host


def at(hh, mm, day=0):
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hh, mm, 0, 0, 0, -1)) + day * 86400


def mail_in(a, to):
    return a.core.db.execute("SELECT frm FROM mail WHERE to_id = ? ORDER BY id", (to,)).fetchall()


async def run():
    air = Air()
    ea, eb = FakeEngine(air, "N0CALL"), FakeEngine(air, "N9ABC")       # ranch is N0CALL, town N9ABC
    ra, a, ha = await up(block("ranch", "town", A_WL), ea)
    rb, b, hb = await up(block("town", "ranch", B_WL), eb)
    a.clock = b.clock = lambda: at(11, 0)

    help_ = a.core.handle("!0000beef", "?", at(11, 0))[0]
    check("? lists SR", "SR who@PO" in help_, True)
    out, _ = a.core.handle("!0000beef", "SR !0000cafe@town Hay / quokkalantern", at(11, 0))
    check("SR: queued, says held for the operator and in the clear",
          ("queued" in out, "in the clear" in out, "releases it" in out), (True, True, True))
    a.core.handle("!0000beef", "S !0000cafe@town Net / internet only", at(11, 0))
    check("held: one, words for the operator", [(h["subject"], h["body"]) for h in a.core.rf_held()],
          [("Hay", "quokkalantern")])
    snap = json.dumps(a.snapshot())
    check("held: the snapshot counts it, never its words", ('"rf_held": 1' in snap, "quokkalantern" in snap), (True, False))

    # 12:00 sked, nothing released: the caller still sends its "still here"
    await a.sked_tick(at(11, 49))
    await a.sked_idle()
    check("prep: not before its time (lead 10 min)", ea.calls, [])
    await a.sked_tick(at(11, 50))
    await a.sked_idle()
    await b.sked_tick(at(11, 50))
    await b.sked_idle()
    check("prep: the caller's empty batch, P2P only, to the peer's call", ea.calls,
          [("post", "N9ABC", "RRBBS v1 ranch>town 0", True)])
    check("prep: the listener opens a window for lead+tail", eb.calls, [("listen", 0.5)])
    await a.sked_tick(at(11, 59))
    await a.sked_idle()
    check("go: not before the sked", [c for c in ea.calls if c[0] == "connect"], [])
    await a.sked_tick(at(12, 0))
    await a.sked_idle()
    check("go: connects as a peer at the sked", [c for c in ea.calls if c[0] == "connect"],
          [("connect", A_WL["url"], True)])
    await b.sked_tick(at(12, 20))
    await b.sked_idle()
    check("check: the listener heard the caller, archived it",
          (len(eb.archived), [x for x in b.degraded() if "sked" in x]), (1, []))
    check("go: the caller's sked is good", a.rf_state["town"].get("missed"), None)

    # release, 17:00 sked carries it
    await a.command(None, "release", {"id": "all"})
    check("release: nothing held, one released", a.core.rf_counts("town"), (0, 1))
    await a.sked_tick(at(16, 50))
    await a.sked_idle()
    check("prep: the released mail stays in the outbox until Pat has sent it (review 2026-12-13)",
          (a.core.outbox_count(), list(a.core.rf_queued("town").values())), (2, [1]))
    await b.sked_tick(at(16, 50))
    await b.sked_idle()
    await a.sked_tick(at(17, 0))
    await a.sked_idle()
    await b.sked_tick(at(17, 20))
    await b.sked_idle()
    check("go: Pat sent the batch, so it's out of the outbox (the S one stays)", a.core.outbox_count(), 1)
    check("delivered by radio: in town's mailbox from !0000beef@ranch",
          ("!0000beef@ranch",) in mail_in(b, "!0000cafe"), True)
    r = b.core.handle("!0000cafe", "L", at(17, 21))[0]
    n = next(ln.split()[0].lstrip("*") for ln in r.splitlines() if "@ranch" in ln)
    check("the recipient reads it", "quokkalantern" in b.core.handle("!0000cafe", f"R {n}", at(17, 22))[0], True)

    # the same batch again: kept once
    count = b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0]
    mails = [{"id": "b" * 32, "frm": "!0000beef", "frm_short": "BASE", "to": "!0000cafe", "subject": "Dup",
              "body": "once", "t": at(17, 0)}]
    s, bd = bbs_rf.render(a.rf_keys["town"], "ranch", "town", mails)
    eb.deliver("N0CALL", s, bd)
    eb.deliver("N0CALL", s, bd)
    await b._rf_poll()
    check("the same mail twice by radio: kept once",
          b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0], count + 1)
    # edited, and a stranger
    eb.deliver("N0CALL", s, bd.replace('"once"', '"twice"').replace("b" * 32, "c" * 32))
    s3, bd3 = bbs_rf.render(a.rf_keys["town"], "ranch", "town", [{**mails[0], "id": "d" * 32}])
    stranger = eb.deliver("N0XYZ", s3, bd3)
    await b._rf_poll()
    check("an edited batch: not taken", b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0], count + 1)
    check("a stranger's callsign: left in the inbox for the operator", stranger in eb.inbox, True)

    # missed: a refused connect, then cleared by a good sked
    ea.refuse = True
    await a.sked_tick(at(11, 50, 1))
    await a.sked_idle()
    await a.sked_tick(at(12, 0, 1))
    await a.sked_idle()
    check("missed: refused connect, degraded names it",
          any("Winlink sked with town: missed 12:00" in x for x in a.degraded()), True)
    ea.refuse = False
    await a.sked_tick(at(16, 50, 1))
    await a.sked_idle()
    await a.sked_tick(at(17, 0, 1))
    await a.sked_idle()
    check("missed: cleared by the next good sked", [x for x in a.degraded() if "sked" in x], [])
    await b._rf_poll(at(17, 1, 1))            # town's every-minute poll takes it
    # no session limit
    ea.session_max = None
    n_conn = len([c for c in ea.calls if c[0] == "connect"])
    await a.sked_tick(at(11, 50, 2))
    await a.sked_idle()
    await a.sked_tick(at(12, 0, 2))
    await a.sked_idle()
    check("no session limit: no connect, said",
          (len([c for c in ea.calls if c[0] == "connect"]), "session limit" in (a.rf_state["town"]["missed"] or "")),
          (n_conn, True))
    ea.session_max = 600
    await a.sked_tick(at(16, 50, 2))
    await a.sked_idle()
    check("peer unreachable: no second empty batch piles up in Pat's outbox",
          len([m for m in ea.out.values() if m["To"] == "N9ABC"]), 1)
    # listener heard nothing
    await b.sked_tick(at(11, 50, 3))
    await b.sked_idle()
    await b.sked_tick(at(12, 20, 3))
    await b.sked_idle()
    check("listener heard nothing: missed", "nothing from N0CALL" in (b.rf_state["ranch"]["missed"] or ""), True)
    # late: a restart at 12:30 doesn't run the 12:00 sked
    a._sked_done.clear()
    n_conn = len([c for c in ea.calls if c[0] == "connect"])
    await a.sked_tick(at(12, 30, 4))
    await a.sked_idle()
    check("a step more than 5 min late is skipped", len([c for c in ea.calls if c[0] == "connect"]), n_conn)
    check("... and said, not silent (review 2026-12-13)", "wasn't running" in (a.rf_state["town"]["missed"] or ""), True)

    # review 2026-12-13: radio intake
    count = b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0]
    old = [{**mails[0], "id": "e" * 32, "t": at(12, 0) - 8 * 86400}]
    s4, bd4 = bbs_rf.render(a.rf_keys["town"], "ranch", "town", old)
    eb.deliver("N0CALL", s4, bd4)
    await b._rf_poll(at(12, 0))
    check("a radio mail older than 6 days (a replay past fed_seen): not taken",
          b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0], count)
    s5, bd5 = bbs_rf.render(a.rf_keys["town"], "ranch", "town", [{**mails[0], "id": "f" * 32, "t": at(12, 0)}])
    mid5 = eb.deliver("N0CALL", s5, bd5)
    b.core.offline = "a test"
    await b._rf_poll(at(12, 1))
    check("mail offline: the batch waits in Pat's inbox", mid5 in eb.inbox, True)
    b.core.offline = None
    real_receive = b.core.receive
    b.core.receive = lambda *a_, **k: ("no", "mail offline here")
    await b._rf_poll(at(12, 2))
    b.core.receive = real_receive
    check("offline as it was read: kept, not archived", mid5 in eb.inbox, True)
    await b._rf_poll(at(12, 3))
    check("... and taken next time", (mid5 in eb.inbox, b.core.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0]),
          (False, count + 1))

    # review 2026-12-13: a batch the operator deleted from Pat unsent comes back for the next sked
    a.core.handle("!0000beef", "SR !0000cafe@town Back / again", at(13, 0))
    a.core.rf_release("all")
    for mid_ in [m for m in ea.out]:
        del ea.out[mid_]
    a._sked_done.clear()
    await a.sked_tick(at(16, 50, 5))
    queued = a.core.rf_queued("town")
    check("queued in Pat", sum(queued.values()), 1)
    del ea.out[next(iter(queued))]             # deleted, never sent
    await a._rf_settle(a._peer("town"), ea)
    check("deleted unsent: released again, not lost", (a.core.rf_counts("town"), a.core.rf_queued("town")), ((0, 1), {}))
    slow = ea._exchange

    async def hang(url):
        await asyncio.sleep(2)
    ea._exchange = hang
    await a.sked_tick(at(11, 50, 6))
    t0 = time.monotonic()
    await a.sked_tick(at(12, 0, 6))
    check("a session under way holds no other sked: the tick returns at once (review 2026-12-13)",
          (time.monotonic() - t0 < 1, len(a._sked_tasks)), (True, 1))
    await a.sked_idle()
    ea._exchange = slow
    await ra.stop()
    await rb.stop()

    # HF, attended; and auto_release
    eh = FakeEngine(Air(), "N0CALL")
    hf = {**A_WL, "url": "varahf:///N9ABC?freq=7101.2"}
    blk = {**block("ranch", "town", hf, {"auto_release": ["!0000beef"]}), "db": os.path.join(tmp, "hf.sqlite"),
           "key": os.path.join(tmp, "hf", "mail.key")}
    rh, h, hh = await up(blk, eh)
    out, _ = h.core.handle("!0000beef", "SR !0000cafe@town Hay / bales", at(11, 0))
    check("auto_release: SR mail released at once", (h.core.rf_counts("town"), "releases it" in out), ((0, 1), False))
    await h.sked_tick(at(11, 50))
    await h.sked_idle()
    await h.sked_tick(at(12, 0))
    await h.sked_idle()
    check("HF: prep posts the batch and asks the operator",
          (ea is not eh and eh.calls[0][:3] == ("post", "N9ABC", "RRBBS v1 ranch>town 1"),
           any("call them from the Winlink page" in n for n in getattr(hh, "notices", []))), (True, True))
    check("HF: go never connects", [c for c in eh.calls if c[0] == "connect"], [])
    await h.sked_tick(at(12, 20))
    await h.sked_idle()
    check("HF: still in Pat's outbox after the sked: missed, said",
          "still in Pat's outbox" in (h.rf_state["town"]["missed"] or ""), True)
    await rh.stop()


asyncio.run(run())
print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
