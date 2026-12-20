"""Check a host file against what its modules need.

    static(h)  -> [Check]   from the host file alone (any machine)
    machine(h) -> [Check]   on this machine: python, binaries, devices, files

Read-only: it runs the host's own pythons only to try an import, looks files
up, and never opens a radio, a port or a key file's contents.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass

import rigs

from .manifest import ASK, CORE, MANIFESTS, asked, template
from . import pip as pipmod

OK, WARN, MISSING = "ok", "warn", "missing"


@dataclass
class Check:
    module: str
    status: str          # ok | warn | missing
    what: str
    fix: str = ""
    recipe: str = ""     # a shell command `doctor --fix` may run (never as root)


def on_modules(h):
    """Switchable modules present in the host file."""
    out = []
    for name, m in MANIFESTS.items():
        cur = h
        for k in m["block"]:
            cur = cur.get(k) if isinstance(cur, dict) else None
        if cur is not None:
            out.append(name)
    return out


def block_of(h, name):
    cur = h
    for k in MANIFESTS[name]["block"]:
        cur = (cur or {}).get(k)
    return cur


def own_block(h, name):
    """name's block without another module's block nested in it (winlink's
    without vara's winlink.xara): each module answers for its own fields."""
    block = block_of(h, name)
    if not isinstance(block, dict):
        return block
    mine = MANIFESTS[name]["block"]
    nested = {MANIFESTS[o]["block"][len(mine)] for o in MANIFESTS
              if o != name and len(MANIFESTS[o]["block"]) > len(mine) and MANIFESTS[o]["block"][:len(mine)] == mine}
    return {k: v for k, v in block.items() if k not in nested}


# ---------------------------------------------------------------- static

def static(h):
    out = []
    for r in h["radios"]:
        rig = r.get("rig", "ic7300")
        p = rigs.PROFILES.get(rig)
        if p is None:
            out.append(Check(r["id"], MISSING, f"rig {rig!r} has no profile",
                             f"pick one of: {', '.join(rigs.PROFILES)}"))
        elif p.get("tested"):
            out.append(Check(r["id"], OK, f"{p['name']}: profile tested on real hardware"))
        else:
            out.append(Check(r["id"], WARN, f"{p['name']}: profile built from the references, "
                                             "not yet run on a real radio"))
    present = on_modules(h)
    for name in present:
        m = MANIFESTS[name]
        if h["os"] not in m["os"]:
            out.append(Check(name, MISSING, f"not shipped on {h['os']} (only {', '.join(m['os'])})"))
        for dep in m.get("requires", []):
            if dep not in present:
                out.append(Check(name, MISSING, f"needs the {dep} module", f"ranch-radio add {dep}"))
        block = own_block(h, name)
        if isinstance(block, dict):
            for f in asked(block):
                out.append(Check(name, MISSING, f"{f} is still {ASK}", (m.get("ask") or {}).get(f, "")))
        for field in m.get("radios", {}):
            for r in h["radios"]:
                if not r.get(field):
                    out.append(Check(name, MISSING, f"radio {r['id']} has no {field!r}",
                                     f"set it in hosts/{h['host']}.json"))
    return out


# ---------------------------------------------------------------- machine

def _expand(p):
    return os.path.expanduser(str(p))


def _which(p, path=None):
    p = _expand(p)
    if "/" in p:
        return p if os.path.isfile(p) and os.access(p, os.X_OK) else None
    return shutil.which(p, path=path)


def search_path(h):
    """The PATH the host's services run with: a Mac agent's own "path" when
    the host file sets one (launchd doesn't read the shell's), else ours."""
    for r in h["radios"]:
        if r.get("path"):
            return r["path"]
    return None


def _imports(python, mod):
    """(ok, detail): can python import mod?"""
    py = _which(python)
    if not py:
        return False, f"{python} not found"
    try:
        r = subprocess.run([py, "-I", "-c", f"import {mod}"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"{type(e).__name__}"
    if r.returncode == 0:
        return True, ""
    last = (r.stderr.strip().splitlines() or ["import failed"])[-1]
    return False, last


def _value(block, key, default):
    v = (block or {}).get(key, default) if key else default
    if isinstance(v, dict):               # a Mac's ardopcf block names its binary
        v = v.get("bin", default)
    return v


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _recipe(n, host_os, ctx):
    auto = n.get("auto")
    if isinstance(auto, dict):
        auto = auto.get(host_os)
    if not auto:
        return ""
    if "{pip}" in auto and not ctx.get("pip"):
        return ""                       # nothing can install into it (pipmod.why_not says so in the fix)
    try:
        return auto.format(repo=REPO, **ctx)
    except (KeyError, IndexError):
        return ""


def _need(name, n, block, host_python, path=None, host_os=None):
    if name == "packet" and "tnc" in n:
        # A need that goes with one kind of TNC: BlueZ for bt:, Direwolf for direwolf.
        if not str((block or {}).get("tnc") or "").startswith(n["tnc"]):
            return []
    level = WARN if n.get("level") == "warn" else MISSING
    fix = n.get("fix", "")
    if "bin" in n:
        exe = _value(block, n.get("key"), n["default"])
        found = _which(exe, path)
        full = _expand(exe) if "/" in str(exe) else os.path.expanduser(f"~/.local/bin/{exe}")
        recipe = _recipe(n, host_os, {"path": full, "dir": os.path.dirname(full), "python": host_python,
                                      "venv": "", "host_python": _expand(host_python),
                                      "pip": pipmod.shell(_expand(host_python))})
        return [Check(name, OK, f"{n['bin']}: {found}")] if found else \
            [Check(name, level, f"{n['bin']} not found ({exe})", fix, recipe)]
    if "pymod" in n:
        py = _value(block, n.get("key"), n.get("default", host_python))
        ok, why = _imports(py, n["pymod"])
        venv = os.path.dirname(os.path.dirname(_expand(py)))
        recipe = _recipe(n, host_os, {"python": _expand(py), "venv": venv, "path": _expand(py),
                                      "dir": venv, "host_python": _expand(host_python),
                                      "pip": pipmod.shell(_expand(py))})
        return [Check(name, OK, f"{n['pymod']} imports in {py}")] if ok else \
            [Check(name, level, f"{n['pymod']} does not import in {py}: {why}", fix, recipe)]
    if "file" in n or "files" in n:
        if "files" in n:
            paths = [str(k).partition("=")[2] or k for k in (block or {}).get(n["files"], [])]
        else:
            paths = [_value(block, n.get("key"), n["file"])]
        out = []
        for p in paths:
            out.append(Check(name, OK, f"{p} present") if os.path.exists(_expand(p))
                       else Check(name, level, f"{p} not present", fix))
        return out
    return []


UNCHECKED = "unchecked"


def machine(h, budget_s=None, include_available=False):
    """Every machine check for h, in order. budget_s caps the whole run: each
    check can take up to 30 s (a venv's python), so once the budget is spent the
    rest are reported as not checked rather than run (plan G6).
    include_available: also check what each module not on yet would need here
    (its template's defaults), for the page's Available rows."""
    import time
    deadline = time.monotonic() + budget_s if budget_s else None
    out = []

    def late(module, what):
        if deadline is not None and time.monotonic() > deadline:
            out.append(Check(module, UNCHECKED, f"{what}: not checked (out of time; Refresh to try again)"))
            return True
        return False

    py = h["python"]
    want = CORE["python"]
    found = _which(py)
    if not found:
        out.append(Check("core", MISSING, f"python {py} not found", "set \"python\" in the host file"))
    else:
        try:
            r = subprocess.run([found, "-I", "-c", "import sys; print('%d.%d' % sys.version_info[:2])"],
                               capture_output=True, text=True, timeout=30)
            ver = r.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            ver = ""
        try:
            good = tuple(int(x) for x in ver.split(".")) >= want
        except ValueError:
            good = False
        out.append(Check("core", OK if good else MISSING, f"python {ver or '?'} ({found})",
                         "" if good else f"needs Python {want[0]}.{want[1]}+"))
        for mod in CORE["pymods"]:
            if late("core", mod):
                continue
            ok, why = _imports(py, mod)
            in_venv = os.path.exists(os.path.join(os.path.dirname(os.path.dirname(_expand(py))), "pyvenv.cfg"))
            out.append(Check("core", OK, f"{mod} imports") if ok else
                       Check("core", MISSING, f"{mod} does not import: {why}", f"{py} -m pip install {mod}",
                             f"{pipmod.shell(_expand(py))} install -q {mod}" if in_venv and pipmod.shell(_expand(py)) else ""))
    sp = search_path(h)
    core_needs = list(CORE["audio"][h["os"]])
    if any(r.get("https") for r in h["radios"]) or (h.get("station") or {}).get("https"):
        core_needs.append(CORE["https"])
    for n in core_needs:
        if not late("core", n.get("bin") or n.get("pymod")):
            out += _need("core", n, None, py, sp, h["os"])
    for r in h["radios"]:
        dev = r["device"]
        if not dev.startswith("/dev/"):
            # A network radio (TCI: host[:port]); the server reconnects to it, nothing to open here.
            out.append(Check(r["id"], OK, f"network radio at {dev} (reached over the LAN, not checked here)"))
        elif os.path.exists(dev) and not os.access(dev, os.R_OK | os.W_OK):
            try:
                import grp
                group = grp.getgrgid(os.stat(dev).st_gid).gr_name
            except (KeyError, OSError):
                group = "dialout"
            out.append(Check(r["id"], MISSING, f"{dev} present, but you can't open it",
                             f"sudo usermod -aG {group} $USER, then log out and back in"))
        elif os.path.exists(dev):
            out.append(Check(r["id"], OK, f"{dev} present"))
        else:
            out.append(Check(r["id"], WARN, f"{dev} not present (radio unplugged or off?)",
                             "plug the radio in, or fix \"device\""))
    present = on_modules(h)
    names = [n for n in MANIFESTS if n in present or include_available]
    for name in names:
        if h["os"] not in MANIFESTS[name]["os"]:
            continue
        block = block_of(h, name) if name in present else template(name, h["os"], present)
        for n in MANIFESTS[name]["needs"]:
            if n.get("os") and n["os"] != h["os"]:
                continue
            if name not in present and "files" in n:
                continue                    # nothing to look for until the operator names them
            if not late(name, n.get("bin") or n.get("pymod") or n.get("file") or n.get("files")):
                out += _need(name, n, block, py, sp, h["os"])
    if "winlink" in present and h["os"] in MANIFESTS["winlink"]["os"] and not late("winlink", "Pat's config"):
        out.append(pat_config_check(block_of(h, "winlink") or {}))
    from .render import vara_modem
    if ("vara" in present and vara_modem(h) == "xara" and h["os"] in MANIFESTS["vara"]["os"]
            and not late("vara", "Pat's VARA settings")):
        out.append(vara_config_check(h))
    if "mercury" in present and h["os"] in MANIFESTS["mercury"]["os"] and not late("mercury", "Mercury HF's build, agent and listeners"):
        out += mercury_checks(h)
        out += vara_switch_checks(h)
    if "vara" not in present and h["os"] == "macos" and not late("vara", "a leftover xara"):
        out += xara_leftover_checks(h)
    if "logsync" in present and not late("logsync", "TQSL, credential files, the UDP intake"):
        out += logsync_checks(block_of(h, "logsync") or {})
    return out


def logsync_checks(b, tqsl_timeout_s=10):
    """The logbook sync's machine checks: TQSL answers -v (within 10 s), each
    credential file exists with mode 600 (looked up, never read), and the
    UDP intake can bind. The LoTW certificate's password can't be seen from
    here: TQSL keeps it to itself. The station kills a TQSL that waits on a
    password dialog and holds LoTW, so a warn says so."""
    import socket
    import struct
    out = []
    lw = b.get("lotw")
    if isinstance(lw, dict):
        exe = _expand(lw.get("tqsl", "tqsl"))
        if not (os.path.isfile(exe) and os.access(exe, os.X_OK)):
            out.append(Check("logsync", MISSING, f"TQSL not found ({lw.get('tqsl')})",
                             "install TrustedQSL (https://lotw.arrl.org) and set logsync.lotw.tqsl"))
        else:
            try:
                r = subprocess.run([exe, "-v"], capture_output=True, text=True, timeout=tqsl_timeout_s,
                                   stdin=subprocess.DEVNULL)
                ver = ((r.stdout or r.stderr).strip().splitlines() or ["?"])[-1][:80]
                # Real TQSL (2.8.6, macOS) prints its version for -v and exits 255:
                # the version line is the answer, not the exit code.
                ok = ver.startswith("TQSL Version")
                out.append(Check("logsync", OK if ok else MISSING,
                                 f"TQSL -v: {ver}" if ok else f"TQSL -v printed no version (exit {r.returncode})"))
            except subprocess.TimeoutExpired:
                out.append(Check("logsync", MISSING, f"TQSL -v did not answer in {tqsl_timeout_s} s (a dialog?)",
                                 "run TQSL once by hand and clear whatever it asks"))
            except OSError as e:
                out.append(Check("logsync", MISSING, f"TQSL -v: {type(e).__name__}"))
        out.append(Check("logsync", WARN, "the LoTW certificate must have no password (not checked here: "
                                          "TQSL never passes -p; a password dialog is killed after 60 s and LoTW held)",
                         "in TQSL, remove the certificate's password, or LoTW uploads will hold"))
    for dest, field in (("wavelog", "key_file"), ("wavelog", "v2_key_file"), ("qrz", "key_file"),
                        ("lotw", "password_file")):
        d = b.get(dest)
        if not isinstance(d, dict) or not d.get(field):
            continue
        p = _expand(d[field])
        try:
            mode = os.stat(p).st_mode
        except OSError:
            out.append(Check("logsync", MISSING, f"{dest} credential file {d[field]} not present",
                             "write it from your password store, one line, then chmod 600"))
            continue
        if mode & 0o077:
            out.append(Check("logsync", MISSING, f"{dest} credential file {d[field]} is readable by others",
                             f"chmod 600 {d[field]}"))
        else:
            out.append(Check("logsync", OK, f"{dest} credential file {d[field]}: present, mode 600"))
    u = b.get("udp") or {}
    try:
        port = int(u.get("port"))
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if u.get("group"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                if hasattr(socket, "SO_REUSEPORT"):
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                s.bind(("", port))
                s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                             struct.pack("4s4s", socket.inet_aton(u["group"]), socket.inet_aton(u.get("iface", "0.0.0.0"))))
                out.append(Check("logsync", OK, f"UDP {port}: can join {u['group']} beside GridTracker"))
            else:
                s.bind((u.get("bind", "127.0.0.1"), port))
                out.append(Check("logsync", OK, f"UDP {u.get('bind')}:{port} is free for the relay"))
        finally:
            s.close()
    except (OSError, TypeError, ValueError) as e:
        out.append(Check("logsync", WARN, f"UDP intake: {type(e).__name__}: {getattr(e, 'strerror', '') or e} "
                                          "(the station's own logsync, if it is running, holds the port)",
                         "stop whatever else holds the port (GridTracker's own UDP server, for the relay shape)"))
    return out


def _pat_path(h):
    import shlex
    from types import SimpleNamespace

    from pat_config import pat_config_path
    w = block_of(h, "winlink") or {}
    cmd = [_expand(p) for p in shlex.split(str(w.get("pat") or "pat"))]
    return pat_config_path(SimpleNamespace(winlink_pat_config=w.get("pat_config")), cmd)


def vara_config_check(h):
    """Pat's varahf settings, checked as the station checks them at every arm
    (pat_config.vara_refusal): the modem is the selected VARA backend here
    (xara, or Mercury HF: varahf.addr its port), Pat's QSY goes through this
    radio's lane, Pat never keys. Names the field; nothing else."""
    from pat_config import MODEM_NAMES, vara_refusal

    from .render import vara_modem
    backend = vara_modem(h)
    w = block_of(h, "winlink") or {}
    b = w.get(backend) or {}
    module = "mercury" if backend == "mercury" else "vara"
    lane = next((r.get("lane") for r in h["radios"] if r.get("lane")), None)
    path = _pat_path(h)
    why = vara_refusal(path, b.get("port"), lane, backend=backend)
    if why:
        return Check(module, WARN, f"VARA sessions will be refused: {why}",
                     "set it by hand in Pat's config (or switch the VARA HF modem from the Winlink page, which writes it)")
    return Check(module, OK, f"Pat's VARA settings in {path}: {MODEM_NAMES[backend]} here, "
                             f"QSY through the lane, Pat never keys")


def _mercury_probe(h):
    """What doctor reads about Mercury HF on this machine, read-only: its
    -V line, whether the binary carries the bind patch (its bytes, never
    run for it), which agents are loaded (launchctl print) and the TCP
    listeners (lsof). Never connects to a port; never runs -Q."""
    import mercury_tnc
    m = (h.get("winlink") or {}).get("mercury") or {}
    exe = _expand(m.get("bin", "~/.local/bin/mercury"))
    out = {"version": None, "patched": None, "loaded": {}, "lsof": None}
    if os.path.isfile(exe):
        try:
            r = subprocess.run([exe, "-V"], capture_output=True, text=True, timeout=10,
                               stdin=subprocess.DEVNULL, cwd="/")
            out["version"] = next((x for x in (r.stdout + r.stderr).splitlines() if "Version" in x), "").strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            with open(exe, "rb") as f:
                out["patched"] = mercury_tnc.PATCH_MARK in f.read()
        except OSError:
            pass
    x = (h.get("winlink") or {}).get("xara") or {}
    for label in (mercury_tnc.LABEL, x.get("label", XARA_LABEL)):
        try:
            out["loaded"][label] = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"],
                                                  capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            out["loaded"][label] = None
    try:
        out["lsof"] = mercury_tnc.run_lsof()      # complete or nothing (panel M1 #1)
    except OSError as e:
        out["lsof_error"] = str(e)
    return out


def vara_switch_checks(h, home=None, loaded=None):
    """The Winlink page's VARA HF modem toggle runs as its own one-shot agent
    (vara_switch.py): rendered for a Mac with Mercury HF set up, its file
    installed as rendered, and loaded (two checks: a matching file that
    launchd never loaded can't be kickstarted). loaded(label): a stand-in."""
    from . import render
    home = home or os.path.expanduser("~")
    label = render.VARA_SWITCH_LABEL
    arts = [(a, s) for a, _, s in render.installed_states(h, home) if a.path.endswith(f"/{label}.plist")]
    if not arts:
        return [Check("mercury", MISSING, f"{label} does not render (the page can't switch the modem)",
                      "a Mac with a station and a winlink.mercury block renders it")]
    art, state = arts[0]
    out = [Check("mercury", OK, f"{label}: its file is installed as rendered") if state == "same" else
           Check("mercury", WARN, f"{label}: its file is {state}; the Winlink page can't switch the modem",
                 "ranch-radio install --apply")]
    if loaded is None:
        from .service import _loaded as loaded
    out.append(Check("mercury", OK, f"{label} is loaded (the Winlink page's modem switch)") if loaded(label) else
               Check("mercury", WARN, f"{label} is not loaded: the Winlink page's modem switch can't start",
                     f"launchctl bootstrap gui/$(id -u) ~/{art.path}"))
    return out


def mercury_checks(h, probe=None):
    """Mercury HF on this machine (plan winlink-mercury 2.5): the pinned
    version with the bind patch, its agent loaded when it is the backend
    (and the other backend's not), its listeners loopback-only on exactly
    its ports, Pat's varahf.addr on the backend's port, and MERCURY in Pat's
    service_codes (a warn: only the gateway list needs it)."""
    import mercury_tnc
    from pat_config import mercury_service_codes_refusal, read_pat_config

    from .render import vara_modem
    m = (h.get("winlink") or {}).get("mercury") or {}
    x = (h.get("winlink") or {}).get("xara") or {}
    backend = vara_modem(h)
    p = (probe or _mercury_probe)(h)
    out = []
    from .manifest import MERCURY_FIX
    if p["version"] is not None:
        good = f"Version {mercury_tnc.VERSION}" in p["version"]
        out.append(Check("mercury", OK if good else MISSING,
                         f"mercury -V: {p['version'] or 'no version line'}" +
                         ("" if good else f" (this repo pins v{mercury_tnc.VERSION})"), "" if good else MERCURY_FIX))
    if p["patched"] is not None:
        out.append(Check("mercury", OK, "the binary carries the bind patch (MERCURY_BIND_ADDR)") if p["patched"] else
                   Check("mercury", MISSING, "the binary has no bind patch: Mercury would listen on every interface "
                                             "and sessions are refused", MERCURY_FIX))
    xl = x.get("label", XARA_LABEL)
    loaded = p["loaded"]
    if backend == "mercury":
        out.append(Check("mercury", OK, f"{mercury_tnc.LABEL} is loaded") if loaded.get(mercury_tnc.LABEL) else
                   Check("mercury", WARN, f"{mercury_tnc.LABEL} is not loaded (VARA HF is Mercury here)",
                         "ranch-radio vara-backend mercury --apply"))
        if loaded.get(xl):
            out.append(Check("mercury", WARN, f"{xl} (xara) is still loaded with Mercury selected",
                             "ranch-radio vara-backend mercury --apply"))
        if p["lsof"] is None:
            out.append(Check("mercury", MISSING, f"Mercury's listeners could not be read "
                                                 f"({p.get('lsof_error', 'lsof')}): sessions are refused"))
        else:
            why = mercury_tnc.listener_refusal(mercury_tnc.parse_lsof(p["lsof"]),
                                               mercury_tnc.ports(m.get("port", mercury_tnc.PORT),
                                                                 m.get("broadcast_port", mercury_tnc.BROADCAST_PORT)))
            out.append(Check("mercury", OK, "Mercury's listeners: 127.0.0.1 only, on its ports") if why is None else
                       Check("mercury", MISSING, f"Mercury sessions will be refused: {why}",
                             "ranch-radio vara-backend mercury --apply (the patched build, loopback only)"))
        out.append(vara_config_check(h))
        fields, err = read_pat_config(_pat_path(h))
        why = err or mercury_service_codes_refusal(fields, _pat_path(h))
        out.append(Check("mercury", OK, "Pat's service_codes include MERCURY") if why is None else
                   Check("mercury", WARN, f"no Mercury gateways in the RMS list: {why}",
                         "set it by hand in Pat's config (or switch the VARA HF modem from the Winlink page, which writes it)"))
    elif loaded.get(mercury_tnc.LABEL):
        out.append(Check("mercury", WARN, f"{mercury_tnc.LABEL} is loaded but VARA HF is xara here",
                         "ranch-radio vara-backend xara --apply"))
    return out


XARA_LABEL = "ranch-radio.xara"
XARA_PORT = 8300


def _xara_probe(label, port):
    """(agent loaded?, plist path if present, a xara process?, listening on port?):
    read-only (launchctl print, pgrep, lsof); never connects to the port."""
    plist = os.path.expanduser(f"~/Library/LaunchAgents/{label}.plist")

    def ok(argv):
        try:
            return subprocess.run(argv, capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    return (ok(["launchctl", "print", f"gui/{os.getuid()}/{label}"]), plist if os.path.exists(plist) else None,
            ok(["pgrep", "-x", "xara"]), ok([_lsof(), "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"]))


def _lsof():
    """The system lsof by absolute path (a launchd agent's PATH lacks /usr/sbin)."""
    import mercury_tnc
    return mercury_tnc.lsof_bin() or "/usr/sbin/lsof"


def xara_leftover_checks(h, probe=None):
    """VARA off, but a xara agent still loaded or xara still listening (plan
    winlink-vara A6): install leaves the agent behind. The VARA lane is closed
    with VARA off, so it can't key; say how to take it out all the same."""
    loaded, plist, proc, listening = (probe or _xara_probe)(XARA_LABEL, XARA_PORT)
    if not (loaded or plist or proc or listening):
        return []
    seen = ", ".join(w for w, on in (("its agent is loaded", loaded), ("its plist is installed", plist),
                                     ("a xara process runs", proc), (f"something listens on {XARA_PORT}", listening))
                     if on)
    fix = (f"launchctl bootout gui/$(id -u)/{XARA_LABEL}; "
           f"mv ~/Library/LaunchAgents/{XARA_LABEL}.plist ~/.Trash/{XARA_LABEL}.plist")
    return [Check("vara", WARN, f"VARA HF is off on this host but xara is still here ({seen})", fix)]


def pat_config_check(w):
    """The Winlink add-on's preflight (pat_config.preflight, the one reader
    of Pat's password-bearing config): would Pat listen, beacon or run
    scheduled connects on its own? Then Radio Remote won't launch it. A warn,
    not missing: a host whose Pat has never run has no config yet."""
    import shlex
    from types import SimpleNamespace

    from pat_config import pat_config_path, preflight
    cmd = [_expand(x) for x in shlex.split(str(w.get("pat") or "pat"))]
    path = pat_config_path(SimpleNamespace(winlink_pat_config=w.get("pat_config")), cmd)
    why = preflight(path, cmd)
    if why:
        return Check("winlink", WARN, f"Pat will not be started: {why}",
                     "clear it; Radio Remote starts any listening itself")
    return Check("winlink", OK, f"Pat's config {path}: no listen, schedule or beacon of its own")


def module_checks(h, name, local):
    """The checks for one module only (add's report)."""
    checks = [c for c in static(h) if c.module == name]
    if local:
        block = block_of(h, name)
        for n in MANIFESTS[name]["needs"]:
            if n.get("os") and n["os"] != h["os"]:
                continue
            checks += _need(name, n, block, h["python"], search_path(h), h["os"])
    return checks


def fix(checks, log=print):
    """Run the recipe of every missing check that has one, in order, as the
    current user (never sudo). Returns [(check, rc)]. What has no recipe, or
    needs root, is left for the caller to print."""
    done, seen = [], set()
    for c in checks:
        if c.status != MISSING or not c.recipe or c.recipe in seen:
            continue
        seen.add(c.recipe)
        if "sudo " in c.recipe:
            continue
        log(f"fixing {c.module}: {c.what}\n  $ {c.recipe}")
        try:
            r = subprocess.run(["/bin/sh", "-c", c.recipe], timeout=1800)
            rc = r.returncode
        except (OSError, subprocess.TimeoutExpired) as e:
            log(f"  failed: {type(e).__name__}: {e}")
            rc = 1
        log("  done" if rc == 0 else f"  failed (exit {rc})")
        done.append((c, rc))
    return done
