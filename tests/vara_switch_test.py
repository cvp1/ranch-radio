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
        os.chmod(exe, 0o755)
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

    def writer(path, text, mode, **kw):        # the write itself: was the backup already there, and equal?
        baks = sorted(Path(path).parent.glob("pat.json.*.bak"))
        seen["backup_before_write"] = bool(baks) and baks[0].read_bytes() == orig
        pat_edit._write(path, text, mode, **kw)
    said = []
    bak = pat_edit.apply(p, "mercury", 8340, home, 4533, log=said.append, writer=writer)
    cfg = json.loads(Path(p).read_text())
    check("pat: the backup existed and matched the original before the write", seen.get("backup_before_write"), True)
    check("pat: the backup is dated, beside the config, the original bytes",
          (bak.parent == Path(p).resolve().parent, ".20" in bak.name, bak.read_bytes() == orig), (True, True, True))
    check("pat: to Mercury -> varahf.addr on 8340, service_codes [PUBLIC, MERCURY]",
          (cfg["varahf"]["addr"], cfg["service_codes"]), ("localhost:8340", ["PUBLIC", "MERCURY"]))
    check("pat: nothing else changed (rig, ptt_ctrl, the password)",
          (cfg["varahf"]["rig"], cfg["varahf"]["ptt_ctrl"], cfg["secure_login_password"]), ("ic7300", False, PW))
    check("pat: mode 0600 and the two-space indent kept",
          (stat.S_IMODE(os.stat(p).st_mode), '\n  "mycall"' in Path(p).read_text()), (0o600, True))
    check("pat: the password is in no log line", any(PW in s for s in said), False)
    check("pat: the real vara_refusal now passes for Mercury", pat_edit_ok(p, 8340, "mercury"), None)
    check("pat: a second run changes nothing (no new backup)",
          (pat_edit.apply(p, "mercury", 8340, home, 4533, log=said.append), len(list(d.glob("pat.json.*.bak")))), (None, 1))
    pat_edit.apply(p, "xara", 8300, home, 4533, log=said.append)
    cfg = json.loads(Path(p).read_text())
    check("pat: back to xara -> 8300, and MERCURY we added is gone (service_codes unset again)",
          (cfg["varahf"]["addr"], "service_codes" in cfg), ("localhost:8300", False))
    check("pat: two dated backups, distinct names", len(list(d.glob("pat.json.*.bak"))), 2)
    # The operator's own MERCURY stays
    p2 = patcfg(d / "pat2.json", addr="localhost:8340", codes=["PUBLIC", "MERCURY"])
    pat_edit.apply(p2, "xara", 8300, d / "home2", 4533, log=said.append)
    check("pat: an operator's own MERCURY stays when going back to xara",
          json.loads(Path(p2).read_text())["service_codes"], ["PUBLIC", "MERCURY"])
    # Codes already there plus another
    p3 = patcfg(d / "pat3.json", codes=["PUBLIC", "EMCOMM"])
    pat_edit.apply(p3, "mercury", 8340, d / "home3", 4533, log=said.append)
    check("pat: other codes kept, MERCURY appended", json.loads(Path(p3).read_text())["service_codes"],
          ["PUBLIC", "EMCOMM", "MERCURY"])


def pat_edit_ok(path, port, backend):
    import pat_config
    return pat_config.vara_refusal(path, port, 4533, backend=backend)


def pat_corrupt():
    d = tmpdir()
    p = patcfg(d / "pat.json")
    orig = Path(p).read_bytes()

    def bad(path, text, mode, **kw):
        Path(path).write_text(text[: len(text) // 2])    # a torn write
    try:
        pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=lambda s: None, writer=bad)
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
            pat_edit.apply(str(p), "mercury", 8340, d / "home", 4533, log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
        check(f"pat: {name} -> refused, the file unchanged, no backup, no password in the reason",
              (why is not None, p.read_bytes() == body, list(d.glob(p.name + ".*.bak")), PW in (why or "")),
              (True, True, [], False))
    try:
        pat_edit.apply(str(d / "missing.json"), "mercury", 8340, d / "home", 4533, log=lambda s: None)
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

    def torn(path, text, mode, **kw):
        if isinstance(text, bytes):                   # putting the original back: a real write
            return orig(path, text, mode, **kw)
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
          (why, st and st["state"], kicks, [req.get(k) for k in ("id", "to", "finish", "host")]),
          (None, "queued", [1], [g["id"], "mercury", False, h["host"]]))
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
    os.chmod(d / "mercury", 0o755)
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
    rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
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
          vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=FakeOps(home, (), (), ())), 0)
    # A failure: its words are the bell
    d2 = tmpdir()
    home2 = d2 / "home"
    (home2 / render.AGENTS).mkdir(parents=True)
    h2, hp2 = host(d2)
    ops2 = FakeOps(home2, {"ranch-radio.xara"}, {"xara"}, {8300, 8301})
    ops2.bootout = lambda label, out: 1                   # the old agent won't go
    P2 = vara_switch.Plans(ops=ops2, kick=lambda: None, home=home2)
    P2.apply(P2.make(hp2, "mercury")["id"])
    vara_switch.run_job(str(hp2), home=home2, log=lambda s: None, ops=ops2, install=noinstall)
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
    yes = lambda label: True  # noqa: E731
    check("doctor: file not installed -> warn (loaded told apart)",
          [ch.status for ch in doctor.vara_switch_checks(h, str(home), loaded=yes)], [doctor.WARN, doctor.OK])
    p = home / a.path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(a.text().encode() if isinstance(a.text(), str) else a.text())
    check("doctor: installed as rendered and loaded -> ok",
          [ch.status for ch in doctor.vara_switch_checks(h, str(home), loaded=yes)], [doctor.OK, doctor.OK])
    un = doctor.vara_switch_checks(h, str(home), loaded=lambda label: False)
    check("K doctor: file matches but the agent is not loaded -> warn, the real load command",
          ([c.status for c in un], "launchctl bootstrap gui/$(id -u)" in un[-1].fix), ([doctor.OK, doctor.WARN], True))
    from ranch_radio import service
    real = service._loaded
    service._loaded = lambda label: False
    try:
        why = vara_switch.kickstart()
    finally:
        service._loaded = real
    check("K kickstart, agent not loaded -> names the launchctl bootstrap line", "launchctl bootstrap gui/$(id -u)" in why, True)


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


# ---------------------------------------------------------------- round 2 (panel on 9c61e7a)

def queued(d, ops=None, to="mercury"):
    """A host, a good plan applied (queued), its Plans and kick list."""
    home = d / "home"
    (home / render.AGENTS).mkdir(parents=True, exist_ok=True)
    h, hp = host(d)
    ops = ops or xara_ops(home)
    kicks = []
    P = vara_switch.Plans(ops=ops, kick=lambda: kicks.append(1), home=home)
    st = P.apply(P.make(hp, to)["id"])
    return home, h, hp, ops, P, st, kicks


def a_binding():
    for what in ("host", "pat", "mercury"):
        d = tmpdir()
        home, h, hp, ops, P, st, kicks = queued(d)
        if what == "host":       # another port, written after the approval and before the job
            hp.write_text(hp.read_text().replace('"port": 8340', '"port": 8350'))
        elif what == "pat":
            pc = Path(h["winlink"]["pat_config"])
            pc.write_text(pc.read_text().replace("N9ABC", "N9ABD"))
        else:                    # D: Mercury removed after the preview
            (d / "mercury").rename(d / "mercury.gone")
        ops.calls.clear()
        rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
        s2 = vara_switch.read_status(home)
        check(f"A/D {what} changed between apply and the job -> the job refuses, zero ops, nothing changed",
              (rc, ops.calls, s2["state"], (home / vara_backend.FENCE).exists(), vara_backend.pending_of(home)),
              (1, [], "failed", False, None))
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    os.chmod(d / "mercury", 0o644)
    rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    check("D Mercury made non-executable after the preview -> refused before any change",
          (rc, [c for c in ops.calls if c[0] != "idle"], "not executable" in vara_switch.read_status(home)["bell"]["msg"]),
          (1, [], True))


def b_one_slot():
    import threading
    d = tmpdir()
    home = d / "home"
    h, hp = host(d)
    ops = xara_ops(home)
    kicks = []
    P = vara_switch.Plans(ops=ops, kick=lambda: kicks.append(1), home=home)
    a, b = P.make(hp, "mercury")["id"], P.make(hp, "mercury")["id"]
    gate = threading.Barrier(2, timeout=10)
    real_idle = ops.idle

    def idle(hh, r):                        # both applies past their idle probe at once
        if r is None:
            gate.wait()
        return real_idle(hh, r)
    ops.idle = idle
    res = {}

    def go(pid):
        res[pid] = try_apply(P, pid)
    ts = [threading.Thread(target=go, args=(x,)) for x in (a, b)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20)
    ok = [pid for pid, (st, why) in res.items() if st and st.get("state") == "queued"]
    req = json.loads((home / vara_switch.REQUEST).read_text())
    check("B two pages apply at once -> exactly one queued, the other refused, one kickstart",
          (len(ok), sum(1 for st, why in res.values() if why and "already running" in why), kicks, req["id"] == (ok or [None])[0]),
          (1, 1, [1], True))
    # a job only writes while it owns its id
    st = vara_switch.read_status(home)
    st["id"] = "someone-else"
    vara_switch._write_json(home / vara_switch.STATUS, st)
    rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    check("B a job whose id is not the queued one does nothing and leaves that request",
          (rc, vara_switch.read_status(home)["id"], (home / vara_switch.REQUEST).exists()), (1, "someone-else", True))


def c_update():
    import fcntl
    from types import SimpleNamespace as NS
    from ranch_radio import cli, service, updater
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    calls = []
    saved = (cli.load_host, cli._guard, updater.lock, updater.status, cli._states, service.restart, cli._say)
    cli.load_host = lambda name: h
    cli._guard = lambda hh, aa: None
    updater.lock = lambda hm: 7
    updater.status = lambda root: calls.append("status") or (_ for _ in ()).throw(RuntimeError("pulled"))
    cli._states = lambda hh, hm: calls.append("install") or iter(())
    service.restart = lambda *x, **k: calls.append("restart") or ([], [])
    said = []
    cli._say = lambda hh, aa, title, text: said.append(text)
    try:
        rc = cli.cmd_update(NS(host=h["host"], apply=True, home=str(home), check=False, scheduled=False, no_pull=False))
    finally:
        cli.load_host, cli._guard, updater.lock, updater.status, cli._states, service.restart, cli._say = saved
    check("C update --apply while a switch is queued -> refused: no pull, no install, no restart",
          (rc, calls, any("VARA HF modem switch" in x for x in said)), (1, [], True))
    # rollback never boots the switch agent out
    downs = []
    saved = (service._loaded, service._mac_down, service._mac_up)
    service._loaded = lambda label: True
    service._mac_down = lambda label, out: downs.append(("down", label))
    service._mac_up = lambda label, path, out: downs.append(("up", label)) or 0
    try:
        (home / render.AGENTS / f"{render.VARA_SWITCH_LABEL}.plist").write_text("<plist/>")
        service.roll_back(h, [{"label": render.VARA_SWITCH_LABEL, "path": f"{render.AGENTS}/{render.VARA_SWITCH_LABEL}.plist",
                               "radio": None, "station": False, "loaded": True, "new": False}], home=home)
    finally:
        service._loaded, service._mac_down, service._mac_up = saved
    check("C a rollback with the switch agent in its journal never boots it out", downs, [])
    # the job refuses while an update holds its lock
    lp = updater.state_path(home).with_name("update.lock")
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lp, os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        ops.calls.clear()
        rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    finally:
        os.close(fd)
    check("C the switch job refuses while an update holds its lock: zero ops",
          (rc, ops.calls, "update" in vara_switch.read_status(home)["bell"]["msg"]), (1, [], True))


def e_f_pat_shapes():
    d = tmpdir()
    base = '{"mycall": "N9ABC", "secure_login_password": "%s", "varahf": {%s, "rig": "ic7300", "ptt_ctrl": false},' \
           ' "hamlib_rigs": {"ic7300": {"address": "localhost:4533"}}%s}'
    for name, body in [("duplicate addr", base % (PW, '"addr": "localhost:8300", "addr": "localhost:9"', "")),
                       ("addr and Addr", base % (PW, '"addr": "localhost:8300", "Addr": "localhost:9"', "")),
                       ("service_codes twice, two spellings", base % (PW, '"addr": "localhost:8300"',
                                                                     ', "service_codes": ["PUBLIC"], "Service_Codes": []'))]:
        p = d / f"pat-{len(name)}.json"
        p.write_text(body)
        before = p.read_bytes()
        try:
            pat_edit.apply(str(p), "mercury", 8340, d / "home", 4533, log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
        check(f"E {name} -> refused, unchanged, no password shown",
              (why is not None, p.read_bytes() == before, PW in (why or "")), (True, True, False))
    p = d / "pat-ptt.json"
    p.write_text((base % (PW, '"addr": "localhost:8300"', "")).replace('"ptt_ctrl": false', '"ptt_ctrl": true'))
    before = p.read_bytes()
    try:
        pat_edit.apply(str(p), "mercury", 8340, d / "home", 4533, log=lambda s: None)
        why = None
    except pat_edit.PatEditError as e:
        why = str(e)
    check("F ptt_ctrl true: the proposed config would still be refused -> refused before writing",
          (bool(why and "ptt_ctrl" in why), p.read_bytes() == before, list(d.glob("pat-ptt.json.*.bak"))), (True, True, []))
    d2 = tmpdir()
    h, hp = host(d2)
    pc = Path(h["winlink"]["pat_config"])
    pc.write_text(pc.read_text().replace('"ptt_ctrl": false', '"ptt_ctrl": true'))
    plan = vara_switch.Plans(ops=xara_ops(d2 / "home"), kick=lambda: 0, home=d2 / "home").make(hp, "mercury")
    check("F plan: Pat would still refuse after the edit -> refused at plan time, no id",
          ("ptt_ctrl" in (plan["refusal"] or ""), plan["id"]), (True, None))
    # other keys kept, unambiguous ones untouched
    p = d / "pat-extra.json"
    p.write_text(base % (PW, '"addr": "localhost:8300", "Other": 1, "other": 2', ', "Extra": {"a": 1}'))
    pat_edit.apply(str(p), "mercury", 8340, d / "home3", 4533, log=lambda s: None)
    cfg = json.loads(p.read_text())
    check("E unrelated keys (even case-twins Pat does not read) kept", (cfg["varahf"]["Other"], cfg["varahf"]["other"],
                                                                         cfg["Extra"]), (1, 2, {"a": 1}))


def g_symlink_conflict():
    d = tmpdir()
    real = patcfg(d / "real-pat.json")
    link = d / "pat.json"
    link.symlink_to(real)
    pat_edit.apply(str(link), "mercury", 8340, d / "home", 4533, log=lambda s: None)
    check("G a symlinked config: the link stays a link, its target is edited, the backup beside the target",
          (link.is_symlink(), json.loads(Path(real).read_text())["varahf"]["addr"], len(list(d.glob("real-pat.json.*.bak")))),
          (True, "localhost:8340", 1))
    p = patcfg(d / "conf.json")
    mine = b'{"operator": "saved this"}'

    def operator_saves(path, text, mode, **kw):
        Path(path).write_bytes(mine)                     # the operator's save lands at the writer boundary
        pat_edit._write(path, text, mode, **kw)
    try:
        pat_edit.apply(p, "mercury", 8340, d / "home2", 4533, log=lambda s: None, writer=operator_saves)
        why = None
    except pat_edit.PatEditError as e:
        why = str(e)
    check("G an operator's save during the edit wins: refused, their bytes kept, the edit kept aside",
          (bool(why and "changed while" in why), Path(p).read_bytes(), len(list(d.glob("conf.json.*.unapplied")))),
          (True, mine, 1))


def h_marker_first():
    d = tmpdir()
    home = d / "home"
    p = patcfg(d / "pat.json")

    class Died(BaseException):
        pass

    def dies_after_replace(path, text, mode, **kw):
        pat_edit._write(path, text, mode, **kw)
        raise Died()
    try:
        pat_edit.apply(p, "mercury", 8340, home, 4533, log=lambda s: None, writer=dies_after_replace)
    except Died:
        pass
    m = pat_edit._marker(home) or {}
    check("H the run dies right after replacing Pat's file -> the MERCURY marker is already there",
          (json.loads(Path(p).read_text())["service_codes"], m.get("added")), (["PUBLIC", "MERCURY"], True))
    pat_edit.apply(p, "mercury", 8340, home, 4533, log=lambda s: None)      # the retry: nothing to change
    pat_edit.apply(p, "xara", 8300, home, 4533, log=lambda s: None)
    check("H ... and going back to xara still removes the MERCURY we added", "service_codes" in json.loads(Path(p).read_text()),
          False)


def i_expiry():
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    s0 = vara_switch.read_status(home)
    s0["at"] -= vara_switch.QUEUED_S + 5
    vara_switch._write_json(home / vara_switch.STATUS, s0)
    v = vara_switch.view(hp, home)
    check("I a request never picked up -> durably expired on disk (not just shown)",
          (v["status"]["state"], json.loads((home / vara_switch.STATUS).read_text())["state"],
           (home / vara_switch.REQUEST).exists()), ("expired", "expired", False))
    ops.calls.clear()
    rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    check("I the agent starting late after that does nothing", (ops.calls, vara_switch.read_status(home)["state"]),
          ([], "expired"))
    s1 = dict(s0, id="live", state="running", pid=os.getpid(), started=time.time() - 3 * 3600)
    vara_switch._write_json(home / vara_switch.STATUS, s1)
    run_fd = vara_switch._hold_running(home)            # the job, alive: it holds the run lock
    vara_switch.view(hp, home)
    check("I a running job with a live process keeps the slot however long it runs",
          (vara_switch.in_flight(home), vara_switch.read_status(home)["state"]), (True, "running"))
    os.close(run_fd)
    vara_switch.view(hp, home)
    check("I running, its pid alive (recycled: this process) but no job holds the run lock -> durably lost",
          vara_switch.read_status(home)["state"], "lost")
    _ = rc


section("A/D binding to the job", a_binding)
section("B one slot", b_one_slot)
section("C update vs switch", c_update)
section("E/F Pat shapes", e_f_pat_shapes)
section("G symlink, conflict", g_symlink_conflict)
section("H marker first", h_marker_first)
section("I expiry", i_expiry)


# ---------------------------------------------------------------- round 3 (panel on 20614ff)

def hold_update_lock(home):
    import fcntl
    from ranch_radio import updater
    lp = updater.state_path(home).with_name("update.lock")
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lp, os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def r3_update_admission():
    from types import SimpleNamespace as NS
    from ranch_radio import cli, updater
    d = tmpdir()
    home = d / "home"
    (home / render.AGENTS).mkdir(parents=True)
    h, hp = host(d)
    kicks = []
    P = vara_switch.Plans(ops=xara_ops(home), kick=lambda: kicks.append(1), home=home)
    pid = P.make(hp, "mercury")["id"]
    fd = hold_update_lock(home)                           # the update, between its pull and its re-exec
    try:
        _, why = try_apply(P, pid)
    finally:
        os.close(fd)
    check("1 Apply while an update holds its lock -> refused, nothing queued, no kickstart",
          ("update" in (why or ""), vara_switch.read_status(home), kicks), (True, None, []))

    class Admitted(Exception):
        pass
    saved = (cli.load_host, cli._guard, updater.lock, updater.status, cli._say)
    cli.load_host = lambda name: h
    cli._guard = lambda hh, aa: None
    updater.lock = lambda hm: 7
    updater.status = lambda root: (_ for _ in ()).throw(Admitted())
    cli._say = lambda *x: None
    try:
        try:
            cli.cmd_update(NS(host=h["host"], apply=True, home=str(home), check=False, scheduled=False, no_pull=False))
            got = "returned"
        except Admitted:
            got = "admitted"
    finally:
        cli.load_host, cli._guard, updater.lock, updater.status, cli._say = saved
    check("1 ... so the update's re-exec is admitted and goes on; no failed revision recorded",
          (got, updater.load_state(home)["failed"]), ("admitted", {}))
    # 3: an aged queued request, no page opened
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    s0 = vara_switch.read_status(home)
    s0["at"] -= 3600
    vara_switch._write_json(home / vara_switch.STATUS, s0)
    check("3 a queued request an hour old, no page opened -> update admission expires it and may proceed",
          (vara_switch.update_refusal(home), vara_switch.read_status(home)["state"]), (None, "expired"))
    s0["state"] = "queued"
    vara_switch._write_json(home / vara_switch.STATUS, s0)
    vara_switch._write_json(home / vara_switch.REQUEST, {"id": s0["id"], "to": "mercury"})
    ops.calls.clear()
    vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    check("3 ... and a worker claiming it expires it under the slot lock and runs nothing",
          (ops.calls, vara_switch.read_status(home)["state"]), ([], "expired"))


def r3_cli_exclusion():
    from types import SimpleNamespace as NS
    from ranch_radio import cli
    d = tmpdir()
    h, hp = host(d)
    home = Path(os.environ["HOME"])
    ran = []
    saved = (cli.this_host, cli.load_host, cli.host_path, vara_backend.main)
    cli.this_host = lambda: h["host"]
    cli.load_host = lambda name: h
    cli.host_path = lambda name: hp
    vara_backend.main = lambda *a, **k: ran.append(1) or 0
    fd = hold_update_lock(home)
    try:
        rc = cli.cmd_vara_backend(NS(host=None, backend="mercury", apply=True, finish=False, edit_pat=False))
    finally:
        os.close(fd)
        cli.this_host, cli.load_host, cli.host_path, vara_backend.main = saved
    check("2 CLI vara-backend --apply while an update holds its lock -> refused, the switch never starts", (rc, ran), (1, []))


def r3_station_busy():
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    ops.busy.add("station")                               # Pat got busy after the approval
    ops.calls.clear()
    rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    check("4 the station busy after approval -> refused at the first fenced idle check: zero bootouts, restarts, loads",
          (rc, [c for c in ops.calls if c[0] in ("bootout", "restart", "up")], vara_backend.pending_of(home)), (1, [], None))


def r3_symlink_retarget():
    import shutil

    class Retargets(FakeOps):
        def edit_pat(self, h, to, log):                   # after the precheck: the link now points elsewhere
            link.unlink()
            link.symlink_to(other)
            return FakeOps.edit_pat(self, h, to, log)
    d = tmpdir()
    home = d / "home"
    (home / render.AGENTS).mkdir(parents=True)
    h, hp = host(d)
    link, real, other = d / "pat.json", d / "real-pat.json", d / "other-pat.json"
    link.rename(real)
    link.symlink_to(real)
    shutil.copy(real, other)
    before = (real.read_bytes(), other.read_bytes())
    ops = Retargets(home, {"ranch-radio.xara"}, {"xara"}, {8300, 8301})
    P = vara_switch.Plans(ops=ops, kick=lambda: None, home=home)
    P.apply(P.make(hp, "mercury")["id"])
    rc = vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    check("5 the Pat symlink re-pointed (to identical bytes) after the precheck -> refused, neither file changed",
          (rc, (real.read_bytes(), other.read_bytes()) == before, ("restart", ST_LABEL) in ops.calls), (1, True, False))


def r3_nested_alias():
    d = tmpdir()
    h, hp = host(d)
    pc = Path(h["winlink"]["pat_config"])
    cfg = json.loads(pc.read_text())
    pc.write_text(json.dumps(cfg)[:-1] + ', "ax25": {"beacon": {"every": 0, "Every": 60}}}')
    plan = vara_switch.Plans(ops=xara_ops(d / "home"), kick=lambda: 0, home=d / "home").make(hp, "mercury")
    check("6 ax25.beacon every/Every -> no plan id, the field named", (plan["id"], "ax25.beacon.every" in (plan["refusal"] or "")),
          (None, True))


def r3_displaced():
    d = tmpdir()
    theirs = b'{"operator": "saved after the compare"}'
    p = patcfg(d / "pat.json")
    fired = []

    def save_late(path):
        if not fired:
            fired.append(1)
            Path(path).write_bytes(theirs)
    pat_edit._before_replace = save_late
    try:
        try:
            pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
    finally:
        pat_edit._before_replace = None
    check("7 a save after the final compare, before our replace -> theirs back, conflict reported, ours kept aside",
          (bool(why and "someone else" in why), Path(p).read_bytes(), len(list(d.glob("pat.json.*.unapplied")))), (True, theirs, 1))
    p2 = patcfg(d / "pat2.json")
    fired.clear()

    def torn_then_save(path, text, mode, **kw):
        Path(path).write_text(text[:20])
        pat_edit._before_replace = save_late              # the operator saves while we restore
    try:
        try:
            pat_edit.apply(p2, "mercury", 8340, d / "home2", 4533, log=lambda s: None, writer=torn_then_save)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
    finally:
        pat_edit._before_replace = None
    check("7 a save during our restore -> their version stays, said, not a success",
          (bool(why and "their version stays" in why), Path(p2).read_bytes()), (True, theirs))


def r3_marker_states():
    for when in ("before", "after"):
        d = tmpdir()
        home = d / "home"
        p = patcfg(d / "pat.json")

        class Died(BaseException):
            pass

        def dies(path, text, mode, **kw):
            if when == "after":
                pat_edit._write(path, text, mode, **kw)
            raise Died()
        try:
            pat_edit.apply(p, "mercury", 8340, home, 4533, log=lambda s: None, writer=dies)
        except Died:
            pass
        cfg = json.loads(Path(p).read_text())             # the operator adds MERCURY themselves, by hand
        cfg["service_codes"] = ["PUBLIC", "MERCURY"]
        cfg["mycall"] = "N9ABD"
        Path(p).write_text(json.dumps(cfg, indent=2))
        pat_edit.apply(p, "xara", 8300, home, 4533, log=lambda s: None)
        check(f"8 died {when} the replace, then the operator saved MERCURY -> going back to xara keeps it",
              json.loads(Path(p).read_text()).get("service_codes"), ["PUBLIC", "MERCURY"])


def r3_announce():
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    vara_backend._pend(home, "xara")                      # a newer switch (the CLI's) waits for Pat
    v = vara_switch.view(hp, home, announce=True)
    check("9 a stored 'ready' with a newer pending switch -> not announced", (v["bell"]["msg"], v.get("announce")),
          ("Mercury HF ready", None))


def r3_semantic_restore():
    d = tmpdir()
    p = patcfg(d / "pat.json")
    orig = Path(p).read_bytes()
    real = pat_edit.proposed_refusal
    n = []

    def second_refuses(*a):
        n.append(1)
        return None if len(n) == 1 else "set varahf.ptt_ctrl to false (as read back)"
    pat_edit.proposed_refusal = second_refuses
    try:
        try:
            pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
    finally:
        pat_edit.proposed_refusal = real
    check("10 the post-write semantic check refuses -> the original put back",
          (bool(why and "would still refuse" in why and "put back" in why), Path(p).read_bytes() == orig), (True, True))


def r3_real_installer():
    d = tmpdir()
    home = d / "home"
    h, hp = host(d)
    t = vara_backend.target_of(h, "mercury")
    written = vara_backend._default_install(t, home)
    check("11 the real by-name installer (cli._states, write_installed) writes the rendered files",
          (len(written) > 0, (home / render.AGENTS / "ranch-radio.mercury.plist").exists()), (True, True))


section("r3 update admission", r3_update_admission)
section("r3 CLI exclusion", r3_cli_exclusion)
section("r3 station busy", r3_station_busy)
section("r3 symlink retarget", r3_symlink_retarget)
section("r3 nested alias", r3_nested_alias)
section("r3 displaced", r3_displaced)
section("r3 marker states", r3_marker_states)
section("r3 announce", r3_announce)
section("r3 semantic restore", r3_semantic_restore)
section("r3 real installer", r3_real_installer)


# ---------------------------------------------------------------- round 4 (panel on 7d5e951)

def r4_kick_starts_worker():
    import threading
    d = tmpdir()
    home = d / "home"
    (home / render.AGENTS).mkdir(parents=True)
    h, hp = host(d)
    ops = xara_ops(home)
    res, ts = {}, []

    def kick():                                  # launchd starts the job at once, mid-publish
        t = threading.Thread(target=lambda: res.setdefault("rc", vara_switch.run_job(
            str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)))
        t.start()
        ts.append(t)
        time.sleep(0.3)                          # the publisher still holds the slot and the update lock
    P = vara_switch.Plans(ops=ops, kick=kick, home=home)
    P.apply(P.make(hp, "mercury")["id"])
    for t in ts:
        t.join(30)
    check("r4-1 the worker started inside kick (publisher still holding its locks) -> the approved job finishes",
          (res.get("rc"), vara_switch.read_status(home)["state"]), (0, "done"))


def r4_rename_race():
    import shutil
    d = tmpdir()
    theirs = b'{"operator": "renamed into place"}'

    def editor_renames(path):                    # an editor's atomic save, right after our capture
        src = Path(path).with_name("editor.tmp")
        src.write_bytes(theirs)
        os.rename(src, path)
    p = patcfg(d / "pat.json")
    pat_edit._before_replace = editor_renames
    try:
        try:
            pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
    finally:
        pat_edit._before_replace = None
    check("r4-2 an editor's rename after the capture, at our write -> their bytes survive, conflict reported",
          (bool(why and "their version stays" in why), Path(p).read_bytes()), (True, theirs))
    p2 = patcfg(d / "pat2.json")

    def torn_then_rename(path, text, mode, **kw):
        Path(path).write_text(text[:20])
        pat_edit._before_replace = editor_renames     # the editor saves while we restore
    try:
        try:
            pat_edit.apply(p2, "mercury", 8340, d / "home2", 4533, log=lambda s: None, writer=torn_then_rename)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
    finally:
        pat_edit._before_replace = None
    check("r4-2 an editor's rename after the capture, at our restore -> their bytes survive, conflict reported",
          (bool(why and "their version stays" in why), Path(p2).read_bytes()), (True, theirs))
    _ = shutil


def r4_update_never_used():
    from types import SimpleNamespace as NS
    from ranch_radio import cli, updater
    d = tmpdir()
    home = d / "home"
    rr = home / ".local/state/radio-remote"
    rr.mkdir(parents=True)
    h, hp = host(d)

    class Admitted(Exception):
        pass
    saved = (cli.load_host, cli._guard, updater.lock, updater.status, cli._say, updater.load_state)
    cli.load_host = lambda name: h
    cli._guard = lambda hh, aa: None
    updater.lock = lambda hm: 7
    updater.status = lambda root: (_ for _ in ()).throw(Admitted())
    cli._say = lambda *x: None
    os.chmod(rr, 0o555)
    try:
        try:
            cli.cmd_update(NS(host=h["host"], apply=True, home=str(home), check=False, scheduled=False, no_pull=False))
            got = "returned"
        except Admitted:
            got = "admitted"
        except Exception as e:                    # noqa: BLE001
            got = f"{type(e).__name__}: {e}"
        failed = updater.load_state(home)["failed"]
    finally:
        os.chmod(rr, 0o755)
        cli.load_host, cli._guard, updater.lock, updater.status, cli._say, updater.load_state = saved
    check("r4-3 never-used switch, radio-remote not writable -> the update is admitted, no exception, no failed revision",
          (got, failed, (rr / "vara-switch.lock").exists()), ("admitted", {}, False))


def r4_ready_target():
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    vara_switch.run_job(str(hp), home=home, log=lambda s: None, ops=ops, install=noinstall)
    # a reverse switch by the CLI, completed: back on xara, nothing pending or fenced
    hp.write_text(hp.read_text().replace('"vara_modem": "mercury"', '"vara_modem": "xara"'))
    v = vara_switch.view(hp, home, announce=True)
    check("r4-4 a stored 'Mercury HF ready' after a completed CLI switch back to xara -> not shown, not announced",
          (v["current"], v["bell"], v.get("announce"), v["pending"], v["fenced"]), ("xara", None, None, None, False))


def r4_untagged_marker():
    d = tmpdir()
    home = d / "home"
    p = patcfg(d / "pat.json", codes=["PUBLIC", "MERCURY"])           # the operator's MERCURY
    mp = home / pat_edit.MARKER
    mp.parent.mkdir(parents=True)
    mp.write_text(json.dumps({"added": True, "created": True, "path": pat_edit.target(p)}))   # 20614ff's format
    pat_edit.apply(p, "xara", 8300, home, 4533, log=lambda s: None)
    check("r4-5 an untagged (older-format) marker is unconfirmed -> the operator's MERCURY survives",
          json.loads(Path(p).read_text()).get("service_codes"), ["PUBLIC", "MERCURY"])


section("r4 kick starts worker", r4_kick_starts_worker)
section("r4 rename race", r4_rename_race)
section("r4 update never used", r4_update_never_used)
section("r4 ready target", r4_ready_target)
section("r4 untagged marker", r4_untagged_marker)


# ---------------------------------------------------------------- round 5 (panel on 0a1db41)

def r5_real_swap():
    import sys as _sys
    d = tmpdir()
    a, b = d / "a", d / "b"
    a.write_bytes(b"A")
    b.write_bytes(b"B")
    ok = pat_edit._swap_syscall(str(a), str(b))
    # macOS (APFS) and Linux (ext4/tmpfs, where CI runs) both exchange: a wrapper
    # that silently returns False there must fail here, not skip into the fallback.
    if _sys.platform == "darwin" or _sys.platform.startswith("linux"):
        check("r5 a real atomic swap on a scratch file (renamex_np / renameat2)", (ok, a.read_bytes(), b.read_bytes()),
              (True, b"B", b"A"))
    else:
        print("skip r5 real swap: no atomic exchange on this OS (the fallback is tested below)")


def r5_death_at_publish():
    class Died(BaseException):
        pass
    for seam, want in (("_before_replace", "old"), ("_after_swap", "new")):
        d = tmpdir()
        p = patcfg(d / "pat.json")
        old = json.loads(Path(p).read_text())

        def die(path):
            raise Died()
        # _after_capture: 0a1db41's seam between its rename-aside and its link (the gap
        # with no live config); unused now, set so this check fails on that design.
        seams = [seam] + (["_after_capture"] if seam == "_after_swap" else [])
        for x in seams:
            setattr(pat_edit, x, die)
        try:
            pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=lambda s: None)
        except Died:
            pass
        finally:
            for x in seams:
                setattr(pat_edit, x, None)
        try:
            cfg = json.loads(Path(p).read_bytes())        # a fresh reader, as Pat at a restart
        except (OSError, ValueError) as e:
            cfg = f"{type(e).__name__}"
        got = "old" if cfg == old else "new" if isinstance(cfg, dict) and cfg["varahf"]["addr"] == "localhost:8340" else cfg
        check(f"r5 the process dies at publish ({seam}) -> a fresh reader opens a complete config ({want})", got, want)


def r5_leftover_alias():
    d = tmpdir()
    p = patcfg(d / "pat.json")
    left = Path(f"{p}.{os.getpid()}.rr-tmp")              # a prior crash's temp, at the name 0a1db41 would reuse
    left.write_bytes(b"left by a crash")
    said = []
    pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=said.append)
    check("r5 a leftover temp from a crash: never reused or overwritten; the retry edits the live file",
          (left.read_bytes(), json.loads(Path(p).read_text())["varahf"]["addr"]), (b"left by a crash", "localhost:8340"))
    check("r5 the backup path is logged before the write (a crash's status names it)",
          (lambda b, t: bool(b and t and b[0] < t[0]))(
              [i for i, x in enumerate(said) if x.startswith("Pat's config: backup")],
              [i for i, x in enumerate(said) if x.startswith("Pat's config: temp file")]), True)


def r5_fallback():
    d = tmpdir()
    real = pat_edit._swap
    pat_edit._swap = lambda a, b: False                   # no renamex_np / renameat2 here
    try:
        p = patcfg(d / "pat.json")
        pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=lambda s: None)
        ok = json.loads(Path(p).read_text())["varahf"]["addr"]
        p2 = patcfg(d / "pat2.json")
        theirs = b'{"operator": "saved"}'
        pat_edit._before_replace = lambda path: Path(path).write_bytes(theirs)
        try:
            pat_edit.apply(p2, "mercury", 8340, d / "home2", 4533, log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
    finally:
        pat_edit._swap, pat_edit._before_replace = real, None
    check("r5 fallback (no atomic swap): the edit lands; a save before its final compare stays live, conflict said",
          (ok, bool(why and "their version stays" in why), Path(p2).read_bytes()), ("localhost:8340", True, theirs))


def r5_lost_names_files():
    d = tmpdir()
    home, h, hp, ops, P, st, kicks = queued(d)
    s0 = vara_switch.read_status(home)
    s0.update(state="running", pid=os.getpid(), started=time.time(),
              lines=["Pat's config: backup /Users/you/pat.json.2026-11-29.bak (written and checked); now writing x",
                     "Pat's config: temp file /Users/you/pat.json.rr-edit-abc.tmp"])
    vara_switch._write_json(home / vara_switch.STATUS, s0)
    v = vara_switch.view(hp, home)
    msg = v["bell"]["msg"]
    check("r5 a job that died mid-edit: the lost status names the dated backup and the leftover temp file",
          (v["status"]["state"], "pat.json.2026-11-29.bak" in msg, "rr-edit-abc.tmp" in msg), ("lost", True, True))


def r6_save_after_restore():
    """A save that lands just after the rollback put the original back must
    stay, and the message must not tell the operator to cp the backup over it."""
    d = tmpdir()
    p = patcfg(d / "pat.json")
    theirs = b'{"operator": "saved after the restore"}\n'
    real = pat_edit.proposed_refusal
    n, swaps = [], []

    def second_refuses(*a):
        n.append(1)
        return None if len(n) == 1 else "set varahf.ptt_ctrl to false (as read back)"

    def after_swap(path):
        swaps.append(1)
        if len(swaps) == 2:                        # the restore's swap: the original is live now
            Path(path).write_bytes(theirs)
    pat_edit.proposed_refusal, pat_edit._after_swap = second_refuses, after_swap
    try:
        try:
            pat_edit.apply(p, "mercury", 8340, d / "home", 4533, log=lambda s: None)
            why = None
        except pat_edit.PatEditError as e:
            why = str(e)
    finally:
        pat_edit.proposed_refusal, pat_edit._after_swap = real, None
    check("r6 a save just after the rollback's restore: theirs stays live, and no 'cp the backup' advice",
          (Path(p).read_bytes() == theirs, bool(why and "BY HAND" not in why and "someone else" in why)), (True, True))


section("r6 save after restore", r6_save_after_restore)
section("r5 real swap", r5_real_swap)
section("r5 death at publish", r5_death_at_publish)
section("r5 leftover alias", r5_leftover_alias)
section("r5 fallback", r5_fallback)
section("r5 lost names files", r5_lost_names_files)
_ = (testkit, time)
print(f"\n{'FAILED' if fails else 'passed'}: {fails} failure(s)")
sys.exit(1 if fails else 0)
