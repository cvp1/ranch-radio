"""bbs_seal's key and the BBS add-on's mailbox on Windows (2026-12-13, for
Mesh Station, whose state lives under %LOCALAPPDATA%). Runs natively on
Windows; elsewhere it turns bbs_seal.WINDOWS on and replaces os.geteuid and
os.fchmod with functions that record a call, and makes os.open of a
directory raise PermissionError as Windows does, so the Windows path is the
one taken and any POSIX-only call shows. Scratch HOME (and USERPROFILE).

  - a key made and loaded under the profile (an AppData\\Local\\MeshStation
    path): 64 hex digits, no temp file left, loads back the same; made with
    no directory fsync (Windows can't open a directory)
  - no os.geteuid call on the Windows path
  - create never replaces: a second create and store_key get the first key
  - a key path outside the profile refused, missing or present (fail
    closed, SealError naming the path and the profile); store_key too
  - a non-regular file (a directory) refused
  - the add-on's _private_db makes the mailbox without os.fchmod, refuses a
    directory and a mailbox outside the profile, and mailbox_state then reads it
  - POSIX only (WINDOWS off): a group-readable key is still refused, and
    the key is made mode 600

    python3 tests/bbs_seal_windows_test.py
"""
import os
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import bbs_core as B  # noqa: E402
import bbs_seal as S  # noqa: E402
from addons import bbs as bbs_mod  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


def why(fn):
    """The SealError's text, or None if FN didn't raise one."""
    try:
        fn()
    except S.SealError as e:
        return str(e)
    return None


NATIVE = os.name == "nt"
scratch = tempfile.mkdtemp()
home = os.path.join(scratch, "home")
outside = os.path.join(scratch, "elsewhere")
os.makedirs(home)
os.makedirs(outside)
os.environ["HOME"] = os.environ["USERPROFILE"] = home     # expanduser("~"): HOME on POSIX, USERPROFILE on Windows

calls = []
saved = {n: getattr(os, n) for n in ("geteuid", "fchmod") if hasattr(os, n)}


def recorder(name):
    def f(*a, **k):
        calls.append(name)
        raise AssertionError(f"os.{name} called on the Windows path")
    return f


real_open = os.open


def windows_open(path, flags, *a, **k):
    if os.path.isdir(path):                 # as Windows answers os.open on a directory
        calls.append("open(directory)")
        raise PermissionError(13, "Permission denied", path)
    return real_open(path, flags, *a, **k)


S.WINDOWS = True
os.geteuid, os.fchmod = recorder("geteuid"), recorder("fchmod")
if not NATIVE:
    os.open = windows_open
try:
    # --- a key under the profile
    kd = os.path.join(home, "AppData", "Local", "MeshStation")
    kp = os.path.join(kd, "bbs-mail.key")
    k, made = S.load_key(kp, create=True)
    check("made under the profile: 32 bytes, made here", (len(k), made), (32, True))
    check("... 64 hex digits", len(open(kp, "rb").read().strip()), 64)
    check("... no temp file left", sorted(os.listdir(kd)), ["bbs-mail.key"])
    check("loads back the same, not made", S.load_key(kp), (k, False))
    check("create never replaces", S.load_key(kp, create=True), (k, False))
    check("store_key never replaces", S.store_key(kp, bytes(range(32))), (k, False))
    check("a ~ path under the profile loads", S.load_key("~/AppData/Local/MeshStation/bbs-mail.key"), (k, False))

    # --- outside the profile: fail closed
    out = os.path.join(outside, "bbs-mail.key")
    e = why(lambda: S.load_key(out, create=True)) or ""
    check("outside the profile, create: refused, names the path and the profile",
          (out in e, "under the user's profile" in e), (True, True))
    check("... and nothing made there", os.listdir(outside), [])
    check("outside the profile, store_key: refused", why(lambda: S.store_key(out, bytes(32))) is not None, True)
    open(out, "w").write("ab" * 32)
    check("outside the profile, present: refused", why(lambda: S.load_key(out)) is not None, True)
    sneaky = os.path.join(home, "..", "elsewhere", "bbs-mail.key")
    check("outside by way of ..: refused", why(lambda: S.load_key(sneaky)) is not None, True)

    check("... with no os.geteuid call nor directory open (fsync)", calls, [])

    # --- not a regular file
    d = os.path.join(kd, "a-directory.key")
    os.makedirs(d)
    check("a directory: refused", why(lambda: S.load_key(d)) is not None, True)
    calls.clear()                           # that open of a directory was the test's own

    # --- the add-on's mailbox
    db = os.path.join(kd, "bbs.sqlite")
    addon = bbs_mod.Bbs(None, {"port": "usb:BBSNODE", "db": db, "key": kp})
    addon._private_db()
    check("_private_db makes the mailbox, a regular file", stat.S_ISREG(os.stat(db).st_mode), True)
    check("... and mailbox_state reads it", B.mailbox_state(db)[0], "clear")
    check("... with no os.fchmod call", calls, [])
    os.makedirs(os.path.join(kd, "dir.sqlite"))
    bad = bbs_mod.Bbs(None, {"port": "usb:BBSNODE", "db": os.path.join(kd, "dir.sqlite"), "key": kp})
    try:
        bad._private_db()
        refused = False
    except RuntimeError:
        refused = True
    check("_private_db refuses a directory", refused, True)
    far = bbs_mod.Bbs(None, {"port": "usb:BBSNODE", "db": os.path.join(outside, "bbs.sqlite"), "key": kp})
    try:
        far._private_db()
        why_far = None
    except RuntimeError as e:
        why_far = str(e)
    check("_private_db refuses a mailbox outside the profile (fail closed)",
          ("under the user's profile" in (why_far or ""), os.path.exists(os.path.join(outside, "bbs.sqlite"))),
          (True, False))
    calls.clear()

    check("no os.geteuid, os.fchmod or directory open on the Windows path", calls, [])
finally:
    S.WINDOWS = NATIVE
    os.open = real_open
    for n in ("geteuid", "fchmod"):
        if n in saved:
            setattr(os, n, saved[n])
        else:
            delattr(os, n)

# --- POSIX: the old checks still bite
if not NATIVE:
    pk = os.path.join(scratch, "posix", "bbs-mail.key")       # outside the profile: POSIX doesn't ask
    k2, made2 = S.load_key(pk, create=True)
    check("POSIX: made outside HOME, mode 600", (made2, stat.S_IMODE(os.stat(pk).st_mode)), (True, 0o600))
    os.chmod(pk, 0o640)
    check("POSIX: a group-readable key refused", "read by others" in (why(lambda: S.load_key(pk)) or ""), True)
    os.chmod(pk, 0o600)
    check("POSIX: mode 600 loads", S.load_key(pk), (k2, False))

print("FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
