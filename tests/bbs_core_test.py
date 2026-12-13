"""bbs_core: the BBS's commands, mailbox, notices and upkeep (pure; a temp DB).

  - split_reply keeps line breaks, numbers parts, never passes PART_BYTES,
    cuts past REPLY_PARTS_MAX and says so; one that fits is left alone
  - ? lists the commands (P only for a sysop); I is the info text
  - S to a short name, an alias, a !id; ambiguous and unknown short names
    refused with why; no " / " is all body; too long refused; to itself refused
  - L lists newest first with * unread, R marks read, D deletes; another
    user's number reads as "no mail" (no probing)
  - members: a non-member can't L, can mail a sysop, not anyone else;
    S! and P are sysop-only
  - notices: due when heard with unread mail; not again until RETRY_S
    unless acked; acked -> quiet until newer mail or RENOTIFY_S; urgent
    goes on every hearing past RETRY_S until read; none to the BBS itself
  - the rate limit: one warning then quiet; a non-command gets "send ?"
    once per HELP_GAP_S
  - prune drops old read mail, very old unread, old bulletins
  - summary has counts and bulletins, never a mail's words
  - the DB survives a reopen

    python3 tests/bbs_core_test.py
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import bbs_core as B  # noqa: E402


def greeted(bbs, *nodes):
    """BBS with NODES already past their first message (the welcome has its own checks)."""
    for n in nodes or ("!0000a11c", "!0000beef", "!0000cafe", "!0000dead", "!0000d00d", "!0badf00d"):
        bbs._first_contact(n, 0.0)
    return bbs

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


OP, BASE, RDG, TRK, ME, OUT = "!0000a11c", "!0000beef", "!0000cafe", "!0000dead", "!0000b055", "!0badf00d"
NODES = [{"id": ME, "shortName": "BBS", "me": True}, {"id": OP, "shortName": "OPR"},
         {"id": BASE, "shortName": "BASE"}, {"id": RDG, "shortName": "RDG"},
         {"id": TRK, "shortName": "TWIN"}, {"id": "!0000d00d", "shortName": "TWIN"}]

# --- split_reply
check("short reply untouched", B.split_reply("hi"), ["hi"])
long = "\n".join(f"line {i} " + "x" * 50 for i in range(24))
parts = B.split_reply(long)
check("long reply: every part within PART_BYTES", all(len(p.encode()) <= B.PART_BYTES for p in parts), True)
check("long reply: numbered", (parts[0][:5], parts[-1].startswith(f"[{len(parts)}/{len(parts)}]")), ("[1/5]", True))
check("long reply: keeps line breaks", "\n" in parts[0], True)
check("too long: cut at REPLY_PARTS_MAX and says so", (len(parts), parts[-1].endswith("(cut)")), (5, True))
uni = B.split_reply("é" * 300)
check("multi-byte: never split inside a character", all(len(p.encode()) <= B.PART_BYTES for p in uni)
      and "".join(p.split("] ", 1)[1] for p in uni) == "é" * 300, True)

tmp = tempfile.mkdtemp()
db = os.path.join(tmp, "bbs.sqlite")
cfg = {"name": "Test BBS", "aliases": {"op": OP}, "sysops": [OP], "boards": ["general", "urgent"]}
b = greeted(B.Bbs(db, cfg))
b.set_nodes(NODES)
check("set_nodes finds this node", b.me, ME)
t0 = 1_800_000_000.0

# --- the first message: the basics, once
w = B.Bbs(os.path.join(tmp, "w.sqlite"), cfg)
w.set_nodes(NODES)
r, ev = w.handle(RDG, "hello?", 1_800_000_000.0)
check("first message, not a command: the welcome", (r.startswith("Welcome to Test BBS"), "S who subject / text" in r),
      (True, True))
check("the welcome fits one packet", len(B.split_reply(r)), 1)
check("... and the event says so", ev, "RDG: first message (welcome)")
check("second message: no welcome", (w.handle(RDG, "L", 1_800_000_001.0)[0] or "").startswith("Welcome"), False)
r, _ = w.handle(BASE, "W", 1_800_000_002.0)
check("first message is a command: welcome, then its answer", (r.startswith("Welcome"), r.endswith("Nobody heard in the last hour.")),
      (True, True))
w.close()
w = B.Bbs(os.path.join(tmp, "w.sqlite"), cfg)
check("welcomed once ever: survives a restart", w.handle(RDG, "?", 1_800_000_003.0)[0].startswith("Welcome"), False)
w.close()

# --- help / info
r, _ = b.handle(BASE, "?", t0)
check("? for a user: P on the open boards only, no S!",
      ("L list mail" in r, "P board text (general)" in r, "S!" in r), (True, True, False))
r, _ = b.handle(OP, "HELP", t0)
check("help for a sysop: P on every board, and S!", ("P board text (general, urgent)" in r, "S!" in r), (True, True))
check("I is the info text", b.handle(BASE, "i", t0)[0].startswith("Test BBS"), True)

# --- send
r, ev = b.handle(BASE, "S opr Gate / north gate is open", t0)
check("S to a short name kept", r.startswith("Mail 1 to OPR"), True)
check("the event names sender and recipient, not words or size", ev, "BASE: S to OPR")
check("last_mail_to is the recipient", b.last_mail_to, OP)
r, _ = b.handle(BASE, "s op no subject here", t0 + 1)
check("S to an alias, no ' / ' is all body", r.startswith("Mail 2 to OPR"), True)
check("... subject (no subject)", b.db.execute("SELECT subject, body FROM mail WHERE id=2").fetchone(),
      ("(no subject)", "no subject here"))
r, _ = b.handle(OP, f"S {RDG} hi / there", t0 + 2)
check("S to a !id", r.startswith("Mail 3 to RDG"), True)
check("ambiguous short name refused with the ids", "2 nodes are twin" in b.handle(BASE, "S twin a / b", t0)[0].lower(),
      True)
check("unknown name refused", b.handle(BASE, "S nobody a / b", t0)[0].startswith("No one called nobody"), True)
check("to the BBS itself refused", b.handle(BASE, "S bbs a / b", t0)[0], "No one called bbs here. Use a !nodeid, "
      "or W to see who's around.")
check("... by !id too", b.handle(BASE, f"S {ME} a / b", t0)[0], "That's the BBS itself.")
check("too long refused", b.handle(BASE, "S rdg a / " + "x" * 700, t0)[0].startswith("Too long: 700"), True)
check("S without text: usage", b.handle(BASE, "S rdg", t0)[0], "S who subject / text")

# --- list / read / delete
r, _ = b.handle(OP, "L", t0 + 10)
check("L: count and new, newest first, * unread", r.split("\n")[:2], ["Mail 2 (2 new):", "*2 BASE " + r.split("\n")[1].split(" ")[2] + " (no subject)"])
r, _ = b.handle(OP, "R 1", t0 + 11)
check("R shows sender, subject, body", (r.split("\n")[0].startswith("#1 from BASE"), r.split("\n")[1:]),
      (True, ["Gate", "north gate is open"]))
check("R marks read", b.db.execute("SELECT read_t FROM mail WHERE id=1").fetchone()[0], t0 + 11)
check("someone else's number reads as none", b.handle(BASE, "R 3", t0)[0], "No mail 3 for you. L lists yours.")
check("R without a number", b.handle(OP, "R x", t0)[0], "Give its number, e.g. R 12")
check("D deletes", b.handle(OP, "D 1", t0)[0], "Deleted 1.")
check("... and it is gone", b.handle(OP, "R 1", t0)[0].startswith("No mail 1"), True)

# --- bulletins
check("P by anyone on an open board", b.handle(BASE, "P general Lost dog near the wash", t0)[0],
      "Posted 1 on general. X 1 takes it down.")
check("P on urgent: sysops only, says where you can",
      b.handle(BASE, "P urgent fire", t0)[0], "Posting on urgent is for sysops. You can post on general.")
check("P by a sysop on urgent", b.handle(OP, "P urgent Road closed at the wash", t0)[0].startswith("Posted 2 on urgent"),
      True)
check("P to no such board", b.handle(OP, "P sales x", t0)[0].startswith("No board 'sales'"), True)
check("B lists", b.handle(BASE, "B", t0)[0].split("\n"),
      ["Bulletins 2:", "2 urgent OPR Road closed at the wash", "1 general BASE Lost dog near the wash"])
check("B n reads", b.handle(BASE, "B 1", t0)[0].split("\n")[1], "Lost dog near the wash")
check("X: not someone else's", b.handle(RDG, "X 1", t0)[0], "No bulletin 1 of yours. B lists them.")
check("X: your own", b.handle(BASE, "X 1", t0)[0], "Took down 1.")
check("X: a sysop, anyone's", (b.handle(BASE, "P general again", t0)[0][:8], b.handle(OP, "X 3", t0)[0]),
      ("Posted 3", "Took down 3."))
for i in range(B.POST_DAY_MAX):
    b.handle(RDG, f"P general note {i}", t0 + i)
check("the daily limit", b.handle(RDG, "P general one more", t0 + 10)[0], "That's 5 posts today; try again tomorrow.")
check("... a new day", b.handle(RDG, "P general next day", t0 + 86400 + 20)[0].startswith("Posted"), True)
check("... a sysop has none", all(b.handle(OP, f"P general op {i}", t0 + i)[0].startswith("Posted") for i in range(7)),
      True)
for (bid,) in b.db.execute("SELECT id FROM bulletins WHERE board = 'general'").fetchall():
    b.delete_bulletin(bid)
p = greeted(B.Bbs(os.path.join(tmp, "closed.sqlite"), {**cfg, "posting": {"general": "sysops"}}))
check("posting set to sysops: a user is told", p.handle(BASE, "P general x", t0)[0], "Posting on general is for sysops.")
p.close()
check("S! by a non-sysop refused", b.handle(BASE, "S! opr x / y", t0)[0], "Urgent mail is for sysops. Use S.")

# --- W
b.heard.update({BASE: t0 - 60, RDG: t0 - 7200})
check("W: heard in the last hour only", b.handle(TRK, "W", t0)[0], "Heard: BASE 1m")

# --- notices
b2 = greeted(B.Bbs(os.path.join(tmp, "n.sqlite"), cfg))
b2.set_nodes(NODES)
check("no mail: no notice", b2.on_heard(RDG, t0), None)
b2.handle(BASE, "S rdg a / b", t0)
due = b2.on_heard(RDG, t0 + 1)
check("heard with unread mail: notice", (due[0], due[1]), ("Test BBS: 1 new mail for you. Send L to list.", 1))
check("not again within RETRY_S (unacked)", b2.on_heard(RDG, t0 + 60), None)
check("again after RETRY_S when it wasn't acked", b2.on_heard(RDG, t0 + 1 + B.RETRY_S + 1) is not None, True)
b2.noticed(RDG, 1, t0 + B.RETRY_S + 5)
check("acked: quiet at the next hearing", b2.on_heard(RDG, t0 + 3 * B.RETRY_S), None)
b2.handle(BASE, "S rdg c / d", t0 + 3 * B.RETRY_S + 1)
due = b2.on_heard(RDG, t0 + 3 * B.RETRY_S + 2)
check("newer mail: noticed again", (due[0].split(": ")[1], due[1]), ("2 new mails for you. Send L to list.", 2))
b2.noticed(RDG, 2, t0 + 3 * B.RETRY_S + 3)
check("still unread after RENOTIFY_S: noticed again",
      b2.on_heard(RDG, t0 + 3 * B.RETRY_S + B.RENOTIFY_S + 10) is not None, True)
check("notice to the BBS itself: never", b2.notice_due(ME, t0), None)
b2.handle(OP, "S! base fire / smoke north", t0)
due = b2.on_heard(BASE, t0 + 1)
check("urgent: says URGENT", "URGENT" in due[0], True)
b2.noticed(BASE, due[1], t0 + 2)
check("urgent: again on a hearing past RETRY_S even when acked", b2.on_heard(BASE, t0 + B.RETRY_S + 10) is not None, True)
b2.handle(BASE, "R " + str(due[1]), t0 + B.RETRY_S + 20)
check("urgent read: quiet", b2.on_heard(BASE, t0 + 3 * B.RETRY_S), None)
check("recently_heard", (b2.recently_heard(BASE, t0 + 3 * B.RETRY_S + 60), b2.recently_heard(TRK, t0)), (True, False))

# --- members
b3 = greeted(B.Bbs(os.path.join(tmp, "m.sqlite"), {**cfg, "members": [BASE]}))
b3.set_nodes(NODES)
check("non-member: L refused", b3.handle(RDG, "L", t0)[0].startswith("Mail here is for members"), True)
check("non-member: may mail a sysop", b3.handle(RDG, "S op hi / there", t0)[0].startswith("Mail 1 to OPR"), True)
check("non-member: not anyone else", b3.handle(RDG, "S base hi / there", t0)[0],
      "Mail here is for members. You can mail a sysop.")
check("member: L works", b3.handle(BASE, "L", t0)[0], "No mail.")
check("non-member: bulletins still readable", b3.handle(RDG, "B", t0)[0], "No bulletins.")

# --- rate limit and nonsense
b4 = greeted(B.Bbs(os.path.join(tmp, "r.sqlite"), cfg))
for i in range(B.RATE_N):
    b4.handle(RDG, "I", t0 + i)
r1 = b4.handle(RDG, "I", t0 + B.RATE_N)
r2 = b4.handle(RDG, "I", t0 + B.RATE_N + 1)
check("over the rate: one warning, then quiet", (r1[0].startswith("Too many"), r2[0]), (True, None))
check("after the window: answers again", b4.handle(RDG, "I", t0 + B.RATE_S * 3)[0].startswith("Test BBS"), True)
check("nonsense: 'send ?' once", b4.handle(TRK, "hello there", t0)[0], "Test BBS. Send ? for commands.")
check("... then quiet within HELP_GAP_S", b4.handle(TRK, "hello again", t0 + 5)[0], None)
check("empty text: nothing", b4.handle(TRK, "   ", t0), (None, None))

# --- prune
b5 = greeted(B.Bbs(os.path.join(tmp, "p.sqlite"), cfg))
b5.set_nodes(NODES)
b5.handle(BASE, "S rdg old / read", t0)
b5.handle(RDG, "R 1", t0 + 1)
b5.handle(BASE, "S rdg old / unread", t0)
b5.handle(BASE, "S rdg new / unread", t0 + B.MAIL_KEEP_S)
b5.post("station", "general", "old", t0)
n = b5.prune(t0 + B.MAIL_KEEP_S + 10)
check("prune: old read, very old unread, old bulletin", (n, [r[0] for r in b5.db.execute("SELECT id FROM mail")]), (3, [3]))

# --- summary and reopen
s = b.summary()
check("summary: boxes with counts", s["boxes"][0]["name"] in ("OPR", "RDG"), True)
check("summary: never a mail's words", "north gate" in repr(s) or "there" in repr(s["boxes"]), False)
b.close()
b6 = greeted(B.Bbs(db, cfg))
check("the DB survives a reopen", b6.db.execute("SELECT COUNT(*) FROM mail").fetchone()[0], 2)
check("unknown sender id shows as itself", b6.label(OUT), OUT)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
