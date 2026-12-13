"""ranch-radio: the command line. See ranch_radio/__init__.py."""

import argparse
import difflib
import functools
import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

from . import backup, catalog, doctor, manifest, modules, paths, render, service, updater
from .render import Artifact, HostError, artifacts, load, same

ROOT = Path(__file__).resolve().parent.parent
HOSTS = ROOT / "hosts"
DEFAULT_STATE = "~/.local/state/radio-remote/addons.json"   # the add-on switches (addons/__init__.py)


def this_host():
    return socket.gethostname().split(".")[0].lower()


def host_files():
    return list(paths.all_hosts(HOSTS).values())


def host_path(name):
    """The host file for name (~/.config/ranch-radio/hosts, then the repo's hosts/)."""
    p = paths.find(HOSTS, name)
    if p is None:
        known = ", ".join(paths.all_hosts(HOSTS)) or "none"
        sys.exit(f"ranch-radio: no host file for {name!r} (known: {known}). "
                 f"On a new machine: ranch-radio init")
    return p


def load_host(name):
    p = host_path(name)
    try:
        return load(p)
    except (HostError, ValueError) as e:
        sys.exit(f"ranch-radio: {paths.shown(p)}: {e}")


def modules_of(h):
    """Catalog names a host runs, in catalog order."""
    on = {r.get("rig") or r["id"] for r in h["radios"]}
    on |= {k for k in ("station", "winlink", "mesh", "packet", "logsync") if h.get(k)}
    on |= set(h.get("addons") or {}) | set(h.get("integrations") or {})
    if render.updates(h):
        on.add("updates")
    return [m["name"] for m in catalog.MODULES if m["name"] in on]


# ---------------------------------------------------------------- commands

def cmd_modules(a):
    for kind in catalog.KINDS:
        rows = [m for m in catalog.MODULES if m["kind"] == kind]
        print(f"\n{kind.upper()}")
        for m in rows:
            print(f"  {m['name']:<15} {m['title']}")
            print(f"  {'':<15} code:  {m['code']}")
            print(f"  {'':<15} ships: {m['ships']}")
            man = manifest.MANIFESTS.get(m["name"])
            if man:
                needs = [n.get("bin") or n.get("pymod") or n.get("file") or n.get("files") for n in man["needs"]]
                bits = [f"on {'/'.join(man['os'])}"] + ([f"needs {', '.join(needs)}"] if needs else []) \
                    + ([f"after {', '.join(man['requires'])}"] if man.get("requires") else [])
                print(f"  {'':<15} add:   ranch-radio add {m['name']}  ({'; '.join(bits)})")


def cmd_hosts(a):
    hosts = [load_host(f.stem) for f in host_files()]
    names = [m["name"] for m in catalog.MODULES if m["kind"] != "external"]
    runs = {h["host"]: set(modules_of(h)) for h in hosts}
    w = max(len(n) for n in names)
    print(" " * (w + 2) + "  ".join(f"{h['host']:<8}" for h in hosts))
    for n in names:
        if any(n in runs[h["host"]] for h in hosts):
            print(f"{n:<{w}}  " + "  ".join(f"{'yes' if n in runs[h['host']] else '-':<8}" for h in hosts))
    for h in hosts:
        if h.get("note"):
            print(f"\n{h['host']}: {h['note']}")


def cmd_render(a):
    h = load_host(a.host)
    out = Path(a.dir)
    for art in artifacts(h, home=a.home):
        p = out / art.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(art.text())
        print(f"{art.module:<13} {art.path}")


def _states(h, home):
    return render.installed_states(h, home)


def _guard(h, a):
    if a.home is None and h["host"] != this_host():
        sys.exit(f"ranch-radio: hosts/{h['host']}.json is not this machine ({this_host()}). "
                 f"Run it on {h['host']}, or pass --home DIR to work on a copy.")


def cmd_drift(a):
    h = load_host(a.host or this_host())
    _guard(h, a)
    home = Path(a.home or os.path.expanduser("~"))
    bad = 0
    for art, p, state in _states(h, home):
        bad += state != "same"
        print(f"{state:<8} {art.module:<13} {art.path}")
        if state == "differs" and a.diff:
            _diff(art, p)
    print(f"\n{h['host']}: " + ("installed files match hosts/" + h["host"] + ".json" if not bad
                              else f"{bad} file(s) differ from hosts/{h['host']}.json"))
    return 1 if bad else 0


def _diff(art: Artifact, p: Path):
    old = p.read_text(errors="replace").splitlines(keepends=True)
    new = art.text().splitlines(keepends=True)
    sys.stdout.writelines(difflib.unified_diff(old, new, f"installed {p}", f"rendered {art.path}"))


def backup_dir(home, suffix=""):
    return Path(home) / ".local/state/ranch-radio/backups" / (time.strftime("%Y-%m-%d_%H%M%S") + suffix)


def _had(p):
    return p.is_symlink() or p.exists()


def write_installed(h, home, todo, backups=None):
    """Write the files in todo [(art, path, state)]; old ones go to a backup
    tree, never beside the live ones (launchd and systemd scan those
    directories, and a stray copy could be loaded). Returns (changed, backups):
    the artifacts whose meaning changed (a linked unit rendering the same only
    becomes a file: a daemon-reload, not a restart)."""
    backups = backups or backup_dir(home)
    changed = [art for art, p, s in todo
               if s != "linked" or not p.exists() or not same(art, p.read_bytes())]
    for art, p, s in todo:
        p.parent.mkdir(parents=True, exist_ok=True)
        if _had(p):
            # A unit linked from the repo (systemctl --user link) is a symlink:
            # move the link itself, never write through it into the repo.
            b = backups / art.path
            b.parent.mkdir(parents=True, exist_ok=True)
            p.rename(b)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(art.text())
        tmp.replace(p)
    return changed, backups


def cmd_install(a):
    h = load_host(a.host or this_host())
    _guard(h, a)
    home = Path(a.home or os.path.expanduser("~"))
    todo = [(art, p, s) for art, p, s in _states(h, home) if s != "same"]
    if not todo:
        print(f"{h['host']}: nothing to install; every file matches.")
        return 0
    for art, p, s in todo:
        print(f"{'write' if a.apply else 'would write'} ({s}) {p}")
        if s == "differs" or (s == "linked" and p.exists() and not same(art, p.read_bytes())):
            _diff(art, p)
    if not a.apply:
        print("\nDry run. Pass --apply to write these files (old ones kept as .bak-<time>).")
        return 0
    changed, backups = write_installed(h, home, todo)
    # The update this points to restarts by what DIFFERS, and these files no
    # longer do: so it found nothing to restart and the station kept its old
    # station.json (2026-11-26, an add-on added by hand). Record what reads
    # them as pending, the list update already restarts when idle.
    # Only a file that was there and changed leaves a running process on the
    # old one (a missing file was never read: a first install starts nothing,
    # and marking it pending would make --check report an update).
    ids = restart_ids(h, [art for art, p, s in todo if s != "missing"])
    if ids:
        # And only what is running holds it.
        up = {k for k, on in updater.serving(h).items() if on}
        ids = {i for i in ids if i in up or (i == "packet" and "station" in up)}
    if ids:
        st = updater.load_state(home)
        st["pending"] = sorted(set(st["pending"]) | ids)
        updater.save_state(home, st)
    print(f"\nWritten; old files in {backups}. Nothing was restarted yet."
          + (f" To load the changes: ranch-radio update {h['host']} --apply restarts "
             f"{', '.join(sorted(ids))} (idle ones; a radio in use is left for later). Or by hand:" if ids
             else " To load the changes:"))
    if h["os"] == "macos":
        # Over SSH the bootstrap fails ("5: Input/output error") after the
        # bootout has already stopped the agent (mac-shack, 2026-10-18).
        print("  # (outside the Mac's GUI session bootstrap fails; the load fallback then")
        print("  # starts it), or Stop/Start the server from its menu-bar widget:")
    for line in reload_commands(h, changed):
        print("  " + line)
    return 0


def restart_ids(h, arts):
    """The modules whose running process reads these files: a radio server,
    the station (its unit, or station.json, read at start) or the packet hub."""
    ours = {r["id"] for r in h["radios"]} | {"station", "packet"}
    ids = {art.module for art in arts if art.module in ours}
    if any(art.path == render.STATION_JSON or art.path.endswith("station.json") for art in arts):
        ids.add("station")
    return ids


def reload_commands(h, arts):
    if h["os"] == "macos":
        labels = {art.content["Label"]: art.path for art in arts if art.fmt == "plist"}
        if any(art.path == render.STATION_JSON for art in arts):   # the station reads it at start
            st_label = (h.get("station") or {}).get("label", render.STATION_LABEL)
            labels.setdefault(st_label, f"{render.AGENTS}/{st_label}.plist")
        out = []
        for label, path in labels.items():
            # Quoted: these lines are meant to be pasted into a shell.
            # bootstrap fails outside the Mac's GUI session ("5: Input/output
            # error") after bootout has stopped the agent; the legacy load
            # works there, so it is the fallback (mac-shack, 2026-10-21).
            # bootout returns before launchd lets go of the old instance; a
            # bootstrap in that window fails too ("5: Input/output error",
            # 2026-11-26), so wait for it to be gone, as service._mac_down does.
            out += [f"launchctl bootout gui/$(id -u)/{shlex.quote(label)}",
                    f"for i in $(seq 40); do launchctl print gui/$(id -u)/{shlex.quote(label)} "
                    f">/dev/null 2>&1 || break; sleep 0.25; done",
                    f"launchctl bootstrap gui/$(id -u) ~/{shlex.quote(path)} "
                    f"|| launchctl load -w ~/{shlex.quote(path)}"]
        return out
    units = set()
    for art in arts:
        if art.path.endswith("station.json"):
            units.add("station.service")
        elif art.fmt == "systemd":
            name = art.path.split("/")[-1]
            units.add(art.path.split("/")[-2][:-2] if name.endswith(".conf") else name)
    manual = h.get("manual_restart") or {}
    out = ["systemctl --user daemon-reload"]
    if any(art.path == render.WIREPLUMBER_CONF for art in arts):
        # First, so the radio servers restarted below find the pinned names.
        # Every radio's audio drops for a moment: not mid-transmit.
        out.append("systemctl --user restart wireplumber   # radio audio drops briefly; not mid-transmit")
    for u in sorted(units):
        if u in manual:
            # Never printed as a command to paste: the file is written, and the
            # running service keeps its old definition until someone who can
            # reach the device restarts it.
            out.append(f"# not restarted: {u}: {manual[u]}")
        else:
            out.append(f"systemctl --user try-restart {shlex.quote(u)}")
    return out


# ---------------------------------------------------------------- add / remove / doctor

def _print_checks(checks):
    w = max((len(c.module) for c in checks), default=4)
    for c in checks:
        print(f"{c.status:<8} {c.module:<{w}}  {c.what}")
        if c.fix and c.status != doctor.OK:
            print(f"{'':<8} {'':<{w}}  -> {c.fix}")


def cmd_doctor(a):
    name = a.host or this_host()
    h = load_host(name)
    checks = doctor.static(h)
    local = h["host"] == this_host()
    if local:
        checks += doctor.machine(h)
    if getattr(a, "fix", False):
        if not local:
            sys.exit(f"ranch-radio: --fix runs on {h['host']} itself")
        done = doctor.fix(checks)
        if done:
            print("\nChecking again:\n")
            checks = doctor.static(h) + doctor.machine(h)
    _print_checks(checks)
    bad = sum(c.status == doctor.MISSING for c in checks)
    warn = sum(c.status == doctor.WARN for c in checks)
    tail = "" if local else f" (host file only: run doctor on {h['host']} to check the machine)"
    print(f"\n{h['host']}: " + (f"{bad} missing, {warn} to know about" if bad or warn
                              else "everything it runs is in place") + tail)
    return 1 if bad else 0


def _module_or_exit(name):
    if name not in manifest.MANIFESTS:
        hint = ""
        if catalog.by_name().get(name, {}).get("kind") == "radio":
            hint = " Radios are not added this way: give each its own entry under \"radios\"."
        sys.exit(f"ranch-radio: {name!r} is not a module you can add or remove "
                 f"(these are: {', '.join(manifest.MANIFESTS)}).{hint}")
    return manifest.MANIFESTS[name]


def _show_plan(plan, path, apply_it, hname):
    """Print a plan's diff; with --apply write it (the one lock, sha-checked)."""
    sys.stdout.write(plan.diff)
    if not apply_it:
        print("\nDry run. Pass --apply to write the host file.")
        return False
    local = hname == this_host()
    why = modules.apply(path, plan, DEFAULT_STATE if local else None)
    if why:
        sys.exit(f"ranch-radio: hosts/{hname}.json: {why}")
    return True


def cmd_add(a):
    _module_or_exit(a.module)
    hname = a.host or this_host()
    load_host(hname)                                  # exits with the reason if it doesn't load
    path = host_path(hname)
    sets = []
    for s in a.set or []:
        key, eq, val = s.partition("=")
        if not eq:
            sys.exit(f"ranch-radio: --set {s!r}: use FIELD=VALUE")
        sets.append((key, val))
    plan = modules.plan_add(path.read_text(), a.module, sets, source="cli")
    if plan.refusal:
        sys.exit(f"ranch-radio: {plan.refusal}.")
    if plan.errors:
        for key, why in plan.errors.items():
            print(f"ranch-radio: --set {key}: {why}; edit hosts/{hname}.json by hand for other fields",
                  file=sys.stderr)
        sys.exit(f"ranch-radio: --set {next(iter(plan.errors))}: {next(iter(plan.errors.values()))}")
    if plan.asks:
        m = manifest.MANIFESTS[a.module]
        print(f"{a.module} needs these from you before it can go on {hname}:")
        for f in plan.asks:
            print(f"  --set {f}=...   {(m.get('ask') or {}).get(f, '')}")
        return 2
    wrote = _show_plan(plan, path, a.apply, hname)
    for n in plan.notes:
        print(n)
    local = hname == this_host()
    checks = doctor.module_checks(json.loads(plan.new_text), a.module, local)
    if checks:
        print(f"\n{a.module} on {hname}"
              + ("" if local else " (host file only; run doctor there for the machine)") + ":")
        _print_checks(checks)
    if wrote:
        print(f"\nNext: ./ranch-radio install {hname}   (shows the files; --apply writes them)")
    return 0


def cmd_remove(a):
    _module_or_exit(a.module)
    hname = a.host or this_host()
    load_host(hname)
    path = host_path(hname)
    plan = modules.plan_remove(path.read_text(), a.module)
    if plan.refusal:
        sys.exit(f"ranch-radio: {plan.refusal}.")
    wrote = _show_plan(plan, path, a.apply, hname)
    if plan.orphans:
        print(f"\nNo longer rendered once {a.module} is off; install leaves them in place, so after it:")
        for line in plan.orphans:
            print("  " + line)
    if wrote:
        print(f"\nNext: ./ranch-radio install {hname}   (the rendered files drop {a.module})")
    for n in plan.notes:
        print(n)
    return 0


def cmd_post_office(a):
    from . import post_office as po
    hname = a.host or this_host()
    load_host(hname)
    path = host_path(hname)
    text = path.read_text()
    try:
        if a.action == "check":
            res = po.check(text)
            for _, ok, line in res:
                print(("ok    " if ok else "FIX   ") + line)
            return 0 if all(ok for _, ok, _ in res) else 1
        if a.action == "setup":
            if not a.arg:
                sys.exit("ranch-radio: post-office setup NAME (this post office's name, e.g. ranch)")
            wrote = _show_plan(po.plan_setup(text, a.arg, a.listen, a.dial_only, a.relay), path, a.apply, hname)
            if wrote:
                print("\nNext: ask the hub's operator for an invite, then ranch-radio post-office join CODE --apply"
                      if a.dial_only else "\nNext: ranch-radio post-office invite --addr HOST:PORT --apply, then "
                      f"ranch-radio install {hname} --apply")
            return 0
        if a.action == "invite":
            code, pending = po.invite(text, a.addr, a.apply)
            if code is None:
                print("Dry run: --apply makes the link's key and prints the invite code.")
                return 0
            print("Invite code (a secret: it holds the link's key). Give it to the other operator in person or by "
                  "a message app you trust; never by email or over the mesh:\n")
            print(code)
            print(f"\nThey run: ranch-radio post-office join CODE --addr THEIR_HOST:PORT --apply (or without "
                  f"--addr if they're dial-only)\n"
                  f"and send you the reply code it prints; you run: ranch-radio post-office join REPLY --apply\n"
                  f"(The key waits in {paths.shown(pending)} until then.)")
            return 0
        if a.action == "join":
            if not a.arg:
                sys.exit("ranch-radio: post-office join CODE")
            plan, reply = po.join(text, a.arg, a.addr, a.apply)
            wrote = _show_plan(plan, path, a.apply, hname)
            if reply:
                print("\nReply code (no secret in it; any channel is fine). Send it back to the operator who "
                      "invited you:\n")
                print(reply)
            if wrote:
                print(f"\nNext: ranch-radio install {hname} --apply (restarts the station when idle), "
                      "then ranch-radio post-office check")
            return 0
    except po.PoError as e:
        sys.exit(f"ranch-radio: post-office {a.action}: {e}")
    return 0


# ---------------------------------------------------------------- init / start / update

def cmd_new_addon(a):
    from . import scaffold
    try:
        written = scaffold.create(ROOT, a.name, a.label or a.name.replace("_", " ").title(),
                                  a.title or a.label or a.name, group=a.group, css=a.css)
    except ValueError as e:
        print(f"new-addon: {e}")
        return 1
    print("wrote " + ", ".join(written))
    print(scaffold.snippets(a.name, a.label or a.name.replace("_", " ").title(), a.title or a.label or a.name))
    return 0


def cmd_init(a):
    from . import init
    return init.run(a, ROOT)


def cmd_peer_pin(a):
    """The SHA-256 of a peer station's certificate, for its host file entry
    (station.peers[].pin_sha256). Compare it with what that station's own
    `ranch-radio peer-pin https://localhost:7300` says before trusting it."""
    import hashlib
    import ssl
    from urllib.parse import urlsplit
    u = urlsplit(a.url)
    if u.scheme != "https" or not u.hostname:
        print(f"{a.url}: an https URL, like https://linux-station.local:7300", file=sys.stderr)
        return 2
    try:
        pem = ssl.get_server_certificate((u.hostname, u.port or 443), timeout=5)
    except (OSError, ssl.SSLError) as e:
        print(f"{a.url}: {e}", file=sys.stderr)
        return 1
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    print(pin)
    print(f'  "peers": [{{"name": "{"peer" if u.hostname.replace(".", "").isdigit() else u.hostname.split(".")[0].lower()}", "url": "{a.url.rstrip("/")}", "pin_sha256": "{pin}"}}]',
          file=sys.stderr)
    return 0


def cmd_where(a):
    """The host file this machine (or HOST) uses; exit 1 if there's none."""
    p = paths.find(HOSTS, a.host or this_host())
    if p is None:
        return 1
    print(p)
    return 0


def _show_service(lines):
    for line, rc, err in lines:
        print(("  ok   " if rc == 0 else f"  FAIL ({rc}) ") + line + (f"\n         {err}" if err else ""))


def log_targets(h, home=None):
    """[(name, module, kind, where)] for every service the host file renders:
    a Mac agent's console file (its StandardErrorPath, where launchd puts both
    streams), a Linux unit's journal. From render, so it names what install
    wrote, not a guess."""
    out = []
    for art in artifacts(h, home):
        if art.fmt == "plist":
            c = art.content
            files = list(dict.fromkeys(x for x in (c.get("StandardErrorPath"), c.get("StandardOutPath")) if x))
            out.append((c["Label"], art.module, "file", files))
        elif art.fmt == "systemd" and art.path.endswith(".service"):
            out.append((Path(art.path).name, art.module, "journal", [Path(art.path).name]))
    return out


def cmd_logs(a):
    h = load_host(a.host or this_host())
    targets = log_targets(h, a.home)
    if not a.service:
        w = max([len(t[0]) for t in targets] + [7])
        for name, module, kind, where in targets:
            print(f"{name:{w}}  {module:12} {', '.join(where) or '(none)'}")
        print("\nranch-radio logs NAME [-f] [-n LINES]   (NAME: a name above, or its module)")
        return 0
    hit = [t for t in targets if a.service in (t[0], t[1])] or [t for t in targets if a.service in t[0]]
    if len(hit) != 1:
        names = ", ".join(t[0] for t in hit) if hit else "none"
        print(f"ranch-radio: {a.service!r} matches {names}; `ranch-radio logs` lists them")
        return 2
    name, _, kind, where = hit[0]
    if kind == "journal":
        argv = [os.environ.get("RANCH_RADIO_JOURNALCTL", "journalctl"), "--user", "-u", where[0], "-n", str(a.lines),
                "--no-pager"] + (["-f"] if a.follow else [])
    else:
        argv = [os.environ.get("RANCH_RADIO_TAIL", "tail"), "-n", str(a.lines)] + (["-F"] if a.follow else []) + where[:1]
    try:
        return subprocess.call(argv)
    except KeyboardInterrupt:
        return 0
    except OSError as e:
        print(f"ranch-radio: {argv[0]}: {e}")
        return 1


def cmd_status(a):
    h = load_host(a.host or this_host())
    rows = service.status(h)
    if a.json:
        print(json.dumps(rows, indent=2))
        return 0
    for x in rows:
        if not x["active"]:
            state = "stopped"
        elif not x.get("up"):
            state = f"running, not answering ({x.get('why', '?')})"
        else:
            bits = [b for b, on in (("TRANSMITTING", x.get("tx")), ("Winlink session", x.get("armed") or x.get("session")),
                                    ("STOP TX latched", x.get("stopped")),
                                    (f"{x.get('rigctl')} rigctl client(s)", x.get("rigctl"))) if on]
            state = "up" + (": " + ", ".join(bits) if bits else ", idle")
        print(f"{x['key']:12} {x['name']:20} {state}")
    return 0


def _lifecycle(a, action):
    h = load_host(a.host or this_host())
    _guard(h, a)
    keys = a.names or list(service.servers(h))
    done, refused = service.lifecycle(h, keys, action, drop_rigctl=a.drop_rigctl)
    _show_service(done)
    for why in refused:
        print(f"not {action}ed: {why}" if action == "restart" else f"not stopped: {why}")
    bad = [x for x in done if x[1]]
    return 1 if refused or bad else 0


def cmd_stop(a):
    return _lifecycle(a, "stop")


def cmd_restart(a):
    return _lifecycle(a, "restart")


def cmd_backup(a):
    name = a.host or this_host()
    h = load_host(name)
    out = a.out or f"ranch-radio-{h['host']}-{time.strftime('%Y-%m-%d-%H%M')}.tar.gz"
    m = backup.backup(h, host_path(name), out, a.home)
    ok, problems = backup.verify(out)
    for f in m["files"]:
        print(f"  {f['name']:40} {f['bytes']:>10} bytes")
    for why in m["left_out"]:
        print(f"  not in it: {why}")
    print(f"{out}: {len(m['files'])} file(s), mode 600" + ("" if ok else f"; DOES NOT VERIFY: {'; '.join(problems)}"))
    return 0 if ok else 1


def cmd_start(a):
    h = load_host(a.host or this_host())
    _guard(h, a)
    lines = service.start(h)
    _show_service(lines)
    url = f"https://{this_host()}:7300/" if (h.get("station") or {}).get("https") else f"http://{this_host()}:7300/"
    bad = [x for x in lines if x[1]]
    # On a Mac a failed bootstrap or a no-op load is recovered by the next
    # step; only the final verdict ("NOT RUNNING ...") is a failure.
    if h["os"] == "macos":
        bad = [x for x in lines if x[1] and "NOT RUNNING" in x[0]]
    print(f"\n{h['host']}: " + ("started. Open " + url if not bad else f"{len(bad)} step(s) failed"))
    return 1 if bad else 0


def _reexec(h, a, *flags, wait=False):
    """Run update again under the code now on disk. wait: as a child,
    returning its exit code (otherwise this process becomes it)."""
    argv = [sys.executable, str(ROOT / "ranch-radio"), "update", h["host"], "--no-pull", *flags]
    argv += ["--apply"] if a.apply else []
    argv += ["--scheduled"] if a.scheduled else []
    argv += ["--home", a.home] if a.home else []
    argv += ["--drop-rigctl"] if getattr(a, "drop_rigctl", False) else []
    sys.stdout.flush()
    if wait:
        fd = os.environ.get("RANCH_RADIO_UPDATE_LOCK")
        return subprocess.run(argv, pass_fds=(int(fd),) if fd else ()).returncode
    os.execv(sys.executable, argv)


def _say(h, a, title, text):
    """Print; and from the scheduled job, a desktop notification too."""
    print(text)
    if a.scheduled:
        updater.notify(f"Ranch Radio ({h['host']}): {title}", text)


def cmd_update_check(h, a, st):
    s = updater.status(ROOT)
    if s.error:
        print(f"ranch-radio: {s.error}")
        return 1
    print(f"code: {updater.short(s.head)}, tracking {s.tracking}")
    stale = bool(st["running"]) and st["running"] != s.head
    if stale:
        print(f"the servers run {updater.short(st['running'])}, not the checkout's {updater.short(s.head)} "
              f"(pulled outside an update?)")
    if s.behind:
        print(f"{s.behind} new commit(s):")
        for c in s.commits:
            print(f"  {c}")
        if s.upstream in st["failed"]:
            print(f"  ({updater.short(s.upstream)} failed here: {st['failed'][s.upstream]})")
    elif not stale:
        print("current")
    if s.ahead:
        print(f"{s.ahead} local commit(s) not on {s.tracking}: update can't fast-forward")
    if st["pending"]:
        print(f"still on the old code (were busy at the last update): {', '.join(st['pending'])}")
    todo = s.behind or st["pending"] or stale
    if todo:
        print("To update: ranch-radio update --apply")
    return 2 if todo else 0


def _rollback(h, a, home, before, bad, was_up, why):
    """Put the code back on before, put back every file the update to bad
    replaced (from its journal, byte for byte) and take out what it added,
    restart on them, and make sure every server in was_up serves again
    (starting any the restart left down: systemd's try-restart leaves a
    failed unit failed). Always returns 1: the update didn't happen.

    Never re-renders. It used to run the old code's update, which installed
    the old code's reading of the host file; a host file edited for the new
    code then rendered something that had never run (2026-11-10: the radio
    page came back on plain http, and the station agent the old code doesn't
    render stayed loaded, crash-looping)."""
    print(f"\n{h['host']}: {why}. Rolling back to {updater.short(before)}.")
    st = updater.load_state(home)
    st["failed"][bad] = f"{why} ({time.strftime('%Y-%m-%d %H:%M')})"
    updater.save_state(home, st)
    ok, err = updater.back(ROOT, before)
    if not ok:
        _say(h, a, "update broke a radio",
             f"{why}, and the rollback failed: {err}. Fix the checkout, then: ranch-radio update --apply")
        return 1
    held, failed = [], False
    j = updater.load_journal(home, bad)
    if j is None:
        # The update died before writing a file or restarting a server.
        print("the update wrote no file and restarted nothing; nothing to put back")
    else:
        aside = backup_dir(home, "-rolled-back")
        restored, removed = updater.restore_files(home, j, aside)
        print(f"files: put back {len(restored)} as they were before the update"
              + (f"; took out {len(removed)} the update added (moved to {aside})" if removed else ""))
        for rel in restored:
            print(f"  restored {rel}")
        for rel in removed:
            print(f"  took out {rel}")
        check = functools.partial(service.idle, drop_rigctl=bool(getattr(a, "drop_rigctl", False)))
        # (The update job's own agent is never in it when the job is what runs.)
        lines, deferred = service.roll_back(h, j["agents"], home=home, check_idle=check, held=held, restored=restored)
        _show_service(lines)
        failed = any(rc for _, rc, _ in lines)
        for d in deferred:
            print(f"  not restarted: {d}")
        updater.clear_journal(home, keep_in=aside if removed else None)
    down = updater.wait_serving(h, [k for k in was_up if k not in held])
    if down:
        _show_service(service.force_start(h, down))
        down = updater.wait_serving(h, down)
    st = updater.load_state(home)
    st["running"] = before
    st["pending"] = sorted(set(held))          # in use, not restarted: restarted at the next update
    updater.save_state(home, st)
    tail = ("every server that was serving is serving again" if not down else
            f"STILL NOT SERVING: {', '.join(down)}; check the server's log")
    if held:
        tail += f"; not restarted (in use), restarted at the next update: {', '.join(sorted(set(held)))}"
    _say(h, a, "update rolled back" if not down else "update rolled back; a radio is still down",
         f"{updater.short(bad)}: {why}. Back on {updater.short(before)}; {tail}. "
         f"{updater.short(bad)} won't be tried again until a newer commit lands"
         + ("" if not failed else " (a step of the rollback's restart failed; see above)") + ".")
    return 1


UPDATE_DEFAULTS = {"apply": False, "check": False, "force": False, "scheduled": False, "no_pull": False,
                   "drop_rigctl": False,
                   "code_changed": False, "from_rev": None, "home": None, "host": None}


def cmd_update(a):
    for k, v in UPDATE_DEFAULTS.items():
        if not hasattr(a, k):
            setattr(a, k, v)
    h = load_host(a.host or this_host())
    _guard(h, a)
    home = Path(a.home or os.path.expanduser("~"))
    st = updater.load_state(home)
    if a.check:
        return cmd_update_check(h, a, st)
    # The job itself, or anything it runs (the rollback runs older code that
    # may not know --scheduled): never restart the update job mid-run.
    job = a.scheduled or bool(os.environ.get("RANCH_RADIO_UPDATE_JOB"))
    if a.scheduled and not a.no_pull:
        u = render.updates(h)
        if u is None:
            print('updates are off in the host file ("updates": false); nothing to do')
            return 0
        if updater.lock(home) is None:
            print("another update is running; this check waits for the next day")
            return 0
        st = updater.load_state(home)
        if not u["apply"]:
            # Check only: say so once per new upstream commit.
            s = updater.status(ROOT)
            if s.error:
                print(f"ranch-radio: {s.error}")
                return 1
            if s.behind and s.upstream != st["notified"]:
                _say(h, a, "update available",
                     f"{s.behind} new commit(s) ({s.commits[0] if s.commits else ''}). "
                     f"To install: ranch-radio update --apply")
                st["notified"] = s.upstream
                updater.save_state(home, st)
            elif not s.behind:
                print(f"code: {updater.short(s.head)} (current)")
            return 0
        a.apply = True
    if a.apply and updater.lock(home) is None:
        _say(h, a, "update skipped", "ranch-radio: another update is running on this machine; try again when it's done")
        return 1
    if a.apply:
        # A VARA HF modem switch (the Winlink page) restarts the same agents
        # this installs and restarts: never both at once. The switch job
        # holds the update lock while it runs; this covers a queued one and
        # a fence left by the CLI's own vara-backend.
        from . import vara_switch
        why = vara_switch.update_refusal(home)
        if why:
            _say(h, a, "update skipped", f"ranch-radio: {why}. Nothing was installed or restarted")
            return 1
    st = updater.load_state(home, log=lambda *_: None)

    if not a.no_pull:
        s = updater.status(ROOT)
        if s.error:
            _say(h, a, "update failed", f"ranch-radio: {s.error}")
            return 1
        if not s.behind:
            print(f"code: {updater.short(s.head)} (current)")
        elif s.upstream in st["failed"] and not a.force:
            print(f"code: {updater.short(s.head)}; {s.tracking} is at {updater.short(s.upstream)}, which failed here "
                  f"({st['failed'][s.upstream]}). Waiting for a newer commit (or: update --apply --force).")
        elif not a.apply:
            print(f"code: {updater.short(s.head)}; would pull {s.behind} commit(s) from {s.tracking}:")
            for c in s.commits:
                print(f"  {c}")
            print("(the files below are what the current code renders; the new code may change them)")
        else:
            was_up = [k for k, up in updater.serving(h).items() if up]
            if a.scheduled and not was_up:
                # Nothing to check the new code against (just booted, or the
                # radio is off): leave it for a run that can check it.
                print("no server is serving, so an update couldn't be checked; leaving it for the next run")
                return 0
            before = s.head
            ok, err = updater.pull(ROOT)
            if not ok:
                _say(h, a, "update failed", f"ranch-radio: git pull --ff-only failed: {err}. Nothing changed.")
                return 1
            after = updater.head(ROOT)
            print(f"code: {updater.short(before)} -> {updater.short(after)}")
            ok, why = updater.requirements(ROOT, h)
            if not ok:
                okb, errb = updater.back(ROOT, before)
                st["failed"][after] = f"packages: {why}"
                updater.save_state(home, st)
                _say(h, a, "update not installed",
                     f"{why}. " + (f"Moved the code back to {updater.short(before)}; nothing was restarted."
                                   if okb else f"Couldn't move the code back ({errb}); nothing was restarted, "
                                   f"but the checkout is at {updater.short(after)}."))
                return 1
            # The new code renders, so it installs: run the update again under
            # it, as a child. The running servers still hold the old code (and
            # import parts of it lazily), so they restart too, idle ones only.
            # The new code checks itself and rolls back; if it dies before it
            # can (an import error, a flag it doesn't know), this does.
            rc = _reexec(h, a, "--code-changed", "--from", before, wait=True)
            if rc == 0 or updater.head(ROOT) != after:
                return rc
            return _rollback(h, a, home, before, after, was_up,
                             f"the update under {updater.short(after)} failed (exit {rc}) before it could finish")

    h = load_host(h["host"])
    states = list(_states(h, home))
    todo = [(art, p, s) for art, p, s in states if s != "same"]
    new = {art.path for art, p, s in todo if s == "missing"}
    code = a.code_changed
    head_now = updater.head(ROOT)
    if not code and st["running"] and st["running"] != head_now:
        # The checkout moved without an update restarting the servers (a
        # manual pull, an older update's dry run): they run st["running"].
        print(f"the servers run {updater.short(st['running'])}; the checkout is at {updater.short(head_now)}")
        code = True
        if not a.from_rev and updater.git(ROOT, "merge-base", "--is-ancestor", st["running"], "HEAD")[0] == 0:
            a.from_rev = st["running"]
    pending = [m for m in st["pending"] if m]
    if a.scheduled and not code and todo:
        # With no code change, host-file edits wait for a person. (A code
        # update installs everything the host file renders.)
        print(f"{len(todo)} file(s) differ from the host file; the scheduled job leaves them "
              f"(to install: ranch-radio update --apply)")
        todo, new = [], set()
    if not todo and not code and not pending:
        if not st["running"] and a.apply:
            st["running"] = head_now
            updater.save_state(home, st)
        print(f"{h['host']}: nothing to install; every file matches. Nothing restarted.")
        return 0
    for art, p, s in todo:
        print(f"{'write' if a.apply else 'would write'} ({s}) {p}")
    if code:
        print("the code changed: every service restarts on it (radios in use are left for later)")
    elif pending:
        print(f"still on the old code, to restart now if idle: {', '.join(pending)}")
    if not a.apply:
        print("\nDry run. --apply writes these and restarts what changed (idle radios only).")
        return 0

    if code and not a.from_rev:
        # Pulled by an older update that neither checked packages nor said
        # where it came from: find that (ORIG_HEAD).
        a.from_rev = updater.before_pull(ROOT) or None
    if code:
        # Packages, before any server restarts onto code that can't import.
        ok, why = updater.requirements(ROOT, h)
        if not ok:
            okb = False
            if a.from_rev:
                st["failed"][head_now] = f"packages: {why}"
                updater.save_state(home, st)
                okb, _ = updater.back(ROOT, a.from_rev)
            _say(h, a, "update not installed", f"{why}. Nothing was restarted." +
                 (f" Moved the code back to {updater.short(a.from_rev)}." if a.from_rev and okb else ""))
            return 1
    was_up = [k for k, up in updater.serving(h).items() if up]
    changed, backups = [], None
    if todo:
        backups = backup_dir(home)
        if code:
            # Before anything is written: what a rollback has to put back.
            updater.journal_files(home, head_now, [(art.path, str(backups / art.path) if _had(p) else "")
                                                   for art, p, s in todo])
        changed, backups = write_installed(h, home, todo, backups=backups)
        print(f"written; old files in {backups}")
    restart_ids = ({r["id"] for r in h["radios"]} | {"station", "packet"}) if code else set(pending)
    if restart_ids:
        # Restart what runs this repo's Python: the radio servers, the station
        # and the packet hub (manual_restart keeps it out). Not ardopcf or the
        # menu-bar widget: neither runs this code, and ardopcf may be mid-session.
        seen = {art.path for art in changed}
        changed += [art for art in render.artifacts(h, home=str(home))
                    if art.path not in seen and art.module in restart_ids
                    and (art.fmt == "plist" or art.path.endswith((".service", "station.json")))]
    held = []
    # strict: a running server that doesn't answer is left for later, not
    # restarted (2026-11-23, bug bash). The rollback above keeps the lenient check.
    check = functools.partial(service.idle, drop_rigctl=bool(getattr(a, "drop_rigctl", False)), strict=True)
    skip = {"updates"} if job else ()
    if code:
        updater.journal_agents(home, head_now, service.touched(h, changed, new=new, skip=skip))
    lines, deferred = service.restart(h, changed, check_idle=check, held=held, new=new, skip=skip)
    _show_service(lines)
    for d in deferred:
        print(f"  not restarted: {d}")
    st["pending"] = sorted(set(held))
    updater.save_state(home, st)

    down = updater.wait_serving(h, [k for k in was_up if k not in held])
    if not down:
        st["running"] = head_now
        updater.save_state(home, st)
        updater.clear_journal(home)
        msg = (f"updated to {updater.short(head_now)}" if code else "installed") + \
              "; every server that was serving is serving"
        if st["pending"]:
            msg += f"; still on the old code (busy): {', '.join(st['pending'])}, restarted at the next update"
        print(f"\n{h['host']}: {msg}")
        if a.scheduled and code:
            updater.notify(f"Ranch Radio ({h['host']}): updated", msg)
        return 0

    why = f"not serving after the update: {', '.join(down)}"
    if a.from_rev and code:
        return _rollback(h, a, home, a.from_rev, head_now, was_up, why)
    _say(h, a, "a radio isn't serving",
         f"{why}." + (f" Old files in {backups}." if backups else "") +
         " Check the server's log; ranch-radio doctor says what's missing.")
    return 1


# The bar's and JTDX's view of the radios: one line per radio, in the field
# order each script already parses. Read from the INSTALLED station.json (what
# the station runs), not the host file, so a script never names a radio the
# station doesn't serve.
RADIO_FORMATS = {
    "server": (":", ["id", "name", "device", "rigctl"]),
    "jtdx": ("|", ["id", "name", "device", "jtdx_profile", "rigctl", "audio_in", "audio_out"]),
}


def _ledger_path(a):
    if a.ledger:
        return os.path.expanduser(a.ledger)
    h = load_host(a.host or this_host())
    b = h.get("logsync")
    if not isinstance(b, dict):
        sys.exit(f"ranch-radio: hosts/{h['host']}.json has no logsync block")
    sys.path.insert(0, str(ROOT))
    from logsync_config import DEFAULT_LEDGER   # stdlib only: this CLI never loads the sync itself
    return os.path.expanduser(str(b.get("ledger", DEFAULT_LEDGER)))


def cmd_logsync(a):
    """The logbook sync's ledger: status, and the backfill review (PLAN §7).
    Reads and writes the ledger only; it never sends anything anywhere. The
    work is logsync.py's own entry point (python -m logsync), run as a child
    so this CLI, and render with it, never import the sync's SQLite, UDP and
    network code."""
    path = _ledger_path(a)
    if not os.path.exists(path):
        sys.exit(f"ranch-radio: no ledger at {paths.shown(path)} yet "
                 f"(the station creates it when logsync starts)")
    argv = [sys.executable, "-m", "logsync", a.action, "--ledger", path]
    if a.apply:
        argv += ["--apply", a.apply]
    for k in ("call", "grid", "band", "mode"):
        if getattr(a, k, None):
            argv += [f"--{k}", getattr(a, k)]
    return subprocess.run(argv, cwd=str(ROOT)).returncode


def cmd_vara_backend(a):
    from . import vara_backend
    hname = a.host or this_host()
    h = load_host(hname)
    if a.apply and hname != this_host():
        sys.exit(f"ranch-radio: vara-backend --apply runs on {hname} itself (it loads and stops its agents)")
    if a.finish and not a.apply:
        sys.exit("ranch-radio: --finish goes with --apply")
    if a.edit_pat and not a.apply:
        sys.exit("ranch-radio: --edit-pat goes with --apply")
    if not a.apply:
        return vara_backend.main(h, host_path(hname), a.backend, False)
    # The same exclusion as the Winlink page's switch job: never while an
    # update (install, restarts, rollback) runs, and none starts during it.
    from . import vara_switch
    home = os.path.expanduser("~")
    fd = vara_switch._update_lock(home)
    if fd is None:
        print("ranch-radio: an update (ranch-radio update) is running; nothing was changed. Switch when it is done")
        return 1
    try:
        vara_switch.reap(home)
        if vara_switch.in_flight(home):
            print("ranch-radio: the Winlink page's VARA HF switch is running; nothing was changed")
            return 1
        return vara_backend.main(h, host_path(hname), a.backend, True, finish=a.finish, edit_pat=a.edit_pat)
    finally:
        os.close(fd)


def cmd_vara_switch_job(a):
    """The org.ranch-radio.vara-switch agent: the Winlink page's planned
    switch (ranch_radio/vara_switch.py), outside the station it restarts."""
    from . import vara_switch
    hname = this_host()
    return vara_switch.run_job(str(host_path(hname)))


def cmd_radios(a):
    import json
    path = Path(os.path.expanduser(a.config))
    try:
        radios = json.loads(path.read_text())["radios"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"ranch-radio radios: {path}: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    sep, keys = RADIO_FORMATS[a.format]
    for r in radios:
        vals = [str(r.get(k, "")) for k in keys]
        # A network radio's device is host:port (TCI), not a node a script can
        # look for: it prints empty, which reads "no node to wait for".
        if "device" in keys and not vals[keys.index("device")].startswith("/"):
            vals[keys.index("device")] = ""
        if any(sep in v for v in vals):
            print(f"ranch-radio radios: {r.get('id')}: a field holds {sep!r}; skipped", file=sys.stderr)
            continue
        print(sep.join(vals))
    return 0


def cmd_demo(a):
    from . import demo       # loaded only here: nothing else needs the launcher
    return demo.run(a.port)


def main(argv=None):
    p = argparse.ArgumentParser(prog="ranch-radio", description="Ranch Radio: ship every radio module from hosts/<host>.json")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("modules", help="every module, where its code is and how it ships")
    sub.add_parser("hosts", help="which host runs which module")
    rr = sub.add_parser("radios", help="the installed station's radios, one line each, for the bar and JTDX")
    rr.add_argument("--config", default="~/.config/radio-remote/station.json")
    rr.add_argument("--format", choices=sorted(RADIO_FORMATS), default="server")
    r = sub.add_parser("render", help="write a host's files into DIR (installs nothing)")
    r.add_argument("host")
    r.add_argument("dir")
    r.add_argument("--home", default="/HOME", help="home directory for a Mac's absolute paths")
    for name, fn_help in (("drift", "rendered vs installed on this machine"),
                          ("install", "show what would change; --apply writes it")):
        s = sub.add_parser(name, help=fn_help)
        s.add_argument("host", nargs="?", help="default: this machine")
        s.add_argument("--home", help="treat DIR as the home directory (a copy, for tests)")
        if name == "drift":
            s.add_argument("--diff", action="store_true", help="show the difference for each file that differs")
        else:
            s.add_argument("--apply", action="store_true")
    d = sub.add_parser("doctor", help="what a host's modules need, and whether this machine has it")
    d.add_argument("host", nargs="?", help="default: this machine (another host: its host file only)")
    d.add_argument("--fix", action="store_true",
                   help="run the fixes that need no root (venvs, pip, the ardop build, brew); print the rest")
    it = sub.add_parser("init", help="write this machine's first host file, from the radio plugged in")
    it.add_argument("--rig", help="the radio's profile (default: guessed from its USB names)")
    it.add_argument("--port", help="its serial port (default: found)")
    it.add_argument("--no-radio", action="store_true",
                    help="no radio on this machine: the station runs add-ons only (a BBS post office)")
    it.add_argument("--call", help="your callsign; without it the radio is receive-only")
    it.add_argument("--name", help="the radio's name on the page")
    it.add_argument("--host", help="the host file's name (default: this machine's)")
    it.add_argument("--force", action="store_true", help="write even if this host has a host file")
    it.add_argument("--dry-run", action="store_true", help="show it, write nothing")
    na = sub.add_parser("new-addon", help="start a new add-on: its module, page script and test, plus what to add by hand")
    na.add_argument("name", help="lowercase, digits and _, e.g. rotator")
    na.add_argument("--label", help="its short name on the page (default: from the name)")
    na.add_argument("--title", help="what it does, one line")
    na.add_argument("--group", default="tools", choices=["radios", "messaging", "mesh", "tools"], help="its tab group")
    na.add_argument("--css", action="store_true", help="also a static/addons/NAME.css")
    dm = sub.add_parser("demo", help="try it without a radio: a simulated station on this machine, until Ctrl-C")
    dm.add_argument("--port", type=int, default=0, help="the station page's port (default: a free one)")
    pp = sub.add_parser("peer-pin", help="a peer station's certificate SHA-256, for station.peers[].pin_sha256")
    pp.add_argument("url", help="the peer station, like https://linux-station.local:7300")
    w = sub.add_parser("where", help="the host file this machine uses (exit 1 if none)")
    w.add_argument("host", nargs="?")
    sx = sub.add_parser("status", help="each server: running, answering, transmitting, latched, rigctl clients")
    sx.add_argument("--host", help="default: this machine")
    sx.add_argument("--json", action="store_true")
    for name, what in (("stop", "stop servers (default all) that are idle: never one transmitting or in Winlink"),
                       ("restart", "restart idle servers (default all); never one transmitting, in Winlink "
                                   "or with STOP TX latched")):
        c = sub.add_parser(name, help=what)
        c.add_argument("names", nargs="*", help="radio ids or 'station' (default: all)")
        c.add_argument("--host", help="default: this machine")
        c.add_argument("--drop-rigctl", action="store_true", help="go ahead even with JTDX/WSJT-X connected")
        c.add_argument("--home", help=argparse.SUPPRESS)
    bk = sub.add_parser("backup", help="one archive (mode 600) of this host's file, state and databases; read-only")
    bk.add_argument("out", nargs="?", help="default: ranch-radio-<host>-<date>.tar.gz here")
    bk.add_argument("--host", help="default: this machine")
    bk.add_argument("--home", help=argparse.SUPPRESS)
    lg = sub.add_parser("logs", help="where each service logs, or one service's log (tail; -f follows)")
    lg.add_argument("service", nargs="?", help="a name from the list, or its module")
    lg.add_argument("-f", "--follow", action="store_true")
    lg.add_argument("-n", "--lines", type=int, default=50)
    lg.add_argument("--host", help="default: this machine")
    lg.add_argument("--home", help=argparse.SUPPRESS)
    st = sub.add_parser("start", help="enable and start everything the host file renders (after install)")
    st.add_argument("host", nargs="?")
    st.add_argument("--home", help=argparse.SUPPRESS)
    up = sub.add_parser("update", help="pull, install and restart what changed (idle radios only); "
                                       "checks they serve, rolls back if not")
    up.add_argument("host", nargs="?")
    up.add_argument("--apply", action="store_true", help="do it (without: show what would change, pull nothing)")
    up.add_argument("--check", action="store_true", help="is there an update? (exit 2 when there is)")
    up.add_argument("--force", action="store_true", help="try a commit that failed here before")
    up.add_argument("--scheduled", action="store_true",
                    help="the daily job: notify, or apply when the host file says \"updates\": {\"apply\": true}")
    up.add_argument("--no-pull", action="store_true", help="skip git pull")
    up.add_argument("--drop-rigctl", action="store_true",
                    help="restart a radio even with JTDX/WSJT-X connected over rigctl (they lose rig control)")
    up.add_argument("--code-changed", action="store_true",
                    help="restart every service (idle ones), as after a pull that changed the code")
    up.add_argument("--from", dest="from_rev", help=argparse.SUPPRESS)      # the commit before the pull
    up.add_argument("--home", help=argparse.SUPPRESS)
    ad = sub.add_parser("add", help="switch a module on in a host file (dry run; --apply writes)")
    ad.add_argument("module")
    ad.add_argument("--host", help="default: this machine")
    ad.add_argument("--set", action="append", metavar="FIELD=VALUE",
                    help="a field of the module's block (dotted for nested; JSON values parse)")
    ad.add_argument("--apply", action="store_true")
    rm = sub.add_parser("remove", help="switch a module off in a host file (dry run; --apply writes)")
    rm.add_argument("module")
    rm.add_argument("--host", help="default: this machine")
    rm.add_argument("--apply", action="store_true")
    po = sub.add_parser("post-office", help="the BBS as a post office: setup, invite, join, check "
                                            "(host-file changes are dry runs; --apply writes)")
    po.add_argument("action", choices=["setup", "invite", "join", "check"])
    po.add_argument("arg", nargs="?", help="setup: this post office's name; join: the code you were given")
    po.add_argument("--listen", help="setup: where this post office listens (default 0.0.0.0:7470)")
    po.add_argument("--addr", help="invite/join: HOST:PORT the other post office reaches this one at "
                                   "(a public name, or a Tailscale/WireGuard name); a dial-only join leaves it out")
    po.add_argument("--dial-only", action="store_true",
                    help="setup: open no port; check in with the hub instead (the usual spoke)")
    po.add_argument("--relay", action="store_true",
                    help="setup: pass mail between the post offices that join this one (the hub)")
    po.add_argument("--host", help="default: this machine")
    po.add_argument("--apply", action="store_true")
    vb = sub.add_parser("vara-backend", help="switch the modem behind Pat's varahf, xara or Mercury HF "
                                             "(prints the plan; --apply runs it, idle radios only)")
    vb.add_argument("backend", choices=["xara", "mercury"])
    vb.add_argument("--host", help="default: this machine")
    vb.add_argument("--apply", action="store_true")
    vb.add_argument("--finish", action="store_true",
                    help="after Pat's two edits: restart the station (and Pat) and lift the VARA fence")
    vb.add_argument("--edit-pat", action="store_true",
                    help="write Pat's varahf.addr and service_codes first (a dated backup beside it, read back)")
    sub.add_parser("vara-switch-job", help="run by the org.ranch-radio.vara-switch agent: the switch the "
                                           "Winlink page planned (not for typing)")
    ls = sub.add_parser("logsync", help="the logbook sync's ledger: status, the backfill review, and needs")
    ls.add_argument("action", choices=["status", "backfill", "needs"])
    ls.add_argument("--apply", metavar="HASH", help="backfill: release exactly the set the report with this hash listed")
    ls.add_argument("--host", help="default: this machine")
    ls.add_argument("--ledger", help="the ledger file (default: from the host file's logsync block)")
    for k, h in (("call", "needs: a station's callsign"), ("grid", "needs: its grid"), ("band", "needs: e.g. 20m"),
                 ("mode", "needs: e.g. FT8")):
        ls.add_argument(f"--{k}", help=h)
    a = p.parse_args(argv)
    return {"modules": cmd_modules, "hosts": cmd_hosts, "render": cmd_render, "radios": cmd_radios,
            "drift": cmd_drift, "install": cmd_install, "doctor": cmd_doctor,
            "add": cmd_add, "remove": cmd_remove, "init": cmd_init, "where": cmd_where, "peer-pin": cmd_peer_pin,
            "start": cmd_start, "update": cmd_update, "new-addon": cmd_new_addon,
            "logsync": cmd_logsync, "demo": cmd_demo, "logs": cmd_logs, "status": cmd_status,
            "stop": cmd_stop, "restart": cmd_restart,
            "backup": cmd_backup, "vara-backend": cmd_vara_backend,
            "vara-switch-job": cmd_vara_switch_job, "post-office": cmd_post_office}[a.cmd](a) or 0
