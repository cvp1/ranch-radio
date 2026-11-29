"""The Winlink page's VARA HF modem toggle: xara <-> Mercury HF, planned on
the page, run outside the station (plan winlink-mercury 8, follow-up "a page
control for the switch").

The switch itself is ranch_radio/vara_backend.py, unchanged in what it
checks: the fence, positive-hello idle with restart_blocker, the durable
pending state, the host-file lock, fail-stop and its recovery lines. This
module only puts a page in front of it:

  plan    (station, operator only) vara_backend.plan's steps, plus what is
          true now: every radio with a lane and the station answering idle
          (each blocker by name; no answer is a blocker), Mercury HF built
          (executable, with the bind patch; else doctor's build recipe), and
          Pat's two edits (pat_edit), checked with the real vara_refusal on
          the proposed config. A plan with a blocker or a refusal gets no id.
  apply   (station, operator only) that plan id and nothing else: unknown,
          expired, a host file or Pat config changed since, a radio busy
          now, another switch holding the one slot -> refused, nothing
          written, nothing started. Else, under the slot lock (two pages
          can't both claim it), the request (the approval: host file path
          and hash, Pat path, hash and edits, the pending state) and a
          "queued" status are written, and the one-shot agent
          org.ranch-radio.vara-switch is kickstarted.
  job     (that agent, `ranch-radio vara-switch-job`) holds the update lock
          (an update and a switch never overlap: `update --apply` refuses
          while a switch is in flight or fenced), claims the queued request
          it owns, and runs vara_backend.apply with edit_pat=True and a
          precheck that re-proves the approval under the host-file lock,
          before anything changes (and Mercury's build again). Status lines
          and cleanup only while it still owns that id.
  view    (station, any page) the status file, the fence and the pending
          state, all on disk, so the page repaints the same after the
          station restarts under it. A request never picked up is durably
          expired (a late start then does nothing); a running job whose
          process is gone is durably lost; a live one keeps the slot.

Stdlib only, apart from the ranch_radio modules it reuses.
"""

import contextlib
import fcntl
import hashlib
import json
import os
import secrets
import subprocess
import threading
import time
from pathlib import Path

from . import render, vara_backend

LABEL = render.VARA_SWITCH_LABEL
LOG = render.VARA_SWITCH_LOG
STATE = ".local/state/radio-remote"
REQUEST = f"{STATE}/vara-switch-request.json"
STATUS = f"{STATE}/vara-switch.json"
SEEN = f"{STATE}/vara-switch.seen"
SLOT = f"{STATE}/vara-switch.lock"
RUNNING = f"{STATE}/vara-switch.run.lock"   # held by the running job for its life: liveness, not a pid
PLAN_TTL_S = 600
MAX_LINES = 120
QUEUED_S = 60                  # the agent did not start within this: expired, durably
NAMES = {"xara": "VARA HF (xara)", "mercury": "Mercury HF"}
FINAL = ("done", "failed", "expired", "lost")
_THREAD_SLOT = threading.Lock()


class SwitchError(Exception):
    """Why a plan or an apply is refused (the page shows it)."""


def _home(home):
    return Path(home or os.path.expanduser("~"))


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _write_json(path, d):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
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


@contextlib.contextmanager
def _slot(home):
    """The one switch slot: every claim, status write and cleanup holds it
    (flock across processes, a lock across the station's threads)."""
    p = _home(home) / SLOT
    p.parent.mkdir(parents=True, exist_ok=True)
    with _THREAD_SLOT:
        fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def _aside(p):
    if Path(p).exists():
        os.replace(p, f"{p}.done")                 # moved aside, not removed


def read_status(home=None):
    """The last switch's status as written (None: never asked for)."""
    d, bad = _read_json(_home(home) / STATUS)
    if bad:
        return {"state": "unreadable", "lines": [f"the switch's status file {STATUS} can't be read"]}
    return d


def _worker_alive(home):
    """Is a job holding the run lock? The kernel drops it when that process
    dies, so a recycled pid can't pass for it (kill(pid, 0) would)."""
    p = _home(home) / RUNNING
    try:
        fd = os.open(p, os.O_RDWR)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    finally:
        os.close(fd)                    # closing drops our probe lock, if we got it
    return False


def _hold_running(home):
    p = _home(home) / RUNNING
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def in_flight(home=None):
    """A switch holds the slot: queued (until expired), or running with its
    job alive (however long it takes)."""
    st = read_status(home)
    if not st:
        return False
    return st.get("state") == "queued" or (st.get("state") == "running" and _worker_alive(home))


def _reap_locked(home, now=None):
    """Durable transitions (the caller holds the slot): a queued request the
    agent never picked up -> expired, its request moved aside, so a late
    start does nothing; running with no process -> lost."""
    home = _home(home)
    st = read_status(home)
    if not st or not st.get("id"):
        return st
    now = time.time() if now is None else now
    if st.get("state") == "queued" and now - float(st.get("at") or 0) > QUEUED_S:
        st.update(state="expired", ended=now,
                  lost=f"the switch agent {LABEL} did not start within {QUEUED_S} s; nothing was changed")
    elif st.get("state") == "running" and not _worker_alive(home):
        files = [x for x in st.get("lines", []) if x.startswith(("Pat's config: backup", "Pat's config: temp file"))]
        st.update(state="lost", ended=now, lost="the switch stopped without a last word; its log: " + LOG +
                  ("; " + "; ".join(files) + " (a temp file left there is not the live config; the backup is the version before the switch)"
                   if files else ""))
    else:
        return st
    st["bell"] = bell(st)
    _write_json(home / STATUS, st)
    req, _ = _read_json(home / REQUEST)
    if req and req.get("id") == st["id"]:
        _aside(home / REQUEST)
    return st


def reap(home=None, now=None):
    with _slot(home):
        return _reap_locked(home, now)


def fenced(home=None, now=None):
    d, bad = _read_json(_home(home) / vara_backend.FENCE)
    if bad:
        return True
    until = (d or {}).get("until")
    return isinstance(until, (int, float)) and (time.time() if now is None else now) < until


def update_refusal(home=None):
    """Why `ranch-radio update --apply` must not run now (None: it may): a
    switch restarts the same agents an update installs and restarts. A
    request nobody picked up is expired first (no page need be open)."""
    if (_home(home) / STATUS).exists():
        reap(home)          # only a switch that was ever asked for: a never-used one writes nothing here
    if in_flight(home):
        return "a VARA HF modem switch is running (the Winlink page); update when it is done"
    if fenced(home):
        return "a VARA HF modem switch holds the radio (its fence); update when it is done"
    return None


def bell(status):
    """{"msg", "level"} for a final state: the page's bell and the station's notice."""
    if not status or status.get("state") not in FINAL:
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
    st = reap(home)
    cur = render.vara_modem(h)
    b = bell(st)
    if b and b["level"] == "info" and st.get("to") != cur:
        b = None            # a "ready" for a backend that is no longer the one (a later CLI switch): not shown
    out = {"available": True, "current": cur,
           "options": [{"v": k, "label": v} for k, v in NAMES.items()],
           "pending": vara_backend.pending_of(home), "fenced": fenced(home), "status": st, "bell": b}
    # The same precedence as the panel: a "ready" from an older switch is not
    # announced while a newer one is pending or holds the fence.
    stale_ok = out["bell"] and out["bell"]["level"] == "info" and (out["pending"] or out["fenced"])
    if announce and out["bell"] and st.get("id") and not stale_ok:
        seen, _ = _read_json(home / SEEN)
        if (seen or {}).get("id") != st["id"]:
            _write_json(home / SEEN, {"id": st["id"], "at": time.time()})
            out["announce"] = out["bell"]
    return out


# ---------------------------------------------------------------- the station: plan and apply

def mercury_missing(h):
    """Why Mercury HF can't be the backend on this machine yet (None: its
    binary is there, executable, with the bind patch). Reads the file's
    bytes, never runs it."""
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
    if not os.access(exe, os.X_OK):
        return f"Mercury HF's binary {exe} is not executable"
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


def _lane(h):
    return next((r.get("lane") for r in h["radios"] if r.get("lane")), None)


def _pat(h, to, home):
    """(target path, raw bytes, edits) for Pat's config; raises SwitchError
    (unreadable, odd, or still refused after the edit)."""
    from . import pat_edit
    from .doctor import _pat_path
    path = pat_edit.target(_pat_path(h))
    try:
        raw, _, edits, _, still = pat_edit.edits_for(path, to, h["winlink"][to]["port"], home, _lane(h))
    except pat_edit.PatEditError as e:
        raise SwitchError(f"{e}; nothing would change") from None
    if still:
        raise SwitchError(f"Pat's config would still be refused after the edit: {still}. Fix that by hand first")
    return path, raw, edits


def kickstart(label=LABEL):
    """Start the one-shot agent (loaded by install, RunAtLoad false). None: ok."""
    from . import service
    if not service._loaded(label):
        return (f"the switch agent {label} is not loaded; load it: launchctl bootstrap gui/$(id -u) "
                f"~/{render.AGENTS}/{label}.plist (its file comes with ranch-radio install --apply), then plan again")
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
        self._lock = threading.Lock()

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
        reap(self.home)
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
        with self._lock:
            self._expire()
            pid = secrets.token_hex(6)
            self.plans[pid] = {"host_path": str(Path(host_path).resolve()), "to": to, "finish": out["finish"],
                               "host": h["host"], "host_sha": _sha(text), "pat_path": out["pat_path"],
                               "pat_sha": _sha(pat_raw), "pat_edits": out["pat"], "pending": pend, "at": self.clock()}
        out["id"] = pid
        return out

    def apply(self, pid):
        """Start exactly that plan; returns the "queued" status. The plan is
        spent either way."""
        with self._lock:
            self._expire()
            p = self.plans.pop(pid, None)
        if p is None:
            raise SwitchError("that plan is unknown or expired; plan the switch again")
        try:
            text = Path(p["host_path"]).read_bytes()
            pat_raw = Path(p["pat_path"]).read_bytes()
        except OSError as e:
            raise SwitchError(f"the plan can't be checked ({type(e).__name__}); plan again") from None
        if _sha(text) != p["host_sha"]:
            raise SwitchError("the host file changed since this plan was made; plan again")
        if _sha(pat_raw) != p["pat_sha"]:
            raise SwitchError("Pat's config changed since this plan was made; plan again")
        h = json.loads(text)
        busy = blockers(h, self.ops)
        if busy:
            raise SwitchError(f"not now: {'; '.join(busy)}. Nothing was changed")
        req = {"id": pid, **{k: v for k, v in p.items() if k != "at"}}
        with _slot(self.home):
            _reap_locked(self.home)
            if in_flight(self.home):
                raise SwitchError("a switch is already running (another page started it); nothing was changed")
            # An update owns the machine while it holds its lock (pull, re-exec,
            # install, restart, rollback): nothing is published then; held while
            # publishing, no update starts mid-publish (one that starts after
            # sees "queued" and skips before it pulls). Never waited on (NB), so
            # slot -> update here and update -> slot in the job can't deadlock.
            ufd = _update_lock(self.home)
            if ufd is None:
                raise SwitchError("an update (ranch-radio update) is running; switch when it is done. "
                                  "Nothing was changed")
            try:
                return self._publish(p, pid, req, h)
            finally:
                os.close(ufd)

    def _publish(self, p, pid, req, h):
        """Write the request and its "queued" status, then start the agent (the caller holds the slot and the
        update lock)."""
        st = {"id": pid, "to": p["to"], "from": render.vara_modem(h), "finish": p["finish"], "state": "queued",
              "at": time.time(), "lines": []}
        _write_json(self.home / REQUEST, req)
        _write_json(self.home / STATUS, st)
        why = self.kick()
        if why:
            st.update(state="failed", ended=time.time(), lines=[f"stopped: {why}; nothing was changed"])
            st["bell"] = bell(st)
            _write_json(self.home / STATUS, st)
            _aside(self.home / REQUEST)
        return read_status(self.home)


# ---------------------------------------------------------------- the job (org.ranch-radio.vara-switch)

def _update_lock(home):
    """The update's lock, held for the whole switch (a fresh descriptor: an
    update in another process holds it, or we do). None: an update runs."""
    from . import updater
    p = updater.state_path(home).with_name("update.lock")
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def approval_refusal(req, home, text, h):
    """Why the host file and Pat config now are not what the page approved
    (None: they are). Called under the host-file lock, before anything
    changes; also Mercury's build again (it may have been removed since)."""
    from . import pat_edit
    from .doctor import _pat_path
    if _sha(text) != req.get("host_sha"):
        return "the host file changed since the switch was approved; plan it again"
    if vara_backend.pending_of(home) != req.get("pending"):
        return "the switch's pending state changed since it was approved; plan it again"
    path = pat_edit.target(_pat_path(h))
    if path != req.get("pat_path"):
        return "the host file names another Pat config than the one approved; plan it again"
    try:
        raw, _, edits, _, still = pat_edit.edits_for(path, req["to"], h["winlink"][req["to"]]["port"], home, _lane(h))
    except (pat_edit.PatEditError, KeyError) as e:
        return f"Pat's config: {e}"
    if _sha(raw) != req.get("pat_sha") or edits != req.get("pat_edits"):
        return "Pat's config changed since the switch was approved; plan it again"
    if still:
        return f"Pat's config would still be refused after the edit: {still}"
    if req["to"] == "mercury":
        why = mercury_missing(h)
        if why:
            return why
    return None


def run_job(host_path, home=None, ops=None, install=None, log=print):
    """Run the request the station wrote, once: vara_backend.apply with
    Pat's edits, its lines into the status file. A start with no queued
    request it can claim (a stray kickstart, an expired request) does nothing."""
    home = _home(home)
    ufd = None
    try:
        with _slot(home):
            _reap_locked(home)                          # an aged request is expired here, not run
            req, bad = _read_json(home / REQUEST)
            st = read_status(home)
            if bad or not req or not st or st.get("id") != req.get("id") or st.get("state") != "queued":
                log("vara-switch: no queued request; nothing to do")
                return 0 if not req and not bad else 1
            my = req["id"]
            # Under the slot: the publisher holds the update lock only while it
            # holds the slot, so a job kickstarted mid-publish waits for the
            # slot and finds the update lock free (never waited on: NB).
            ufd = _update_lock(home)
            if ufd is None:
                st.update(state="failed", ended=time.time(),
                          lines=["refused: an update (ranch-radio update) is running; nothing was changed. Plan the "
                                 "switch again when it is done"])
                st["bell"] = bell(st)
                _write_json(home / STATUS, st)
                _aside(home / REQUEST)
                log("vara-switch: refused, an update is running")
                return 1
            run_fd = _hold_running(home)
            if run_fd is None:
                log("vara-switch: another switch job is running; nothing to do")
                return 1
            st.update(state="running", pid=os.getpid(), started=time.time())
            _write_json(home / STATUS, st)

        def say(line):
            log(line)
            with _slot(home):
                cur = read_status(home)
                if not cur or cur.get("id") != my:
                    return                                  # not ours any more: never clobber
                cur["lines"] = (cur.get("lines", []) + [str(line)])[-MAX_LINES:]
                _write_json(home / STATUS, cur)
        rc = 1
        try:
            if str(Path(host_path).resolve()) != req.get("host_path"):
                say(f"refused: the request is for {req.get('host_path')}, this host file is {host_path}; "
                    f"nothing was changed")
            elif req.get("to") not in NAMES:
                say(f"refused: the request names no backend ({req.get('to')!r})")
            else:
                h = json.loads(Path(host_path).read_text())
                ops = ops or vara_backend.Ops(home)
                ops.pat_expect, ops.pat_target = req.get("pat_sha"), req.get("pat_path")
                rc = vara_backend.apply(h, host_path, req["to"], ops=ops, home=home, log=say, install=install,
                                        finish=bool(req.get("finish")), edit_pat=True,
                                        precheck=lambda text, hh: approval_refusal(req, home, text, hh))
        except Exception as e:                       # noqa: BLE001 - the status must get a last word
            say(f"stopped: {type(e).__name__}: {e}")
            rc = 1
        finally:
            with _slot(home):
                cur = read_status(home)
                if cur and cur.get("id") == my:
                    cur.update(state="done" if rc == 0 else "failed", rc=rc, ended=time.time())
                    cur["bell"] = bell(cur)
                    _write_json(home / STATUS, cur)
                    log(f"vara-switch: {cur['bell']['msg']}")
                r2, _ = _read_json(home / REQUEST)
                if r2 and r2.get("id") == my:
                    _aside(home / REQUEST)
            os.close(run_fd)
        return rc
    finally:
        if ufd is not None:
            os.close(ufd)
