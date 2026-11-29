"""The Winlink page's VARA HF modem toggle (ranch_radio/vara_switch.py) and
Pat's two edits (ranch_radio/pat_edit.py). Nothing here runs Mercury or
xara, keys a radio, runs launchctl or lsof, opens a port, or reads this
machine's Pat config: HOME is a scratch dir, every probe and the agent's
kickstart are fakes, Pat's config is a temp file.

  - Pat's edits: to Mercury, varahf.addr on Mercury's port and MERCURY added
    (PUBLIC kept; unset becomes ["PUBLIC", "MERCURY"]), the dated backup
    written and equal to the original BEFORE the write, the file's mode and
    indent kept, the password untouched and never in a log line; back to
    xara, MERCURY removed only when this tool added it (an operator's own
    MERCURY stays); a write that does not read back -> refused and the
    original put back; an unreadable config, no varahf block, service_codes
    not a list -> refused, the file byte-for-byte unchanged, no backup
  - through vara_backend.apply (fake Ops) with edit_pat: the whole switch in
    one go, Pat's edit checked by the real vara_refusal; a corrupt write ->
    stopped before Pat's restart, the pending state kept (VARA refused)
  - plans: a busy radio or station -> the blocker by name, no plan id, and
    an apply then makes zero ops calls; a forged or unknown id, an expired
    plan, a host file or Pat config changed since, a radio busy at apply ->
    refused, nothing written, nothing started; a good plan -> request +
    "queued" status, the agent started once, the plan spent; Mercury not
    built -> refused with doctor's recipe
  - the station: a read-only page can't plan or apply (it may read status)
  - the job: its lines in the status file while it runs, readable by a new
    station process mid-switch (the restart) and after; "Mercury HF ready"
    announced once; a stray start with no request does nothing
  - render: the one-shot agent (RunAtLoad and KeepAlive false) on a Mac with
    Mercury set up, none without; doctor: missing -> warn, installed -> ok

    python3 tests/vara_switch_test.py
"""
import asyncio
import copy
import functools
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

SCRATCH = Path(tempfile.mkdtemp(prefix="rr-vara-switch-"))
os.environ["HOME"] = str(SCRATCH / "home")
os.environ["XDG_CONFIG_HOME"] = str(SCRATCH / "xdg")
os.environ["RANCH_RADIO_HOSTS"] = ""
os.environ.pop("CC_OBS_TOKENS_FILE", None)
(SCRATCH / "home").mkdir()
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from ranch_radio import doctor, manifest, modules, pat_edit, render, vara_backend, vara_switch  # noqa: E402
import mercury_tnc  # noqa: E402
import testkit  # noqa: E402

fails = 0
PW = "s3cret-fake-pw"
ST_LABEL = render.STATION_LABEL


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


def section(name, fn):
    global fails
    try:
        r = fn()
        if asyncio.iscoroutine(r):
            asyncio.run(r)
    except Exception as e:                 # noqa: BLE001
        fails += 1
        print(f"FAIL {name}: raised {type(e).__name__}: {e}")


_n = [0]


def tmpdir():
    _n[0] += 1
    d = SCRATCH / f"t{_n[0]}"
    d.mkdir()
    return d


def patcfg(path, addr="localhost:8300", codes=None, indent=2):
    cfg = {"mycall": "N9ABC", "secure_login_password": PW, "listen": [], "schedule": {},
           "varahf": {"addr": addr, "rig": "ic7300", "ptt_ctrl": False},
           "hamlib_rigs": {"ic7300": {"address": "localhost:4533"}}}
    if codes is not None:
        cfg["service_codes"] = codes
    Path(path).write_text(json.dumps(cfg, indent=indent) + "\n")
    os.chmod(path, 0o600)
    return str(path)


def host(d, vara_modem="xara", mercury_built=True):
    """mac-shack with xara and Mercury HF, its Pat config and Mercury binary in d."""
    text = (ROOT / "examples/hosts/mac-shack.json").read_text()
    h = json.loads(modules.plan_add(text, "mercury", {"audio_in": "BuiltInCodecUID", "audio_out": "BuiltInCodecUID",
                                                      "call": "N0CALL"}, source="page").new_text)
    h["winlink"]["xara"] = manifest.template("vara", "macos", ["winlink"])
    h["winlink"]["xara"].update(audio_in="USB Audio CODEC", audio_out="USB Audio CODEC", call="N0CALL")
    h["winlink"]["vara_modem"] = vara_modem
    h["winlink"]["pat_config"] = patcfg(d / "pat.json")
    exe = d / "mercury"
    if mercury_built:
        exe.write_bytes(b"\x7fELF..." + mercury_tnc.PATCH_MARK + b"...")
    h["winlink"]["mercury"]["bin"] = str(exe)
    hp = d / "hosts" / f"{h['host']}.json"
    hp.parent.mkdir(exist_ok=True)
    hp.write_text(json.dumps(h, indent=2) + "\n")
    return h, hp


# ---------------------------------------------------------------- Pat's edits

def pat_edits():
    d = tmpdir()
    home = d / "home"
    p = patcfg(d / "pat.json")
    orig = Path(p).read_bytes()
    seen = {}

    def writer(path, text, mode):        # the write itself: was the backup already there, and equal?
        baks = sorted(Path(path).parent.glob("pat.json.*.bak"))
        seen["backup_before_write"] = bool(baks) and baks[0].read_bytes() == orig
        pat_edit._write(path, text, mode)
    said = []
    bak = pat_edit.apply(p, "mercury", 8340, home, log=said.append, writer=writer)
    cfg = json.loads(Path(p).read_text())
    check("pat: the backup existed and matched the original before the write", seen.get("backup_before_write"), True)
    check("pat: the backup is dated, beside the config, the original bytes",
          (bak.parent == Path(p).parent, ".20" in bak.name, bak.read_bytes() == orig), (True, True, True))
    check("pat: to Mercury -> varahf.addr on 8340, service_codes [PUBLIC, MERCURY]",
          (cfg["varahf"]["addr"], cfg["service_codes"]), ("localhost:8340", ["PUBLIC", "MERCURY"]))
    check("pat: nothing else changed (rig, ptt_ctrl, the password)",
          (cfg["varahf"]["rig"], cfg["varahf"]["ptt_ctrl"], cfg["secure_login_password"]), ("ic7300", False, PW))
    check("pat: mode 0600 and the two-space indent kept",
          (stat.S_IMODE(os.stat(p).st_mode), '\n  "mycall"' in Path(p).read_text()), (0o600, True))
    check("pat: the password is in no log line", any(PW in s for s in said), False)
    check("pat: the real vara_refusal now passes for Mercury", pat_edit_ok(p, 8340, "mercury"), None)
    check("pat: a second run changes nothing (no new backup)",
          (pat_edit.apply(p, "mercury", 8340, home, log=said.append), len(list(d.glob("pat.json.*.bak")))), (None, 1))
    pat_edit.apply(p, "xara", 8300, home, log=said.append)
    cfg = json.loads(Path(p).read_text())
    check("pat: back to xara -> 8300, and MERCURY we added is gone (service_codes unset again)",
          (cfg["varahf"]["addr"], "service_codes" in cfg), ("localhost:8300", False))
    check("pat: two dated backups, distinct names", len(list(d.glob("pat.json.*.bak"))), 2)
    # The operator's own MERCURY stays
    p2 = patcfg(d / "pat2.json", addr="localhost:8340", codes=["PUBLIC", "MERCURY"])
    pat_edit.apply(p2, "xara", 8300, d / "home2", log=said.append)
    check("pat: an operator's own MERCURY stays when going back to xara",
          json.loads(Path(p2).read_text())["service_codes"], ["PUBLIC", "MERCURY"])
    # Codes already there plus another
    p3 = patcfg(d / "pat3.json", codes=["PUBLIC", "EMCOMM"])
    pat_edit.apply(p3, "mercury", 8340, d / "home3", log=said.append)
    check("pat: other codes kept, MERCURY appended", json.loads(Path(p3).read_text())["service_codes"],
          ["PUBLIC", "EMCOMM", "MERCURY"])


def pat_edit_ok(path, port, backend):
    import pat_config
    return pat_config.vara_refusal(path, port, 4533, backend=backend)


def pat_corrupt():
    d = tmpdir()
    p = patcfg(d / "pat.json")
    orig = Path(p).read_bytes()

    def bad(path, text, mode):
        Path(path).write_text(text[: len(text) // 2])    # a torn write
    try:
        pat_edit.apply(p, "mercury", 8340, d / "home", log=lambda s: None, writer=bad)
        raised = None
    except pat_edit.PatEditError as e:
        raised = str(e)
    check("pat: a write that does not read back -> refused", bool(raised and "did not read back" in raised), True)
    check("pat: ... and the original put back, the backup kept",
          (Path(p).read_bytes() == orig, len(list(d.glob("pat.json.*.bak")))), (True, 1))


def pat_unreadable():
    d = tmpdir()
    for name, body in [("not JSON", b'{"varahf": {"addr": "localhost:8300",'),
                       ("no varahf", json.dumps({"mycall": "N9ABC", "secure_login_password": PW}).encode()),
                       ("service_codes a string", json.dumps({"varahf": {"addr": "x"}, "service_codes": "PUBLIC"}).encode()),
                       ("an array", b"[]")]:
        p = d / f"pat-{len(name)}.json"
        p.write_bytes(body)
        try:
            pat_edit.apply(str(p), "mercury", 8340, d / "home", log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
        check(f"pat: {name} -> refused, the file unchanged, no backup, no password in the reason",
              (why is not None, p.read_bytes() == body, list(d.glob(p.name + ".*.bak")), PW in (why or "")),
              (True, True, [], False))
    try:
        pat_edit.apply(str(d / "missing.json"), "mercury", 8340, d / "home", log=lambda s: None)
        why = None
    except pat_edit.PatEditError as e:
        why = str(e)
    check("pat: no config file -> refused, none created", (why is not None, (d / "missing.json").exists()), (True, False))


# ---------------------------------------------------------------- vara_backend with edit_pat, fake Ops

PORTS = {"xara": [8300, 8301], "mercury": [8340, 8341, 8342]}


class FakeOps:
    """launchd, processes and sockets as sets (as mercury_module_test's);
    Pat's edit and the Pat check are the real code on the temp config."""

    def __init__(self, home, loaded, procs, listening, busy=(), on_station_restart=None):
        self.home = Path(home)
        self.loaded_set, self.procs, self.listen = set(loaded), set(procs), set(listening)
        self.busy, self.lane_up, self.modem_up = set(busy), False, set()
        self.pids, self.calls, self.on_station_restart = {ST_LABEL: 1000}, [], on_station_restart

    def idle(self, h, r):
        rid = r["id"] if r else "station"
        self.calls.append(("idle", rid))
        if rid in self.busy:
            return False, (f"{r['name'] if r else 'the station'} has 1 rigctl client connected (JTDX, WSJT-X...)")
        return True, "idle"

    def loaded(self, label):
        return label in self.loaded_set

    def bootout(self, label, out):
        self.calls.append(("bootout", label))
        self.loaded_set.discard(label)
        name = "mercury" if "mercury" in label else "xara"
        self.procs.discard(name)
        self.modem_up.discard(name)
        self.listen -= set(PORTS[name])
        return 0

    def up(self, label, path, out):
        self.calls.append(("up", label))
        self.loaded_set.add(label)
        if self.lane_up:
            self.modem_up.add("mercury" if "mercury" in label else "xara")
        return 0

    def pid(self, label):
        return self.pids.get(label)

    def restart(self, label, path, out):
        self.calls.append(("restart", label))
        if label == ST_LABEL:
            self.pids[label] += 1
            if self.on_station_restart:
                self.on_station_restart()
        else:
            self.lane_up = True
        return 0

    def proc_alive(self, name):
        return name in self.procs

    def listening(self, port):
        return "present" if port in self.listen else "absent"

    def connected(self, port):
        return "absent"

    def lane_refusal(self, h, r, backend):
        return None if self.lane_up else "port 4535: absent"

    def modem_refusal(self, h, backend):
        return None if backend in self.modem_up else f"{backend} is not listening"

    def pat_ready(self, h):
        return True

    def pat_refusal(self, h, to):
        return vara_backend.pat_refusal(h, to)          # the real check, on what was written

    def edit_pat(self, h, to, log):
        self.calls.append(("edit_pat", to))
        return vara_backend.Ops.edit_pat(self, h, to, log)

    def wait(self, pred, timeout):
        return pred()


def xara_ops(home, **kw):
    return FakeOps(home, {"ranch-radio.xara"}, {"xara"}, {8300, 8301}, **kw)


def noinstall(hh, hm):
    return []


def backend_edit_pat():
    d = tmpdir()
    home = d / "home"
    (home / render.AGENTS).mkdir(parents=True)
    h, hp = host(d)
    ops = xara_ops(home)
    said = []
    rc = vara_backend.apply(h, hp, "mercury", ops=ops, home=home, log=said.append, install=noinstall, edit_pat=True)
    cfg = json.loads(Path(h["winlink"]["pat_config"]).read_text())
    check("apply --edit-pat: one run all the way (exit 0)", (rc, said[-1][-40:] if rc else ""), (0, ""))
    check("apply --edit-pat: Pat's edit after the idle checks, before the station restart",
          [c for c in ops.calls if c[0] in ("edit_pat", "restart") or c == ("idle", "station")][-3:],
          [("idle", "station"), ("edit_pat", "mercury"), ("restart", ST_LABEL)])
    check("apply --edit-pat: Pat's config on Mercury, MERCURY listed",
          (cfg["varahf"]["addr"], cfg["service_codes"]), ("localhost:8340", ["PUBLIC", "MERCURY"]))
    check("apply --edit-pat: fence and pending lifted",
          ((home / vara_backend.FENCE).exists(), vara_backend.pending_of(home)), (False, None))
    # Without the flag: unchanged behaviour (stops for Pat's edits, exit 2, writes nothing)
    d2 = tmpdir()
    home2 = d2 / "home"
    (home2 / render.AGENTS).mkdir(parents=True)
    h2, hp2 = host(d2)
    before = Path(h2["winlink"]["pat_config"]).read_bytes()
    rc = vara_backend.apply(h2, hp2, "mercury", ops=xara_ops(home2), home=home2, log=lambda s: None, install=noinstall)
    check("apply without --edit-pat: exit 2, Pat's config untouched, pending set",
          (rc, Path(h2["winlink"]["pat_config"]).read_bytes() == before, vara_backend.pending_of(home2)["to"]),
          (2, True, "mercury"))


def backend_corrupt_write():
    d = tmpdir()
    home = d / "home"
    (home / render.AGENTS).mkdir(parents=True)
    h, hp = host(d)
    orig = pat_edit._write

    def torn(path, text, mode):
        if isinstance(text, bytes):                   # putting the original back: a real write
            return orig(path, text, mode)
        Path(path).write_text(text[:20])
    pat_edit._write = torn
    try:
        said = []
        ops = xara_ops(home)
        rc = vara_backend.apply(h, hp, "mercury", ops=ops, home=home, log=said.append, install=noinstall, edit_pat=True)
    finally:
        pat_edit._write = orig
    check("corrupt Pat write: stopped (exit 1), the station (Pat) NOT restarted",
          (rc, ("restart", ST_LABEL) in ops.calls), (1, False))
    check("corrupt Pat write: VARA stays refused (pending kept)", (vara_backend.pending_of(home) or {}).get("to"), "mercury")
    check("corrupt Pat write: the reason is said", any("did not read back" in s for s in said), True)


# ---------------------------------------------------------------- plans

def plans_busy():
    d = tmpdir()
    home = d / "home"
    h, hp = host(d)
    kicks = []
    ops = xara_ops(home, busy={"ic7300"})
    P = vara_switch.Plans(ops=ops, kick=lambda: kicks.append(1), home=home)
    plan = P.make(hp, "mercury")
    check("busy radio: the plan names the blocker", plan["blockers"], ["IC-7300 has 1 rigctl client connected (JTDX, WSJT-X...)"])
    check("busy radio: the plan still shows its steps and Pat's edits, but no id",
          (len(plan["steps"]), [e["key"] for e in plan["pat"]], plan["id"]), (7, ["varahf.addr", "service_codes"], None))
    ops.calls.clear()
    for pid in (plan["id"], "", "deadbeef0000"):
        try:
            P.apply(pid)
            why = None
        except vara_switch.SwitchError as e:
            why = str(e)
        check(f"busy radio: apply({pid!r}) refused", bool(why and "unknown" in why), True)
    check("busy radio: apply made zero ops calls, started nothing, wrote nothing",
          (ops.calls, kicks, (home / vara_switch.REQUEST).exists(), (home / vara_switch.STATUS).exists()),
          ([], [], False, False))
    ops2 = xara_ops(home, busy={"station"})
    check("busy station: a blocker too (Pat is restarted with it)",
          vara_switch.Plans(ops=ops2, kick=lambda: 0, home=home).make(hp, "mercury")["blockers"],
          ["the station has 1 rigctl client connected (JTDX, WSJT-X...)"])


def try_apply(P, pid):
    try:
        return P.apply(pid), None
    except vara_switch.SwitchError as e:
        return None, str(e)


def plans_stale():
    d = tmpdir()
    home = d / "home"
    h, hp = host(d)
    kicks = []
    clock = [1000.0]
    ops = xara_ops(home)
    P = vara_switch.Plans(ops=ops, kick=lambda: kicks.append(1), home=home, clock=lambda: clock[0])
    # host file changed since
    a = P.make(hp, "mercury")
    hp.write_text(hp.read_text().replace('"vara_modem": "xara"', '"vara_modem": "xara" '))
    _, why = try_apply(P, a["id"])
    check("stale: the host file changed -> refused", "host file changed" in (why or ""), True)
    # Pat's config changed since
    b = P.make(hp, "mercury")
    pc = Path(h["winlink"]["pat_config"])
    pc.write_text(pc.read_text().replace("N9ABC", "N9ABD"))
    _, why = try_apply(P, b["id"])
    check("stale: Pat's config changed -> refused", "Pat's config changed" in (why or ""), True)
    # expired
    c = P.make(hp, "mercury")
    clock[0] += vara_switch.PLAN_TTL_S + 1
    _, why = try_apply(P, c["id"])
    check("stale: expired -> refused", "unknown or expired" in (why or ""), True)
    # unknown id while a good plan exists
    e = P.make(hp, "mercury")
    _, why = try_apply(P, "f" * 12)
    check("unknown id (a good plan exists) -> refused", "unknown or expired" in (why or ""), True)
    # busy now, though idle at plan time
    ops.busy.add("ic7300")
    calls0 = len(ops.calls)
    _, why = try_apply(P, e["id"])
    ops.busy.clear()
    check("busy at apply (idle at plan) -> refused by name",
          ("not now" in (why or ""), "IC-7300" in (why or "")), (True, True))
    check("refused applies: nothing started, nothing written; only idle reads at apply",
          (kicks, (home / vara_switch.REQUEST).exists(), {c[0] for c in ops.calls[calls0:]}), ([], False, {"idle"}))
    # a good one
    g = P.make(hp, "mercury")
    st, why = try_apply(P, g["id"])
    req = json.loads((home / vara_switch.REQUEST).read_text())
    check("good plan: queued, the agent started once, the request names exactly that plan",
          (why, st and st["state"], kicks, req), (None, "queued", [1], {"id": g["id"], "to": "mercury", "finish": False,
                                                                      "host": h["host"]}))
    _, why = try_apply(P, g["id"])
    check("good plan: spent (a second apply is refused)", "unknown" in (why or ""), True)
    check("while it is queued, a new plan is refused", bool(P.make(hp, "xara")["refusal"]), True)


def plans_mercury_missing():
    d = tmpdir()
    home = d / "home"
    h, hp = host(d, mercury_built=False)
    plan = vara_switch.Plans(ops=xara_ops(home), kick=lambda: 0, home=home).make(hp, "mercury")
    check("Mercury not built -> refused with doctor's build recipe, no id",
          ("not built" in (plan["refusal"] or ""), plan["recipe"] == manifest.MERCURY_FIX, plan["id"]), (True, True, None))
    hb = copy.deepcopy(h)
    hb["winlink"]["pat_config"] = str(d / "nope.json")
    hp.write_text(json.dumps(hb))
    (d / "mercury").write_bytes(mercury_tnc.PATCH_MARK)
    plan = vara_switch.Plans(ops=xara_ops(home), kick=lambda: 0, home=home).make(hp, "mercury")
    check("no Pat config -> refused, nothing would change", ("nothing would change" in (plan["refusal"] or ""), plan["id"]),
          (True, None))


# ---------------------------------------------------------------- the station: read-only

async def station_readonly():
    import station
    for role, do, want in [("readonly", "plan", False), ("readonly", "apply", False), ("readonly", "status", True),
                           ("operator", "plan", True), ("operator", "apply", True)]:
        got, notes = [], []

        async def vs(ws, m, got=got):
            got.append(m["do"])
        stub = SimpleNamespace(READONLY_OK=station.Station.READONLY_OK, addons=None, modules=None,
                               notice=lambda msg, level="info", ws=None, notes=notes: notes.append(msg), _vara_switch=vs)
        ws = SimpleNamespace(rr_role=role, rr_expiry=None)
        await station.Station._command(stub, ws, {"t": "vara_switch", "do": do, "to": "mercury", "id": "x"})
        check(f"station: {role} page, {do} -> {'handled' if want else 'refused'}",
              (bool(got), bool(notes and "Read-only" in notes[0])), (want, not want))


# ---------------------------------------------------------------- the job, and the page's view after a restart

def job_and_restart():
    d = tmpdir()
    home = d / "home"
    (home / render.AGENTS).mkdir(parents=True)
    h, hp = host(d)
    mid = {}

    def station_restarts():               # a NEW station process reads the progress from disk, mid-switch
        mid["view"] = vara_switch.view(hp, home, announce=True)
    ops = xara_ops(home, on_station_restart=station_restarts)
    P = vara_switch.Plans(ops=ops, kick=lambda: None, home=home)
    st = P.apply(P.make(hp, "mercury")["id"])
    check("job: queued before it runs", st["state"], "queued")
    rc = vara_switch.run_job(hp, home=home, log=lambda s: None,
                             apply_fn=functools.partial(vara_backend.apply, ops=ops, install=noinstall))
    v = mid.get("view") or {}
    check("restart: mid-switch, a new station reads 'running' with the switch's lines so far",
          ((v.get("status") or {}).get("state"), any("Pat's config" in x for x in (v.get("status") or {}).get("lines", [])),
           v.get("announce")), ("running", True, None))
    check("job: exit 0, the status says done", (rc, vara_switch.read_status(home)["state"]), (0, "done"))
    after = vara_switch.view(hp, home, announce=True)
    check("restart: after it, a fresh view (another process) shows Mercury HF ready, announced once",
          (after["current"], after["bell"], after.get("announce")),
          ("mercury", {"msg": "Mercury HF ready", "level": "info"}, {"msg": "Mercury HF ready", "level": "info"}))
    check("restart: ... and not again", vara_switch.view(hp, home, announce=True).get("announce"), None)
    check("job: the request moved aside, never removed",
          ((home / vara_switch.REQUEST).exists(), (home / (vara_switch.REQUEST + ".done")).exists()), (False, True))
    check("job: a stray start with no request does nothing",
          vara_switch.run_job(hp, home=home, log=lambda s: None, apply_fn=lambda *a, **k: 1 / 0), 0)
    # A failure: its words are the bell
    d2 = tmpdir()
    home2 = d2 / "home"
    (home2 / render.AGENTS).mkdir(parents=True)
    h2, hp2 = host(d2)
    ops2 = FakeOps(home2, {"ranch-radio.xara"}, {"xara"}, {8300, 8301})
    ops2.bootout = lambda label, out: 1                   # the old agent won't go
    P2 = vara_switch.Plans(ops=ops2, kick=lambda: None, home=home2)
    P2.apply(P2.make(hp2, "mercury")["id"])
    vara_switch.run_job(hp2, home=home2, log=lambda s: None,
                        apply_fn=functools.partial(vara_backend.apply, ops=ops2, install=noinstall))
    b = vara_switch.view(hp2, home2)["bell"]
    check("job failed: the bell carries vara_backend's own stop line",
          (b["level"], "still loaded after bootout" in b["msg"]), ("warn", True))


# ---------------------------------------------------------------- render and doctor

def render_doctor():
    d = tmpdir()
    h, _ = host(d)
    home = d / "home"
    arts = {a.path: a for a in render.artifacts(h, home=str(home))}
    a = arts.get(f"{render.AGENTS}/{render.VARA_SWITCH_LABEL}.plist")
    c = a.content if a else {}
    check("render: the switch agent, one shot", (c.get("RunAtLoad"), c.get("KeepAlive"), c.get("ProgramArguments", [])[-1:]),
          (False, False, ["vara-switch-job"]))
    plain = json.loads((ROOT / "examples/hosts/mac-shack.json").read_text())
    check("render: no Mercury block -> no switch agent",
          any(render.VARA_SWITCH_LABEL in x.path for x in render.artifacts(plain, home=str(home))), False)
    check("doctor: not installed -> warn", [ch.status for ch in doctor.vara_switch_checks(h, str(home))], [doctor.WARN])
    p = home / a.path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(a.text().encode() if isinstance(a.text(), str) else a.text())
    check("doctor: installed as rendered -> ok", [ch.status for ch in doctor.vara_switch_checks(h, str(home))], [doctor.OK])


section("pat edits", pat_edits)
section("pat corrupt", pat_corrupt)
section("pat unreadable", pat_unreadable)
section("backend edit_pat", backend_edit_pat)
section("backend corrupt", backend_corrupt_write)
section("plans busy", plans_busy)
section("plans stale", plans_stale)
section("plans mercury", plans_mercury_missing)
section("station readonly", station_readonly)
section("job and restart", job_and_restart)
section("render doctor", render_doctor)
_ = (testkit, time)
print(f"\n{'FAILED' if fails else 'passed'}: {fails} failure(s)")
sys.exit(1 if fails else 0)
