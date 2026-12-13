"""The BBS on a shared node: "node": "mesh" (addons/bbs.py) over the Mesh
add-on's own engine (mesh.py taps and send_raw), and commands-only mode
(bbs_core is_command). Both decide who gets a reply on someone's own node.

  - is_command: ?, L, W, I, B alone; R, D, X, B with a number; S, S!, SR
    with an address (alias, !id, a short name heard, who@PO) and words; P
    with a board and words. Not: "I think so", "R u there", "help", "who",
    "Sure", "S" alone, "? what", a short name nobody has
  - commands-only in the core: a friend's DM gets no reply, no welcome,
    and doesn't count against the rate limit; a command gets no welcome
  - config: node other than "mesh", node with port, node with keys, node
    with commands_only false: not loaded, and says why
  - start refused with no Mesh add-on, and with a Mesh node that has an
    MQTT feed (the broker would get the commands' words)
  - a run, the real Mesh engine over a fake bridge: the BBS knows the
    node; a DM command is claimed (not in the chat, not in its log file),
    answered outside the chat with no welcome; the recipient heard gets a
    notice, and its ack is recorded; a channel message and a friend's
    ordinary DMs ("I think so", "R u there", "help") stay in the chat,
    unanswered; a chatty friend never trips the rate limit; a bare "?"
    is answered; every BBS send is a DM, none is a chat record
  - send_raw refuses a broadcast (none, ^all, !ffffffff) and a text over one packet
  - review 2026-12-13: is_command and handle read "R\n2" alike; "R ²" isn't a
    number; a Meshtastic reply (even "?") is the chat's; a command that fails
    is still claimed; a Mesh node with an MQTT uplink is refused
  - the Mesh switch: off, the BBS says the Mesh add-on is off and the stopped
    engine sends nothing; on, the new engine is tapped from its start (the tap
    waits on the Mesh add-on) and the BBS answers again
  - stop takes the tap off

    python3 tests/bbs_shared_node_test.py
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
import bbs_core  # noqa: E402
from addons import Addons  # noqa: E402
from addons import bbs as bbs_mod  # noqa: E402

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
os.environ["HOME"] = tmp                 # never the real HOME
LOG = os.path.join(tmp, "bridge.jsonl")
os.environ["FAKE_BBS_LOG"] = LOG
bbs_mod.SEND_GAP_S = 0.02
bbs_mod.SHARE_TICK_S = 0.05
MESH = {"port": "usb:MYNODE", "python": sys.executable, "bridge": str(ROOT / "tests" / "fake_bbs_bridge.py"),
        "log": os.path.join(tmp, "mesh.jsonl")}
BBS = {"enabled": True, "node": "mesh", "db": os.path.join(tmp, "bbs.sqlite"),
       "key": os.path.join(tmp, "keys", "bbs-mail.key"), "name": "Test BBS", "sysops": ["!0000beef"]}


def sends():
    try:
        return [json.loads(x) for x in open(LOG)]
    except OSError:
        return []


# --- is_command
core = bbs_core.Bbs(os.path.join(tmp, "core.sqlite"), {"name": "T", "aliases": {"base": "!0000beef"},
                                                        "commands_only": True})
core.set_nodes([{"id": "!0000cafe", "shortName": "RDG"}])
for text, want in [("?", True), ("L", True), ("l", True), ("W", True), ("I", True), ("B", True),
                   ("R 12", True), ("d 3", True), ("X 7", True), ("B 2", True),
                   ("S base Hay / Tuesday", True), ("S !0000abcd hi", True), ("s rdg gate open", True),
                   ("S bob@HUB hello there", True), ("S! base now", True), ("SR bob@HUB hi", True),
                   ("P general Hay for sale", True), ("  r   12 ", True),
                   ("I think so", False), ("R u there", False), ("help", False), ("info", False),
                   ("who", False), ("Sure", False), ("S", False), ("S base", False), ("? what", False),
                   ("S nobody hi", False), ("P nosuchboard hi", False), ("P general", False),
                   ("B there soon", False), ("L8r", False), ("", False), ("S @x@ y", False),
                   ("R ²", False), ("R \u0662", False), ("R\n2", True), ("R\u00a02", True)]:
    check(f"is_command {ascii(text)}", core.is_command(text), want)   # ascii: a Windows console can't print every digit

now = 1_800_000_000.0
check("commands-only: a friend's DM, no reply", core.handle("!0000cafe", "I think so", now), (None, None))
check("... and no welcome recorded for it",
      core.db.execute("SELECT COUNT(*) FROM users").fetchone()[0], 0)
for i in range(30):
    core.handle("!0000cafe", f"chat {i}", now + i)
reply, _ = core.handle("!0000cafe", "?", now + 31)
check("commands-only: a chatty friend's ? still answered (chat isn't counted)", reply.startswith("T\n"), True)
check("commands-only: no welcome on a first command", "Welcome" in reply, False)
for text in ("R\n2", "R\u00a02"):    # review 2026-12-13: claimed by is_command, read as no command by handle
    reply, _ = core.handle("!0000cafe", text, now + 40)
    check(f"handle reads {ascii(text)} as is_command does (an answer, not silence)", reply, "No mail 2 for you. L lists yours.")
core.close()


# --- config checks
for name, block, want in [
        ("node not mesh", {**BBS, "node": "other"}, "node"),
        ("node and port", {**BBS, "port": "usb:X"}, "not both"),
        ("node and keys", {**BBS, "keys": ["A=/x"]}, "keys"),
        ("node and commands_only false", {**BBS, "commands_only": False}, "commands only"),
        ("commands_only not a bool", {**BBS, "commands_only": "yes"}, "commands_only")]:
    reg = Addons(Host(), {"bbs": block}, state_path=None)
    err = reg.items["bbs"]["error"] or ""
    check(f"does not load: {name}, and says why", (err.startswith("not loaded"), want in err), (True, True))


async def refused(cfg):
    host = Host()
    reg = Addons(host, cfg, state_path=None)
    host.addons = reg
    try:
        await reg.get("bbs").start()
        return None
    except RuntimeError as e:
        return str(e)


check("start refused: no Mesh add-on", asyncio.run(refused({"bbs": BBS})),
      "no Mesh add-on on this station to share a node with")
check("start refused: the Mesh node carries an MQTT uplink",
      "MQTT uplink" in (asyncio.run(refused({"mesh": {**MESH, "uplink": "mqtt://192.168.1.5/msh", "uplink_channels": ["LongFast"]},
                                            "bbs": BBS})) or ""), True)
check("start refused: the Mesh node has an MQTT feed",
      "MQTT feed" in (asyncio.run(refused({"mesh": {**MESH, "feed": "mqtt://192.168.1.5/x"}, "bbs": BBS})) or ""),
      True)


# --- a run
async def run():
    host = Host()
    reg = Addons(host, {"mesh": MESH, "bbs": BBS}, state_path=None)
    host.addons = reg
    await reg.start()
    a, mesh = reg.get("bbs"), reg.get("mesh")
    eng = mesh.engine
    check("both on", (reg.items["mesh"]["running"], reg.items["bbs"]["running"]), (True, True))
    check("the BBS runs no bridge of its own", (a.cmd, a.proc), (None, None))
    check("tapped the Mesh engine, knows the node",
          await until(lambda: a._tap in eng.taps and bool(a.me) and a.me["id"] == "!0000b055"), True)
    check("connected", await until(lambda: a.connected), True)
    check("the DM command answered to its sender, outside the chat, no welcome",
          await until(lambda: any(s["to"] == "!0000beef" and "Mail 1 to RDG" in s["text"] for s in sends())), True)
    check("... no welcome", any("Welcome" in s.get("text", "") for s in sends()), False)
    check("the recipient heard: a notice", await until(
        lambda: any(s["to"] == "!0000cafe" and "1 new mail" in s["text"] for s in sends())), True)
    check("the notice's ack is recorded (through the tap)", await until(lambda: a.core.db.execute(
        "SELECT acked_max_id FROM notices WHERE node='!0000cafe'").fetchone() == (1,)), True)
    texts = [r.get("text") for r in eng.messages]
    check("the command is not in the chat", any("it is open" in (t or "") for t in texts), False)
    check("the channel message is the chat's", "L" in texts, True)
    check("no BBS reply or notice is a chat record", any("new mail" in (t or "") or "Mail 1" in (t or "")
                                                          for t in texts), False)
    await asyncio.sleep(0.2)
    check("the chat's log file has no mail words", "it is open" in open(MESH["log"]).read(), False)

    n = len(sends())
    for i, text in enumerate(["I think so", "R u there", "help"] + [f"chat {i}" for i in range(20)]):
        eng._on_bridge({"ev": "msg", "id": 3000 + i, "from": "!0000cafe", "to": "!0000b055", "ch": 0, "dm": True,
                        "text": text})
    await asyncio.sleep(0.3)
    texts = [r.get("text") for r in eng.messages]
    check("a friend's ordinary DMs stay in the chat",
          all(t in texts for t in ("I think so", "R u there", "help", "chat 19")), True)
    check("... and get no reply", len(sends()), n)
    eng._on_bridge({"ev": "msg", "id": 3100, "from": "!0000cafe", "to": "!0000b055", "ch": 0, "dm": True, "text": "?"})
    check("a bare ? is answered, after all that chat (no rate limit)",
          await until(lambda: any(s["to"] == "!0000cafe" and s["text"].startswith("Test BBS") for s in sends())), True)
    check("every BBS send is a DM to a node", all(bbs_core.NODE_ID.match(str(s.get("to") or ""))
                                                   for s in sends() if s.get("cmd") == "send"), True)

    for to, text in ((None, "hi"), ("^all", "hi"), ("!ffffffff", "hi"), ("!0000cafe", "x" * 300)):
        try:
            await eng.send_raw(eng.raw_ref(), text, 0, to)
            got = "sent"
        except ValueError:
            got = "refused"
        check(f"send_raw refuses {('over one packet' if to == '!0000cafe' else 'a broadcast')} ({to})",
              got, "refused")
    check("... and keeps no ref for it", eng._raw, set())

    # Review 2026-12-13: a Meshtastic reply to the owner's message is conversation, even "?".
    await until(lambda: not a.queue)            # the help's last part out first
    await asyncio.sleep(0.2)
    n = len(sends())
    eng._on_bridge({"ev": "msg", "id": 3150, "from": "!0000cafe", "to": "!0000b055", "ch": 0, "dm": True, "text": "?",
                    "reply_id": 1001})
    await asyncio.sleep(0.3)
    check("a reply to the owner's message, even ?, is the chat's, unanswered",
          (any(r.get("id") == 3150 for r in eng.messages), len(sends())), (True, n))
    # Review 2026-12-13: a command that fails is still claimed: its words never fall into the chat.
    real = a.core.handle
    a.core.handle = lambda *x: (_ for _ in ()).throw(OverflowError("boom"))
    eng._on_bridge({"ev": "msg", "id": 3160, "from": "!0000cafe", "to": "!0000b055", "ch": 0, "dm": True,
                    "text": "S base private words"})
    a.core.handle = real
    check("a command that fails is still claimed (not in the chat)",
          any("private words" in (r.get("text") or "") for r in eng.messages), False)
    check("... and the page says it failed", any("a command failed" in r["line"] for r in a.activity), True)

    await reg.power(None, "mesh", False)
    check("Mesh off: the BBS says so", await until(lambda: (a.connected, a.error) == (False, "the Mesh add-on is off")),
          True)
    check("Mesh off: the stopped engine sends nothing", eng._live(), False)
    check("Mesh off: the tap waits on the Mesh add-on for the next engine", a._tap in mesh.taps, True)
    await reg.power(None, "mesh", True)
    eng2 = mesh.engine
    check("Mesh on: the new engine is tapped from its start (no gap for the first DMs)",
          (eng2 is not eng, a._tap in eng2.taps), (True, True))
    check("Mesh on: connected", await until(lambda: a.connected), True)
    n = len(sends())
    eng2._on_bridge({"ev": "msg", "id": 3200, "from": "!0000beef", "to": "!0000b055", "ch": 0, "dm": True, "text": "L"})
    check("... and answers there", await until(lambda: any(s["to"] == "!0000beef" and s["text"].startswith("Mail")
                                                           for s in sends()[n:])), True)
    await reg.power(None, "bbs", False)
    check("BBS off: the tap is gone, from the engine and the add-on", (a._tap in eng2.taps, a._tap in mesh.taps),
          (False, False))
    await reg.stop()


asyncio.run(run())

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
