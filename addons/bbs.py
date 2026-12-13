"""BBS: a mailbox and bulletin board that people reach by direct message to a
Meshtastic node of its own (bbs_core.py has the commands and the mailbox).

Anyone on the mesh DMs the BBS node from any Meshtastic app and sends a
command (? lists them): their mail (L, R n, D n), sending mail (S who
subject / text), bulletins (B, B n), who is around (W). Mail waits on this
host; its recipient is told "N new mail" when their node is next heard,
and again until the notice is acked (bbs_core: notices).

It runs mesh_bridge.py on its own node, as the Mesh tab does on its own,
under the same venv. The BBS node must not be one the Mesh add-on uses (two
bridges would fight over one radio): start() refuses a port the Mesh
block also lists.

Config (the host file's addons block):
    "bbs": {"enabled": true,
            "port": "usb:1A2B3C4D5E6F7A8B",            the node: as the Mesh block's port
            "python": "~/.local/share/venvs/meshtastic/bin/python",
            "keys": ["HomeNet=~/.config/ranch-radio/keys/homenet"],
            "db": "~/.local/state/radio-remote/bbs.sqlite",
            "name": "Ranch Radio BBS", "info": "...",
            "boards": ["general", "news", "urgent"],
            "posting": {"urgent": "sysops"},           who may post where: everyone, members or sysops
                                                        (default: urgent sysops, the rest everyone)
            "aliases": {"base": "!0000beef"},
            "sysops": ["!0000beef"],                   post anywhere, take down any post, urgent mail
            "members": ["!0000beef", "!0000cafe"],     absent: anyone may use mail
            "key": "~/.config/radio-remote/bbs-mail.key",   mail sealed with it (made on first start)
            "keep_read_days": 30}                       read mail kept this long

On the air, it only ever answers: a reply to a DM, and a new-mail notice to
a node that has mail waiting. It never broadcasts. Airtime (SPEC P4): one
packet every SEND_GAP_S, at most HOUR_MAX an hour (urgent notices aside),
a reply at most bbs_core.REPLY_PARTS_MAX packets, a queue of QUEUE_MAX;
past those, a reply is dropped and the page says so.

Mail is sealed in the database (bbs_seal.py; the file is mode 600 too):
a backup or copy of the file without the key can't be read. The key is made
on the first start, in "key" (mode 600, beside the host config by default;
point it at an encrypted folder for more), and must stay readable by its
owner only or mail goes offline. Keep a copy of it: without it the mail
kept so far can't be read. The key is made only while the mailbox has never
been sealed (and never because the mailbox couldn't be read), so a key that
goes missing later is never quietly replaced: mail goes OFFLINE (bbs_core)
and /healthz says why, until it is put back. Mail kept in clear is sealed
only when the key was made this start, so a clear copy swapped in for a
sealed mailbox is not adopted.
The BBS itself reads every mail (it has to, to send it on), and the page
shows who has mail and how much, never what it says.

The page: the node and its link, the queue and the hour's packets, the
mailboxes (counts), the bulletins (post and delete, as "station"), and
what was asked of it lately.
"""

import asyncio
import json
import logging
import os
import re
import stat
import sys
import time
from collections import deque
from pathlib import Path

from . import Addon

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import bbs_core  # noqa: E402
import bbs_fed  # noqa: E402
import bbs_seal  # noqa: E402

log = logging.getLogger("addons.bbs")

RESTART_S = (5.0, 15.0, 60.0)   # wait before restarting the bridge, growing while the node stays away
SEND_GAP_S = 3.0                # between packets we send: give the channel room
HOUR_MAX = 120                  # packets an hour, urgent notices aside
QUEUE_MAX = 50
ACTIVITY_KEEP = 100
DOWN_GRACE_S = 300              # not connected this long: a line in /healthz
PRUNE_EVERY_S = 3600
FWD_EVERY_S = 5.0               # look at the outbox this often (and at once when mail is queued)
FWD_IO_S = 10.0                 # connect, send, and read the reply within this
DIR_EVERY_S = 6 * 3600          # tell peers who our users are this often
FED_CONNS_MAX = 4               # peer connections taken at once
FED_IN_HOUR_MAX = 200           # frames taken from one peer an hour
NODE_ID = re.compile(r"^![0-9a-f]{8}$")


def _ids(opts, key):
    v = opts.get(key)
    if v is None:
        return None
    if not isinstance(v, list) or not all(isinstance(x, str) and NODE_ID.match(x.lower()) for x in v):
        raise ValueError(f"bbs {key}: a list of node ids like \"!0000beef\"")
    return [x.lower() for x in v]


def _short(err):
    """A bridge error for the page and log: one line, bounded (it never
    needs a DM's words to say what went wrong)."""
    return " ".join(str(err or "error").split())[:60]


def _ports(spec):
    return {p.strip() for p in str(spec or "").split(",") if p.strip()}


class Bbs(Addon):
    name = "bbs"
    label = "BBS"
    title = "Mailbox and bulletin board on a Meshtastic node"
    group = "messaging"
    css = True

    def __init__(self, host, opts):
        super().__init__(host, opts)
        if not opts.get("port"):
            raise ValueError("bbs needs a \"port\": the BBS's own node (as the Mesh block's port)")
        keys = opts.get("keys") or []
        if not isinstance(keys, list) or not all(isinstance(k, str) and "=" in k for k in keys):
            raise ValueError("bbs keys: a list of \"NAME=FILE\"")
        self.cmd = [os.path.expanduser(opts.get("python", "~/.local/share/venvs/meshtastic/bin/python")),
                    os.path.expanduser(opts.get("bridge", str(HERE / "mesh_bridge.py"))), opts["port"]]
        for k in keys:
            self.cmd += ["--key", os.path.expanduser(k)]
        self.db_path = os.path.expanduser(opts.get("db", "~/.local/state/radio-remote/bbs.sqlite"))
        key = opts.get("key", "~/.config/radio-remote/bbs-mail.key")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("bbs key: the key file's path")
        self.key_path = os.path.expanduser(key)
        keep = opts.get("keep_read_days", 30)
        if not (isinstance(keep, int) and not isinstance(keep, bool) and 1 <= keep <= 365):
            raise ValueError("bbs keep_read_days: a whole number of days, 1 to 365")
        boards = opts.get("boards")
        if boards is not None and not (isinstance(boards, list) and boards and all(
                isinstance(b, str) and bbs_core.BOARD.match(b.lower()) for b in boards)):
            raise ValueError("bbs boards: a list of short lower-case names")
        posting = opts.get("posting") or {}
        if not isinstance(posting, dict) or not all(isinstance(k, str) and v in bbs_core.POSTERS
                                                    for k, v in posting.items()):
            raise ValueError("bbs posting: {\"board\": \"everyone\" | \"members\" | \"sysops\"}")
        aliases = opts.get("aliases") or {}
        if not isinstance(aliases, dict) or not all(isinstance(v, str) and NODE_ID.match(v.lower())
                                                    for v in aliases.values()):
            raise ValueError("bbs aliases: {\"name\": \"!nodeid\"}")
        self.cfg = {"name": opts.get("name"), "info": opts.get("info"), "boards": boards, "aliases": aliases,
                    "sysops": _ids(opts, "sysops") or [], "members": _ids(opts, "members"), "posting": posting,
                    "keep_read_days": keep}
        self.fed = self._fed_opts(opts.get("post_office"))
        if self.fed:
            self.cfg.update(po=self.fed["name"], peers=[p["name"] for p in self.fed["peers"]])
        self.core = None
        self.activity = deque(maxlen=ACTIVITY_KEEP)
        self._reset()

    @staticmethod
    def _fed_opts(po):
        """The "post_office" block, checked: {"name", "listen": (host, port) or None,
        "peers": [{"name", "addr": (host, port), "key"}]}, or None."""
        if po is None:
            return None
        def hostport(v, what):
            host, _, port = str(v or "").rpartition(":")
            if not host or not port.isdigit() or not 0 < int(port) < 65536:
                raise ValueError(f"bbs post_office {what}: \"HOST:PORT\"")
            return host.strip("[]"), int(port)
        if not isinstance(po, dict) or not bbs_fed.PO_NAME.match(str(po.get("name", ""))):
            raise ValueError("bbs post_office name: up to 16 letters, digits, - or _")
        peers = po.get("peers") or []
        if not isinstance(peers, list):
            raise ValueError("bbs post_office peers: a list")
        out = []
        for p in peers:
            if not (isinstance(p, dict) and bbs_fed.PO_NAME.match(str(p.get("name", "")))
                    and isinstance(p.get("key"), str) and p["key"].strip()):
                raise ValueError("bbs post_office peers: [{\"name\", \"addr\": \"HOST:PORT\", \"key\": FILE}]")
            if p["name"].lower() == po["name"].lower() or p["name"].lower() in {x["name"].lower() for x in out}:
                raise ValueError(f"bbs post_office peers: {p['name']} twice, or our own name")
            out.append({"name": p["name"], "addr": hostport(p.get("addr"), "peers addr"),
                        "key": os.path.expanduser(p["key"])})
        listen = hostport(po["listen"], "listen") if po.get("listen") else None
        return {"name": po["name"], "listen": listen, "peers": out}

    def _reset(self):
        self.proc = None
        self.connected, self.error = False, None
        self.down_t = time.time()
        self.me = None
        self.queue = deque()
        self.sent_t = deque()           # when each packet went, for HOUR_MAX
        self._ref = 0
        self._by_ref = {}               # send ref -> item
        self._by_id = {}                # packet id -> item (acks)
        self._closing = False
        self._task = self._sender = None
        self._wake = asyncio.Event()
        self._fwd_wake = asyncio.Event()
        self._fed_tasks = []
        self._server = None
        self.peer_keys = {}             # peer name (lower) -> Sealer
        self.peer_errors = {}           # peer name -> why it can't be used, or its last failure
        self._in_t = {}                 # peer name -> deque of when its frames came (FED_IN_HOUR_MAX)
        self._conns = asyncio.Semaphore(FED_CONNS_MAX)

    # --- lifecycle

    def _clash(self):
        """Why this node can't be ours: the Mesh add-on lists it too."""
        addons = getattr(self.host, "addons", None)
        mesh = addons.get("mesh") if addons else None
        if mesh is None:
            return None
        theirs = _ports(mesh.opts.get("port"))
        for r in mesh.opts.get("radios") or []:
            theirs |= _ports(r.get("port"))
        both = _ports(self.opts["port"]) & theirs
        return f"the Mesh add-on uses {', '.join(sorted(both))} too" if both else None

    async def start(self):
        why = self._clash()
        if why:
            raise RuntimeError(why)
        self._reset()
        os.makedirs(os.path.dirname(self.db_path), mode=0o700, exist_ok=True)
        self._private_db()
        state, detail = bbs_core.mailbox_state(self.db_path)
        key, why, made = None, None, False
        try:      # a new key only for a mailbox never sealed: never a quiet swap for a lost one, nor on a read error
            key, made = bbs_seal.load_key(self.key_path, create=state in ("absent", "clear"))
        except bbs_seal.SealError as e:
            why = str(e)
        if state == "unknown" and key is None:
            why = f"{detail}; {why}" if why else detail
        self.core = bbs_core.Bbs(self.db_path, self.cfg, key=key, key_why=why, seal_clear=made)
        if self.core.offline:
            log.error("BBS mail is offline: %s", self.core.offline)
            self._note(f"mail offline: {self.core.offline}")
        elif self.core.sealed_now:
            self._note(f"sealed {self.core.sealed_now} mail kept in clear before")
        if self.core.clear_refused:
            log.warning("BBS mailbox: %d mail in clear in a sealed mailbox, not read as mail", self.core.clear_refused)
            self._note(f"{self.core.clear_refused} mail in clear in a sealed mailbox: not read as mail")
        self.core.prune(time.time())
        self._task = asyncio.create_task(self._supervise(), name="bbs-bridge")
        self._sender = asyncio.create_task(self._send_loop(), name="bbs-send")
        if self.fed:
            await self._fed_start()

    async def _fed_start(self):
        for p in self.fed["peers"]:
            try:
                self.peer_keys[p["name"].lower()] = bbs_seal.Sealer(bbs_seal.load_key(p["key"])[0])
            except bbs_seal.SealError as e:            # that peer is off until its key is there; the rest run
                self.peer_errors[p["name"]] = f"no key: {e}"
                log.error("BBS post office %s: %s", p["name"], self.peer_errors[p["name"]])
        if self.fed["listen"]:
            host, port = self.fed["listen"]
            try:
                self._server = await asyncio.start_server(self._fed_conn, host, port, limit=bbs_fed.FRAME_MAX + 8)
                log.info("BBS post office %s listening on %s:%d", self.fed["name"], host, port)
            except OSError as e:
                self.peer_errors["(listener)"] = f"can't listen on {host}:{port}: {e}"
                log.error("BBS post office: %s", self.peer_errors["(listener)"])
        self._fed_tasks = [asyncio.create_task(self._fwd_loop(), name="bbs-fwd"),
                           asyncio.create_task(self._dir_loop(), name="bbs-dir")]

    def _private_db(self):
        """The mailbox file: a regular file only its owner may read, from its
        first byte (who mailed whom is in clear). Can't be made so: no start."""
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(self.db_path, flags, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise OSError("not a regular file")
                os.fchmod(fd, 0o600)
            finally:
                os.close(fd)
        except OSError as e:
            raise RuntimeError(f"the BBS mailbox {self.db_path} can't be made private: {e}") from None

    async def stop(self):
        self._closing = True
        for t in (self._task, self._sender, *self._fed_tasks):
            if t:
                t.cancel()
        if self._server:
            self._server.close()
            try:
                await asyncio.wait_for(self._server.wait_closed(), 2)
            except TimeoutError:
                pass
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.stdin.close()          # the bridge closes the node cleanly on EOF
                await asyncio.wait_for(self.proc.wait(), 5)
            except (TimeoutError, OSError):
                self.proc.kill()
        self.connected = False
        if self.core:
            self.core.close()
            self.core = None

    # --- other post offices (bbs_fed.py; SPEC.md section 7)

    async def _read_frame(self, reader):
        n = int.from_bytes(await asyncio.wait_for(reader.readexactly(4), FWD_IO_S), "big")
        if not 0 < n <= bbs_fed.FRAME_MAX:
            raise bbs_fed.FedError("frame size")
        return await asyncio.wait_for(reader.readexactly(n), FWD_IO_S)

    async def _fed_conn(self, reader, writer):
        """One peer's connection: one frame in, one reply out. Anything that
        isn't a frame from a known peer that opens is dropped unanswered."""
        if self._conns.locked():
            writer.close()
            return
        async with self._conns:
            try:
                env = bbs_fed.head(await self._read_frame(reader))
                peer = self.core.peers.get(env["from"].lower()) if self.core else None
                sealer = self.peer_keys.get(env["from"].lower())
                if peer is None or sealer is None:
                    raise bbs_fed.FedError(f"no peer {env['from']}")
                now = time.time()
                body = bbs_fed.open_body(sealer, env, self.fed["name"], now)
                seen = self._in_t.setdefault(peer, deque())
                while seen and seen[0] < now - 3600:
                    seen.popleft()
                if len(seen) >= FED_IN_HOUR_MAX:
                    reply = {"kind": "no", "why": "too many this hour"}
                elif self.core.fed_seen(env["id"], now):
                    reply = {"kind": "ok", "again": True}          # a repeat: acked, not acted on twice
                else:
                    seen.append(now)
                    verdict, why = self.core.receive(peer, body, now)
                    reply = {"kind": "ok"} if verdict == "ok" else {"kind": "no", "why": why}
                    if body.get("kind") == "mail":
                        self._note(f"{peer}: mail in for {self.core.label(body.get('to', ''))}"
                                   + ("" if verdict == "ok" else f" refused ({why})"))
                        self._after_inbound(now)
                writer.write(bbs_fed.make(sealer, self.fed["name"], peer, reply, now, "rep", env["id"]))
                await asyncio.wait_for(writer.drain(), FWD_IO_S)
            except (bbs_fed.FedError, asyncio.IncompleteReadError, TimeoutError, OSError, ValueError) as e:
                log.info("BBS post office: a connection dropped (%s)", type(e).__name__ if not
                         isinstance(e, bbs_fed.FedError) else e)
            finally:
                writer.close()

    def _after_inbound(self, now):
        to, self.core.last_mail_to = self.core.last_mail_to, None
        if to and self.core.recently_heard(to, now):
            due = self.core.notice_due(to, now)
            if due:
                self._queue_notice(to, *due)
        self.emit({"summary": self.core.summary()})

    async def _exchange(self, peer, body, now):
        """Send BODY to PEER; its reply body, or FedError/OSError."""
        sealer = self.peer_keys.get(peer.lower())
        if sealer is None:
            raise bbs_fed.FedError(self.peer_errors.get(peer, "no key"))
        host, port = next(p["addr"] for p in self.fed["peers"] if p["name"] == peer)
        frame = bbs_fed.make(sealer, self.fed["name"], peer, body, now)
        mid = bbs_fed.head(frame[4:])["id"]
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port, limit=bbs_fed.FRAME_MAX + 8),
                                                FWD_IO_S)
        try:
            writer.write(frame)
            await asyncio.wait_for(writer.drain(), FWD_IO_S)
            env = bbs_fed.head(await self._read_frame(reader))
            if env["id"] != mid or env["from"].lower() != peer.lower():
                raise bbs_fed.FedError("a reply to something else")
            return bbs_fed.open_body(sealer, env, self.fed["name"], time.time(), "rep")
        finally:
            writer.close()

    async def _fwd_loop(self):
        while not self._closing:
            try:
                await asyncio.wait_for(self._fwd_wake.wait(), FWD_EVERY_S)
            except TimeoutError:
                pass
            self._fwd_wake.clear()
            if self.core is None:
                continue
            for oid, peer, payload in self.core.outbox_due(time.time()):
                now = time.time()
                try:
                    reply = await self._exchange(peer, payload, now)
                    if reply.get("kind") != "ok":
                        raise bbs_fed.FedError(f"refused: {_short(reply.get('why'))}")
                    self.core.outbox_sent(oid)
                    self.peer_errors.pop(peer, None)
                    self._note(f"mail to {self.core.label(payload.get('to', '') + '@' + peer)} delivered to {peer}")
                except (bbs_fed.FedError, OSError, TimeoutError, asyncio.IncompleteReadError) as e:
                    why = str(e) if isinstance(e, bbs_fed.FedError) else type(e).__name__
                    self.peer_errors[peer] = why
                    if self.core.outbox_retry(oid, payload, now, why) == "bounced":
                        self._note(f"mail to {peer} bounced after {bbs_core.FWD_GIVE_UP_S // 86400} days ({why})")
            self.emit({"summary": self.core.summary()})

    async def _dir_loop(self):
        for _ in range(120):                        # first, the node list (names), up to a minute
            if self._closing or (self.core is not None and self.core.nodes):
                break
            await asyncio.sleep(0.5)
        while not self._closing:
            for p in self.fed["peers"]:
                if self.core is None or p["name"].lower() not in self.peer_keys:
                    continue
                try:
                    await self._exchange(p["name"], {"kind": "dir", "users": self.core.directory_out()}, time.time())
                except (bbs_fed.FedError, OSError, TimeoutError, asyncio.IncompleteReadError) as e:
                    log.info("BBS post office %s: directory not sent (%s)", p["name"], e)
            await asyncio.sleep(DIR_EVERY_S)

    async def _supervise(self):
        fails = 0
        last_prune = time.time()
        while not self._closing:
            reached = False
            try:
                self.proc = await asyncio.create_subprocess_exec(
                    *self.cmd, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, limit=2 ** 22)   # a big node list is one long line
            except OSError as e:
                log.error("cannot start the BBS bridge (%s): %s", self.cmd[0], e)
                self._status(False, f"bridge not started: {e}")
                await asyncio.sleep(RESTART_S[-1])
                continue
            log.info("BBS bridge started (pid %d) on %s", self.proc.pid, self.cmd[2])
            err = asyncio.create_task(self._stderr(self.proc.stderr))
            async for raw in self.proc.stdout:
                try:
                    self._on_bridge(json.loads(raw))
                except (ValueError, KeyError, TypeError) as e:     # never the line itself: a DM's words ride in it
                    log.warning("BBS bridge: a bad line (%d bytes; %s)", len(raw), type(e).__name__)
                reached = reached or self.connected
                if time.time() - last_prune > PRUNE_EVERY_S and self.core:
                    last_prune = time.time()
                    n = self.core.prune(last_prune)
                    if n:
                        self._note(f"pruned {n} old mail and bulletins")
            code = await self.proc.wait()
            await err
            if self._closing:
                return
            self._by_ref.clear()
            self._by_id.clear()
            if self.connected:
                self._status(False, self.error or "BBS bridge stopped")
            fails = 0 if reached else fails + 1
            wait = RESTART_S[min(fails, len(RESTART_S) - 1)]
            (log.info if fails > 1 else log.warning)("BBS bridge exited (code %s); restarting in %gs", code, wait)
            await asyncio.sleep(wait)

    async def _stderr(self, stream):
        async for raw in stream:
            log.info("bridge: %s", raw.decode(errors="replace").rstrip())

    # --- bridge -> BBS

    def _status(self, connected, error):
        if connected != self.connected:
            self.down_t = time.time()
        self.connected, self.error = bool(connected), error
        self.emit({"status": {"connected": self.connected, "error": self.error}})

    def _on_bridge(self, m):
        ev, now = m["ev"], time.time()
        if ev == "status":
            self._status(m["connected"], m.get("error"))
        elif ev == "info":
            me = m.get("me") or {}
            self.me = {"id": str(me.get("id") or "").lower(), "short": me.get("short"), "long": me.get("long")}
            self.core.me = self.me["id"]
            self.emit({"me": self.me})
        elif ev == "nodes":
            self.core.set_nodes(m.get("nodes"))
        elif ev == "rx":
            frm = str(m.get("from") or "").lower()
            if NODE_ID.match(frm) and not m.get("mqtt"):     # heard on the air, not via a broker
                due = self.core.on_heard(frm, now)
                if due:
                    self._queue_notice(frm, *due)
        elif ev == "msg":
            if m.get("dm") and not m.get("emoji") and m.get("via") != "feed":
                self._on_dm(str(m.get("from") or "").lower(), m.get("text") or "", int(m.get("ch") or 0), now)
        elif ev == "sent":
            item = self._by_ref.pop(m.get("ref"), None)
            if item is not None and m.get("id") is not None:
                self._by_id[m["id"]] = item
        elif ev == "send_failed":
            item = self._by_ref.pop(m.get("ref"), None)
            if item is not None:
                self._note(f"send to {self.core.label(item['to'])} failed: {_short(m.get('error'))}")
        elif ev == "ack":
            item = self._by_id.pop(m.get("id"), None)
            if item is not None and item.get("notice"):
                if m.get("ok"):
                    self.core.noticed(item["to"], item["notice"], now)
                    self._note(f"notice to {self.core.label(item['to'])} delivered")
                else:
                    self._note(f"notice to {self.core.label(item['to'])} not acked ({m.get('reason')}); "
                               "again when next heard")

    def _on_dm(self, frm, text, ch, now):
        if not NODE_ID.match(frm) or frm == (self.me or {}).get("id"):
            return
        self.core.heard[frm] = now
        reply, event = self.core.handle(frm, text, now)
        if event:
            self._note(event)
        if reply:
            self._queue_reply(frm, ch, reply)
        if self.fed and self.core.outbox_count():
            self._fwd_wake.set()                        # mail for another post office: go now
        to, self.core.last_mail_to = self.core.last_mail_to, None
        if to and self.core.recently_heard(to, now):    # around now: tell them now, not at the next hearing
            due = self.core.notice_due(to, now)
            if due:
                self._queue_notice(to, *due)
        self.emit({"summary": self.core.summary()})

    # --- sending

    def _queue_reply(self, to, ch, text):
        parts = bbs_core.split_reply(text)
        if len(self.queue) + len(parts) > QUEUE_MAX:
            self._note(f"reply to {self.core.label(to)} dropped: the send queue is full")
            return
        for p in parts:
            self.queue.append({"to": to, "ch": ch, "text": p, "urgent": False})
        self._wake.set()

    def _queue_notice(self, to, text, max_id):
        urgent = "URGENT" in text
        item = {"to": to, "ch": 0, "text": text, "notice": max_id, "urgent": urgent}
        if urgent:
            self.queue.appendleft(item)
        elif len(self.queue) < QUEUE_MAX:
            self.queue.append(item)
        else:
            return
        self._wake.set()

    def _hour_used(self, now):
        while self.sent_t and self.sent_t[0] < now - 3600:
            self.sent_t.popleft()
        return len(self.sent_t)

    async def _send_loop(self):
        while not self._closing:
            if not self.queue:
                self._wake.clear()
                await self._wake.wait()
                continue
            if not self._live():
                await asyncio.sleep(1.0)
                continue
            item = self.queue.popleft()
            now = time.time()
            if not item["urgent"] and self._hour_used(now) >= HOUR_MAX:
                self._note(f"to {self.core.label(item['to'])} dropped: {HOUR_MAX} packets this hour already")
                continue
            self._ref += 1
            self._by_ref[self._ref] = item
            try:
                self.proc.stdin.write((json.dumps({"cmd": "send", "ref": self._ref, "text": item["text"],
                                                   "ch": item["ch"], "to": item["to"]}) + "\n").encode())
                await self.proc.stdin.drain()
            except (OSError, ConnectionError) as e:
                self._by_ref.pop(self._ref, None)
                self._note(f"send to {self.core.label(item['to'])} failed: {e}")
                continue
            self.sent_t.append(now)
            self.emit({"queue": len(self.queue), "hour": self._hour_used(now)})
            await asyncio.sleep(SEND_GAP_S)

    def _live(self):
        return self.connected and self.proc is not None and self.proc.returncode is None

    # --- pages

    def _note(self, line):
        rec = {"t": time.time(), "line": line}
        self.activity.appendleft(rec)
        log.info("%s", line)
        self.emit({"activity": rec})

    def snapshot(self):
        return {"connected": self.connected, "error": self.error, "me": self.me, "port": self.opts["port"],
                "queue": len(self.queue), "hour": self._hour_used(time.time()), "hour_max": HOUR_MAX,
                "activity": list(self.activity)[:40],
                **({"summary": self.core.summary()} if self.core else {})}

    async def command(self, ws, verb, m):
        if self.core is None:
            self.notice("BBS: not running.", "warn", ws)
            return
        if verb == "post":
            try:
                bid = self.core.post("station", str(m.get("board") or ""), str(m.get("text") or ""), time.time())
            except ValueError as e:
                self.notice(f"BBS: {e}", "warn", ws)
                return
            self._note(f"station: P {m.get('board')} (bulletin {bid})")
        elif verb == "delete":
            try:
                ok = self.core.delete_bulletin(int(m.get("id")))
            except (TypeError, ValueError):
                ok = False
            if not ok:
                self.notice("BBS: no such bulletin.", "warn", ws)
                return
            self._note(f"station: deleted bulletin {m.get('id')}")
        else:
            await super().command(ws, verb, m)
            return
        self.emit({"summary": self.core.summary()})

    def degraded(self):
        out = [f"bbs: post office {p}: {why}" for p, why in sorted(self.peer_errors.items())] if self.fed else []
        if self.core and self.core.offline:
            out.append(f"bbs: mail offline ({self.core.offline})")
        if not self.connected and time.time() - self.down_t > DOWN_GRACE_S:
            out.append(f"bbs: node not connected for {int((time.time() - self.down_t) // 60)} min"
                       + (f" ({self.error})" if self.error else ""))
        return out


ADDON = Bbs
