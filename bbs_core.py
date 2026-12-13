"""The BBS's mailbox, bulletin boards and command language (addons/bbs.py
runs it on a Meshtastic node). Pure but for its SQLite file: stdlib only, no
network, no clock of its own (every call is given `now`), so a test drives
it directly.

A user talks to it by direct message from any Meshtastic app. Every command
stands alone (no menus to be "in"), case doesn't matter:

    ?                  the commands
    L                  your mail, newest first (* = unread)
    R 12               read mail 12 (marks it read)
    D 12               delete mail 12
    S who subj / body  send mail; who = an alias, a short name, or a !nodeid;
                       no " / " and it is all body
    S! who subj / body the same, urgent (sysops only): noticed at once
    B                  the bulletins, newest first
    B 7                read bulletin 7
    P board text       post a bulletin (sysops)
    W                  who the node has heard in the last hour
    I                  the station's information

Why no menus (2026-12-12): TC2-BBS's nested menus keep per-user state in
memory, so a lost packet or a restart leaves a user "in" a menu that
answers the next message wrongly. A command that stands alone can't.

Mail is kept by node id, never short name: anyone can set any short name,
and two nodes can share one. A short name resolves only when exactly one
node heard by this node has it.

New-mail notices (the gap TC2-BBS left, SPEC.md P1): TC2-BBS sends one
notice when the mail is posted and none after, so a node that was off
never hears of it. Here a notice goes when the recipient is next HEARD
(any packet: position, telemetry, node info), is kept as sent only once the
mesh acks it, and goes again when more mail has come or RENOTIFY_S has
passed with mail still unread. Urgent mail is noticed at once and on every
hearing (no more often than RETRY_S) until read.

Mail at rest (2026-12-13): given a key, a mail's subject and body are
sealed in the database (bbs_seal.py), and mail kept in clear before is
sealed on start. Who mailed whom and when stay in clear: notices need them.
A mailbox that has been sealed never goes back to clear: without its key
(missing, unreadable, a different key) mail is OFFLINE. L, R, D and S say
so and no notice goes; bulletins and the rest work on. The add-on always
gives a key or the reason it has none; a Bbs made with neither keeps mail
in clear (an unsealed mailbox only; the tests use it).
"""

import re
import sqlite3
import time

import bbs_seal

PART_BYTES = 200         # one packet's text: Meshtastic's payload is 233 bytes, apps cap near 200
PART_PREFIX = "[9/9] "
REPLY_PARTS_MAX = 5      # the most packets one reply may take (airtime, SPEC.md P4)
MAIL_BODY_MAX = 600      # bytes: a read mail stays within REPLY_PARTS_MAX with its header
SUBJECT_MAX = 40
BULLETIN_MAX = 400
LIST_MAX = 8             # rows in L and B
HEARD_RECENT_S = 900     # heard this recently: a new mail's notice goes now, not at the next hearing
RETRY_S = 600            # a notice that wasn't acked goes again no sooner than this
RENOTIFY_S = 12 * 3600   # unread mail is noticed again after this, if nothing newer came
WHO_WINDOW_S = 3600
RATE_N, RATE_S = 20, 600  # at most RATE_N commands per sender per RATE_S; then one warning, then quiet
HELP_GAP_S = 600         # "send ? for commands" to someone talking nonsense: once per this long
MAIL_KEEP_READ_S = 30 * 86400
MAIL_KEEP_S = 90 * 86400
BULLETIN_KEEP_S = 30 * 86400
NODE_ID = re.compile(r"^![0-9a-f]{8}$")
BOARD = re.compile(r"^[a-z][a-z0-9_-]{0,15}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS mail (
    id INTEGER PRIMARY KEY, frm TEXT NOT NULL, to_id TEXT NOT NULL, subject TEXT NOT NULL,
    body TEXT NOT NULL, t REAL NOT NULL, read_t REAL, urgent INTEGER NOT NULL DEFAULT 0,
    sealed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS mail_to ON mail (to_id);
CREATE TABLE IF NOT EXISTS bulletins (
    id INTEGER PRIMARY KEY, board TEXT NOT NULL, frm TEXT NOT NULL, text TEXT NOT NULL, t REAL NOT NULL);
CREATE TABLE IF NOT EXISTS notices (
    node TEXT PRIMARY KEY, acked_t REAL, acked_max_id INTEGER NOT NULL DEFAULT 0, tried_t REAL);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""
OFFLINE = "BBS mail is offline just now. Bulletins (B) still work."
UNREADABLE = "(can't be read)"


def mailbox_key_id(db_path):
    """The id of the key DB_PATH's mail is sealed with, "" when it has mail
    sealed but no id (it shouldn't), None when nothing there is sealed (or
    there is no file): the add-on makes a new key only for None."""
    try:
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        row = db.execute("SELECT v FROM meta WHERE k = 'key_id'").fetchone()
        if row:
            return row[0]
        return "" if db.execute("SELECT 1 FROM mail WHERE sealed = 1 LIMIT 1").fetchone() else None
    except sqlite3.Error:
        return None
    finally:
        db.close()


def _ad(field, frm, to_id, t):
    return f"mail|{field}|{frm}|{to_id}|{t!r}".encode()


def split_reply(text, limit=PART_BYTES, parts_max=REPLY_PARTS_MAX):
    """TEXT as the packets to send, keeping its line breaks (mesh.split_text
    joins words and loses them, which a list needs). More than PARTS_MAX
    parts: the last is cut and says so."""
    if len(text.encode()) <= limit:
        return [text]
    room = limit - len(PART_PREFIX.encode())
    parts, cur = [], ""
    for line in text.split("\n"):
        while line:
            joined = f"{cur}\n{line}" if cur else line
            if len(joined.encode()) <= room:
                cur, line = joined, ""
                continue
            if cur:
                parts.append(cur)
                cur = ""
                continue
            head = _cut(line, room)                 # a line longer than a part on its own
            cut = head.rfind(" ")
            if cut > room // 2:
                head = head[:cut]
            parts.append(head)
            line = line[len(head):].lstrip()
    if cur:
        parts.append(cur)
    if len(parts) > parts_max:
        parts = parts[:parts_max]
        parts[-1] = _cut(parts[-1], room - 6) + " (cut)"
    return [f"[{i}/{len(parts)}] {p}" for i, p in enumerate(parts, 1)]


def _cut(s, nbytes):
    """S cut to at most NBYTES of UTF-8, never inside a character."""
    return s.encode()[:nbytes].decode(errors="ignore")


def _ago(s):
    s = max(0, int(s))
    return f"{s // 60}m" if s < 3600 else f"{s // 3600}h" if s < 86400 else f"{s // 86400}d"


class Bbs:
    """One BBS. cfg (the add-on's options, checked by the add-on):
        name     the station's name, in the help line
        info     the I command's text
        boards   bulletin boards (default general, news, urgent)
        aliases  {"op": "!0000a11c"}: names S accepts besides short names
        sysops   node ids that may post bulletins and send urgent mail
        members  node ids that may use mail; absent: everyone may. A
                 non-member may still read bulletins and mail a sysop.
        keep_read_days  read mail kept this long (default 30)
    KEY: the 32-byte key mail is sealed with; or KEY_WHY: why there is none.
    """

    def __init__(self, db_path, cfg=None, key=None, key_why=None):
        cfg = cfg or {}
        self.keep_read_s = int(cfg.get("keep_read_days") or MAIL_KEEP_READ_S // 86400) * 86400
        self.name = cfg.get("name") or "Ranch Radio BBS"
        self.info = cfg.get("info") or f"{self.name}: mail and bulletins over the mesh. Send ? for commands."
        self.boards = [b.lower() for b in (cfg.get("boards") or ["general", "news", "urgent"])]
        self.aliases = {k.lower(): v.lower() for k, v in (cfg.get("aliases") or {}).items()}
        self.sysops = {s.lower() for s in (cfg.get("sysops") or [])}
        members = cfg.get("members")
        self.members = None if members is None else {s.lower() for s in members}
        self.db = sqlite3.connect(db_path)
        self.db.execute("PRAGMA secure_delete = ON")    # a deleted or resealed mail's bytes are zeroed, not left
        self.db.executescript(SCHEMA)
        if "sealed" not in {r[1] for r in self.db.execute("PRAGMA table_info(mail)")}:
            self.db.execute("ALTER TABLE mail ADD COLUMN sealed INTEGER NOT NULL DEFAULT 0")   # a 2026-12-12 mailbox
            self.db.commit()
        self.sealer = None
        self.offline = None   # why mail is offline, or None
        self.sealed_now = 0   # mail kept in clear before, sealed by this start
        self._keyed(key, key_why)
        self.nodes = {}       # id -> {"short", "long"}, from the node's node list
        self.heard = {}       # id -> when last heard (this run)
        self._rate = {}       # id -> [times of recent commands]
        self._warned = {}     # id -> when told to slow down
        self._helped = {}     # id -> when last told "send ?"
        self.me = None        # this BBS node's id: never mail to or notice itself
        self.last_mail_to = None   # the recipient of the mail handle() just kept (the add-on takes it)

    def _keyed(self, key, why):
        row = self.db.execute("SELECT v FROM meta WHERE k = 'key_id'").fetchone()
        has_sealed = self.db.execute("SELECT 1 FROM mail WHERE sealed = 1 LIMIT 1").fetchone() is not None
        if key is None:
            if why or row or has_sealed:
                self.offline = why or "no key for this mailbox"
            return
        try:
            sealer = bbs_seal.Sealer(key)
        except bbs_seal.SealError as e:
            self.offline = str(e)
            return
        if row and row[0] != sealer.key_id:
            self.offline = "the key isn't the one this mailbox was sealed with"
            return
        if not row and has_sealed:
            self.offline = "this mailbox has sealed mail but no key id"
            return
        self.sealer = sealer
        if not row:
            self.db.execute("INSERT INTO meta (k, v) VALUES ('key_id', ?)", (sealer.key_id,))
        clear = self.db.execute("SELECT id, frm, to_id, t, subject, body FROM mail WHERE sealed = 0").fetchall()
        for mid, frm, to, t, subj, body in clear:
            self.db.execute("UPDATE mail SET subject = ?, body = ?, sealed = 1 WHERE id = ?",
                            (sealer.seal(subj, _ad("subject", frm, to, t)),
                             sealer.seal(body, _ad("body", frm, to, t)), mid))
        self.db.commit()
        if clear:
            self.db.execute("VACUUM")       # the clear copies out of free pages too
        self.sealed_now = len(clear)

    def _open(self, field, value, sealed, frm, to, t):
        if not sealed:
            return value
        try:
            return self.sealer.open(value, _ad(field, frm, to, t))
        except bbs_seal.SealError:
            return UNREADABLE

    # --- what the node tells us

    def set_nodes(self, nodes):
        for n in nodes or []:
            nid = str(n.get("id") or "").lower()
            if NODE_ID.match(nid):
                self.nodes[nid] = {"short": n.get("shortName") or "", "long": n.get("longName") or ""}
                if n.get("me"):
                    self.me = nid

    def label(self, nid):
        n = self.nodes.get(nid)
        return (n and n["short"]) or nid

    def is_member(self, nid):
        return self.members is None or nid in self.members or nid in self.sysops

    # --- commands

    def handle(self, frm, text, now):
        """A DM from FRM: the reply (one string; the add-on splits it), or None
        to say nothing. Returns (reply, event), event a short line for the
        page's activity list: what was done, never a mail's words."""
        frm = frm.lower()
        text = (text or "").strip()
        if not text:
            return None, None
        if self._limited(frm, now):
            if self._warned.get(frm, 0) > now - RATE_S:
                return None, f"{self.label(frm)}: over the rate limit (quiet)"
            self._warned[frm] = now
            return f"Too many commands; wait {RATE_S // 60} min.", f"{self.label(frm)}: over the rate limit"
        verb, _, rest = text.partition(" ")
        verb, rest = verb.lower(), rest.strip()
        try:
            if verb in ("?", "h", "help"):
                return self._help(frm), f"{self.label(frm)}: ?"
            if verb in ("i", "info"):
                return self.info, f"{self.label(frm)}: I"
            if verb in ("w", "who"):
                return self._who(now), f"{self.label(frm)}: W"
            if verb == "b":
                return (self._bulletin(rest) if rest else self._bulletins()), f"{self.label(frm)}: B {rest}".rstrip()
            if verb == "p":
                return self._post(frm, rest, now)
            if verb in ("l", "r", "d", "s", "s!") and self.offline:
                return OFFLINE, f"{self.label(frm)}: {verb.upper()} refused (mail offline: {self.offline})"
            if verb in ("l", "r", "d", "s", "s!") and not self.is_member(frm) and verb != "s":
                return "Mail here is for members. You can mail a sysop: S who subject / text", \
                    f"{self.label(frm)}: {verb.upper()} refused (not a member)"
            if verb == "l":
                return self._list(frm), f"{self.label(frm)}: L"
            if verb == "r":
                return self._read(frm, rest, now), f"{self.label(frm)}: R {rest}"
            if verb == "d":
                return self._delete(frm, rest), f"{self.label(frm)}: D {rest}"
            if verb in ("s", "s!"):
                return self._send(frm, rest, now, urgent=verb == "s!")
        except ValueError as e:
            return str(e), f"{self.label(frm)}: {verb.upper()} refused: {e}"
        if self._helped.get(frm, 0) > now - HELP_GAP_S:
            return None, None
        self._helped[frm] = now
        return f"{self.name}. Send ? for commands.", f"{self.label(frm)}: not a command"

    def _limited(self, frm, now):
        recent = [t for t in self._rate.get(frm, []) if t > now - RATE_S]
        recent.append(now)
        self._rate[frm] = recent
        return len(recent) > RATE_N

    def _help(self, frm):
        lines = [f"{self.name}", "L list mail, R n read, D n delete",
                 "S who subject / text", "B bulletins, B n read", "W who's around, I info"]
        if frm in self.sysops:
            lines.append(f"P board text ({', '.join(self.boards)}); S! urgent mail")
        return "\n".join(lines)

    def _who(self, now):
        recent = sorted(((t, n) for n, t in self.heard.items() if t > now - WHO_WINDOW_S and n != self.me),
                        reverse=True)
        if not recent:
            return "Nobody heard in the last hour."
        return "Heard: " + ", ".join(f"{self.label(n)} {_ago(now - t)}" for t, n in recent[:12])

    def _number(self, rest):
        if not rest.isdigit():
            raise ValueError("Give its number, e.g. R 12")
        return int(rest)

    def _list(self, frm):
        rows = self.db.execute("SELECT id, frm, subject, t, read_t, urgent, sealed FROM mail WHERE to_id = ? "
                               "ORDER BY id DESC", (frm,)).fetchall()
        if not rows:
            return "No mail."
        new = sum(1 for r in rows if r[4] is None)
        out = [f"Mail {len(rows)} ({new} new):"]
        for mid, sender, subj, t, read_t, urgent, sealed in rows[:LIST_MAX]:
            subj = self._open("subject", subj, sealed, sender, frm, t)
            mark = "!" if urgent and read_t is None else "*" if read_t is None else " "
            out.append(f"{mark}{mid} {self.label(sender)} {time.strftime('%m-%d', time.localtime(t))} {subj}")
        if len(rows) > LIST_MAX:
            out.append(f"+{len(rows) - LIST_MAX} older")
        return "\n".join(out)

    def _mail(self, frm, rest):
        mid = self._number(rest)
        row = self.db.execute("SELECT id, frm, subject, body, t, urgent, sealed FROM mail WHERE id = ? AND to_id = ?",
                              (mid, frm)).fetchone()
        if row is None:            # someone else's number reads the same as none: no probing
            raise ValueError(f"No mail {mid} for you. L lists yours.")
        return row

    def _read(self, frm, rest, now):
        mid, sender, subj, body, t, urgent, sealed = self._mail(frm, rest)
        subj = self._open("subject", subj, sealed, sender, frm, t)
        body = self._open("body", body, sealed, sender, frm, t)
        self.db.execute("UPDATE mail SET read_t = ? WHERE id = ? AND read_t IS NULL", (now, mid))
        self.db.commit()
        head = f"#{mid} {'URGENT ' if urgent else ''}from {self.label(sender)} " \
               f"{time.strftime('%m-%d %H:%M', time.localtime(t))}"
        return f"{head}\n{subj}\n{body}"

    def _delete(self, frm, rest):
        mid = self._mail(frm, rest)[0]
        self.db.execute("DELETE FROM mail WHERE id = ?", (mid,))
        self.db.commit()
        return f"Deleted {mid}."

    def resolve(self, who):
        """WHO (an alias, a !nodeid, or a short name) as a node id; ValueError
        saying why not."""
        w = who.lower().lstrip("@")
        if w in self.aliases:
            return self.aliases[w]
        if NODE_ID.match(w):
            return w
        hits = sorted(n for n, v in self.nodes.items() if v["short"].lower() == w and n != self.me)
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ValueError(f"{len(hits)} nodes are {who}: {', '.join(hits[:3])}. Use the !id.")
        raise ValueError(f"No one called {who} here. Use a !nodeid, or W to see who's around.")

    def _send(self, frm, rest, now, urgent=False):
        if urgent and frm not in self.sysops:
            raise ValueError("Urgent mail is for sysops. Use S.")
        who, _, msg = rest.partition(" ")
        if not who or not msg.strip():
            raise ValueError("S who subject / text")
        to = self.resolve(who)
        if to == self.me:
            raise ValueError("That's the BBS itself.")
        if not self.is_member(frm) and to not in self.sysops:
            raise ValueError("Mail here is for members. You can mail a sysop.")
        subj, sep, body = msg.partition(" / ")
        if not sep:
            subj, body = "(no subject)", msg
        subj, body = subj.strip() or "(no subject)", body.strip()
        if len(subj.encode()) > SUBJECT_MAX:
            subj = _cut(subj, SUBJECT_MAX)
        if len(body.encode()) > MAIL_BODY_MAX:
            raise ValueError(f"Too long: {len(body.encode())} bytes, the most is {MAIL_BODY_MAX}.")
        if self.sealer:
            subj_v = self.sealer.seal(subj, _ad("subject", frm, to, now))
            body_v = self.sealer.seal(body, _ad("body", frm, to, now))
        else:
            subj_v, body_v = subj, body
        cur = self.db.execute("INSERT INTO mail (frm, to_id, subject, body, t, urgent, sealed) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?)", (frm, to, subj_v, body_v, now, int(urgent),
                                                               int(self.sealer is not None)))
        self.db.commit()
        self.last_mail_to = to
        return (f"Mail {cur.lastrowid} to {self.label(to)} kept; they'll be told when heard.",
                f"{self.label(frm)}: S{'!' if urgent else ''} to {self.label(to)} ({len(body.encode())} bytes)")

    def _bulletins(self):
        rows = self.db.execute("SELECT id, board, frm, text, t FROM bulletins ORDER BY id DESC").fetchall()
        if not rows:
            return "No bulletins."
        out = [f"Bulletins {len(rows)}:"]
        for bid, board, sender, text, t in rows[:LIST_MAX]:
            out.append(f"{bid} {board} {self.label(sender)} {_cut(text.split(chr(10))[0], 40)}")
        return "\n".join(out)

    def _bulletin(self, rest):
        bid = self._number(rest)
        row = self.db.execute("SELECT id, board, frm, text, t FROM bulletins WHERE id = ?", (bid,)).fetchone()
        if row is None:
            raise ValueError(f"No bulletin {bid}. B lists them.")
        bid, board, sender, text, t = row
        return f"#{bid} {board} from {self.label(sender)} {time.strftime('%m-%d %H:%M', time.localtime(t))}\n{text}"

    def _post(self, frm, rest, now):
        if frm not in self.sysops:
            raise ValueError("Posting is for sysops.")
        board, _, text = rest.partition(" ")
        bid = self.post(frm, board, text, now)
        return f"Posted {bid} on {board.lower()}.", f"{self.label(frm)}: P {board.lower()} ({len(text.encode())} bytes)"

    def post(self, frm, board, text, now):
        """A bulletin (from the mesh, or the page as "station"); its id."""
        board, text = board.lower().strip(), (text or "").strip()
        if board not in self.boards:
            raise ValueError(f"No board {board!r}: {', '.join(self.boards)}")
        if not text:
            raise ValueError("P board text")
        if len(text.encode()) > BULLETIN_MAX:
            raise ValueError(f"Too long: {len(text.encode())} bytes, the most is {BULLETIN_MAX}.")
        cur = self.db.execute("INSERT INTO bulletins (board, frm, text, t) VALUES (?, ?, ?, ?)",
                              (board, frm, text, now))
        self.db.commit()
        return cur.lastrowid

    def delete_bulletin(self, bid):
        n = self.db.execute("DELETE FROM bulletins WHERE id = ?", (int(bid),)).rowcount
        self.db.commit()
        return n == 1

    # --- notices

    def on_heard(self, nid, now):
        """NID was heard (any packet). A notice to send it now, or None:
        (text, max_id) -- max_id goes back in noticed() once acked."""
        nid = nid.lower()
        self.heard[nid] = now
        return self.notice_due(nid, now)

    def notice_due(self, nid, now, force=False):
        if nid == self.me or self.offline:
            return None
        rows = self.db.execute("SELECT id, urgent FROM mail WHERE to_id = ? AND read_t IS NULL", (nid,)).fetchall()
        if not rows:
            return None
        max_id = max(r[0] for r in rows)
        urgent = any(r[1] for r in rows)
        rec = self.db.execute("SELECT acked_t, acked_max_id, tried_t FROM notices WHERE node = ?",
                              (nid,)).fetchone() or (None, 0, None)
        acked_t, acked_max, tried_t = rec
        if tried_t and tried_t > now - RETRY_S:
            return None
        newer = max_id > acked_max
        stale = acked_t is None or acked_t < now - RENOTIFY_S
        if not (newer or stale or urgent or force):
            return None
        self.db.execute("INSERT INTO notices (node, acked_max_id, tried_t) VALUES (?, 0, ?) "
                        "ON CONFLICT(node) DO UPDATE SET tried_t = excluded.tried_t", (nid, now))
        self.db.commit()
        word = "URGENT mail" if urgent else "new mail" if len(rows) == 1 else "new mails"
        return f"{self.name}: {len(rows)} {word} for you. Send L to list.", max_id

    def recently_heard(self, nid, now):
        t = self.heard.get(nid.lower())
        return t is not None and t > now - HEARD_RECENT_S

    def noticed(self, nid, max_id, now):
        """The notice for mail up to MAX_ID was acked by NID's node."""
        self.db.execute("UPDATE notices SET acked_t = ?, acked_max_id = MAX(acked_max_id, ?) WHERE node = ?",
                        (now, max_id, nid.lower()))
        self.db.commit()

    # --- upkeep and the page

    def prune(self, now):
        """Old mail and bulletins out (Principle 23: what accretes needs a way out)."""
        c = self.db.execute("DELETE FROM mail WHERE (read_t IS NOT NULL AND read_t < ?) OR t < ?",
                            (now - self.keep_read_s, now - MAIL_KEEP_S)).rowcount
        c += self.db.execute("DELETE FROM bulletins WHERE t < ?", (now - BULLETIN_KEEP_S,)).rowcount
        self.db.commit()
        return c

    def summary(self):
        """For the page: counts and boxes, never a mail's words."""
        boxes = self.db.execute("SELECT to_id, COUNT(*), SUM(read_t IS NULL) FROM mail GROUP BY to_id "
                                "ORDER BY MAX(t) DESC").fetchall()
        bulletins = self.db.execute("SELECT id, board, frm, text, t FROM bulletins ORDER BY id DESC LIMIT 30").fetchall()
        return {"boxes": [{"id": b, "name": self.label(b), "total": n, "unread": u or 0} for b, n, u in boxes],
                "bulletins": [{"id": i, "board": bd, "from": self.label(f), "text": tx, "t": t}
                              for i, bd, f, tx, t in bulletins],
                "boards": self.boards,
                "mail": "offline: " + self.offline if self.offline else "sealed" if self.sealer else "in clear"}

    def close(self):
        self.db.close()
