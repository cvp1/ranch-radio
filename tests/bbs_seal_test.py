"""bbs_seal and bbs_core's sealed mailbox (pure; temp files, no node). The
cases marked (review N) are the 2026-12-13 independent review's findings.

  - seal/open round-trips (empty, multi-byte, longer than one HMAC block);
    two seals of one text differ (fresh nonce); lengths within one PAD
    bucket store the same size
  - open refuses: one flipped bit, another row's AD, another key, a cut,
    unprefixed or non-canonical base64 value (review 12)
  - load_key: missing without create says so; create writes 64 hex digits,
    mode 600, no temp file left, the same key loads back; never overwrites;
    garbage, a short key, a key readable by others refused (review 11)
  - a sealed mailbox: S, L, R as before; the file holds no subject or body
  - an int or -0.0 time seals and reads back (review 7)
  - two mails with one sender, recipient and time: bodies swapped between
    rows don't open (review 6)
  - a mail that fails its check is not marked read (review 8)
  - S with a newline after WHO: the event carries no words (review 9)
  - the previous schema with deleted mail and no live rows: no clear words
    left after sealing (review 1); a sealing interrupted before its VACUUM
    finishes on the next start; a WAL mailbox leaves WAL, no -wal file,
    no clear words (review 2)
  - a clear row in a sealed mailbox is never read as mail nor resealed
    (review 3); clear mail with a key that isn't new: offline, not sealed
  - mailbox_state: absent, clear, sealed (its id), unknown for a file that
    isn't a mailbox (review 4)
  - no key, a wrong key, or a reason given: mail OFFLINE; L/R/D/S say so,
    no notice, B still answers, summary says why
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


def has(path, *words):
    blob = b""
    for p in (path, path + "-wal", path + "-journal"):
        if os.path.exists(p):
            blob += open(p, "rb").read()
    return any(w.encode() in blob for w in words)


K1, K2 = bytes(range(32)), bytes(range(1, 33))
s1, s2 = S.Sealer(K1), S.Sealer(K2)
AD = b"mail|m|1|body|!0000beef|!0000cafe|1.5|0"

# --- the construction
for text in ("", "gate open", "é ✓ " * 40, "x" * 600):
    check(f"round trip ({len(text.encode())} bytes)", s1.open(s1.seal(text, AD), AD), text)
check("fresh nonce: two seals differ", s1.seal("same", AD) != s1.seal("same", AD), True)
check("padded: 3 and 20 bytes store the same size", len(s1.seal("abc", AD)) == len(s1.seal("a" * 20, AD)), True)
v = s1.seal("east gate is open", AD)
raw = bytearray(base64.b64decode(v[3:]))
raw[20] ^= 1
check("one flipped bit refused", refused(lambda: s1.open("v1." + base64.b64encode(raw).decode(), AD)), True)
check("another row's AD refused", refused(lambda: s1.open(v, AD.replace(b"|1|", b"|2|"))), True)
check("another key refused", refused(lambda: s2.open(v, AD)), True)
check("cut value refused", refused(lambda: s1.open(v[:12], AD)), True)
check("unprefixed refused", refused(lambda: s1.open("east gate", AD)), True)
odd = s1.seal("ab", AD)                     # re-spell the last base64 char's unused bits (review 12)
body = odd[3:].rstrip("=")
pad = odd[3 + len(body):]
if pad:
    alt = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    last = alt[alt.index(body[-1]) ^ 1]
    check("non-canonical base64 refused", refused(lambda: s1.open("v1." + body[:-1] + last + pad, AD)), True)
check("key ids differ by key", s1.key_id != s2.key_id and len(s1.key_id) == 16, True)
check("a short key refused", refused(lambda: S.Sealer(b"short")), True)

# --- the key file
tmp = tempfile.mkdtemp()
kd = os.path.join(tmp, "keys")
kp = os.path.join(kd, "bbs-mail.key")
check("missing, no create: refused", refused(lambda: S.load_key(kp)), True)
k, made = S.load_key(kp, create=True)
check("created: 32 bytes, made here", (len(k), made), (32, True))
check("created: mode 600", stat.S_IMODE(os.stat(kp).st_mode), 0o600)
check("created: 64 hex digits", len(open(kp).read().strip()), 64)
check("created: no temp file left", sorted(os.listdir(kd)), ["bbs-mail.key"])
check("loads back the same, not made", S.load_key(kp), (k, False))
check("create never overwrites", S.load_key(kp, create=True), (k, False))
os.chmod(kp, 0o644)
check("readable by others: refused", refused(lambda: S.load_key(kp)), True)
os.chmod(kp, 0o600)
bad = os.path.join(tmp, "bad.key")
open(bad, "w").write("not hex at all")
os.chmod(bad, 0o600)
check("garbage refused", refused(lambda: S.load_key(bad)), True)
open(bad, "w").write("ab" * 16)
check("short key refused", refused(lambda: S.load_key(bad)), True)
kp2 = os.path.join(tmp, "keys3", "k.key")                           # review 2.3: a failed write publishes nothing
real_fsync = S.os.fsync
S.os.fsync = lambda fd: (_ for _ in ()).throw(OSError("disk full"))
check("a failed write: refused", refused(lambda: S.load_key(kp2, create=True)), True)
S.os.fsync = real_fsync
check("... and no key, no temp file", os.listdir(os.path.dirname(kp2)), [])
check("an oversized stored value refused", refused(lambda: s1.open("v1." + "A" * 10000, AD)), True)

# --- a sealed mailbox
OP, BASE, RDG, ME = "!0000a11c", "!0000beef", "!0000cafe", "!0000b055"
NODES = [{"id": ME, "shortName": "BBS", "me": True}, {"id": OP, "shortName": "OPR"},
         {"id": BASE, "shortName": "BASE"}, {"id": RDG, "shortName": "RDG"}]
T0 = 1_800_000_000.0
db = os.path.join(tmp, "sealed.sqlite")
check("state: no file", B.mailbox_state(db), ("absent", None))
b = B.Bbs(db, {}, key=K1)
b.set_nodes(NODES)
b.handle(BASE, "S RDG Cattle / northbound on the wash road", T0)
check("L lists the subject", "Cattle" in b.handle(RDG, "L", T0 + 1)[0], True)
check("R reads the body", "northbound on the wash road" in b.handle(RDG, "R 1", T0 + 2)[0], True)
check("summary says sealed", b.summary()["mail"], "sealed")
b.handle(BASE, "S RDG Int / int time", 1_800_000_100)                     # review 7
check("an int time reads back", "int time" in b.handle(RDG, "R 2", T0 + 3)[0], True)
b.handle(BASE, "S RDG Zero / signed zero", -0.0)
check("-0.0 reads back", "signed zero" in b.handle(RDG, "R 3", T0 + 4)[0], True)
b.handle(BASE, "S RDG One / first body", T0 + 50)                         # review 6: same sender, recipient, time
b.handle(BASE, "S RDG Two / second body", T0 + 50)
r4, r5 = b.db.execute("SELECT body FROM mail WHERE id IN (4, 5) ORDER BY id").fetchall()
b.db.execute("UPDATE mail SET body = ? WHERE id = 4", r5)
b.db.execute("UPDATE mail SET body = ? WHERE id = 5", r4)
b.db.commit()
check("swapped between twin rows: won't open", "can't be read" in b.handle(RDG, "R 4", T0 + 60)[0], True)
check("... and not marked read (review 8)",
      b.db.execute("SELECT read_t FROM mail WHERE id = 4").fetchone()[0], None)
ev = b.handle(BASE, "S RDG\nPrivateSubj / words", T0 + 70)[1]          # review 9
check("newline after WHO: no words in the event", ("PrivateSubj" in ev, "words" in ev), (False, False))
b.db.execute("INSERT INTO mail (frm, to_id, subject, body, t, sealed) VALUES (?, ?, 'FORGED', 'injected', ?, 0)",
             (BASE, RDG, T0))                                             # review 3
b.db.commit()
fid = b.db.execute("SELECT MAX(id) FROM mail").fetchone()[0]
check("a clear row in a sealed mailbox isn't read as mail", "injected" in b.handle(RDG, f"R {fid}", T0 + 80)[0], False)
b.close()
b = B.Bbs(db, {}, key=K1)
check("... nor resealed on the next start", (b.clear_refused, b.sealed_now), (1, 0))
b.db.execute("DELETE FROM mail WHERE sealed = 0")
b.db.commit()
b.close()
check("file holds no subject or body", has(db, "Cattle", "northbound"), False)
check("state: sealed, with its key id", B.mailbox_state(db), ("sealed", s1.key_id))

# --- sealing a mailbox kept in clear (the previous schema, made by hand)
LEGACY = """CREATE TABLE mail (id INTEGER PRIMARY KEY, frm TEXT NOT NULL, to_id TEXT NOT NULL,
    subject TEXT NOT NULL, body TEXT NOT NULL, t REAL NOT NULL, read_t REAL, urgent INTEGER NOT NULL DEFAULT 0);
CREATE TABLE bulletins (id INTEGER PRIMARY KEY, board TEXT NOT NULL, frm TEXT NOT NULL, text TEXT NOT NULL,
    t REAL NOT NULL);
CREATE TABLE notices (node TEXT PRIMARY KEY, acked_t REAL, acked_max_id INTEGER NOT NULL DEFAULT 0, tried_t REAL);"""


def legacy(name, rows, deleted=(), wal=False):
    p = os.path.join(tmp, name)
    con = sqlite3.connect(p)
    con.execute("PRAGMA secure_delete = OFF")        # as the old code left it, whatever this build's default
    if wal:
        con.execute("PRAGMA journal_mode = WAL")
    con.executescript(LEGACY)
    for subj, body in list(rows) + list(deleted):
        con.execute("INSERT INTO mail (frm, to_id, subject, body, t) VALUES (?, ?, ?, ?, ?)",
                    (BASE, RDG, subj, body, T0))
    con.commit()
    for subj, _ in deleted:
        con.execute("DELETE FROM mail WHERE subject = ?", (subj,))
    con.commit()
    con.close()
    return p


p = legacy("deleted-only.sqlite", [], deleted=[("Gone", "deleted words linger")])     # review 1
check("previous schema: deleted words are in the file", has(p, "deleted words linger"), True)
check("state: clear", B.mailbox_state(p), ("clear", None))
c = B.Bbs(p, {}, key=K1, seal_clear=True)
c.close()
check("sealed with no live rows: deleted words gone", has(p, "deleted words linger"), False)

p = legacy("live.sqlite", [("Hay", "twenty bales at the feed store")])
c = B.Bbs(p, {}, key=K1, seal_clear=True)
c.set_nodes(NODES)
check("sealed on start: count", c.sealed_now, 1)
check("still reads", "twenty bales" in c.handle(RDG, "R 1", T0 + 5)[0], True)
c.close()
check("clear words gone from the file", has(p, "twenty bales", "Hay"), False)

p = legacy("crash.sqlite", [("Hay", "x")])                                # a crash before VACUUM finished
c = B.Bbs(p, {}, key=K1, seal_clear=True)
c.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('seal_state', 'vacuum_pending')")
c.db.commit()
c.close()
con = sqlite3.connect(p)                     # clear words left in free pages, secure_delete off
con.execute("PRAGMA secure_delete = OFF")
con.execute("INSERT INTO bulletins (board, frm, text, t) VALUES ('x', 'x', 'left behind by the crash', 0)")
con.commit()
con.execute("DELETE FROM bulletins")
con.commit()
con.close()
check("interrupted: words still in the file", has(p, "left behind by the crash"), True)
c = B.Bbs(p, {}, key=K1)
check("next start finishes the VACUUM", (has(p, "left behind by the crash"),
      c.db.execute("SELECT v FROM meta WHERE k = 'seal_state'").fetchone()[0]), (False, "done"))
c.close()

p = legacy("wal.sqlite", [("Wal", "wal words")], wal=True)                # review 2
c = B.Bbs(p, {}, key=K1, seal_clear=True)
check("WAL mailbox: back to DELETE journaling", c.db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
c.close()
check("WAL mailbox: no -wal file, no clear words", (os.path.exists(p + "-wal"), has(p, "wal words")), (False, False))

p = legacy("swapped.sqlite", [("Swap", "kept in clear")])
c = B.Bbs(p, {}, key=K1, seal_clear=False)
check("clear mail, key not new: offline, not sealed", (bool(c.offline), c.sealed_now), (True, 0))
c.close()

p = legacy("odd-state.sqlite", [("Odd", "unauthenticated words")])       # review 2.1: sealed = 2 isn't "sealed"
con = sqlite3.connect(p)
con.execute("ALTER TABLE mail ADD COLUMN sealed INTEGER NOT NULL DEFAULT 0")
con.execute("UPDATE mail SET sealed = 2")
con.commit()
con.close()
c = B.Bbs(p, {}, key=K1)
check("sealed = 2, key not new: offline, not adopted", (bool(c.offline), c.sealed_now), (True, 0))
c.close()

p = legacy("old-build.sqlite", [])                                        # review 2.2: ccb189d's format
c = B.Bbs(p, {}, key=K1, seal_clear=True)
c.db.execute("DELETE FROM meta WHERE k = 'mailbox'")
c.db.commit()
c.close()
c = B.Bbs(p, {}, key=K1)
check("sealed by the older test build: offline, says so", "older test build" in (c.offline or ""), True)
c.close()

p = legacy("trigger.sqlite", [])
con = sqlite3.connect(p)
con.execute("CREATE TRIGGER t AFTER INSERT ON mail BEGIN SELECT 1; END")
con.commit()
con.close()
check("a trigger: state unknown", B.mailbox_state(p)[0], "unknown")
c = B.Bbs(p, {}, key=K1, seal_clear=True)
check("a trigger: offline", bool(c.offline), True)
c.close()

other = os.path.join(tmp, "other.sqlite")
sqlite3.connect(other).execute("CREATE TABLE photos (id INTEGER)").connection.commit()
check("someone else's database: state unknown", B.mailbox_state(other)[0], "unknown")

f = B.Bbs(os.path.join(tmp, "rollback.sqlite"), {}, key=K1)               # review 2: a failed send leaves nothing
f.set_nodes(NODES)
real_seal = f.sealer.seal
f.sealer.seal = lambda *a: (_ for _ in ()).throw(S.SealError("boom"))
try:
    f.handle(BASE, "S RDG a / b", T0)
except S.SealError:
    pass
f.sealer.seal = real_seal
f.post("station", "general", "an unrelated commit", T0)
check("a failed send: no half-made mail kept", f.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0], 0)
f.db.execute("INSERT INTO mail (frm, to_id, subject, body, t, urgent, sealed) VALUES (?, ?, 'x', 'y', ?, 1, 1)",
             (BASE, RDG, T0))
f.db.commit()
check("a forged urgent row: no notice", f.notice_due(RDG, T0 + 1, force=True), None)
f.close()

junk = os.path.join(tmp, "junk.sqlite")                                  # review 4
open(junk, "wb").write(b"this is not a database at all, not even close" * 20)
check("state: unknown for a file that isn't a mailbox", B.mailbox_state(junk)[0], "unknown")

# --- offline
for label, kw in (("no key", {}), ("wrong key", {"key": K2}), ("a reason", {"key_why": "key file is missing"})):
    o = B.Bbs(db, {}, **kw)
    o.set_nodes(NODES)
    check(f"{label}: offline", bool(o.offline), True)
    check(f"{label}: L says offline", o.handle(RDG, "L", T0 + 100)[0], B.OFFLINE)
    check(f"{label}: S says offline", o.handle(BASE, "S RDG x / y", T0 + 101)[0], B.OFFLINE)
    check(f"{label}: no notice", o.notice_due(RDG, T0 + 102, force=True), None)
    check(f"{label}: B still answers", o.handle(RDG, "B", T0 + 103)[0], "No bulletins.")
    check(f"{label}: summary says why", o.summary()["mail"].startswith("offline: "), True)
    o.close()

# --- keep_read_days
r = B.Bbs(os.path.join(tmp, "keep.sqlite"), {"keep_read_days": 7}, key=K1)
r.set_nodes(NODES)
r.handle(BASE, "S RDG a / b", T0)
r.handle(RDG, "R 1", T0 + 60)
check("kept at 6 days", r.prune(T0 + 6 * 86400), 0)
check("pruned at 8 days", r.prune(T0 + 8 * 86400), 1)

print("all passed" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
