"""`ranch-radio post-office` (ranch_radio/post_office.py): set up and link two
BBS post offices without editing the host file or handling key files.

  - setup: needs the BBS on; names the post office, listens on 0.0.0.0:7470
    by default; a dry run writes nothing; --apply writes (CLI, scratch HOME)
  - invite: needs setup; a dry run makes no key; with apply, a code holding
    the key and a pending key file, mode 600
  - join an invite: the peer entry (name, address, key file) and the key file
    (mode 600, the same key); a reply code with no key in it
  - join the reply: the inviter's peer entry with the joiner's address, the
    same key in its own file; the pending file gone; a second use refused
  - refused: a damaged code, a reply that doesn't match (forged tag), a code
    from a post office with our own name, an existing key file with another key
  - the written blocks load in the BBS add-on, and check against both,
    running: listener ok, peer "linked"; with the other one stopped, the peer
    line says it can't be reached; with a wrong key, it says so
  - an invited peer with no address yet loads, and says so in check

    python3 tests/post_office_cli_test.py
"""
import asyncio
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import testkit  # noqa: E402
from addons import Addons  # noqa: E402
from addons import bbs as bbs_mod  # noqa: E402
from ranch_radio import post_office as po  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


def refused(fn):
    try:
        fn()
    except po.PoError as e:
        return str(e)
    return None


tmp = Path(tempfile.mkdtemp())
os.environ["FAKE_BBS_LOG"] = str(tmp / "bridge.jsonl")
base = json.loads((ROOT / "examples" / "hosts" / "mac-shack.json").read_text())
PA, PB = testkit.free_port(), testkit.free_port()


def host(name):
    h = json.loads(json.dumps(base))
    h["host"] = name
    h.setdefault("addons", {})["bbs"] = {
        "enabled": True, "port": f"usb:{name.upper()}", "python": sys.executable,
        "bridge": str(ROOT / "tests" / "fake_bbs_bridge.py"), "db": str(tmp / f"{name}.sqlite"),
        "key": str(tmp / name / "mail.key"), "name": f"{name} BBS"}
    return json.dumps(h, indent=2) + "\n"


def apply(plan):
    return plan.new_text


KA, KB = tmp / "ka", tmp / "kb"
a_text, b_text = host("ranch"), host("town")
nobbs = json.loads(a_text)
del nobbs["addons"]["bbs"]
check("setup: needs the BBS on", "ranch-radio add bbs" in (refused(lambda: po.plan_setup(json.dumps(nobbs), "ranch")) or ""),
      True)
check("setup: a bad name", "name" in (refused(lambda: po.plan_setup(a_text, "has space")) or ""), True)
check("invite: needs setup", "setup" in (refused(lambda: po.invite(a_text, "a.example:7470", True, KA)) or ""), True)
a_text = apply(po.plan_setup(a_text, "ranch", f"127.0.0.1:{PA}"))
b_text = apply(po.plan_setup(b_text, "town", f"127.0.0.1:{PB}"))
check("setup: the block", json.loads(a_text)["addons"]["bbs"]["post_office"],
      {"name": "ranch", "listen": f"127.0.0.1:{PA}", "peers": []})
check("setup: default listen", json.loads(apply(po.plan_setup(host("x"), "x")))["addons"]["bbs"]["post_office"]["listen"],
      "0.0.0.0:7470")

check("invite: a dry run makes no key", (po.invite(a_text, f"127.0.0.1:{PA}", False, KA), KA.exists()),
      ((None, None), False))
code, pending = po.invite(a_text, f"127.0.0.1:{PA}", True, KA)
check("invite: a code, and a pending key file, mode 600",
      (code.startswith("RRPO1."), stat.S_IMODE(pending.stat().st_mode)), (True, 0o600))
inv = po.decode(code)
check("invite: who and where", (inv["kind"], inv["po"], inv["addr"]), ("invite", "ranch", f"127.0.0.1:{PA}"))

check("join: a damaged code", "damaged" in (refused(lambda: po.join(b_text, code[:-6] + "xxxxxx", "h:1", True, KB)) or ""),
      True)
check("join: our own name", "own name" in (refused(lambda: po.join(a_text, code, "h:1", True, KA)) or ""), True)
plan, reply = po.join(b_text, code, f"127.0.0.1:{PB}", True, KB)
b_text = apply(plan)
bpeer = json.loads(b_text)["addons"]["bbs"]["post_office"]["peers"]
check("join: town's peer entry for ranch", [(p["name"], p["addr"]) for p in bpeer], [("ranch", f"127.0.0.1:{PA}")])
check("join: the key file, mode 600, the same key",
      (po.bbs_seal.load_key(str(KB / "ranch.key"))[0] == po.bbs_seal.load_key(str(pending))[0], stat.S_IMODE((KB / "ranch.key").stat().st_mode)),
      (True, 0o600))
rep = po.decode(reply)
check("join: the reply carries no key", ("key" in rep, rep["kind"], rep["po"]), (False, "reply", "town"))

forged = po._encode({**rep, "addr": "evil.example:7470"})
check("reply: one that doesn't match our invite", "doesn't match" in (refused(lambda: po.join(a_text, forged, None, True, KA))
                                                                       or ""), True)
plan, _ = po.join(a_text, reply, None, True, KA)
a_text = apply(plan)
apeer = json.loads(a_text)["addons"]["bbs"]["post_office"]["peers"]
check("reply: ranch's peer entry for town, with town's address", [(p["name"], p["addr"]) for p in apeer],
      [("town", f"127.0.0.1:{PB}")])
check("reply: the same key both ends; the pending file gone",
      ((KA / "town.key").read_bytes() == (KB / "ranch.key").read_bytes(), pending.exists()), (True, False))
check("reply: a second use refused", "no invite" in (refused(lambda: po.join(a_text, reply, None, True, KA)) or ""), True)
code2, _ = po.invite(a_text, f"127.0.0.1:{PA}", True, KA)
other = json.loads(host("town"))
other["addons"]["bbs"]["post_office"] = {"name": "town", "listen": "127.0.0.1:1", "peers": []}
check("join: an existing key file with another key is refused, not replaced",
      "another key" in (refused(lambda: po.join(json.dumps(other), code2, "h:1", True, KB)) or ""), True)


async def run():
    async def up(text):
        h = json.loads(text)
        host_ = type("H", (), {"notice": lambda *a, **k: None, "_broadcast": lambda *a: None, "addons": None})()

        async def _send(ws, p):
            pass
        host_._send = _send
        reg = Addons(host_, {"bbs": h["addons"]["bbs"]}, state_path=None)
        host_.addons = reg
        check(f"{h['host']}: the written block loads in the add-on", reg.items["bbs"]["error"], None)
        await reg.start()
        return reg

    ra, rb = await up(a_text), await up(b_text)
    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, po.check, a_text)
    check("check: listener and peer, live", [(w, ok) for w, ok, _ in res], [("listener", True), ("town", True)])
    check("check: says linked", "linked" in res[1][2], True)
    await rb.stop()
    res = await loop.run_in_executor(None, po.check, a_text)
    check("check: the other one down: can't reach it", (res[1][1], "reach" in res[1][2] or "answer" in res[1][2]),
          (False, True))
    rb = await up(b_text)
    bad = json.loads(a_text)
    wrong = tmp / "wrong.key"
    import bbs_seal
    bbs_seal.load_key(str(wrong), create=True)
    bad["addons"]["bbs"]["post_office"]["peers"][0]["key"] = str(wrong)
    res = await loop.run_in_executor(None, po.check, json.dumps(bad))
    check("check: a wrong key: they hang up, said", (res[1][1], "key differs" in res[1][2]), (False, True))
    await ra.stop()
    await rb.stop()


bbs_mod.FWD_EVERY_S = 3600
asyncio.run(run())

# an invited peer whose reply hasn't come: loads, check says so
half = json.loads(b_text)
half["addons"]["bbs"]["post_office"]["peers"][0].pop("addr")
reg = Addons(type("H", (), {"notice": lambda *a, **k: None})(), {"bbs": half["addons"]["bbs"]}, state_path=None)
check("a peer with no address yet loads", reg.items["bbs"]["error"], None)
check("check: a peer with no address dials in, said", (po.check(json.dumps(half))[-1][1], "dials in" in
      po.check(json.dumps(half))[-1][2]), (True, True))

# the hub model (SPEC 7.1): a relaying hub with an address, a dial-only spoke
KH, KF = tmp / "kh", tmp / "kf"
hub_text = apply(po.plan_setup(host("hub"), "hub", "127.0.0.1:7470", relay=True))
check("setup --relay: the hub's block", json.loads(hub_text)["addons"]["bbs"]["post_office"],
      {"name": "hub", "listen": "127.0.0.1:7470", "relay": True, "peers": []})
check("setup --dial-only: can't also listen or relay",
      [("can't" in (refused(lambda: po.plan_setup(host("farm"), "farm", **kw)) or "")) for kw in
       ({"listen": "127.0.0.1:1", "dial_only": True}, {"relay": True, "dial_only": True})], [True, True])
farm_text = apply(po.plan_setup(host("farm"), "farm", dial_only=True))
check("setup --dial-only: no listener", json.loads(farm_text)["addons"]["bbs"]["post_office"],
      {"name": "farm", "peers": []})
check("setup again with an address: dial-only undone, relay cleared",
      json.loads(apply(po.plan_setup(hub_text, "hub", "127.0.0.1:7471")))["addons"]["bbs"]["post_office"].get("relay"),
      None)
check("dial-only: can't invite", "dial-only" in (refused(lambda: po.invite(farm_text, "h:1", True, KF)) or ""), True)
hcode, _ = po.invite(hub_text, "hub.example:7470", True, KH)
check("dial-only join: --addr refused", "leave out --addr" in
      (refused(lambda: po.join(farm_text, hcode, "farm.example:1", True, KF)) or ""), True)
plan, freply = po.join(farm_text, hcode, None, True, KF)
farm_text = apply(plan)
fpo = json.loads(farm_text)["addons"]["bbs"]["post_office"]
check("dial-only join: the hub's address, and mail routed by it",
      ([(p["name"], p["addr"]) for p in fpo["peers"]], fpo["route"]), ([("hub", "hub.example:7470")], "hub"))
check("dial-only join: the reply has no address", po.decode(freply)["addr"], None)
lis_text = apply(po.plan_setup(host("mill"), "mill", "127.0.0.1:7472"))
mcode, _ = po.invite(hub_text, "hub.example:7470", True, KH)
check("a hub's invite says it relays", po.decode(mcode)["relay"], True)
plan, _ = po.join(lis_text, mcode, "mill.example:7472", True, tmp / "km")
check("a listening post office joining a hub routes by it (only its hub passes on others' mail)",
      json.loads(apply(plan))["addons"]["bbs"]["post_office"].get("route"), "hub")
forged = po._encode({**po.decode(freply), "addr": "evil.example:7470"})
check("hub: a reply with an address added is refused", "doesn't match" in
      (refused(lambda: po.join(hub_text, forged, None, True, KH)) or ""), True)
plan, _ = po.join(hub_text, freply, None, True, KH)
hub_text = apply(plan)
check("hub: farm's entry has no address (it dials in)",
      [("addr" in p, p["name"]) for p in json.loads(hub_text)["addons"]["bbs"]["post_office"]["peers"]],
      [(False, "farm")])
H0 = type("H", (), {"notice": lambda *a, **k: None})()
for name, t in (("hub", hub_text), ("farm", farm_text)):
    reg = Addons(H0, {"bbs": json.loads(t)["addons"]["bbs"]}, state_path=None)
    check(f"{name}: the written block loads", reg.items["bbs"]["error"], None)
    if name == "farm":
        a_ = reg.items["bbs"]["addon"]
        check("farm: polls the hub, routes by it", (a_.fed["peers"][0]["poll"], a_.fed["route"]), (True, "hub"))

# the CLI, in a scratch HOME
home = tmp / "home"
(home / ".config" / "ranch-radio" / "hosts").mkdir(parents=True)
hf = home / ".config" / "ranch-radio" / "hosts" / "ranch.json"
hf.write_text(host("ranch"))
env = {**os.environ, "HOME": str(home)}
cli = [sys.executable, str(ROOT / "ranch-radio"), "post-office"]
r = subprocess.run(cli + ["setup", "ranch", "--host", "ranch"], env=env, capture_output=True, text=True)
check("CLI setup: a dry run shows the diff, writes nothing",
      ('"post_office"' in r.stdout, "Dry run" in r.stdout, "post_office" in hf.read_text()), (True, True, False))
r = subprocess.run(cli + ["setup", "ranch", "--host", "ranch", "--apply"], env=env, capture_output=True, text=True)
check("CLI setup --apply: written", json.loads(hf.read_text())["addons"]["bbs"]["post_office"]["name"], "ranch")
r = subprocess.run(cli + ["invite", "--addr", "ranch.example:7470", "--host", "ranch", "--apply"], env=env,
                   capture_output=True, text=True)
check("CLI invite: the code, the warning, the key in HOME's post-office dir",
      ("RRPO1." in r.stdout, "never by email" in r.stdout,
       len(list((home / ".config" / "ranch-radio" / "post-office").glob("pending-*.key")))), (True, True, 1))
shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
