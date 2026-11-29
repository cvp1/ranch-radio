"""Pat's config, edited for a VARA backend switch (the Winlink page's VARA HF
modem toggle; plan winlink-mercury 8, follow-up "Pat's two edits").

Two keys only, and nothing else in the file is touched or ever shown (it
holds the Winlink password):

  varahf.addr     localhost:<the backend's control port>
  service_codes   MERCURY added when the target is Mercury HF (Mercury RMS
                  channels carry it); PUBLIC and the rest stay. Going back to
                  xara removes MERCURY only when this tool added it (a marker
                  file records that), so a code the operator set stays.

The write: a dated copy beside the file first (never overwritten, never
removed), then temp + replace with the file's own mode and indent, then a
re-read: the file must parse to exactly what was meant (an ack is not
adoption). A re-read that differs puts the backup back and refuses. A config
that can't be read, or has an unexpected shape, changes nothing. Stdlib only.
"""

import json
import os
import re
import shutil
from datetime import date
from pathlib import Path

MARKER = ".local/state/radio-remote/pat-mercury-code.json"   # {"added", "created", "path"}


class PatEditError(Exception):
    """Why Pat's config was not (or must not be) changed."""


def _find(d, name):
    """The key Go's encoding/json would match for field `name` (exact first,
    then case-insensitive), or None."""
    if name in d:
        return name
    return next((k for k in d if isinstance(k, str) and k.lower() == name), None)


def _load(path):
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        raise PatEditError(f"Pat's config file {path} does not exist") from None
    except OSError as e:
        raise PatEditError(f"Pat's config file {path} can't be read ({type(e).__name__})") from None
    try:
        cfg = json.loads(raw)
    except ValueError as e:
        raise PatEditError(f"Pat's config file {path} can't be read ({type(e).__name__})") from None
    if not isinstance(cfg, dict):
        raise PatEditError(f"Pat's config file {path} is not a JSON object")
    return raw, cfg


def _marker(home):
    p = Path(home) / MARKER
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def edits_for(path, to, port, home):
    """(raw bytes, the new config, [{"key", "from", "to"}], marker) for backend
    `to` on control port `port`. Raises PatEditError for a config that can't
    be read or has a shape this must not guess at; never returns another
    value from the file. An empty list: nothing to change."""
    raw, cfg = _load(path)
    new = json.loads(raw)
    vk = _find(new, "varahf")
    if vk is None or not isinstance(new[vk], dict):
        raise PatEditError(f"Pat's config file {path} has no varahf block (an object); "
                           f"set it up by hand once (pat configure)")
    vara = new[vk]
    ak = _find(vara, "addr") or "addr"
    old_addr = vara.get(ak)
    if old_addr is not None and not isinstance(old_addr, str):
        raise PatEditError(f"varahf.addr in {path} is not a string")
    want = f"localhost:{int(port)}"
    out, mark = [], None
    if old_addr != want:
        vara[ak] = want
        out.append({"key": "varahf.addr", "from": old_addr, "to": want})
    ck = _find(new, "service_codes")
    codes = new.get(ck) if ck else None
    if codes is not None and not (isinstance(codes, list) and all(isinstance(c, str) for c in codes)):
        raise PatEditError(f"service_codes in {path} is not a list of strings")
    has = codes is not None and "MERCURY" in [c.upper() for c in codes]
    if to == "mercury" and not has:
        created = codes is None or codes == []
        new_codes = (["PUBLIC"] if created else list(codes)) + ["MERCURY"]   # unset means PUBLIC to Pat
        new[ck or "service_codes"] = new_codes
        out.append({"key": "service_codes", "from": codes, "to": new_codes})
        mark = {"added": True, "created": created, "path": str(path)}
    elif to == "xara" and has:
        m = _marker(home)
        if m and m.get("added") and m.get("path") == str(path):
            kept = [c for c in codes if c.upper() != "MERCURY"]
            if m.get("created") and kept == ["PUBLIC"]:
                del new[ck]                                   # as it was: unset
                out.append({"key": "service_codes", "from": codes, "to": None})
            else:
                new[ck] = kept
                out.append({"key": "service_codes", "from": codes, "to": kept})
            mark = {"added": False}
    return raw, new, out, mark


def _indent(raw):
    """The file's indent (Pat writes two spaces), or None for compact JSON."""
    m = re.search(rb"\n([ \t]+)\S", raw)
    if not m:
        return None
    s = m.group(1).decode()
    return "\t" if "\t" in s else len(s)


def backup_path(path, today=None):
    """<config>.<YYYY-MM-DD>.bak beside it, never one that exists."""
    stamp = (today or date.today()).isoformat()
    p = Path(path)
    base = p.with_name(f"{p.name}.{stamp}.bak")
    n, b = 1, base
    while b.exists():
        n += 1
        b = p.with_name(f"{p.name}.{stamp}-{n}.bak")
    return b


def _write(path, data, mode):
    """temp + replace, with the file's own mode (it holds a password)."""
    tmp = f"{path}.{os.getpid()}.rr-tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def apply(path, to, port, home, log=print, today=None, writer=None):
    """Make Pat's config fit backend `to`; returns the backup path (None when
    nothing needed changing). Raises PatEditError with nothing changed (an
    unreadable or odd config, a backup that did not copy), or with the backup
    put back (a write that did not read back as meant)."""
    raw, new, out, mark = edits_for(path, to, port, home)
    if not out:
        log(f"Pat's config {path} already fits {to} (nothing to change)")
        return None
    mode = os.stat(path).st_mode & 0o777
    bak = backup_path(path, today)
    try:
        shutil.copy2(path, bak)
        ok = bak.read_bytes() == raw
    except OSError as e:
        raise PatEditError(f"the backup {bak} could not be written ({type(e).__name__}); "
                           f"Pat's config was not changed") from None
    if not ok:
        raise PatEditError(f"the backup {bak} does not match Pat's config; Pat's config was not changed")
    text = json.dumps(new, indent=_indent(raw), ensure_ascii=False) + ("\n" if raw.endswith(b"\n") else "")
    try:
        (writer or _write)(path, text, mode)
    except OSError as e:
        raise PatEditError(f"Pat's config {path} could not be written ({type(e).__name__}); "
                           f"the original is in {bak}") from None
    try:
        back = json.loads(Path(path).read_bytes())
    except (OSError, ValueError):
        back = None
    if back != new:
        try:
            _write(path, raw, mode)
            restored = Path(path).read_bytes() == raw
        except OSError:
            restored = False
        raise PatEditError(f"Pat's config {path} did not read back as written; "
                           + (f"the original was put back (copy kept in {bak})" if restored else
                              f"PUT IT BACK BY HAND: cp {bak} {path}"))
    for e in out:
        log(f"Pat's config: {e['key']} {json.dumps(e['from'])} -> {json.dumps(e['to'])}")
    log(f"Pat's config backed up to {bak}")
    if mark is not None:
        mp = Path(home) / MARKER
        if mark.get("added"):
            mp.parent.mkdir(parents=True, exist_ok=True)
            tmp = mp.with_name(mp.name + ".tmp")
            tmp.write_text(json.dumps(mark))
            tmp.replace(mp)
        elif mp.exists():
            mp.replace(mp.with_name(mp.name + ".done"))       # moved aside, not removed
    return bak
