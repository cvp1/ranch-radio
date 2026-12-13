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
    P board text       post a bulletin (who may, per board: "posting")
    X 7                take down bulletin 7 (your own; a sysop, any)
    W                  who the node has heard in the last hour
    I                  the station's information

A node's first message ever, whatever it says, is answered with the
basics (self.welcome, one packet); a command sent first is answered too,
after them. The users table remembers who has been welcomed.

Commands only (cfg "commands_only", 2026-12-13): on someone's personal node
(the add-on's shared node) a DM is answered only when the whole of it is a
command (is_command); anything else is the owner's friend talking, and gets
no reply, no welcome, no "send ?" and no count against the rate limit.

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
sealed in the database (bbs_seal.py), bound to this mailbox, the row, the
field, and the row's sender, recipient, time and urgency. In clear, because
notices and the list need them: who mailed whom, when, whether it is urgent,
when it was read, and the notice bookkeeping; the sealed size gives a mail's
length only to the nearest bbs_seal.PAD bytes. Bulletins are public.

Sealing a mailbox kept in clear before (once, on the first keyed start, and
only when the add-on has just made the key): every clear row is sealed and
the state set to "vacuum_pending" in one transaction; then VACUUM (with
secure_delete on and the rollback journal, never WAL) rewrites the file so
clear words in free pages go too, and the state becomes "done". A crash in
between finishes the VACUUM on the next start. After that, a clear row is
never trusted: it reads as "(can't be read)", not as mail. (An independent
review, 2026-12-13, found clear words of deleted mail surviving a sealing
that had no live rows to seal, and clear rows accepted after it.)

A sealed mailbox never goes back to clear: without its key (missing,
unreadable, a different key) mail is OFFLINE. L, R, D and S say so and no
notice goes; bulletins and the rest work on. A mail that fails its check
is not marked read. The add-on always gives a key or the reason it has
none; a Bbs made with neither keeps mail in clear (an unsealed mailbox
only; the tests use it).
"""

import json
import math
import os
import re
import secrets
import sqlite3
import stat
import time
from urllib.request import pathname2url

import bbs_seal


def _digits(s):
    """ASCII digits only: str.isdigit takes "²" and other scripts' digits, which int() refuses (review 2026-12-13)."""
    return bool(s) and s.isascii() and s.isdigit()

PART_BYTES = 200         # one packet's text: Meshtastic's payload is 233 bytes, apps cap near 200
PART_PREFIX = "[9/9] "
REPLY_PARTS_MAX = 5      # the most packets one reply may take (airtime, SPEC.md P4)
MAIL_BODY_MAX = 600      # bytes: a read mail stays within REPLY_PARTS_MAX with its header
SUBJECT_MAX = 40
BULLETIN_MAX = 400
POST_DAY_MAX = 5         # bulletins a non-sysop may post in 24 h (posting is open, 2026-12-13)
POSTERS = ("everyone", "members", "sysops")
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
CREATE TABLE IF NOT EXISTS users (node TEXT PRIMARY KEY, first_t REAL NOT NULL);
CREATE TABLE IF NOT EXISTS directory (po TEXT NOT NULL, node TEXT NOT NULL, short TEXT NOT NULL, t REAL NOT NULL,
    PRIMARY KEY (po, node));
CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, po TEXT NOT NULL, frm TEXT NOT NULL, payload TEXT NOT NULL,
    sealed INTEGER NOT NULL, t REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, next_t REAL NOT NULL,
    rf INTEGER NOT NULL DEFAULT 0, rf_mid TEXT);
CREATE TABLE IF NOT EXISTS fed_seen (id TEXT PRIMARY KEY, t REAL NOT NULL);
"""
OFFLINE = "BBS mail is offline just now. Bulletins (B) still work."
UNREADABLE = "(can't be read)"
KNOWN_TABLES = {"mail", "bulletins", "notices", "meta", "users", "directory", "outbox", "fed_seen",
                "sqlite_sequence"}
FWD_BACKOFF_S = (30, 120, 600, 3600)   # retry a forward after these, then hourly
FWD_GIVE_UP_S = 3 * 86400              # then the sender gets a bounce from postmaster
DIRECTORY_MAX = 1000                   # entries taken from one post office
DIRECTORY_SEND_MAX = 500               # entries sent: 500 with 8-emoji names still seal under bbs_fed.FRAME_MAX
DIRECTORY_KEEP_S = 30 * 86400
FED_SEEN_KEEP_S = 7 * 86400
FED_TAKE_MAX = 20                      # mails taken from one check-in's answer
PO_NAME = re.compile(r"^[A-Za-z0-9_-]{1,16}$")   # bbs_fed.PO_NAME; kept here so the core stays import-light


def bbs_fed_name(v):
    return isinstance(v, str) and bool(PO_NAME.match(v))
            # mail ids remembered: past the 3-day retries and a sked's wait
RF_NONE, RF_HELD, RF_RELEASED = 0, 1, 2   # outbox.rf: internet only; by radio too, held / released
RF_QUEUED = 3                             # in a batch in Pat's outbox (rf_mid): out only once Pat has sent it
RF_STALE_S = 6 * 86400                    # radio mail older than this is refused (fed_seen keeps ids 7 days)
POSTMASTER = "postmaster"
COMMANDS = {"?", "h", "help", "i", "info", "w", "who", "b", "p", "x", "l", "r", "d", "s", "s!", "sr"}


def mailbox_state(db_path):
    """What DB_PATH holds, read-only, as (state, detail): "absent" (no file),
    "clear" (a mailbox never sealed), "sealed" (detail: its key id) or
    "unknown" (detail: why it couldn't be told). The add-on makes a new key
    only for "absent" or "clear": never because a read failed."""
    try:
        st = os.stat(db_path)
    except FileNotFoundError:
        return "absent", None
    except OSError as e:
        return "unknown", f"can't see the mailbox: {e}"
    if not stat.S_ISREG(st.st_mode):
        return "unknown", "the mailbox isn't a regular file"
    try:
        db = sqlite3.connect(f"file:{pathname2url(os.path.abspath(db_path))}?mode=ro", uri=True)
    except sqlite3.Error as e:
        return "unknown", f"can't open the mailbox: {e}"
    try:
        objs = db.execute("SELECT type, lower(name) FROM sqlite_master").fetchall()
        if any(t in ("trigger", "view") for t, _ in objs):
            return "unknown", "the mailbox has triggers or views it shouldn't"
        tables = {n for t, n in objs if t == "table"}
        if not tables <= KNOWN_TABLES or (tables and "mail" not in tables):
            return "unknown", "not a BBS mailbox"
        if "meta" in tables:
            row = db.execute("SELECT v FROM meta WHERE k = 'key_id'").fetchone()
            if row:
                return "sealed", row[0]
        if "mail" in tables and "sealed" in {r[1].lower() for r in db.execute("PRAGMA table_info(mail)")} \
                and db.execute("SELECT 1 FROM mail WHERE sealed != 0 LIMIT 1").fetchone():
            return "unknown", "the mailbox has sealed mail but no key id"
        return "clear", None
    except sqlite3.Error as e:
        return "unknown", f"can't read the mailbox: {e}"
    finally:
        db.close()


def _t(t):
    """A time as it is stored and sealed: a finite float, never -0.0 (an
    int or -0.0 read back from SQLite differs from what was sealed)."""
    t = float(t)
    if not math.isfinite(t):
        raise ValueError("not a time")
    return t + 0.0


def _ad(mailbox, mid, field, frm, to_id, t, urgent):
    return f"mail|{mailbox}|{mid}|{field}|{frm}|{to_id}|{_t(t)!r}|{int(bool(urgent))}".encode()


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


def _date(t, fmt):
    """T formatted, or "?" for a stored time that isn't one (a damaged row
    must not stop the whole list)."""
    try:
        return time.strftime(fmt, time.localtime(float(t)))
    except (ValueError, TypeError, OverflowError, OSError):
        return "?"


def _ago(s):
    s = max(0, int(s))
    return f"{s // 60}m" if s < 3600 else f"{s // 3600}h" if s < 86400 else f"{s // 86400}d"


class Bbs:
    """One BBS. cfg (the add-on's options, checked by the add-on):
        name     the station's name, in the help line
        info     the I command's text
        boards   bulletin boards (default general, news, urgent)
        posting  {"board": "everyone" | "members" | "sysops"}: who may post
                 where (default: urgent sysops, every other board everyone)
        aliases  {"op": "!0000a11c"}: names S accepts besides short names
        sysops   node ids that may post on every board, take down any post, and send urgent mail
        members  node ids that may use mail; absent: everyone may. A
                 non-member may still read bulletins and mail a sysop.
        keep_read_days  read mail kept this long (default 30)
    KEY: the 32-byte key mail is sealed with; or KEY_WHY: why there is none.
    SEAL_CLEAR: seal mail kept in clear (the add-on: only when it just made
    the key, so a clear copy put in place of a sealed mailbox isn't adopted).
    """

    def __init__(self, db_path, cfg=None, key=None, key_why=None, seal_clear=False):
        cfg = cfg or {}
        self.keep_read_s = int(cfg.get("keep_read_days") or MAIL_KEEP_READ_S // 86400) * 86400
        self.name = cfg.get("name") or "Ranch Radio BBS"
        self.info = cfg.get("info") or f"{self.name}: mail and bulletins over the mesh. Send ? for commands."
        self.welcome = (f"Welcome to {self.name}, mail for the mesh. S who subject / text sends mail; L lists yours, "
                        "R n reads, D n deletes. B bulletins, W who's around, I info, ? help.")
        self.po = cfg.get("po") or None                     # this post office's name, when it has peers
        self.peers = {p.lower(): p for p in (cfg.get("peers") or [])}   # lower -> as written
        self.rf_peers = {p.lower() for p in (cfg.get("rf_peers") or [])}   # peers reached by Winlink skeds too
        # The hub model (SPEC 7.1): a spoke sends mail for any post office it doesn't peer with through
        # ROUTE (its hub); a hub with RELAY passes mail on to the peer it names, one hop at most.
        self.route = (cfg.get("route") or "").lower() or None
        self.relay = bool(cfg.get("relay"))
        self.auto_release = {s.lower() for s in (cfg.get("auto_release") or [])}   # senders whose radio mail isn't held
        self.boards = [b.lower() for b in (cfg.get("boards") or ["general", "news", "urgent"])]
        posting = {k.lower(): v for k, v in (cfg.get("posting") or {}).items()}
        self.posting = {b: posting.get(b, "sysops" if b == "urgent" else "everyone") for b in self.boards}
        self.aliases = {k.lower(): v.lower() for k, v in (cfg.get("aliases") or {}).items()}
        self.sysops = {s.lower() for s in (cfg.get("sysops") or [])}
        members = cfg.get("members")
        self.members = None if members is None else {s.lower() for s in members}
        self.commands_only = bool(cfg.get("commands_only"))   # a personal node: answer commands, nothing else
        self.db = sqlite3.connect(db_path)
        self.db.execute("PRAGMA trusted_schema = OFF")   # an edited file's schema runs no functions of ours
        self.db.execute("PRAGMA secure_delete = ON")    # a deleted or resealed mail's bytes are zeroed, not left
        journal = self.db.execute("PRAGMA journal_mode = DELETE").fetchone()[0]   # never WAL: its file keeps old pages
        self.db.executescript(SCHEMA)
        if "rf" not in {r[1] for r in self.db.execute("PRAGMA table_info(outbox)")}:
            self.db.execute("ALTER TABLE outbox ADD COLUMN rf INTEGER NOT NULL DEFAULT 0")   # a bbs-federation outbox
            self.db.commit()
        if "rf_mid" not in {r[1] for r in self.db.execute("PRAGMA table_info(outbox)")}:
            self.db.execute("ALTER TABLE outbox ADD COLUMN rf_mid TEXT")   # a bbs-winlink outbox (2026-12-13)
            self.db.commit()
        if "sealed" not in {r[1] for r in self.db.execute("PRAGMA table_info(mail)")}:
            self.db.execute("ALTER TABLE mail ADD COLUMN sealed INTEGER NOT NULL DEFAULT 0")   # a 2026-12-12 mailbox
            self.db.commit()
        self.sealer = None
        self.offline = None   # why mail is offline, or None
        self.mailbox = None   # this mailbox's random id, in every seal's AD
        self.sealed_now = 0   # mail kept in clear before, sealed by this start
        self.clear_refused = 0   # clear rows in a sealed mailbox: never read as mail
        if str(journal).lower() != "delete":
            key, key_why = None, f"the mailbox can't leave {journal} journaling"
        self._keyed(key, key_why, seal_clear)
        self.nodes = {}       # id -> {"short", "long"}, from the node's node list
        self.heard = {}       # id -> when last heard (this run)
        self._rate = {}       # id -> [times of recent commands]
        self._warned = {}     # id -> when told to slow down
        self._helped = {}     # id -> when last told "send ?"
        self.me = None        # this BBS node's id: never mail to or notice itself
        self.last_mail_to = None   # the recipient of the mail handle() just kept (the add-on takes it)

    def _keyed(self, key, why, seal_clear):
        self.db.execute("BEGIN IMMEDIATE")     # decide and migrate under one write lock: no stale snapshot
        try:
            self._keyed_locked(key, why, seal_clear)
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        if self.sealer and self.db.execute("SELECT v FROM meta WHERE k = 'seal_state'").fetchone() != ("done",):
            self.db.execute("VACUUM")   # every start until it is done: clear words out of free pages too
            self.db.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('seal_state', 'done')")
            self.db.commit()

    def _keyed_locked(self, key, why, seal_clear):
        meta = dict(self.db.execute("SELECT k, v FROM meta"))
        has_sealed = self.db.execute("SELECT 1 FROM mail WHERE sealed = 1 LIMIT 1").fetchone() is not None
        odd = self.db.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger', 'view') LIMIT 1").fetchone()
        if key is None:
            if why or meta.get("key_id") or has_sealed:
                self.offline = why or "no key for this mailbox"
            return
        if odd:
            self.offline = "the mailbox has triggers or views it shouldn't"
            return
        try:
            sealer = bbs_seal.Sealer(key)
        except bbs_seal.SealError as e:
            self.offline = str(e)
            return
        kid = meta.get("key_id")
        if kid and kid != sealer.key_id:
            self.offline = "the key isn't the one this mailbox was sealed with"
            return
        if kid and not meta.get("mailbox"):
            self.offline = "sealed by an older test build of the BBS, whose mail can't be read: start a new mailbox"
            return
        if not kid and has_sealed:
            self.offline = "this mailbox has sealed mail but no key id"
            return
        if not kid:                     # first keyed start: seal what was kept in clear (anything not sealed = 1)
            rows = self.db.execute("SELECT id, frm, to_id, t, urgent, subject, body FROM mail").fetchall()
            if rows and not seal_clear:
                self.offline = ("mail kept in clear, but the key wasn't made by this start, so it isn't sealed "
                                "(a clear copy swapped in looks the same). If the key file has never sealed this "
                                "mailbox, move it aside and restart: a new key is made and the mail sealed")
                return
            mailbox = secrets.token_hex(8)
            try:
                for mid, frm, to, t, urgent, subj, body in rows:
                    t = _t(t)
                    self.db.execute("UPDATE mail SET t = ?, urgent = ?, subject = ?, body = ?, sealed = 1 WHERE id = ?",
                                    (t, int(bool(urgent)),
                                     sealer.seal(str(subj), _ad(mailbox, mid, "subject", frm, to, t, urgent)),
                                     sealer.seal(str(body), _ad(mailbox, mid, "body", frm, to, t, urgent)), mid))
            except (ValueError, TypeError, bbs_seal.SealError) as e:
                self.db.rollback()
                self.db.execute("BEGIN IMMEDIATE")
                self.offline = f"mail kept in clear has a damaged row: {e}"
                return
            self.db.executemany("INSERT OR REPLACE INTO meta (k, v) VALUES (?, ?)",
                                [("key_id", sealer.key_id), ("mailbox", mailbox), ("seal_state", "vacuum_pending")])
            self.sealed_now = len(rows)
            meta = dict(self.db.execute("SELECT k, v FROM meta"))
        self.mailbox = meta["mailbox"]
        self.sealer = sealer
        self.clear_refused = self.db.execute("SELECT COUNT(*) FROM mail WHERE sealed != 1").fetchone()[0]

    def _open(self, mid, field, value, sealed, frm, to, t, urgent):
        """A mail's field as it was given, or SealError. With a key, only a
        sealed value that opens for this exact row counts."""
        if self.sealer is None:
            if sealed:
                raise bbs_seal.SealError("sealed, and no key")
            return value
        if sealed != 1:
            raise bbs_seal.SealError("in clear in a sealed mailbox")
        try:
            ad = _ad(self.mailbox, mid, field, frm, to, t, urgent)
        except (ValueError, TypeError):
            raise bbs_seal.SealError("damaged row") from None
        return self.sealer.open(value, ad)

    # --- what the node tells us

    def set_nodes(self, nodes):
        for n in nodes or []:
            nid = str(n.get("id") or "").lower()
            if NODE_ID.match(nid):
                self.nodes[nid] = {"short": n.get("shortName") or "", "long": n.get("longName") or ""}
                if n.get("me"):
                    self.me = nid

    def label(self, nid):
        if "@" in nid:                                  # a sender at another post office
            node, po = nid.split("@", 1)
            row = self.db.execute("SELECT short FROM directory WHERE po = ? AND node = ?", (po, node)).fetchone()
            return f"{(row and row[0]) or node}@{po}"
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
        if self.commands_only and not self.is_command(text):
            return None, None                   # a friend's DM on a personal node: not ours, not counted
        # The verb ends at any whitespace, as is_command reads it (review 2026-12-13: "R\n2", or a
        # non-breaking space after the verb, was claimed there and read here as no command, so it was
        # swallowed unanswered). The rest keeps its own line breaks.
        parts = text.split(None, 1)
        text = parts[0] + (" " + parts[1] if len(parts) > 1 else "")
        if self._limited(frm, now):
            if self._warned.get(frm, 0) > now - RATE_S:
                return None, f"{self.label(frm)}: over the rate limit (quiet)"
            self._warned[frm] = now
            return f"Too many commands; wait {RATE_S // 60} min.", f"{self.label(frm)}: over the rate limit"
        verb, _, rest = text.partition(" ")
        verb, rest = verb.lower(), rest.strip()
        if self.commands_only:                  # no welcome: they asked for something; the users table still counts them
            self._first_contact(frm, now)
            return self._command(frm, verb, rest, now)
        if self._first_contact(frm, now):       # whatever they sent first, they get the basics
            if verb in ("?", "h", "help") or verb not in COMMANDS:
                return self.welcome, f"{self.label(frm)}: first message (welcome)"
            reply, event = self._command(frm, verb, rest, now)
            return f"{self.welcome}\n\n{reply}" if reply else self.welcome, f"{event} (first message, welcome)"
        return self._command(frm, verb, rest, now)

    def is_command(self, text):
        """True when TEXT is a whole BBS command (commands-only mode, on a
        personal node, 2026-12-13). The first word alone isn't enough: "I
        think so" would get the info and "R u there" a refusal. So the verb's
        own shape must hold: ?, L, W, I and B alone; R, D, X and B with a
        number; S, S! and SR with an address first (an alias, a !nodeid, a
        short name heard here, or who@PO) and words after; P with one of the
        boards and words after. The long forms (help, info, who) don't count:
        "help" from a friend is theirs, not a request for the menu."""
        verb, _, rest = " ".join(str(text or "").split()).partition(" ")
        verb = verb.lower()
        if not rest:
            return verb in ("?", "l", "w", "i", "b")
        if verb in ("r", "d", "x", "b"):
            return _digits(rest)
        word, _, more = rest.partition(" ")
        if not more:
            return False
        if verb == "p":
            return word.lower() in self.boards
        if verb in ("s", "s!", "sr"):
            node, at, po = word.lower().lstrip("@").partition("@")
            if at:
                return bool(node) and bool(PO_NAME.match(po))
            try:
                self.resolve(word)
            except ValueError:
                return False
            return True
        return False

    def _first_contact(self, frm, now):
        """True once per node, ever: the first message it sends."""
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO users (node, first_t) VALUES (?, ?)",
                                   (frm, _t(now))).rowcount == 1

    def _command(self, frm, verb, rest, now):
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
            if verb == "x":
                return self._take_down(frm, rest)
            if verb in ("l", "r", "d", "s", "s!", "sr") and self.offline:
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
            if verb == "sr":
                return self._send_radio(frm, rest, now)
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
        mine = [b for b in self.boards if self.may_post(frm, b)]
        if mine:
            lines.append(f"P board text ({', '.join(mine)}); X n takes yours down")
        if self.route:
            lines.append(f"S who@PO to any post office (through {self.peers.get(self.route, self.route)})")
        elif self.peers:
            lines.append(f"S who@PO to another post office ({', '.join(sorted(self.peers.values()))})")
        if self.rf_peers:
            lines.append("SR who@PO: the same, and by ham radio if the internet is down (in the clear)")
        if frm in self.sysops:
            lines.append("S! urgent mail")
        return "\n".join(lines)

    def may_post(self, frm, board):
        who = self.posting.get(board)
        return frm in self.sysops or who == "everyone" or (who == "members" and self.is_member(frm))

    def _who(self, now):
        recent = sorted(((t, n) for n, t in self.heard.items() if t > now - WHO_WINDOW_S and n != self.me),
                        reverse=True)
        if not recent:
            return "Nobody heard in the last hour."
        return "Heard: " + ", ".join(f"{self.label(n)} {_ago(now - t)}" for t, n in recent[:12])

    def _number(self, rest):
        if not _digits(rest):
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
            try:
                subj = self._open(mid, "subject", subj, sealed, sender, frm, t, urgent)
            except bbs_seal.SealError:
                subj = UNREADABLE
            mark = "!" if urgent and read_t is None else "*" if read_t is None else " "
            out.append(f"{mark}{mid} {self.label(sender)} {_date(t, '%m-%d')} {subj}")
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
        try:
            subj = self._open(mid, "subject", subj, sealed, sender, frm, t, urgent)
            body = self._open(mid, "body", body, sealed, sender, frm, t, urgent)
        except bbs_seal.SealError:      # not marked read: its notices and retention stay as they were
            raise ValueError(f"Mail {mid} can't be read; the operator will see why.") from None
        self.db.execute("UPDATE mail SET read_t = ? WHERE id = ? AND read_t IS NULL", (now, mid))
        self.db.commit()
        head = f"#{mid} {'URGENT ' if urgent else ''}from {self.label(sender)} " \
               f"{_date(t, '%m-%d %H:%M')}"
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
        who, msg = (rest.split(None, 1) + ["", ""])[:2]     # any space or newline ends WHO: no words in the refusal
        if not who or not msg.strip():
            raise ValueError("S who subject / text")
        if "@" in who:
            if urgent:
                raise ValueError("Urgent mail stays on this post office. Use S.")
            return self._send_remote(frm, who, msg, now)
        to = self.resolve(who)
        if to == self.me:
            raise ValueError("That's the BBS itself.")
        if not self.is_member(frm) and to not in self.sysops:
            raise ValueError("Mail here is for members. You can mail a sysop.")
        subj, body = self._subject_body(msg)
        now = _t(now)
        with self.db:          # the placeholder row, its seal and the update commit together or not at all
            mid = self._insert_mail(frm, to, subj, body, now, urgent)
        self.last_mail_to = to
        return (f"Mail {mid} to {self.label(to)} kept; they'll be told when heard.",
                f"{self.label(frm)}: S{'!' if urgent else ''} to {self.label(to)}")

    def _insert_mail(self, frm, to, subj, body, now, urgent):
        cur = self.db.execute("INSERT INTO mail (frm, to_id, subject, body, t, urgent, sealed) "
                              "VALUES (?, ?, '', '', ?, ?, ?)", (frm, to, now, int(urgent),
                                                                 int(self.sealer is not None)))
        mid = cur.lastrowid
        if self.sealer:        # sealed with its own row id, in the same transaction as the insert
            subj = self.sealer.seal(subj, _ad(self.mailbox, mid, "subject", frm, to, now, urgent))
            body = self.sealer.seal(body, _ad(self.mailbox, mid, "body", frm, to, now, urgent))
        if self.db.execute("UPDATE mail SET subject = ?, body = ? WHERE id = ?", (subj, body, mid)).rowcount != 1:
            raise sqlite3.DatabaseError("the new mail's row went missing")
        return mid

    # --- other post offices (bbs_fed.py; SPEC.md section 7)

    @staticmethod
    def _subject_body(msg):
        subj, sep, body = msg.partition(" / ")
        if not sep:
            subj, body = "(no subject)", msg
        subj, body = subj.strip() or "(no subject)", body.strip()
        if len(subj.encode()) > SUBJECT_MAX:
            subj = _cut(subj, SUBJECT_MAX)
        if len(body.encode()) > MAIL_BODY_MAX:
            raise ValueError(f"Too long: {len(body.encode())} bytes, the most is {MAIL_BODY_MAX}.")
        return subj, body

    def _send_radio(self, frm, rest, now):
        """SR who@PO subject / text: mail that may go by ham radio at a sked
        if the internet lane hasn't delivered it by then. The sender says yes
        here, at the point of sending: over the air it goes in the clear."""
        who, msg = (rest.split(None, 1) + ["", ""])[:2]
        if not who or not msg.strip() or "@" not in who:
            raise ValueError("SR who@PO subject / text")
        po = who.rpartition("@")[2].lower()
        if po in self.peers and po not in self.rf_peers:
            raise ValueError(f"No ham radio link to {self.peers[po]}. Use S.")
        reply, event = self._send_remote(frm, who, msg, now,
                                         rf=RF_RELEASED if frm in self.auto_release else RF_HELD)
        held = frm not in self.auto_release
        return (reply + " If the internet is down, it goes by ham radio at the next sked, in the clear"
                + (", once the operator releases it." if held else "."), event + " (radio OK)")

    def _send_remote(self, frm, who, msg, now, rf=RF_NONE):
        name, _, po = who.rpartition("@")
        peer, dest = self.peers.get(po.lower()), None
        if peer is None and self.route and self.route in self.peers and bbs_fed_name(po):
            peer, dest = self.peers[self.route], po          # through the hub, which knows the rest
        if peer is None:
            known = ", ".join(sorted(self.peers.values())) or "none"
            raise ValueError(f"No post office {po}. Post offices: {known}.")
        if not self.is_member(frm):
            raise ValueError("Mail to other post offices is for members.")
        to = self._resolve_at(dest or peer, name)
        subj, body = self._subject_body(msg)
        payload = {"kind": "mail", "frm": frm, "frm_short": self.label(frm), "to": to,
                   "subject": subj, "body": body, "t": _t(now)}
        if dest:
            payload.update(dest_po=dest, hops=0)
        self._enqueue(peer, frm, payload, now, rf)
        where = f"{name}@{dest}" if dest else f"{name}@{peer}"
        return (f"Mail to {where} queued; it goes over the network" + (f" through {peer}." if dest else f" to {peer}."),
                f"{self.label(frm)}: S to {self.label(to + '@' + (dest or peer))}")

    def _resolve_at(self, peer, name):
        w = name.lower().lstrip("@")
        if NODE_ID.match(w):
            return w
        hits = [r[0] for r in self.db.execute("SELECT node FROM directory WHERE po = ? AND lower(short) = ?",
                                              (peer, w))]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ValueError(f"{len(hits)} at {peer} are {name}. Use the !id.")
        raise ValueError(f"No one called {name} at {peer} that I know of. Use their !nodeid.")

    def _enqueue(self, peer, frm, payload, now, rf=RF_NONE, oid=None):
        oid = oid or secrets.token_hex(16)
        text = json.dumps(payload, separators=(",", ":"))
        if self.sealer:          # the outbox holds a mail's words: sealed like the mailbox
            text = self.sealer.seal(text, f"outbox|{self.mailbox}|{oid}|{peer}|{frm}".encode())
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO outbox (id, po, frm, payload, sealed, t, tries, next_t, rf) "
                            "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)", (oid, peer, frm, text, int(self.sealer is not None),
                                                                   _t(now), _t(now), rf))
        return oid

    def outbox_due(self, now, limit=20):
        """[(id, po, payload)] to forward now. One that won't open is dropped
        and said (it can't be sent, and retrying won't change that)."""
        out = []
        for oid, po, frm, text, sealed in self.db.execute(
                "SELECT id, po, frm, payload, sealed FROM outbox WHERE next_t <= ? ORDER BY next_t LIMIT ?",
                (now, limit)).fetchall():
            try:
                if sealed:
                    if self.sealer is None:
                        continue                         # offline: it waits for the key
                    text = self.sealer.open(text, f"outbox|{self.mailbox}|{oid}|{po}|{frm}".encode())
                elif self.sealer is not None:
                    raise bbs_seal.SealError("in clear in a sealed outbox")
                out.append((oid, po, json.loads(text)))
            except (bbs_seal.SealError, ValueError):
                with self.db:
                    self.db.execute("DELETE FROM outbox WHERE id = ?", (oid,))
        return out

    def outbox_sent(self, oid):
        with self.db:
            self.db.execute("DELETE FROM outbox WHERE id = ?", (oid,))

    def outbox_retry(self, oid, payload, now, why):
        """A forward that didn't go: try again later, or after FWD_GIVE_UP_S
        bounce it to its sender. Returns "bounced" or None."""
        row = self.db.execute("SELECT po, t, tries FROM outbox WHERE id = ?", (oid,)).fetchone()
        if row is None:
            return None
        po, t, tries = row
        if now - t >= FWD_GIVE_UP_S:
            self.outbox_bounce(oid, payload, po, now, f"not delivered in {int(FWD_GIVE_UP_S // 86400)} days: {why}")
            return "bounced"
        wait = FWD_BACKOFF_S[min(tries, len(FWD_BACKOFF_S) - 1)]
        with self.db:
            self.db.execute("UPDATE outbox SET tries = tries + 1, next_t = ? WHERE id = ?", (_t(now + wait), oid))
        return None

    def outbox_bounce(self, oid, payload, po, now, why):
        """Out of the outbox, and back to its sender: from postmaster when the
        sender is ours; mail a hub relayed for another post office goes back
        to the post office it came from, as mail from this BBS (review
        2026-12-13: it was dropped, after the hub had said ok). A bounce
        that can't be delivered is dropped, never bounced again. Returns
        True if a bounce was written."""
        with self.db:
            self.db.execute("DELETE FROM outbox WHERE id = ?", (oid,))
            if payload.get("kind") != "mail" or self.offline or payload.get("bounce"):
                return False
            where = payload.get("dest_po") or po
            if payload.get("origin_po"):
                back = self.peers.get(str(payload["origin_po"]).lower())
                if back is None or not self.me or not NODE_ID.match(str(payload.get("frm", ""))):
                    return False
                self._enqueue(back, self.me, {
                    "kind": "mail", "frm": self.me, "frm_short": "PM", "to": payload["frm"], "subject": "Undelivered",
                    "body": f"Your mail \"{_cut(str(payload.get('subject', '')), 60)}\" to "
                            f"{payload.get('to', '?')}@{where} couldn't be delivered ({_cut(str(why), 100)}).",
                    "t": now, "bounce": True}, now)
                return True
            self._insert_mail(POSTMASTER, payload["frm"], "Undelivered",
                              f"Your mail \"{payload.get('subject', '')}\" to {self.label(payload['to'] + '@' + where)} "
                              f"couldn't be delivered ({_cut(str(why), 100)}).", _t(now), False)
        return True

    def outbox_for(self, peer, limit=10):
        """[(id, payload)] waiting for PEER, a post office that dials us (no
        address): handed over in our reply when it checks in, kept until it
        acks them (outbox_acked)."""
        out = []
        for oid, po, frm, text, sealed in self.db.execute(
                "SELECT id, po, frm, payload, sealed FROM outbox WHERE po = ? ORDER BY t LIMIT ?",
                (peer, limit)).fetchall():
            try:
                p = self._outbox_open(oid, po, frm, text, sealed)
            except (bbs_seal.SealError, ValueError):
                continue
            if p is not None:
                out.append((oid, p))
        return out

    def outbox_acked(self, peer, acks, now):
        """PEER took these (acks: [{"id", "no": why?}]): out of the outbox;
        one it refused for good goes back to its sender."""
        n = 0
        for a in acks[:50] if isinstance(acks, list) else []:
            oid = str((a or {}).get("id", "")) if isinstance(a, dict) else ""
            row = self.db.execute("SELECT po, frm, payload, sealed FROM outbox WHERE id = ? AND po = ?",
                                  (oid, peer)).fetchone()
            if row is None:
                continue
            n += 1
            if a.get("no"):
                try:
                    p = self._outbox_open(oid, row[0], row[1], row[2], row[3]) or {}
                except (bbs_seal.SealError, ValueError):
                    p = {}
                self.outbox_bounce(oid, p, peer, now, f"{peer} refused it: {a['no']}")
            else:
                self.outbox_sent(oid)
        return n

    def _outbox_open(self, oid, po, frm, text, sealed):
        if sealed:
            if self.sealer is None:
                return None
            text = self.sealer.open(text, f"outbox|{self.mailbox}|{oid}|{po}|{frm}".encode())
        elif self.sealer is not None:
            raise bbs_seal.SealError("in clear in a sealed outbox")
        return json.loads(text)

    def rf_held(self):
        """Radio mail waiting for the operator's release: [{id, po, from, to,
        subject, body, t}]. Words included: the operator reads what goes out
        under their call (47 CFR 97.219(d)). For the operator's page only."""
        out = []
        for oid, po, frm, text, sealed, t in self.db.execute(
                "SELECT id, po, frm, payload, sealed, t FROM outbox WHERE rf = ? ORDER BY t", (RF_HELD,)).fetchall():
            try:
                p = self._outbox_open(oid, po, frm, text, sealed)
            except (bbs_seal.SealError, ValueError):
                continue
            if p is not None:
                out.append({"id": oid, "po": po, "from": self.label(frm), "to": self.label(p["to"] + "@" + po),
                            "subject": p.get("subject", ""), "body": p.get("body", ""), "t": t})
        return out

    def rf_release(self, oid):
        """Release held radio mail OID (or "all"): it goes at the next sked
        if the internet hasn't taken it by then. The number released."""
        with self.db:
            if oid == "all":
                return self.db.execute("UPDATE outbox SET rf = ? WHERE rf = ?", (RF_RELEASED, RF_HELD)).rowcount
            return self.db.execute("UPDATE outbox SET rf = ? WHERE id = ? AND rf = ?",
                                   (RF_RELEASED, str(oid), RF_HELD)).rowcount

    def rf_counts(self, peer=None):
        """(held, released) radio mail, for PEER or all."""
        q, a = "SELECT rf, COUNT(*) FROM outbox WHERE rf > 0", []
        if peer:
            q, a = q + " AND po = ?", [peer]
        got = dict(self.db.execute(q + " GROUP BY rf", a).fetchall())
        return got.get(RF_HELD, 0), got.get(RF_RELEASED, 0)

    def rf_batch(self, peer, limit=50):
        """Released radio mail for PEER: [mail dict for bbs_rf.render], each
        with its outbox id as "id"."""
        out = []
        for oid, po, frm, text, sealed in self.db.execute(
                "SELECT id, po, frm, payload, sealed FROM outbox WHERE po = ? AND rf = ? ORDER BY t LIMIT ?",
                (peer, RF_RELEASED, limit)).fetchall():
            try:
                p = self._outbox_open(oid, po, frm, text, sealed)
            except (bbs_seal.SealError, ValueError):
                continue
            if p is not None:
                out.append({"id": oid, "frm": p["frm"], "frm_short": p.get("frm_short", ""), "to": p["to"],
                            "dest_po": p.get("dest_po") or "",   # through a hub: where it's going (review 2026-12-13)
                            "subject": p["subject"], "body": p["body"], "t": float(p["t"])})
        return out

    def rf_done(self, oids, mid):
        """Mail in a batch in Pat's outbox as message MID: kept (the internet
        lane may still take it; the receiver keeps one) until rf_settle sees
        Pat sent it. Deleting it here lost mail when a sked never happened
        (review 2026-12-13)."""
        with self.db:
            self.db.executemany("UPDATE outbox SET rf = ?, rf_mid = ? WHERE id = ?", [(RF_QUEUED, mid, o) for o in oids])

    def rf_queued(self, peer):
        """{Pat MID: count} of batches for PEER waiting on Pat."""
        return dict(self.db.execute("SELECT rf_mid, COUNT(*) FROM outbox WHERE po = ? AND rf = ? GROUP BY rf_mid",
                                    (peer, RF_QUEUED)).fetchall())

    def rf_settle(self, mid, sent):
        """Pat's batch MID left its outbox: SENT, out of ours; not sent (the
        operator deleted it), back to released for the next sked."""
        with self.db:
            if sent:
                return self.db.execute("DELETE FROM outbox WHERE rf = ? AND rf_mid = ?", (RF_QUEUED, mid)).rowcount
            return self.db.execute("UPDATE outbox SET rf = ?, rf_mid = NULL WHERE rf = ? AND rf_mid = ?",
                                   (RF_RELEASED, RF_QUEUED, mid)).rowcount

    def outbox_count(self):
        return self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def fed_unseen(self, mid):
        """MID wasn't taken after all (mail offline, an error): let it come again."""
        with self.db:
            self.db.execute("DELETE FROM fed_seen WHERE id = ?", (mid,))

    def fed_seen(self, mid, now):
        """True if frame MID was already taken (ack it again, don't act)."""
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO fed_seen (id, t) VALUES (?, ?)",
                                   (mid, _t(now))).rowcount == 0

    def directory_out(self):
        """This post office's users, for its peers: node id and short name."""
        rows = self.db.execute("SELECT node FROM users ORDER BY first_t DESC LIMIT ?", (DIRECTORY_SEND_MAX,)).fetchall()
        # Only users whose short name we know: an entry is for finding someone by name (by !id
        # needs none), and a blank one would replace a good one at the peer (seen 2026-12-13 in
        # bbs_fed_test: a restarted PO sent its directory before the node list came in).
        out = []
        for (n,) in rows:
            short = (self.nodes.get(n) or {}).get("short", "")
            if NODE_ID.match(n) and short:
                out.append({"id": n, "short": short})
        return out

    def receive(self, po, body, now, mid=None):
        """A frame's body from peer PO: ("ok", None) or ("no", why). Mail
        lands in the recipient's box here; self.last_mail_to says whose.
        Mail for another post office (dest_po) is passed on, keeping its id
        MID, when this is a relay and that post office is a peer of ours."""
        kind = body.get("kind")
        if kind in ("ping", "poll"):            # a check, or a post office checking in: nothing to do here
            return "ok", None
        dest = body.get("dest_po")
        if kind == "mail" and dest and self.po and str(dest).lower() != self.po.lower():
            return self._relay(po, body, now, mid)
        if kind == "dir":
            users = body.get("users")
            if not isinstance(users, list):
                return "no", "bad directory"
            rows = [(po, str(u.get("id", "")).lower(), str(u.get("short") or "")[:8], _t(now))
                    for u in users[:DIRECTORY_MAX] if isinstance(u, dict) and NODE_ID.match(str(u.get("id", "")).lower())]
            with self.db:
                self.db.execute("DELETE FROM directory WHERE po = ?", (po,))
                self.db.executemany("INSERT OR REPLACE INTO directory (po, node, short, t) VALUES (?, ?, ?, ?)", rows)
            return "ok", None
        if kind != "mail":
            return "no", "unknown kind"
        if self.offline:
            return "no", "mail offline here"
        frm, to = str(body.get("frm", "")).lower(), str(body.get("to", "")).lower()
        subj, text = body.get("subject"), body.get("body")
        if not (NODE_ID.match(frm) and NODE_ID.match(to) and isinstance(subj, str) and isinstance(text, str)):
            return "no", "bad mail"
        if to == self.me:
            return "no", "that's the BBS itself"
        if not self.is_member(to):
            return "no", "not a member here"
        if len(subj.encode()) > SUBJECT_MAX or len(text.encode()) > MAIL_BODY_MAX:
            return "no", "too long"
        short = str(body.get("frm_short") or "")[:8]
        origin = str(body.get("origin_po") or po)          # relayed: the post office it started at
        if not bbs_fed_name(origin):
            return "no", "bad mail"
        if body.get("origin_po") is not None and po.lower() != (self.route or ""):
            # Only the hub we route through passes on others' mail: any other peer naming an
            # origin would be speaking for a post office it isn't (review 2026-12-13).
            return "no", "only our hub passes on other post offices' mail"
        with self.db:
            if short:
                self.db.execute("INSERT OR IGNORE INTO directory (po, node, short, t) VALUES (?, ?, ?, ?)",
                                (origin, frm, short, _t(now)))
            self._insert_mail(f"{frm}@{origin}", to, subj, text, _t(now), False)
        self.last_mail_to = to
        return "ok", None

    def _relay(self, po, body, now, mid):
        if not self.relay:
            return "no", "this post office doesn't relay"
        hops = body.get("hops") or 0
        if not isinstance(hops, int) or isinstance(hops, bool) or hops < 0:
            return "no", "bad mail"
        if hops >= 1:
            return "no", "relayed once already"
        nxt = self.peers.get(str(body["dest_po"]).lower())
        if nxt is None:
            return "no", f"no post office {_cut(str(body['dest_po']), 16)} here"
        if nxt.lower() == po.lower():
            return "no", "that's where it came from"
        if not (isinstance(mid, str) and re.fullmatch(r"[0-9a-f]{32}", mid)):
            return "no", "bad mail"
        fwd = {k: body[k] for k in ("kind", "frm", "frm_short", "to", "subject", "body", "t", "dest_po") if k in body}
        if not (NODE_ID.match(str(fwd.get("frm", ""))) and NODE_ID.match(str(fwd.get("to", "")))):
            return "no", "bad mail"
        fwd.update(origin_po=body.get("origin_po") or po, hops=hops + 1)
        self._enqueue(nxt, f"{fwd['frm']}@{fwd['origin_po']}", fwd, now, oid=mid)   # the same id: kept once at the end
        return "ok", None

    def directory_all(self, but=None):
        """{po: [{"id", "short"}]} this post office knows of, its own users
        under its own name: what a hub hands a spoke. BUT is left out (the
        spoke knows its own)."""
        out = {self.po: self.directory_out()} if self.po else {}
        n = sum(len(v) for v in out.values())
        for po, node, short in self.db.execute("SELECT po, node, short FROM directory ORDER BY t DESC").fetchall():
            if n >= DIRECTORY_SEND_MAX:
                break
            if short and (but is None or po.lower() != but.lower()) and po != self.po:
                out.setdefault(po, []).append({"id": node, "short": short})
                n += 1
        return out

    def receive_dirs(self, via, dirs, now):
        """A hub's directory_all: each post office's entries replace that
        post office's, except our own name's and VIA's own (it sends its own
        users under its name, which is VIA)."""
        if not isinstance(dirs, dict):
            return
        for po, users in list(dirs.items())[:50]:
            if bbs_fed_name(po) and (not self.po or po.lower() != self.po.lower()):
                self.receive(po, {"kind": "dir", "users": users}, now)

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
        board, text = (rest.split(None, 1) + ["", ""])[:2]
        board = board.lower()
        if board in self.boards and not self.may_post(frm, board):
            open_ = [b for b in self.boards if self.may_post(frm, b)]
            raise ValueError(f"Posting on {board} is for sysops." + (f" You can post on {', '.join(open_)}."
                                                                      if open_ else ""))
        if frm not in self.sysops:
            n = self.db.execute("SELECT COUNT(*) FROM bulletins WHERE frm = ? AND t > ?", (frm, now - 86400)).fetchone()[0]
            if n >= POST_DAY_MAX:
                raise ValueError(f"That's {POST_DAY_MAX} posts today; try again tomorrow.")
        bid = self.post(frm, board, text, now)
        return f"Posted {bid} on {board}. X {bid} takes it down.", f"{self.label(frm)}: P {board} (bulletin {bid})"

    def _take_down(self, frm, rest):
        bid = self._number(rest)
        row = self.db.execute("SELECT frm FROM bulletins WHERE id = ?", (bid,)).fetchone()
        if row is None or (row[0] != frm and frm not in self.sysops):
            raise ValueError(f"No bulletin {bid} of yours. B lists them.")
        self.delete_bulletin(bid)
        return f"Took down {bid}.", f"{self.label(frm)}: X {bid}"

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
        rows = self.db.execute("SELECT id, urgent, subject, sealed, frm, t FROM mail WHERE to_id = ? AND read_t IS NULL",
                               (nid,)).fetchall()
        rows = [r for r in rows if self._opens(r[0], r[2], r[3], r[4], nid, r[5], r[1])]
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

    def _opens(self, mid, subj, sealed, frm, to, t, urgent):
        """Whether a mail is real mail here (with a key: it opens for its row,
        so its urgency and recipient are as sealed). Notices count only these."""
        try:
            self._open(mid, "subject", subj, sealed, frm, to, t, urgent)
            return True
        except bbs_seal.SealError:
            return False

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
        c = 0
        if not self.offline:   # offline: keep every mail while the key is being put back
            c = self.db.execute("DELETE FROM mail WHERE (read_t IS NOT NULL AND read_t < ?) OR t < ?",
                                (now - self.keep_read_s, now - MAIL_KEEP_S)).rowcount
        c += self.db.execute("DELETE FROM bulletins WHERE t < ?", (now - BULLETIN_KEEP_S,)).rowcount
        self.db.execute("DELETE FROM fed_seen WHERE t < ?", (now - FED_SEEN_KEEP_S,))
        self.db.execute("DELETE FROM directory WHERE t < ?", (now - DIRECTORY_KEEP_S,))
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
                "boards": self.boards, "outbox": self.outbox_count(), "po": self.po,
                "rf_held": self.rf_counts()[0],
                "peers": sorted(self.peers.values()),
                "mail": "offline: " + self.offline if self.offline else "sealed" if self.sealer else "in clear"}

    def close(self):
        self.db.close()
