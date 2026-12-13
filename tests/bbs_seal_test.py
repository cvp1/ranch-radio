"""bbs_seal and bbs_core's sealed mailbox (pure; temp files, no node).

  - seal/open round-trips (empty, multi-byte, longer than one HMAC block);
    two seals of one text differ (fresh nonce)
  - open refuses: one flipped bit, another row's AD, another key, a cut or
    unprefixed value
  - load_key: missing without create says so; create writes 64 hex digits,
    mode 600, and the same key loads back; never overwrites; garbage and a
    short key refused
  - a sealed mailbox: S then L and R read as before; the file's bytes hold
    neither the subject nor the body
  - mail kept in clear before is sealed on the first keyed start, and the
    clear words are gone from the file (VACUUM, secure_delete)
  - no key for a sealed mailbox, a wrong key, or a reason given: mail
    OFFLINE; L/R/D/S say so, no notice goes, B and ? still answer; summary
    says why; a moved sealed value reads as "(can't be read)"
  - mailbox_key_id: None for no file or a clear mailbox, the id once sealed
  - keep_read_days: read mail pruned after that many days

    python3 tests/bbs_seal_test.py
"""
import base64
import os
import sqlite3
import stat
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import bbs_core as B  # noqa: E402
import bbs_seal as S  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


def refused(fn):
    try:
        fn()
    except S.SealError:
        return True
    return False


K1, K2 = bytes(range(32)), bytes(range(1, 33))
s1, s2 = S.Sealer(K1), S.Sealer(K2)
AD = b"mail|body|!0000beef|!0000cafe|1.5"

# --- the construction
for text in ("", "gate open", "é ✓ " * 40, "x" * 600):
    check(f"round trip ({len(text.encode())} bytes)", s1.open(s1.seal(text, AD), AD), text)
check("fresh nonce: two seals differ", s1.seal("same", AD) != s1.seal("same", AD), True)
v = s1.seal("east gate is open", AD)
raw = bytearray(base64.b64decode(v[3:]))
raw[20] ^= 1
check("one flipped bit refused", refused(lambda: s1.open("v1." + base64.b64encode(raw).decode(), AD)), True)
check("another row's AD refused", refused(lambda: s1.open(v, AD.replace(b"cafe", b"dead"))), True)
check("another key refused", refused(lambda: s2.open(v, AD)), True)
check("cut value refused", refused(lambda: s1.open(v[:12], AD)), True)
check("unprefixed refused", refused(lambda: s1.open("east gate", AD)), True)
check("key ids differ by key", s1.key_id != s2.key_id and len(s1.key_id) == 16, True)
check("a short key refused", refused(lambda: S.Sealer(b"short")), True)

# --- the key file
tmp = tempfile.mkdtemp()
kp = os.path.join(tmp, "keys", "bbs-mail.key")
check("missing, no create: refused", refused(lambda: S.load_key(kp)), True)
k = S.load_key(kp, create=True)
check("created: 32 bytes", len(k), 32)
check("created: mode 600", stat.S_IMODE(os.stat(kp).st_mode), 0o600)
check("created: 64 hex digits", len(open(kp).read().strip()), 64)
check("loads back the same", S.load_key(kp), k)
check("create never overwrites", S.load_key(kp, create=True), k)
check("not open to others", S.key_file_open_to_others(kp), False)
bad = os.path.join(tmp, "bad.key")
open(bad, "w").write("not hex at all")
check("garbage refused", refused(lambda: S.load_key(bad)), True)
open(bad, "w").write("ab" * 16)
check("short key refused", refused(lambda: S.load_key(bad)), True)

# --- a sealed mailbox
OP, BASE, RDG, ME = "!0000a11c", "!0000beef", "!0000cafe", "!0000b055"
NODES = [{"id": ME, "shortName": "BBS", "me": True}, {"id": OP, "shortName": "OPR"},
         {"id": BASE, "shortName": "BASE"}, {"id": RDG, "shortName": "RDG"}]
T0 = 1_800_000_000.0
db = os.path.join(tmp, "sealed.sqlite")
check("key id: no file yet", B.mailbox_key_id(db), None)
b = B.Bbs(db, {}, key=K1)
b.set_nodes(NODES)
b.handle(BASE, "S RDG Cattle / northbound on the wash road", T0)
check("L lists the subject", "Cattle" in b.handle(RDG, "L", T0 + 1)[0], True)
check("R reads the body", "northbound on the wash road" in b.handle(RDG, "R 1", T0 + 2)[0], True)
check("summary says sealed", b.summary()["mail"], "sealed")
b.close()
blob = open(db, "rb").read()
check("file holds neither subject nor body", (b"Cattle" in blob, b"northbound" in blob), (False, False))
check("key id once sealed", B.mailbox_key_id(db), s1.key_id)

# --- clear mail from before is sealed on the first keyed start
old = os.path.join(tmp, "old.sqlite")
c = B.Bbs(old, {})                     # no key, no reason: the pre-seal mailbox
c.set_nodes(NODES)
c.handle(BASE, "S RDG Hay / twenty bales at the feed store", T0)
c.close()
check("before: clear in the file", b"twenty bales" in open(old, "rb").read(), True)
check("key id: clear mailbox", B.mailbox_key_id(old), None)
c = B.Bbs(old, {}, key=K1)
c.set_nodes(NODES)
check("sealed on start: count", c.sealed_now, 1)
check("still reads", "twenty bales" in c.handle(RDG, "R 1", T0 + 5)[0], True)
c.close()
blob = open(old, "rb").read()
check("after: clear words gone from the file", (b"twenty bales" in blob, b"Hay" in blob), (False, False))

# --- offline
for label, kw in (("no key", {}), ("wrong key", {"key": K2}), ("a reason", {"key_why": "key file is missing"})):
    o = B.Bbs(db, {}, **kw)
    o.set_nodes(NODES)
    check(f"{label}: offline", bool(o.offline), True)
    check(f"{label}: L says offline", o.handle(RDG, "L", T0 + 10)[0], B.OFFLINE)
    check(f"{label}: S says offline", o.handle(BASE, "S RDG x / y", T0 + 11)[0], B.OFFLINE)
    check(f"{label}: no notice", o.notice_due(RDG, T0 + 12, force=True), None)
    check(f"{label}: B still answers", o.handle(RDG, "B", T0 + 13)[0], "No bulletins.")
    check(f"{label}: summary says why", o.summary()["mail"].startswith("offline: "), True)
    o.close()
check("offline: nothing was added", sqlite3.connect(db).execute("SELECT COUNT(*) FROM mail").fetchone()[0], 1)

con = sqlite3.connect(db)                  # a sealed body moved onto another row
con.execute("INSERT INTO mail (frm, to_id, subject, body, t, sealed) SELECT frm, ?, subject, body, t, 1 FROM mail",
            (BASE,))
con.commit()
con.close()
m = B.Bbs(db, {}, key=K1)
m.set_nodes(NODES)
check("moved value: can't be read", B.UNREADABLE in m.handle(BASE, "R 2", T0 + 20)[0], True)

# --- keep_read_days
r = B.Bbs(os.path.join(tmp, "keep.sqlite"), {"keep_read_days": 7}, key=K1)
r.set_nodes(NODES)
r.handle(BASE, "S RDG a / b", T0)
r.handle(RDG, "R 1", T0 + 60)
check("kept at 6 days", r.prune(T0 + 6 * 86400), 0)
check("pruned at 8 days", r.prune(T0 + 8 * 86400), 1)

print("all passed" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
