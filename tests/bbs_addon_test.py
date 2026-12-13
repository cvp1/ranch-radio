"""The BBS add-on (addons/bbs.py) over a fake bridge (tests/fake_bbs_bridge.py).

  - a good block loads, on, in the messaging group; a block without a port,
    with a bad sysop id, bad boards or bad keys does not load, and says why
  - it refuses to start on a port the Mesh add-on lists too
  - started: the bridge runs on the block's port; the node's id is known
  - a DM command is answered to its sender; a channel message and a
    reaction are not answered
  - the recipient, heard on the air (not over MQTT), gets a new-mail
    notice; its ack marks the notice delivered (no second one)
  - the hourly cap drops a reply past HOUR_MAX and says so
  - the page: post and delete a bulletin as "station"; a bad board is a
    notice, not a crash; the snapshot has counts but never a mail's words
  - the database file is mode 600; the key is made on first start (mode
    600), the mail is sealed (the file holds no mail words) and the page
    says "sealed"
  - started again with the key gone: the key is NOT remade, mail is
    offline, a DM is answered "offline", degraded() says why
  - a mailbox file that can't be read: no key is made
  - degraded() is empty while connected; stop ends the bridge
  - it is in the catalog and the manifest

    python3 tests/bbs_addon_test.py
"""
import asyncio
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from addons import Addons  # noqa: E402
from addons import bbs as bbs_mod  # noqa: E402
from ranch_radio import catalog, manifest  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


class Host:
    def __init__(self):
        self.notices, self.sent = [], []
        self.addons = None

    def notice(self, msg, level="info", ws=None):
        self.notices.append((msg, level))

    def _broadcast(self, payload):
        self.sent.append(json.loads(payload))

    async def _send(self, ws, payload):
        self.sent.append(json.loads(payload))


async def until(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
    return bool(pred())


tmp = tempfile.mkdtemp()
LOG = os.path.join(tmp, "bridge.jsonl")
os.environ["FAKE_BBS_LOG"] = LOG
bbs_mod.SEND_GAP_S = 0.02
BLOCK = {"enabled": True, "port": "usb:BBSNODE", "python": sys.executable,
         "bridge": str(ROOT / "tests" / "fake_bbs_bridge.py"), "db": os.path.join(tmp, "bbs.sqlite"),
         "key": os.path.join(tmp, "keys", "bbs-mail.key"),       # never the real HOME's default
         "name": "Test BBS", "sysops": ["!0000BEEF"]}


def sends():
    try:
        return [json.loads(x) for x in open(LOG)]
    except OSError:
        return []


# --- config checks
for name, block, want in [
        ("no port", {"enabled": True}, "port"),
        ("bad sysop id", {**BLOCK, "sysops": ["beef"]}, "sysops"),
        ("bad boards", {**BLOCK, "boards": ["Has Space"]}, "boards"),
        ("bad keys", {**BLOCK, "keys": ["nofile"]}, "keys"),
        ("bad keep_read_days", {**BLOCK, "keep_read_days": 0}, "keep_read_days"),
        ("bad key", {**BLOCK, "key": 7}, "key"),
        ("bad posting", {**BLOCK, "posting": {"general": "anyone"}}, "posting")]:
    reg = Addons(Host(), {"bbs": block}, state_path=None)
    err = reg.items["bbs"]["error"] or ""
    check(f"does not load: {name}, and says why", (err.startswith("not loaded"), want in err), (True, True))


# --- clash with the Mesh add-on
class FakeMesh:
    opts = {"port": "ble:NODE_A", "radios": [{"port": "/dev/x,usb:BBSNODE"}]}


host = Host()
reg = Addons(host, {"bbs": BLOCK}, state_path=None)
host.addons = reg
reg.items["mesh"] = {"addon": FakeMesh(), "on": True, "error": None, "running": True}
try:
    asyncio.run(reg.get("bbs").start())
    clash = None
except RuntimeError as e:
    clash = str(e)
check("refuses a port the Mesh add-on lists", clash, "the Mesh add-on uses usb:BBSNODE too")


# --- a run
async def run():
    host = Host()
    reg = Addons(host, {"bbs": BLOCK}, state_path=None)
    host.addons = reg
    d = {x["name"]: x for x in reg.describe()}["bbs"]
    check("loads, on, in messaging, no error", (d["label"], d["group"], d["on"], d["error"]),
          ("BBS", "messaging", True, None))
    await reg.start()
    a = reg.get("bbs")
    check("started", reg.items["bbs"]["running"], True)
    check("bridge on the block's port", a.cmd[2], "usb:BBSNODE")
    check("connected, knows its node", await until(lambda: bool(a.me) and a.me["id"] == "!0000b055"), True)
    check("DM answered to its sender, welcomed (its first message)",
          await until(lambda: any(s["to"] == "!0000beef" and "Mail 1 to RDG" in s["text"] for s in sends())
                      and any(s["to"] == "!0000beef" and "Welcome to Test BBS" in s["text"] for s in sends())),
          True)
    check("recipient heard on the air: notice sent",
          await until(lambda: any(s["to"] == "!0000cafe" and "1 new mail" in s["text"] for s in sends())), True)
    check("the notice's ack is recorded", await until(lambda: a.core.db.execute(
        "SELECT acked_max_id FROM notices WHERE node='!0000cafe'").fetchone() == (1,)), True)
    await asyncio.sleep(0.3)
    replies = [s["text"] for s in sends() if s["to"] == "!0000beef"]
    check("channel message and reaction not answered (one reply, in its parts)",
          (len(replies), all(r.startswith(f"[{i}/{len(replies)}]") for i, r in enumerate(replies, 1))), (2, True))
    check("one notice, not two (MQTT hearing doesn't count; acked)",
          sum(1 for s in sends() if s["to"] == "!0000cafe"), 1)
    check("activity says what was done", any("BASE: S to RDG" in r["line"] for r in a.activity), True)
    check("database is mode 600", stat.S_IMODE(os.stat(BLOCK["db"]).st_mode), 0o600)
    check("key made on first start, mode 600", stat.S_IMODE(os.stat(BLOCK["key"]).st_mode), 0o600)
    check("page says mail is sealed", a.snapshot()["summary"]["mail"], "sealed")
    check("the file holds no mail words", b"it is open" in open(BLOCK["db"], "rb").read(), False)

    await reg.command(None, {"t": "addon", "addon": "bbs", "do": "post", "board": "general", "text": "Hay Tuesday"})
    s = a.snapshot()
    check("page post: a bulletin from station",
          [(b["board"], b["from"], b["text"]) for b in s["summary"]["bulletins"]], [("general", "station", "Hay Tuesday")])
    await reg.command(None, {"t": "addon", "addon": "bbs", "do": "post", "board": "nope", "text": "x"})
    check("bad board: a notice", host.notices[-1][0].startswith("BBS: No board 'nope'"), True)
    await reg.command(None, {"t": "addon", "addon": "bbs", "do": "delete", "id": s["summary"]["bulletins"][0]["id"]})
    check("page delete", a.snapshot()["summary"]["bulletins"], [])
    check("snapshot: boxes with counts", a.snapshot()["summary"]["boxes"],
          [{"id": "!0000cafe", "name": "RDG", "total": 1, "unread": 1}])
    check("snapshot: never a mail's words", "it is open" in json.dumps(a.snapshot()), False)
    check("degraded: nothing while connected", a.degraded(), [])

    a.sent_t.extend([time.time()] * bbs_mod.HOUR_MAX)
    n = len(sends())
    a._queue_reply("!0000beef", 0, "over the cap")
    check("past HOUR_MAX: dropped and said", await until(lambda: any("dropped" in r["line"] for r in a.activity)), True)
    check("... and not sent", len(sends()), n)

    proc = a.proc
    await reg.stop()
    check("stop ends the bridge", proc.returncode is not None, True)


asyncio.run(run())


async def run_keyless():
    os.replace(BLOCK["key"], BLOCK["key"] + ".away")
    open(LOG, "w").close()
    host = Host()
    reg = Addons(host, {"bbs": BLOCK}, state_path=None)
    host.addons = reg
    await reg.start()
    a = reg.get("bbs")
    check("key gone: not remade", os.path.exists(BLOCK["key"]), False)
    check("key gone: mail offline", bool(a.core.offline), True)
    check("key gone: a DM is answered offline",
          await until(lambda: any(s["to"] == "!0000beef" and s["text"].startswith("BBS mail is offline") for s in sends())), True)
    check("key gone: degraded says why", any(x.startswith("bbs: mail offline") for x in a.degraded()), True)
    await reg.stop()


asyncio.run(run_keyless())


async def run_junk_mailbox():
    junk = {**BLOCK, "db": os.path.join(tmp, "junk.sqlite"), "key": os.path.join(tmp, "keys2", "bbs-mail.key")}
    open(junk["db"], "wb").write(b"not a database " * 100)
    host = Host()
    reg = Addons(host, {"bbs": junk}, state_path=None)
    host.addons = reg
    try:
        await reg.start()
    except Exception:       # a mailbox SQLite refuses may stop the start; what matters is no key was made
        pass
    check("a mailbox that can't be read: no key made (review 4)", os.path.exists(junk["key"]), False)
    await reg.stop()


asyncio.run(run_junk_mailbox())

check("in the catalog (ranch_radio/catalog.py)", "bbs" in catalog.by_name(), True)
check("in the manifest, an add-on in the addons block (ranch_radio/manifest.py)",
      (manifest.MANIFESTS.get("bbs") or {}).get("block"), ("addons", "bbs"))
check("manifest, no Mesh add-on: asks for the BBS's own node",
      manifest.asked(manifest.template("bbs", "linux", ())), ["port"])
shared_t = manifest.template("bbs", "macos", ("mesh",))
check("manifest, Mesh add-on on: shares its node, commands only, nothing to ask",
      (shared_t, manifest.asked(shared_t)), ({"enabled": True, "node": "mesh", "commands_only": True}, []))
check("manifest, the shared block is one the BBS accepts", bbs_mod.Bbs(Host(), shared_t).shared, True)
check("manifest, the template itself is untouched", manifest.MANIFESTS["bbs"]["template"]["any"],
      {"enabled": True, "port": manifest.ASK})

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
