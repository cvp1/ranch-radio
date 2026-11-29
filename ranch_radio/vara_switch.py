"""The Winlink page's VARA HF modem toggle: xara <-> Mercury HF, planned on
the page, run outside the station (plan winlink-mercury 8, follow-up "a page
control for the switch").

The switch itself is ranch_radio/vara_backend.py, unchanged in what it
checks: the fence, positive-hello idle with restart_blocker, the durable
pending state, the host-file lock, fail-stop and its recovery lines. This
module only puts a page in front of it:

  plan    (station, operator only) vara_backend.plan's steps, plus what is
          true now: every radio with a lane and the station answering idle
          (each blocker by name: "IC-7300 has 1 rigctl client connected
          (JTDX, WSJT-X...)"; no answer is a blocker), Mercury HF built
          (else doctor's build recipe), and Pat's two edits (pat_edit; a
          config that can't be read refuses). A plan with a blocker or a
          refusal gets no id, so nothing can apply it.
  apply   (station, operator only) that plan id and nothing else: unknown,
          expired, a host file or Pat config changed since, or a radio
          busy now -> refused, nothing written, nothing started. Else the
          request and a "queued" status are written (temp + replace) and
          the one-shot agent org.ranch-radio.vara-switch is kickstarted.
  job     (that agent, `ranch-radio vara-switch-job`) vara_backend.apply
          with edit_pat=True (and finish=True when a switch is waiting only
          for Pat), every log line into the status file as it goes; the
          last state "done" or "failed" with vara_backend's own words.
  view    (station, any page) the status file, the fence and the pending
          state, all on disk, so the page repaints the same after the
          station restarts under it; a final state is announced (the
          bell, a station log line) once per switch.

Stdlib only, apart from the ranch_radio modules it reuses.
"""

import hashlib
import json
import os
import secrets
import subprocess
import time
from pathlib import Path

from . import render, vara_backend

LABEL = render.VARA_SWITCH_LABEL
LOG = render.VARA_SWITCH_LOG
STATE = ".local/state/radio-remote"
REQUEST = f"{STATE}/vara-switch-request.json"
STATUS = f"{STATE}/vara-switch.json"
SEEN = f"{STATE}/vara-switch.seen"
PLAN_TTL_S = 600
MAX_LINES = 120
QUEUED_S = 60                  # the agent did not start within this: say so
RUN_S = vara_backend.FENCE_SWITCH_S + 300
NAMES = {"xara": "VARA HF (xara)", "mercury": "Mercury HF"}
FINAL = ("done", "failed")


class SwitchError(Exception):
    """Why a plan or an apply is refused (the page shows it)."""


def _home(home):
    return Path(home or os.path.expanduser("~"))


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _write_json(path, d):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d))
    os.replace(tmp, path)


def _read_json(path):
    """(dict | None, unreadable?)"""
    try:
        d = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return None, False
    except (OSError, ValueError):
        return None, True
    return (d, False) if isinstance(d, dict) else (None, True)


def _alive(pid):
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    return True


def read_status(home=None, now=None):
    """The last switch's status, as the job wrote it, with "lost" when it
    can't be running any more (queued but never started, or its process
    gone without a final word). None: no switch was ever asked for."""
    d, bad = _read_json(_home(home) / STATUS)
    if bad:
        return {"state": "unreadable", "lines": [f"the switch's status file {STATUS} can't be read"]}
    if d is None:
        return None
    now = time.time() if now is None else now
    st = d.get("state")
    if st == "queued" and now - float(d.get("at") or 0) > QUEUED_S:
        d = {**d, "state": "lost", "lost": f"the switch agent {LABEL} did not start (ranch-radio install, then plan again)"}
    elif st == "running" and (not _alive(d.get("pid")) or now - float(d.get("started") or 0) > RUN_S):
        d = {**d, "state": "lost", "lost": "the switch stopped without a last word; its log: " + LOG}
    return d


def in_flight(home=None):
    st = read_status(home)
    return bool(st and st.get("state") in ("queued", "running"))


def fenced(home=None, now=None):
    d, bad = _read_json(_home(home) / vara_backend.FENCE)
    if bad:
        return True
    until = (d or {}).get("until")
    return isinstance(until, (int, float)) and (time.time() if now is None else now) < until


def bell(status):
    """{"msg", "level"} for a final state: the page's bell and the station's notice."""
    if not status or status.get("state") not in FINAL + ("lost",):
        return None
    to = status.get("to")
    if status["state"] == "done":
        return {"msg": f"{NAMES.get(to, to)} ready", "level": "info"}
    lines = status.get("lines") or []
    last = next((x for x in reversed(lines) if x.lstrip().startswith(("stopped", "refused", "WARNING"))),
                status.get("lost") or (lines[-1] if lines else "no reason was written"))
    return {"msg": f"VARA HF switch to {NAMES.get(to, to)} stopped: {last.strip()}", "level": "warn"}


def view(host_path, home=None, announce=False):
    """What the page shows: {"available", "current", "options", "pending",
    "fenced", "status", "bell", "announce"}. announce: the first view of a
    final state says so once (the station broadcasts it)."""
    home = _home(home)
    try:
        h = render.load(host_path)
    except Exception as e:                       # a host file that doesn't load: say so
        return {"available": False, "why": f"the host file does not load ({type(e).__name__})"}
    w = h.get("winlink") or {}
    if h.get("os") != "macos" or not isinstance(w.get("mercury"), dict):
        return {"available": False}
    st = read_status(home)
    out = {"available": True, "current": render.vara_modem(h),
           "options": [{"v": k, "label": v} for k, v in NAMES.items()],
           "pending": vara_backend.pending_of(home), "fenced": fenced(home), "status": st, "bell": bell(st)}
    if announce and out["bell"] and st.get("id"):
        seen, _ = _read_json(home / SEEN)
        if (seen or {}).get("id") != st["id"]:
            _write_json(home / SEEN, {"id": st["id"], "at": time.time()})
            out["announce"] = out["bell"]
    return out


# ---------------------------------------------------------------- the station: plan and apply

def mercury_missing(h):
    """Why Mercury HF can't be the backend on this machine yet (None: its
    binary is there with the bind patch). Reads the file's bytes, never runs it."""
    import mercury_tnc
    m = (h.get("winlink") or {}).get("mercury") or {}
    exe = os.path.expanduser(m.get("bin", "~/.local/bin/mercury"))
    try:
        with open(exe, "rb") as f:
            patched = mercury_tnc.PATCH_MARK in f.read()
    except FileNotFoundError:
        return f"Mercury HF is not built on this machine ({exe} does not exist)"
    except OSError as e:
        return f"Mercury HF's binary {exe} can't be read ({type(e).__name__})"
    return None if patched else f"{exe} has no bind patch (it would listen on every interface)"


def blockers(h, ops):
    """Every reason, by name, that the station or a radio with a lane may not
    be restarted now (vara_backend.Ops.idle: one hello; no answer is busy)."""
    out = []
    for r in [None] + [r for r in h["radios"] if r.get("lane")]:
        ok, why = ops.idle(h, r)
        if not ok:
            out.append(why)
    return out


def _pat(h, to, home):
    """(path, raw bytes, edits) for Pat's config; raises SwitchError."""
    from . import pat_edit
    from .doctor import _pat_path
    path = _pat_path(h)
    try:
        raw, _, edits, _ = pat_edit.edits_for(path, to, h["winlink"][to]["port"], home)
    except pat_edit.PatEditError as e:
        raise SwitchError(f"{e}; nothing would change") from None
    return path, raw, edits


def kickstart(label=LABEL):
    """Start the one-shot agent (loaded by install, RunAtLoad false). 0 ok."""
    from . import service
    if not service._loaded(label):
        return f"the switch agent {label} is not loaded (ranch-radio install, then plan again)"
    try:
        r = subprocess.run([service._cmd("launchctl"), "kickstart", f"gui/{os.getuid()}/{label}"],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"launchctl kickstart {label}: {type(e).__name__}"
    return None if r.returncode == 0 else f"launchctl kickstart {label}: exit {r.returncode} {r.stderr.strip()[:200]}"


class Plans:
    """Planned switches, each bound to the host file and Pat config bytes it
    was made from, expiring unapplied; one apply per plan."""

    def __init__(self, ops=None, kick=kickstart, home=None, clock=time.monotonic):
        self.home = _home(home)
        self.ops = ops or vara_backend.Ops(self.home)
        self.kick = kick
        self.clock = clock
        self.plans = {}

    def _expire(self):
        now = self.clock()
        for k in [k for k, p in self.plans.items() if now - p["at"] > PLAN_TTL_S]:
            del self.plans[k]

    def make(self, host_path, to):
        """The plan's page view: {"to", "from", "finish", "steps", "pat",
        "pat_path", "blockers", "refusal", "recipe", "id"}; "id" only when
        nothing stands in the way."""
        text = Path(host_path).read_bytes()
        h = json.loads(text)
        render.validate(h)
        cur = render.vara_modem(h)
        out = {"to": to, "from": cur, "finish": False, "steps": [], "pat": [], "pat_path": None,
               "blockers": [], "refusal": None, "recipe": None, "id": None}
        if in_flight(self.home):
            out["refusal"] = "a switch is already running (its progress is below)"
            return out
        pend = vara_backend.pending_of(self.home)
        out["finish"] = bool(pend and pend.get("to") == to == cur)
        if cur == to and not out["finish"]:
            out["refusal"] = f"VARA HF is already {NAMES.get(to, to)} here"
            return out
        steps, refusal = vara_backend.plan(h, to)
        if refusal:
            out["refusal"] = refusal
            return out
        out["steps"] = steps[5:] if out["finish"] else steps
        if to == "mercury":
            why = mercury_missing(h)
            if why:
                from .manifest import MERCURY_FIX
                out["refusal"], out["recipe"] = f"{why}; build it first (ranch-radio doctor shows the same)", MERCURY_FIX
                return out
        try:
            out["pat_path"], pat_raw, out["pat"] = _pat(h, to, self.home)
        except SwitchError as e:
            out["refusal"] = str(e)
            return out
        out["blockers"] = blockers(h, self.ops)
        if out["blockers"]:
            return out
        self._expire()
        pid = secrets.token_hex(6)
        self.plans[pid] = {"path": str(host_path), "to": to, "finish": out["finish"], "host": h["host"],
                           "base": _sha(text), "pat": _sha(pat_raw), "pat_path": out["pat_path"], "at": self.clock()}
        out["id"] = pid
        return out

    def apply(self, pid):
        """Start exactly that plan; returns the "queued" status. The plan is
        spent either way."""
        self._expire()
        p = self.plans.pop(pid, None)
        if p is None:
            raise SwitchError("that plan is unknown or expired; plan the switch again")
        try:
            text = Path(p["path"]).read_bytes()
            pat_raw = Path(p["pat_path"]).read_bytes()
        except OSError as e:
            raise SwitchError(f"the plan can't be checked ({type(e).__name__}); plan again") from None
        if _sha(text) != p["base"]:
            raise SwitchError("the host file changed since this plan was made; plan again")
        if _sha(pat_raw) != p["pat"]:
            raise SwitchError("Pat's config changed since this plan was made; plan again")
        if in_flight(self.home):
            raise SwitchError("a switch is already running")
        h = json.loads(text)
        busy = blockers(h, self.ops)
        if busy:
            raise SwitchError(f"not now: {'; '.join(busy)}. Nothing was changed")
        st = {"id": pid, "to": p["to"], "from": render.vara_modem(h), "finish": p["finish"], "state": "queued",
              "at": time.time(), "lines": []}
        _write_json(self.home / REQUEST, {"id": pid, "to": p["to"], "finish": p["finish"], "host": p["host"]})
        _write_json(self.home / STATUS, st)
        why = self.kick()
        if why:
            st.update(state="failed", ended=time.time(), lines=[f"stopped: {why}; nothing was changed"])
            _write_json(self.home / STATUS, st)
            _aside(self.home / REQUEST)
        return read_status(self.home)


def _aside(p):
    if Path(p).exists():
        os.replace(p, f"{p}.done")                 # moved aside, not removed


# ---------------------------------------------------------------- the job (org.ranch-radio.vara-switch)

def run_job(host_path, home=None, apply_fn=None, log=print):
    """Run the request the station wrote, once: vara_backend.apply with
    Pat's edits, its lines into the status file. A start with no queued
    request (a stray kickstart) does nothing."""
    home = _home(home)
    req, bad = _read_json(home / REQUEST)
    st, _ = _read_json(home / STATUS)
    if bad or req is None or st is None or st.get("id") != req.get("id") or st.get("state") != "queued":
        log("vara-switch: no queued request; nothing to do")
        return 0 if req is None and not bad else 1
    st.update(state="running", pid=os.getpid(), started=time.time())
    _write_json(home / STATUS, st)

    def say(line):
        log(line)
        st["lines"] = (st["lines"] + [str(line)])[-MAX_LINES:]
        _write_json(home / STATUS, st)
    rc = 1
    try:
        h = json.loads(Path(host_path).read_text())
        if h.get("host") != req.get("host"):
            say(f"refused: the request is for {req.get('host')!r}, this host file is {h.get('host')!r}")
        elif req.get("to") not in NAMES:
            say(f"refused: the request names no backend ({req.get('to')!r})")
        else:
            rc = (apply_fn or vara_backend.apply)(h, host_path, req["to"], home=home, log=say,
                                                   finish=bool(req.get("finish")), edit_pat=True)
    except Exception as e:                       # noqa: BLE001 - the status must get a last word
        say(f"stopped: {type(e).__name__}: {e}")
        rc = 1
    finally:
        st.update(state="done" if rc == 0 else "failed", rc=rc, ended=time.time())
        b = bell(st)
        st["bell"] = b
        _write_json(home / STATUS, st)
        _aside(home / REQUEST)
        log(f"vara-switch: {b['msg'] if b else st['state']}")
    return rc
