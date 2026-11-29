"""Pat's config, edited for a VARA backend switch (the Winlink page's VARA HF
modem toggle; plan winlink-mercury 8, follow-up "Pat's two edits").

Two keys only, and nothing else in the file is touched or ever shown (it
holds the Winlink password):

  varahf.addr     localhost:<the backend's control port>
  service_codes   MERCURY added when the target is Mercury HF (Mercury RMS
                  channels carry it); PUBLIC and the rest stay. Going back to
                  xara removes MERCURY only when this tool added it: a marker
                  file says so, written BEFORE Pat's file is replaced, so a
                  run that dies between the two still owns what it added.

Refused, with nothing written: a config that can't be read, is not an
object, has a duplicate key anywhere, or has two spellings of a field Pat
reads case-blind ("addr" and "Addr": Go's decoder takes the last, so an edit
of the first would verify and not take effect); a varahf block or
service_codes of an unexpected shape; and a proposed config that the real
vara_refusal would still refuse (another field to fix by hand first).

A symlinked config is resolved and its TARGET is edited (the link stays a
link); the backup goes beside the target.

The write: a dated copy beside the file first (never overwritten, never
removed), checked equal and logged before anything else; then a fresh
exclusive temp file with the file's own mode and indent, ATOMICALLY SWAPPED
with the live one (the live path is never absent: see _write), and what the
swap displaced must be the bytes this read (an operator's save in between
wins: swapped back, nothing is written, the would-be file is kept as
<backup>.unapplied). Then a re-read: it must parse to
exactly what was meant AND pass vara_refusal; otherwise the original is put
back (unless someone else wrote meanwhile: then it is left, and said).
Stdlib only.
"""

import hashlib
import json
import os
import re
import shutil
from datetime import date
from pathlib import Path

MARKER = ".local/state/radio-remote/pat-mercury-code.json"   # {"added", "created", "path"}
# Fields Pat matches case-blind that this tool or vara_refusal reads.
TOP_FIELDS = ("varahf", "service_codes", "hamlib_rigs", "listen", "schedule", "ax25", "agwpe", "locator")
VARA_FIELDS = ("addr", "rig", "ptt_ctrl")


class PatEditError(Exception):
    """Why Pat's config was not (or must not be) changed."""


class Conflict(PatEditError):
    """Someone else wrote Pat's config while it was being edited."""


class _Duplicate(Exception):
    pass


def sha(b):
    return hashlib.sha256(b).hexdigest()


def _no_dupes(pairs):
    seen = set()
    for k, _ in pairs:
        if k in seen:
            raise _Duplicate(k)
        seen.add(k)
    return dict(pairs)


def _aliases(d, names, where, path):
    if not isinstance(d, dict):
        return
    for n in names:
        ks = [k for k in d if isinstance(k, str) and k.lower() == n]
        if len(ks) > 1:
            raise PatEditError(f"{where}{n} is spelled more than one way in {path} ({len(ks)} keys; Pat would read "
                               f"the last): keep one, by hand")


def _find(d, name):
    """The one key Pat would match for field `name` (case-blind), or None."""
    return next((k for k in d if isinstance(k, str) and k.lower() == name), None)


def target(path):
    """The file a write must replace: a symlink's target (the link stays)."""
    return os.path.realpath(os.path.expanduser(str(path)))


def _load(path):
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        raise PatEditError(f"Pat's config file {path} does not exist") from None
    except OSError as e:
        raise PatEditError(f"Pat's config file {path} can't be read ({type(e).__name__})") from None
    try:
        cfg = json.loads(raw, object_pairs_hook=_no_dupes)
    except _Duplicate:
        raise PatEditError(f"Pat's config file {path} has a key twice in one object; keep one, by hand") from None
    except ValueError as e:
        raise PatEditError(f"Pat's config file {path} can't be read ({type(e).__name__})") from None
    if not isinstance(cfg, dict):
        raise PatEditError(f"Pat's config file {path} is not a JSON object")
    _aliases(cfg, TOP_FIELDS, "", path)
    vk = _find(cfg, "varahf")
    if vk is not None:
        _aliases(cfg[vk], VARA_FIELDS, "varahf.", path)
    rk = _find(cfg, "hamlib_rigs")
    if rk is not None and isinstance(cfg[rk], dict):
        for name, rig in cfg[rk].items():
            _aliases(rig, ("address",), f"hamlib_rigs.{name}.", path)
    # The nested fields Pat's preflight reads (pat_config.preflight): an
    # "every": 0 checked while Pat applies a later "Every": 60 is a beacon.
    ak = _find(cfg, "ax25")
    if ak is not None and isinstance(cfg[ak], dict):
        _aliases(cfg[ak], ("beacon",), "ax25.", path)
        bk = _find(cfg[ak], "beacon")
        if bk is not None:
            _aliases(cfg[ak][bk], ("every",), "ax25.beacon.", path)
    gk = _find(cfg, "agwpe")
    if gk is not None:
        _aliases(cfg[gk], ("addr",), "agwpe.", path)
    return raw, cfg


def _marker(home):
    p = Path(home) / MARKER
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def owns_mercury(home, path, raw):
    """Did this tool add the MERCURY in Pat's config at path (bytes raw)?
    Owned once a write was confirmed; an intent left by a run that died is
    owned only if the file is still exactly what that run meant to write.
    Anything else can't be established: the code is the operator's."""
    m = _marker(home)
    if not m or not m.get("added") or m.get("path") != path:
        return False
    if m.get("state") == "owned":
        return True         # an untagged (older-format) marker is unconfirmed: below
    return m.get("new_sha") == sha(raw)


def proposed_refusal(path, cfg, to, port, lane):
    """Why Pat would still refuse VARA HF on `to` with config cfg (None: it
    would not): the station's own check (pat_config.vara_refusal), plus
    MERCURY in service_codes for Mercury HF."""
    import pat_config
    f = pat_config.fields_of(cfg)
    why = pat_config.vara_refusal(path, int(port), lane, fields=f, backend=to)
    if why is None and to == "mercury":
        why = pat_config.mercury_service_codes_refusal(f, path)
    return why


def edits_for(path, to, port, home, lane=None):
    """(raw bytes, the new config, [{"key", "from", "to"}], marker, still)
    for backend `to` on control port `port`; still: why Pat would refuse
    even after the edit (not checked when lane is None). Raises
    PatEditError for a config this must not guess at. Never returns another
    value from the file. An empty list: nothing to change."""
    path = target(path)
    raw, _ = _load(path)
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
        mark = {"added": True, "created": created, "path": path}
    elif to == "xara" and has:
        m = _marker(home)
        if owns_mercury(home, path, raw):
            kept = [c for c in codes if c.upper() != "MERCURY"]
            if m.get("created") and kept == ["PUBLIC"]:
                del new[ck]                                   # as it was: unset
                out.append({"key": "service_codes", "from": codes, "to": None})
            else:
                new[ck] = kept
                out.append({"key": "service_codes", "from": codes, "to": kept})
            mark = {"added": False}
    still = proposed_refusal(path, new, to, port, lane) if lane is not None else None
    return raw, new, out, mark, still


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


_before_replace = None          # test seams (tests/vara_switch_test.py): between the last compare and the swap,
_after_swap = None              # and right after it (a process dying there)


def _libc():
    import ctypes
    import ctypes.util
    return ctypes.CDLL(ctypes.util.find_library("c") or None, use_errno=True)


def _swap_syscall(a, b):
    """Atomically exchange the names a and b (both must exist): True when
    done, False when this OS or filesystem can't (then the caller falls
    back). macOS renamex_np(RENAME_SWAP); Linux renameat2(RENAME_EXCHANGE)."""
    import ctypes
    import errno
    import sys
    try:
        libc = _libc()
        if sys.platform == "darwin":
            fn = libc.renamex_np
            fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
            rc = fn(os.fsencode(a), os.fsencode(b), 0x2)                    # RENAME_SWAP
        elif sys.platform.startswith("linux"):
            fn = libc.renameat2
            fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rc = fn(-100, os.fsencode(a), -100, os.fsencode(b), 0x2)         # AT_FDCWD, RENAME_EXCHANGE
        else:
            return False
    except (AttributeError, OSError):
        return False                                    # no such call in this libc
    if rc == 0:
        return True
    e = ctypes.get_errno()
    if e in (errno.ENOTSUP, errno.EINVAL, errno.ENOSYS, getattr(errno, "EOPNOTSUPP", errno.ENOTSUP)):
        return False
    raise OSError(e, os.strerror(e), a)


_swap = _swap_syscall           # a test forces the fallback by replacing this


def _temp(path, kind, mode):
    """A fresh file beside path, created exclusively under a random name
    (never a pid-reused name opened with O_TRUNC: a leftover from a crash
    is never reused or overwritten). Returns (fd, name)."""
    import tempfile
    p = Path(path)
    fd, name = tempfile.mkstemp(dir=str(p.parent), prefix=f"{p.name}.rr-{kind}-", suffix=".tmp")
    os.fchmod(fd, mode)
    return fd, name


def _keep(src, want):
    """Give src a kept name: want, or want-2, -3 ... (never one that exists)."""
    n, dest = 1, want
    while True:
        try:
            os.link(src, dest)
            break
        except FileExistsError:
            n += 1
            dest = f"{want}-{n}"
    os.unlink(src)                     # the temp name; the bytes live on at dest
    return dest


def _write(path, data, mode, expect=None, aside=None, note=None):
    """Publish data at path with the file's own mode (it holds a password).

    The live path is never absent: Pat v1.0 writes its defaults over a
    missing config at start or SIGHUP. With expect (the bytes we compared):
    after a last compare, the new file is ATOMICALLY SWAPPED with the live
    one, so the temp name then holds exactly what was displaced. If that is
    not expect (a save that landed after the compare), it is swapped back:
    the operator's bytes are live again, ours are kept aside, and Conflict
    is raised. A process that dies at any point leaves a complete config at
    path, old or new.

    Where the swap can't be had (no renamex_np / renameat2, or the
    filesystem refuses): a final compare, then os.replace. The race left is
    a save landing between that compare and the replace, microseconds wide;
    it would be lost (said here because it can't be closed without the swap)."""
    fd, tmp = _temp(path, "edit", mode)
    if note:
        note(f"Pat's config: temp file {tmp}")
    with os.fdopen(fd, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
        f.flush()
        os.fsync(f.fileno())
    kept_name = aside or f"{path}.unapplied"

    def live():
        try:
            return Path(path).read_bytes()
        except OSError:
            return None
    if expect is not None and live() != expect:
        kept = _keep(tmp, kept_name)
        raise Conflict(f"Pat's config {path} changed while it was being edited; nothing was written "
                       f"(the edit is kept in {kept})")
    if _before_replace:
        _before_replace(path)
    if expect is None:
        os.replace(tmp, path)
        return
    if not _swap(tmp, path):
        # Fallback (see the docstring): one more compare, then the replace.
        if live() != expect:
            kept = _keep(tmp, kept_name)
            raise Conflict(f"Pat's config {path} was saved by someone else during the edit; their version stays "
                           f"live, nothing was written (the edit is kept in {kept})")
        os.replace(tmp, path)
        return
    if _after_swap:
        _after_swap(path)
    if Path(tmp).read_bytes() != expect:            # what we displaced is not what we compared
        if not _swap(tmp, path):
            raise OSError("the swap back failed")
        kept = _keep(tmp, kept_name)
        raise Conflict(f"Pat's config {path} was saved by someone else during the edit; their version stays "
                       f"live, nothing was written (the edit is kept in {kept})")
    os.unlink(tmp)          # the displaced file: the bytes we compared, which the dated backup holds


def _set_marker(home, mark):
    mp = Path(home) / MARKER
    if mark.get("added"):
        mp.parent.mkdir(parents=True, exist_ok=True)
        tmp = mp.with_name(mp.name + ".tmp")
        tmp.write_text(json.dumps(mark))
        tmp.replace(mp)
    elif mp.exists():
        mp.replace(mp.with_name(mp.name + ".done"))       # moved aside, not removed


def apply(path, to, port, home, lane, log=print, today=None, writer=None, expect_sha=None, expect_target=None):
    """Make Pat's config fit backend `to`; returns the backup path (None when
    nothing needed changing). expect_sha: the bytes the switch was approved
    on (changed -> refused). Raises PatEditError with nothing changed, or
    with the original put back (a write that did not read back as meant)."""
    given, path = path, target(path)
    if expect_target is not None and path != expect_target:
        raise PatEditError(f"Pat's config {given} now resolves to {path}, not the approved {expect_target}; "
                           f"nothing was written. Plan the switch again")
    raw, new, out, mark, still = edits_for(path, to, port, home, lane)
    if expect_sha is not None and sha(raw) != expect_sha:
        raise PatEditError(f"Pat's config {path} changed since the switch was approved; nothing was written. "
                           f"Plan the switch again")
    if still:
        raise PatEditError(f"Pat's config would still be refused after the edit ({still}); nothing was written")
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
    old_mark = _marker(home)
    adding = bool(mark and mark.get("added"))
    if adding:
        # Intent first, with what will be written: a run that dies after the
        # replace still owns MERCURY (the file is those bytes); one that dies
        # before it owns nothing (owns_mercury).
        _set_marker(home, {**mark, "state": "intent", "new_sha": sha(text.encode())})

    def undo_marker():
        if adding:
            _set_marker(home, old_mark or {"added": False})
    try:
        if target(given) != path:
            raise PatEditError(f"Pat's config {given} was re-pointed during the edit; nothing was written")
        log(f"Pat's config: backup {bak} (written and checked); now writing {path}")
        (writer or _write)(path, text, mode, expect=raw, aside=f"{bak}.unapplied", note=log)
    except PatEditError:
        undo_marker()
        raise
    except OSError as e:
        undo_marker()
        raise PatEditError(f"Pat's config {path} could not be written ({type(e).__name__}); "
                           f"the original is in {bak}") from None
    try:
        now = Path(path).read_bytes()
    except OSError:
        now = None
    try:
        back = json.loads(now) if now is not None else None
    except ValueError:
        back = None
    if back != new:
        why = "it did not read back as written"
    else:
        w = proposed_refusal(path, back, to, port, lane)
        why = f"Pat would still refuse it ({w})" if w else None
    if why:
        undo_marker()
        if back is not None and now != text.encode():
            raise PatEditError(f"Pat's config {path}: {why}, and someone else has written it since; left as it "
                               f"is (the original is in {bak})")
        try:
            _write(path, raw, mode, expect=now, aside=f"{bak}.unrestored", note=log)
        except Conflict as e:
            raise PatEditError(f"Pat's config {path}: {why}; someone else saved it meanwhile, so their version "
                               f"stays ({e})") from None
        except OSError:
            raise PatEditError(f"Pat's config {path}: {why}; the original could not be put back. "
                               f"PUT IT BACK BY HAND: cp {bak} {path}") from None
        # _write returned: the original was published. Bytes that differ now are
        # a save that landed after it, never ours: say so, and never advise a cp
        # of the backup over them (panel toggle r5: codex, reproduced 2026-11-29).
        try:
            restored = Path(path).read_bytes() == raw
        except OSError:
            restored = False
        raise PatEditError(f"Pat's config {path}: {why}; "
                           + (f"the original was put back (copy kept in {bak})" if restored else
                              f"the original was put back, then someone else saved it; their version stays "
                              f"(the original is in {bak})"))
    for e in out:
        log(f"Pat's config: {e['key']} {json.dumps(e['from'])} -> {json.dumps(e['to'])}")
    log(f"Pat's config backed up to {bak}")
    if adding:
        _set_marker(home, {**mark, "state": "owned"})
    elif mark is not None:
        _set_marker(home, mark)
    return bak
