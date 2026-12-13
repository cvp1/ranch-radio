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

A shared node (2026-12-13, for Mesh Station): "node": "mesh" in place of
"port" (and no "keys") runs the BBS on the Mesh add-on's node (its first)
instead of a node of its own. It taps that engine (mesh.py taps): it hears
what the node hears, and a DM that is a whole BBS command (bbs_core
is_command) is the BBS's: answered, and kept out of the owner's chat and
its log (mail words in a command never land there in clear). Any other DM
is the owner's, untouched and unanswered: a shared node is always
"commands_only" (also settable on a node of its own), with no welcome on
first contact. Replies and notices go through mesh.py send_raw: DMs
only, outside the chat, under the same airtime caps as below. It follows
the Mesh switch: off, the BBS says the node isn't connected; on again, it
takes the new engine. Refused at start: no Mesh add-on, or a Mesh node
with an MQTT "feed" (the bridge publishes every decoded packet, and the
commands' words would go to the broker).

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
from urllib.parse import parse_qs, urlsplit

from . import Addon

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import bbs_core  # noqa: E402
import bbs_fed  # noqa: E402
import bbs_rf  # noqa: E402
import bbs_seal  # noqa: E402
import listen_plan  # noqa: E402

log = logging.getLogger("addons.bbs")

RESTART_S = (5.0, 15.0, 60.0)   # wait before restarting the bridge, growing while the node stays away
SHARE_TICK_S = 1.0              # a shared node: how often the Mesh engine is looked for (a switch-on makes a new one)
SEND_GAP_S = 3.0                # between packets we send: give the channel room
HOUR_MAX = 120                  # packets an hour, urgent notices aside
QUEUE_MAX = 50
ACTIVITY_KEEP = 100
DOWN_GRACE_S = 300              # not connected this long: a line in /healthz
PRUNE_EVERY_S = 3600
FWD_EVERY_S = 5.0               # look at the outbox this often (and at once when mail is queued)
FWD_IO_S = 10.0                 # connect, send, and read the reply within this
DIR_EVERY_S = 6 * 3600          # tell peers who our users are this often
FED_CONNS_MAX = 32              # peer connections taken at once
FED_CONNS_PER_IP = 4            # ... from one address (a hub is public: one host can't take every slot)
FED_HELLO_S = 5.0               # a connection's first frame within this (before it proves who it is)
FED_IN_HOUR_MAX = 200           # frames taken from one peer an hour
POLL_S = 60.0                   # a post office that only dials out checks in this often
POLL_ROUNDS = 10                # check-ins back to back while the other side has more for us
DIALIN_LATE_S = 600             # a post office that dials us, silent this long with mail waiting: said
# Winlink skeds (SPEC section 8). Every time is the host file's; these are defaults.
SKEDS_DEFAULT = ("08:00", "12:00", "17:00")
LEAD_MIN, TAIL_MIN = 10, 20     # before a sked: post the batch (and open the window); after: call it missed
ATTENDED_DEFAULT = "05:00-21:00"   # HF skeds need someone at the radio: only inside these hours
SKED_TICK_S = 20.0
SKED_LATE_S = 300               # a step more than this late (a restart at 12:30) is skipped, never run late
RF_POLL_S = 60.0                # Pat's inbox read for batches this often
CALL = re.compile(r"^[A-Z0-9]{3,7}(-[0-9]{1,2})?$")
RF_SCHEMES = {"ax25", "ax25+agwpe", "ax25+linux", "ax25+serial-tnc", "ardop", "varahf", "varafm", "pactor", "telnet"}
NODE_ID = re.compile(r"^![0-9a-f]{8}$")


def _ids(opts, key):
    v = opts.get(key)
    if v is None:
        return None
    if not isinstance(v, list) or not all(isinstance(x, str) and NODE_ID.match(x.lower()) for x in v):
        raise ValueError(f"bbs {key}: a list of node ids like \"!0000beef\"")
    return [x.lower() for x in v]


def _addrs(to):
    """Pat's To (a list of {"Addr"}), or a plain string: the callsigns, upper case."""
    if isinstance(to, str):
        return {x.upper() for x in to.replace(",", " ").split()}
    return {str((x or {}).get("Addr", "")).upper() for x in (to or []) if isinstance(x, dict)}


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
        node = opts.get("node")
        if node is not None and node != "mesh":
            raise ValueError("bbs node: \"mesh\" (share the Mesh add-on's node), or leave it out and give a \"port\"")
        self.shared = node == "mesh"
        if self.shared and opts.get("port"):
            raise ValueError("bbs: a \"port\" (a node of its own) or \"node\": \"mesh\" (the Mesh node), not both")
        if not self.shared and not opts.get("port"):
            raise ValueError("bbs needs a \"port\": the BBS's own node (as the Mesh block's port), "
                             "or \"node\": \"mesh\" to share the Mesh add-on's node")
        commands_only = opts.get("commands_only", self.shared)
        if not isinstance(commands_only, bool):
            raise ValueError("bbs commands_only: true or false")
        if self.shared and not commands_only:      # someone's own node: their friends' DMs are never the BBS's
            raise ValueError("bbs: a shared node answers commands only (commands_only can't be false)")
        keys = opts.get("keys") or []
        if not isinstance(keys, list) or not all(isinstance(k, str) and "=" in k for k in keys):
            raise ValueError("bbs keys: a list of \"NAME=FILE\"")
        if self.shared and keys:
            raise ValueError("bbs keys: the Mesh node's own; a shared node takes none here")
        self.cmd = None if self.shared else [
            os.path.expanduser(opts.get("python", "~/.local/share/venvs/meshtastic/bin/python")),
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
                    "keep_read_days": keep, "commands_only": commands_only}
        self.fed = self._fed_opts(opts.get("post_office"))
        if self.fed:
            self.cfg.update(po=self.fed["name"], peers=[p["name"] for p in self.fed["peers"]],
                            route=self.fed["route"], relay=self.fed["relay"],
                            rf_peers=[p["name"] for p in self.fed["peers"] if p.get("winlink")],
                            auto_release=self.fed["winlink"]["auto_release"])
        self.core = None
        self.activity = deque(maxlen=ACTIVITY_KEEP)
        self._reset()

    @staticmethod
    def _fed_opts(po):
        """The "post_office" block, checked: {"name", "listen": (host, port) or None,
        "peers": [{"name", "addr": (host, port) or None (invited, no reply yet), "key"}]}, or None."""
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
            out.append({"name": p["name"], "addr": hostport(p["addr"], "peers addr") if p.get("addr") else None,
                        "key": os.path.expanduser(p["key"])})
        listen = hostport(po["listen"], "listen") if po.get("listen") else None
        wl = Bbs._rf_opts(po.get("winlink") or {})
        for p, raw in zip(out, peers):
            if raw.get("winlink") is not None:
                p["winlink"] = Bbs._rf_peer(p["name"], raw["winlink"], wl)
            poll = raw.get("poll", listen is None)    # nobody can reach us: we check in with them
            if not isinstance(poll, bool):
                raise ValueError(f"bbs post_office peers {p['name']} poll: true or false")
            p["poll"] = poll and p["addr"] is not None
        route = po.get("route")
        if route is not None and str(route).lower() not in {p["name"].lower() for p in out}:
            raise ValueError("bbs post_office route: the name of one of the peers (the hub)")
        if not isinstance(po.get("relay", False), bool):
            raise ValueError("bbs post_office relay: true or false")
        return {"name": po["name"], "listen": listen, "peers": out, "winlink": wl,
                "route": route, "relay": po.get("relay", False)}

    @staticmethod
    def _hhmm(v, what):
        m = re.fullmatch(r"([01][0-9]|2[0-3]):([0-5][0-9])", str(v))
        if not m:
            raise ValueError(f"bbs post_office {what}: \"HH:MM\" (24-hour), not {v!r}")
        return int(m.group(1)) * 60 + int(m.group(2))

    @staticmethod
    def _rf_opts(w):
        """The post office's own "winlink" settings, checked."""
        if not isinstance(w, dict):
            raise ValueError("bbs post_office winlink: an object")
        rel = w.get("auto_release") or []
        if not isinstance(rel, list) or not all(isinstance(x, str) and bbs_core.NODE_ID.match(x.lower()) for x in rel):
            raise ValueError("bbs post_office winlink auto_release: a list of node ids (!xxxxxxxx)")
        lead, tail = w.get("lead_min", LEAD_MIN), w.get("tail_min", TAIL_MIN)
        for v, what in ((lead, "lead_min"), (tail, "tail_min")):
            if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 120:
                raise ValueError(f"bbs post_office winlink {what}: minutes, 1 to 120")
        if lead + tail < 15:
            raise ValueError("bbs post_office winlink: lead_min + tail_min must be at least 15 (a listen window's least)")
        a, _, b = str(w.get("attended_hours", ATTENDED_DEFAULT)).partition("-")
        return {"auto_release": [x.lower() for x in rel], "lead_min": lead, "tail_min": tail,
                "attended": (Bbs._hhmm(a, "winlink attended_hours"), Bbs._hhmm(b, "winlink attended_hours"))}

    @staticmethod
    def _rf_peer(name, w, wl):
        """A peer's "winlink" block, checked: {call, url, scheme, role, skeds
        (minutes after midnight), unattended, via, p2p_only}."""
        where = f"bbs post_office peers {name} winlink"
        if not isinstance(w, dict):
            raise ValueError(f"{where}: an object")
        call = str(w.get("call", "")).upper()
        if not CALL.match(call):
            raise ValueError(f"{where} call: a callsign (N0CALL or N0CALL-5)")
        url = w.get("url")
        scheme = urlsplit(url).scheme if isinstance(url, str) else ""
        if scheme not in RF_SCHEMES:
            raise ValueError(f"{where} url: a Winlink URL ({', '.join(sorted(RF_SCHEMES))})")
        role = w.get("role", "call")
        if role not in ("call", "listen"):
            raise ValueError(f"{where} role: \"call\" or \"listen\"")
        path = w.get("path", "p2p")
        if path not in ("p2p", "either"):
            raise ValueError(f"{where} path: \"p2p\" or \"either\"")
        skeds = w.get("skeds", list(SKEDS_DEFAULT))
        if not isinstance(skeds, list) or not skeds:
            raise ValueError(f"{where} skeds: a list of \"HH:MM\"")
        mins = sorted(Bbs._hhmm(x, f"peers {name} winlink skeds") for x in skeds)
        gap = wl["lead_min"] + wl["tail_min"]
        for x, y in zip(mins, mins[1:] + [mins[0] + 1440]):
            if y - x < gap and len(mins) > 1:
                raise ValueError(f"{where} skeds: {x // 60:02d}:{x % 60:02d} and the next are closer than "
                                 f"lead_min + tail_min ({gap} min)")
        # Unattended only where the rules and this tree allow it: VHF/UHF packet (automatic control
        # of data, 47 CFR 97.221(b), 6 m and up; listen_plan.py fences the frequencies), and telnet
        # (no transmitter). Everything else is HF or not fenced here: someone at the radio starts it.
        # Review 2026-12-13: the scheme alone let ax25 on 20 m (or wherever the radio sat, with no freq) run
        # at 03:00; winlink.check_url fences ax25 only at 144 MHz and up. An unattended ax25 sked
        # needs a freq, inside listen_plan's packet sub-bands; anything else is attended.
        # A listener's window is listen_plan's (fenced there), not the URL's.
        unattended = scheme == "telnet" or (scheme.startswith("ax25") and role == "listen")
        if scheme.startswith("ax25") and role == "call":
            try:
                khz = float((parse_qs(urlsplit(url).query).get("freq") or ["x"])[0])
            except ValueError:
                khz = 0.0
            unattended = listen_plan.packet_band_of(khz * 1000) is not None and abs(khz - 144390) > 5
        if not unattended:
            a, b = wl["attended"]
            for x in mins:
                if not (a <= x < b if a <= b else x >= a or x < b):
                    raise ValueError(f"{where} skeds: {x // 60:02d}:{x % 60:02d} is outside attended_hours, and a "
                                     f"{scheme} sked needs someone at the radio")
        via = w.get("via")
        if via is not None and not isinstance(via, str):
            raise ValueError(f"{where} via: a radio's name")
        return {"call": call, "url": url, "scheme": scheme, "role": role, "skeds": mins,
                "unattended": unattended, "via": via, "p2p_only": path == "p2p"}

    def _reset(self):
        self.proc = None
        self._eng = None                # shared: the Mesh engine our tap is on (a new one each Mesh switch-on)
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
        self.rf_keys = {}               # peer name (lower) -> bbs_rf tag key
        self.rf_state = {}              # peer name -> {"last_ok", "last_rx", "missed", "next"}
        self._sked_done = set()         # (peer, day, minute, step) already run
        self.clock = time.time          # tests move it
        self.peer_errors = {}           # peer name -> why it can't be used, or its last failure
        self._in_t = {}                 # peer name -> deque of when its frames came (FED_IN_HOUR_MAX)
        self._acks = {}                 # peer name -> acks for mail it handed us, sent with our next check-in
        self.last_seen = {}             # peer name -> when it last reached us
        self._conns = asyncio.Semaphore(FED_CONNS_MAX)
        self._conn_ip = {}              # remote address -> connections open now (FED_CONNS_PER_IP)
        self._sked_tasks = set()        # sked sessions running (a long one holds no other peer's sked)
        self.loop_errors = {}           # federation loop -> its last unexpected error (degraded until it runs clean)
        self._last_prune = time.time()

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

    def _mesh(self):
        addons = getattr(self.host, "addons", None)
        return addons.get("mesh") if addons else None

    def _share_refused(self):
        """Why the Mesh node can't be shared, or None. A node whose traffic goes
        to an MQTT feed would hand the broker every command's words, mail
        included (mesh_bridge publishes each decoded packet): refused."""
        mesh = self._mesh()
        if mesh is None:
            return "no Mesh add-on on this station to share a node with"
        if (mesh.opts or {}).get("feed"):
            return "the Mesh node publishes what it hears to an MQTT feed, and BBS mail must not go there"
        if (mesh.opts or {}).get("uplink"):     # review 2026-12-13: its channels' packets go to a broker too
            return "the Mesh node carries its MQTT uplink to a broker, and BBS mail must not go there"
        return None

    async def start(self):
        why = self._share_refused() if self.shared else self._clash()
        if why:
            raise RuntimeError(why)
        self._reset()
        if self.shared:                         # on the add-on, so the next Mesh engine starts tapped (review
            taps = getattr(self._mesh(), "taps", None)   # 2026-12-13: a DM in the first tick after a switch-on
            if taps is not None and self._tap not in taps:   # went to the chat)
                taps.append(self._tap)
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
        self._task = asyncio.create_task(self._share_loop() if self.shared else self._supervise(),
                                         name="bbs-share" if self.shared else "bbs-bridge")
        self._sender = asyncio.create_task(self._send_loop(), name="bbs-send")
        if self.fed:
            await self._fed_start()

    async def _fed_start(self):
        for p in self.fed["peers"]:
            try:
                key = bbs_seal.load_key(p["key"])[0]
                self.peer_keys[p["name"].lower()] = bbs_seal.Sealer(key)
                self.rf_keys[p["name"].lower()] = bbs_rf.rf_key(key)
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
                           asyncio.create_task(self._dir_loop(), name="bbs-dir"),
                           asyncio.create_task(self._poll_loop(), name="bbs-poll")]
        self._fed_t0 = time.time()
        if any(p.get("winlink") for p in self.fed["peers"]):
            self._fed_tasks += [asyncio.create_task(self._sked_loop(), name="bbs-sked"),
                                asyncio.create_task(self._rf_poll_loop(), name="bbs-rf-poll")]

    def _private_db(self):
        """The mailbox file: a regular file only its owner may read, from its
        first byte (who mailed whom is in clear). Can't be made so: no start."""
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        if bbs_seal.WINDOWS:            # no mode to set there: private only inside the profile, as the key
            try:
                bbs_seal.under_profile(self.db_path)
            except bbs_seal.SealError:
                raise RuntimeError(f"the BBS mailbox {self.db_path} must be under the user's profile on Windows "
                                   "(fail closed)") from None
        try:
            fd = os.open(self.db_path, flags, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise OSError("not a regular file")
                # Windows (2026-12-13, Mesh Station): no Unix mode to set, and no
                # os.fchmod before Python 3.13; the mailbox sits in the user's
                # profile (%LOCALAPPDATA%), which Windows keeps other users out of.
                if not bbs_seal.WINDOWS:
                    os.fchmod(fd, 0o600)
            finally:
                os.close(fd)
        except OSError as e:
            raise RuntimeError(f"the BBS mailbox {self.db_path} can't be made private: {e}") from None

    async def stop(self):
        self._closing = True
        for t in (self._task, self._sender, *self._fed_tasks, *self._sked_tasks):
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
        self._detach(forget=True)
        self.connected = False
        if self.core:
            self.core.close()
            self.core = None

    # --- other post offices (bbs_fed.py; SPEC.md section 7)

    async def _read_frame(self, reader, first_s=FWD_IO_S):
        n = int.from_bytes(await asyncio.wait_for(reader.readexactly(4), first_s), "big")
        if not 0 < n <= bbs_fed.FRAME_MAX:
            raise bbs_fed.FedError("frame size")
        return await asyncio.wait_for(reader.readexactly(n), FWD_IO_S)

    async def _fed_conn(self, reader, writer):
        """One peer's connection: one frame in, one reply out. Anything that
        isn't a frame from a known peer that opens is dropped unanswered."""
        ip = (writer.get_extra_info("peername") or ("?",))[0]
        if self._conns.locked() or self._conn_ip.get(ip, 0) >= FED_CONNS_PER_IP:
            writer.close()
            return
        self._conn_ip[ip] = self._conn_ip.get(ip, 0) + 1
        async with self._conns:
            try:
                env = bbs_fed.head(await self._read_frame(reader, FED_HELLO_S))
                peer = self.core.peers.get(env["from"].lower()) if self.core else None
                sealer = self.peer_keys.get(env["from"].lower())
                if peer is None or sealer is None:
                    raise bbs_fed.FedError(f"no peer {env['from']}")
                now = time.time()
                body = bbs_fed.open_body(sealer, env, self.fed["name"], now)
                seen = self._in_t.setdefault(peer, deque())
                while seen and seen[0] < now - 3600:
                    seen.popleft()
                self.last_seen[peer] = now
                dials_in = self._peer(peer).get("addr") is None
                if dials_in and body.get("acks"):
                    if self.core.outbox_acked(peer, body["acks"], now):
                        self.emit({"summary": self.core.summary()})
                if len(seen) >= FED_IN_HOUR_MAX:
                    reply = {"kind": "no", "why": "too many this hour"}
                elif self.core.fed_seen(env["id"], now):
                    reply = {"kind": "ok", "again": True}          # a repeat: acked, not acted on twice
                else:
                    if body.get("kind") != "poll":
                        seen.append(now)                           # check-ins don't count against the cap
                    try:
                        verdict, why = self.core.receive(peer, body, now, mid=env["id"])
                    except Exception:
                        self.core.fed_unseen(env["id"])            # not taken: the retry must be acted on
                        raise
                    if verdict != "ok" and why == "mail offline here":
                        self.core.fed_unseen(env["id"])            # review 2026-12-13: else the retry was acked unread
                    reply = {"kind": "ok"} if verdict == "ok" else {"kind": "no", "why": why,
                                                                    "final": why != "mail offline here"}
                    if body.get("kind") == "mail":
                        relayed = body.get("dest_po") and verdict == "ok" and str(body["dest_po"]).lower() != \
                            self.fed["name"].lower()
                        self._note(f"{peer}: mail in for {self.core.label(body.get('to', ''))}"
                                   + (f", passed on to {body['dest_po']}" if relayed else "")
                                   + ("" if verdict == "ok" else f" refused ({why})"))
                        if relayed:
                            self._fwd_wake.set()
                        self._after_inbound(now)
                if dials_in:            # it can't be reached: what's waiting for it goes back with our answer
                    reply["mail"] = [{"id": oid, **p} for oid, p in self.core.outbox_for(peer)]
                    if body.get("kind") == "dir":
                        reply["dirs"] = self.core.directory_all(but=peer)
                writer.write(bbs_fed.make(sealer, self.fed["name"], peer, reply, now, "rep", env["id"]))
                await asyncio.wait_for(writer.drain(), FWD_IO_S)
            except (bbs_fed.FedError, asyncio.IncompleteReadError, TimeoutError, OSError, ValueError) as e:
                log.info("BBS post office: a connection dropped (%s)", type(e).__name__ if not
                         isinstance(e, bbs_fed.FedError) else e)
            except Exception:                   # noqa: BLE001 - one bad frame never stops the listener
                log.exception("BBS post office: a frame failed")
            finally:
                self._conn_ip[ip] -= 1
                if not self._conn_ip[ip]:
                    del self._conn_ip[ip]
                writer.close()

    def _after_inbound(self, now):
        to, self.core.last_mail_to = self.core.last_mail_to, None
        if to and self.core.recently_heard(to, now):
            due = self.core.notice_due(to, now)
            if due:
                self._queue_notice(to, *due)
        self.emit({"summary": self.core.summary()})

    async def _exchange(self, peer, body, now, mid=None):
        """Send BODY to PEER; its reply body, or FedError/OSError."""
        sealer = self.peer_keys.get(peer.lower())
        if sealer is None:
            raise bbs_fed.FedError(self.peer_errors.get(peer, "no key"))
        addr = next(p["addr"] for p in self.fed["peers"] if p["name"] == peer)
        if addr is None:            # invited, reply not in yet: they can reach us, we can't reach them
            raise bbs_fed.FedError("no address yet (post-office join with their reply)")
        host, port = addr
        frame = bbs_fed.make(sealer, self.fed["name"], peer, body, now, mid=mid)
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

    def _peer(self, name):
        return next((p for p in (self.fed or {}).get("peers", []) if p["name"].lower() == str(name).lower()), {})

    def _take_reply(self, peer, reply, now):
        """Mail and directories a post office that we dial handed back:
        taken (or refused), and acked with our next check-in. True if mail came."""
        if isinstance(reply.get("dirs"), dict) and peer.lower() == (self.core.route or ""):
            self.core.receive_dirs(peer, reply["dirs"], now)      # only the hub speaks for other post offices
        items = reply.get("mail") if isinstance(reply.get("mail"), list) else []
        for it in items[:bbs_core.FED_TAKE_MAX]:
            mid = it.get("id") if isinstance(it, dict) else None
            if not (isinstance(mid, str) and re.fullmatch(r"[0-9a-f]{32}", mid)):
                continue
            ack = {"id": mid}
            if not self.core.fed_seen(mid, now):
                try:
                    verdict, why = self.core.receive(peer, {**it, "kind": "mail"}, now, mid=mid)
                except Exception:                # noqa: BLE001 - not acked: it comes again
                    log.exception("BBS post office: mail from %s", peer)
                    self.core.fed_unseen(mid)
                    continue
                self._note(f"{peer}: mail in for {self.core.label(str(it.get('to', '')))}"
                           + ("" if verdict == "ok" else f" refused ({why})"))
                if verdict == "ok":
                    self._after_inbound(now)
                elif why == "mail offline here":
                    with self.core.db:           # not taken: let it come again
                        self.core.db.execute("DELETE FROM fed_seen WHERE id = ?", (mid,))
                    continue
                else:
                    ack["no"] = why
            self._acks.setdefault(peer, []).append(ack)
        return bool(items)

    def _loop_failed(self, name, e):
        """An unexpected error in a federation loop: logged and shown, and
        the loop goes on (review 2026-12-13: it ended the task, silently)."""
        log.exception("BBS post office: %s", name)
        self.loop_errors[name] = f"{type(e).__name__}: {_short(e)}"

    async def _poll_loop(self):
        """Check in with every peer we dial and that can't reach us: hand
        over the acks, take what it has for us, again while there's more."""
        while not self._closing:
            try:
                for p in (self.fed or {}).get("peers", []):
                    if p.get("poll") and self.core is not None and p["name"].lower() in self.peer_keys:
                        await self.check_in(p["name"])
                self.loop_errors.pop("check-in", None)
            except Exception as e:              # noqa: BLE001
                self._loop_failed("check-in", e)
            await asyncio.sleep(POLL_S)

    async def check_in(self, peer):
        """One check-in with PEER, repeated while it has more for us (or we
        owe it acks). False if it couldn't be reached."""
        for _ in range(POLL_ROUNDS):
            acks = self._acks.pop(peer, [])
            try:
                reply = await self._exchange(peer, {"kind": "poll", "acks": acks}, time.time())
            except (bbs_fed.FedError, OSError, TimeoutError, asyncio.IncompleteReadError) as e:
                self._acks.setdefault(peer, [])[:0] = acks      # sent next time
                self.peer_errors[peer] = str(e) if isinstance(e, bbs_fed.FedError) else type(e).__name__
                return False
            self.peer_errors.pop(peer, None)
            if not self._take_reply(peer, reply, time.time()) and not self._acks.get(peer):
                break
        return True

    async def _fwd_loop(self):
        while not self._closing:
            try:
                await asyncio.wait_for(self._fwd_wake.wait(), FWD_EVERY_S)
            except TimeoutError:
                pass
            self._fwd_wake.clear()
            if self.core is None:
                continue
            try:
                await self._forward()
                self.loop_errors.pop("forward", None)
            except Exception as e:              # noqa: BLE001
                self._loop_failed("forward", e)

    async def _forward(self):
        if time.time() - self._last_prune > PRUNE_EVERY_S:     # here too: the bridge loop prunes only while the
            self._last_prune = time.time()                     # node talks (review 2026-12-13)
            self.core.prune(self._last_prune)
        for oid, peer, payload in self.core.outbox_due(time.time()):
            now = time.time()
            if self._peer(peer).get("addr") is None:     # it dials us: this waits for its check-in
                if now - float(payload.get("t") or now) >= bbs_core.FWD_GIVE_UP_S:
                    self.core.outbox_bounce(oid, payload, peer, now, f"{peer} didn't check in for "
                                            f"{bbs_core.FWD_GIVE_UP_S // 86400} days")
                continue
            try:
                reply = await self._exchange(peer, payload, now, mid=oid)   # the mail's id: a retry
                # whose reply was lost, or the same mail by radio, is kept once (fed_seen)
                if reply.get("kind") != "ok" and reply.get("final"):
                    self.core.outbox_bounce(oid, payload, peer, now, f"{peer} refused it: {_short(reply.get('why'))}")
                    self._note(f"mail to {peer} refused ({_short(reply.get('why'))}); back to its sender")
                    continue
                if reply.get("kind") != "ok":
                    raise bbs_fed.FedError(f"refused: {_short(reply.get('why'))}")
                self.core.outbox_sent(oid)
                self._take_reply(peer, reply, now)
                self.peer_errors.pop(peer, None)
                self._note(f"mail to {self.core.label(payload.get('to', '') + '@' + peer)} delivered to {peer}")
            except Exception as e:          # noqa: BLE001 - one mail's failure is its own, retried then bounced
                if not isinstance(e, (bbs_fed.FedError, OSError, TimeoutError, asyncio.IncompleteReadError)):
                    log.exception("BBS post office: mail %s to %s", oid, peer)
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
                if self.core is None or p["name"].lower() not in self.peer_keys or p["addr"] is None:
                    continue
                try:
                    reply = await self._exchange(p["name"], {"kind": "dir", "users": self.core.directory_out()},
                                                 time.time())
                    self._take_reply(p["name"], reply, time.time())
                except (bbs_fed.FedError, OSError, TimeoutError, asyncio.IncompleteReadError) as e:
                    log.info("BBS post office %s: directory not sent (%s)", p["name"], e)
                except Exception as e:          # noqa: BLE001
                    self._loop_failed("directory", e)
            await asyncio.sleep(DIR_EVERY_S)

    # --- Winlink skeds (bbs_rf.py; SPEC section 8). The BBS never keys a radio itself:
    # a sked's call is the Winlink engine's connect() and its window listen_start(),
    # the same paths and gates as the page's (license class, STOP TX, the lane,
    # station ID, the session limit). Here: when, and what goes in Pat's outbox.

    def _rf_peers(self):
        return [p for p in (self.fed or {}).get("peers", []) if p.get("winlink")]

    def _engine(self):
        return getattr(self.host, "winlink", None)

    @staticmethod
    def _hm(m):
        return f"{m // 60:02d}:{m % 60:02d}"

    def _sked_steps(self, p, now):
        """[(step, when, sked minute, day)] for PEER around NOW: prep at the
        sked less lead, go at the sked, check at the sked plus tail."""
        wl, w = self.fed["winlink"], p["winlink"]
        lt = time.localtime(now)
        midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
        out = []
        for day in (midnight - 86400, midnight, midnight + 86400):       # a sked near midnight
            for m in w["skeds"]:
                at = day + m * 60
                out += [("prep", at - wl["lead_min"] * 60, m, day), ("go", at, m, day),
                        ("check", at + wl["tail_min"] * 60, m, day)]
        return out

    def next_sked(self, p, now):
        later = [at for step, at, _, _ in self._sked_steps(p, now) if step == "go" and at > now]
        return min(later) if later else None

    async def _sked_loop(self):
        while not self._closing:
            # Sleep first: a tick at start ran before a test could set its clock, and marked the
            # wall-clock day's past steps done (CI 2026-12-13, 18:33 UTC). A sked 20 s after a
            # restart loses nothing.
            await asyncio.sleep(SKED_TICK_S)
            await self.sked_tick(self.clock())

    async def sked_tick(self, now):
        """Run every sked step that's due and not yet run; one that's more
        than SKED_LATE_S late is skipped and said (never transmit late)."""
        for p in self._rf_peers():
            for step, at, m, day in self._sked_steps(p, now):
                key = (p["name"], day, m, step)
                if at > now or key in self._sked_done:
                    continue
                self._sked_done.add(key)
                if now - at > SKED_LATE_S:      # e.g. started at 12:30: the 12:00 sked's steps are past
                    if step == "prep" and now - at < 3600:
                        self._sked_missed(p, self._hm(m), "the station wasn't running at its time")
                    continue
                if step == "go":                # a session runs for minutes: never hold another peer's sked
                    t = asyncio.create_task(self._sked_step(p, step, m, now))
                    self._sked_tasks.add(t)
                    t.add_done_callback(self._sked_tasks.discard)
                else:
                    await self._sked_step(p, step, m, now)
        old = self.clock() - 3 * 86400
        self._sked_done = {k for k in self._sked_done if k[1] > old}

    async def _sked_step(self, p, step, m, now):
        try:
            await getattr(self, f"_sked_{step}")(p, self._hm(m), now)
        except Exception as e:                  # noqa: BLE001 - one peer's sked never stops the rest
            log.exception("BBS sked %s with %s", step, p["name"])
            self._sked_missed(p, self._hm(m), f"{type(e).__name__}: {_short(e)}")

    async def sked_idle(self):
        """Wait for the sked sessions running now (tests; stop)."""
        while self._sked_tasks:
            await asyncio.gather(*list(self._sked_tasks), return_exceptions=True)

    async def _rf_settle(self, p, eng):
        """Batches of ours that left Pat's outbox: sent (in Pat's sent box)
        and out of ours, or deleted unsent and back for the next sked."""
        queued = self.core.rf_queued(p["name"]) if self.core else {}
        if not queued:
            return
        out, sent = await eng.read_box("out"), await eng.read_box("sent")
        if out is None or sent is None:
            return                              # Pat unreadable: settle next time
        out_ids, sent_ids = {m.get("MID") for m in out}, {m.get("MID") for m in sent}
        for mid in queued:
            if mid not in out_ids:
                self.core.rf_settle(mid, mid in sent_ids)

    def _sked_missed(self, p, hm, why):
        st = self.rf_state.setdefault(p["name"], {})
        st["missed"] = f"{hm}: {why}"
        self._note(f"sked with {p['name']} at {hm} missed: {why}")
        self.notice(f"BBS: the {hm} Winlink sked with {p['name']} was missed ({why}).", "warn")
        self.emit({"skeds": self._sked_view()})

    def _sked_ok(self, p, now):
        st = self.rf_state.setdefault(p["name"], {})
        st["last_ok"], st["missed"] = now, None
        self.emit({"skeds": self._sked_view()})

    async def _sked_prep(self, p, hm, now):
        """Before the sked: the batch into Pat's outbox (the caller always
        sends one, even empty: the sked's "still here"); the listener's
        window opens (VHF/UHF), or the operator is reminded (HF)."""
        w, eng = p["winlink"], self._engine()
        st = self.rf_state.setdefault(p["name"], {})
        st["prep_t"] = now
        if eng is None:
            return self._sked_missed(p, hm, "the Winlink add-on is off")
        await self._rf_settle(p, eng)
        mails = self.core.rf_batch(p["name"]) if self.core else []
        waiting = None
        if not mails and w["role"] == "call":   # a "still here" already waiting for them: not another
            waiting = next((m["MID"] for m in await eng.read_box("out") or []
                            if bbs_rf.is_batch(m.get("Subject")) and w["call"] in _addrs(m.get("To"))), None)
            st["batch_mid"] = waiting or st.get("batch_mid")
        if mails or (w["role"] == "call" and not waiting):
            subject, body = bbs_rf.render(self.rf_keys[p["name"].lower()], self.fed["name"], p["name"], mails, now)
            mid, why = await eng.post_message(w["call"], subject, body, w["p2p_only"])
            if mid is None:
                return self._sked_missed(p, hm, f"the batch didn't reach Pat's outbox ({why})")
            st["batch_mid"] = mid
            self.core.rf_done([m["id"] for m in mails], mid)
            self._note(f"sked {hm} with {p['name']}: {len(mails)} mail(s) in Pat's outbox for {w['call']}")
            self.emit({"summary": self.core.summary()})
        if not w["unattended"]:
            self.notice(f"BBS: Winlink sked with {p['name']} ({w['call']}) at {hm}: "
                        + ("call them from the Winlink page (" + w["url"].split("?")[0] + ")." if w["role"] == "call"
                           else "open an HF listen window on the Winlink page."), "warn")
        elif w["role"] == "listen" and w["scheme"] != "telnet":
            hours = (self.fed["winlink"]["lead_min"] + self.fed["winlink"]["tail_min"]) / 60
            await eng.listen_start(None, hours)
            if not eng.listening:
                self._sked_missed(p, hm, "the listen window didn't open (the station said why)")

    async def _sked_go(self, p, hm, now):
        """At the sked: an unattended caller connects; nothing else to do."""
        w, eng = p["winlink"], self._engine()
        if w["role"] != "call" or not w["unattended"] or eng is None:
            return
        if not getattr(eng, "session_max", None):
            return self._sked_missed(p, hm, "no Winlink session limit (winlink.session_max); an unattended "
                                            "sked needs one")
        before = eng.session
        await eng.connect(None, w["url"], w["via"], peer=True)
        task = eng.session
        if task is None or task is before:
            return self._sked_missed(p, hm, "the station didn't start the session (it said why)")
        done, _ = await asyncio.wait({task}, timeout=eng.session_max + 120)
        mid = self.rf_state.get(p["name"], {}).get("batch_mid")
        left = await eng.read_box("out")
        if not done:
            return self._sked_missed(p, hm, "the session didn't end in its limit")
        if left is None or (mid and any(m.get("MID") == mid for m in left)):
            return self._sked_missed(p, hm, "the batch is still in Pat's outbox (no contact, or cut short)")
        await self._rf_settle(p, eng)
        self._sked_ok(p, now)
        self._note(f"sked {hm} with {p['name']}: done")

    async def _sked_check(self, p, hm, now):
        """After the sked: a listener that heard nothing from its peer since
        the prep says so (a caller already knows from its session)."""
        w, eng = p["winlink"], self._engine()
        if w["role"] == "call":
            if w["unattended"] or eng is None:
                return                          # an unattended caller knew at "go"
            mid = self.rf_state.get(p["name"], {}).get("batch_mid")
            left = await eng.read_box("out")
            if left is None or (mid and any(m.get("MID") == mid for m in left)):
                return self._sked_missed(p, hm, "the batch is still in Pat's outbox (no session to them yet)")
            await self._rf_settle(p, eng)
            return self._sked_ok(p, now)
        await self._rf_poll(now)
        st = self.rf_state.setdefault(p["name"], {})
        if (st.get("last_rx") or 0) < (st.get("prep_t") or now):
            return self._sked_missed(p, hm, f"nothing from {p['winlink']['call']}")
        self._sked_ok(p, now)

    async def _rf_poll_loop(self):
        while not self._closing:
            try:
                await self._rf_poll()
            except Exception:                   # noqa: BLE001 - next poll tries again
                log.exception("BBS: reading Pat's inbox")
            await asyncio.sleep(RF_POLL_S)

    async def _rf_poll(self, now=None):
        """Batches in Pat's inbox from a peer's callsign: each mail whose tag
        checks out lands here like an internet one; the message goes to the
        archive. Anything else in the inbox is the operator's and untouched."""
        eng = self._engine()
        if eng is None or self.core is None or self.core.offline:
            return                              # mail offline: the batches wait in Pat's inbox (review 2026-12-13)
        listing = await eng.read_box("in")
        by_call = {p["winlink"]["call"]: p for p in self._rf_peers()}
        at = now
        for m in listing or []:
            frm = str(((m.get("From") or {}).get("Addr")) or "").upper()
            p = by_call.get(frm) or by_call.get(frm.split("-")[0])
            if p is None or not bbs_rf.is_batch(m.get("Subject")) or self.core.fed_seen("pat:" + m["MID"], at or self.clock()):
                continue
            full = await eng.read_message("in", m["MID"])
            if full is None:
                with self.core.db:                 # read it next time
                    self.core.db.execute("DELETE FROM fed_seen WHERE id = ?", ("pat:" + m["MID"],))
                continue
            now = self.clock() if at is None else at
            try:
                mails, bad = bbs_rf.parse(self.rf_keys[p["name"].lower()], m.get("Subject"), full.get("Body") or "",
                                          p["name"], self.fed["name"])
            except bbs_rf.RfError as e:
                self._note(f"Winlink from {frm}: not taken ({e})")
                continue
            self.rf_state.setdefault(p["name"], {})["last_rx"] = now
            took, stale, keep = 0, 0, False
            for mail in mails:
                if now - mail["t"] > bbs_core.RF_STALE_S:
                    stale += 1                      # older than fed_seen remembers: a replay could pass it
                    continue
                if self.core.fed_seen(mail["id"], now):
                    continue                        # it came over the internet already
                try:
                    verdict, why = self.core.receive(p["name"], {"kind": "mail", **mail}, now)
                except Exception:                   # noqa: BLE001 - kept in Pat's inbox, read again next poll
                    log.exception("BBS: a mail by radio from %s", p["name"])
                    verdict, why = "no", "mail offline here"
                if verdict != "ok" and why == "mail offline here":
                    self.core.fed_unseen(mail["id"])
                    keep = True
                    continue
                if verdict == "ok":
                    took += 1
                    self._after_inbound(now)
                else:
                    self._note(f"{p['name']} by radio: mail for {mail['to']} refused ({why})")
            if bad:
                self._note(f"Winlink from {frm}: {bad} mail line(s) didn't check out (wrong key, or changed); not taken")
                self.notice(f"BBS: a Winlink batch from {frm} had {bad} mail(s) that didn't check out.", "warn")
            if stale:
                self._note(f"Winlink from {frm}: {stale} mail(s) older than {bbs_core.RF_STALE_S // 86400} days; not taken")
            self._note(f"{p['name']} by radio ({frm}): {took} mail(s) in")
            if keep:                                # not all taken: the message stays for the next poll
                self.core.fed_unseen("pat:" + m["MID"])
                continue
            await eng.archive("in", m["MID"])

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

    # --- a shared node: the Mesh add-on's (mesh.py taps; "node": "mesh")

    async def _share_loop(self):
        """Keep our tap on the Mesh add-on's engine (its first node): a new
        one comes with every switch-on, and none while it is off."""
        last_prune = time.time()
        while not self._closing:
            try:
                self._share_tick()
                if time.time() - last_prune > PRUNE_EVERY_S and self.core:
                    last_prune = time.time()
                    n = self.core.prune(last_prune)
                    if n:
                        self._note(f"pruned {n} old mail and bulletins")
            except Exception:                   # noqa: BLE001 - next tick tries again
                log.exception("BBS: sharing the Mesh node")
            await asyncio.sleep(SHARE_TICK_S)

    def _share_tick(self):
        addons = getattr(self.host, "addons", None)
        eng = addons.engine("mesh") if addons else None     # as the station's winlink: off reads as none
        if eng is not self._eng:
            self._detach()
            if eng is not None:
                self._eng = eng
                if self._tap not in eng.taps:   # already there when the Mesh add-on handed it on (its taps)
                    eng.taps.append(self._tap)
                me = ((eng.info or {}).get("me") or {})
                if me.get("id"):
                    self._on_bridge({"ev": "info", "me": me})
                if eng.nodes:
                    self.core.set_nodes(eng.nodes)
                log.info("BBS on the Mesh node %s", eng.cmd[2] if getattr(eng, "cmd", None) else "")
        if eng is None:
            state = (False, "the Mesh add-on is off")
        else:
            state = (bool(eng.connected), None if eng.connected else (eng.error or "the Mesh node is not connected"))
        if state != (self.connected, self.error):
            self._status(*state)

    def _detach(self, forget=False):
        """Off the current engine. FORGET (stop): off the Mesh add-on's list
        too, so no later engine starts tapped. Without it the add-on's list
        (the same list as each of its engines' taps) keeps the tap for the next."""
        mesh = self._mesh() if self.shared else None
        theirs = getattr(mesh, "taps", None)
        if forget and theirs is not None and self._tap in theirs:
            theirs.remove(self._tap)
        if self._eng is not None:
            if (forget or self._eng.taps is not theirs) and self._tap in self._eng.taps:
                self._eng.taps.remove(self._tap)
            self._eng = None
        self._by_ref.clear()
        self._by_id.clear()

    def _tap(self, m):
        """Every event of the Mesh node's bridge, after the engine's; a DM
        before it: True claims it (a BBS command, kept out of the owner's chat
        and its log, as the BBS's mail stays sealed). Not a command: the
        owner's, untouched, and no reply (bbs_core commands_only)."""
        if self.core is None:
            return False
        ev = m.get("ev")
        if ev == "gone":                        # the bridge restarted: our sends in flight are lost
            self._by_ref.clear()
            self._by_id.clear()
            return False
        if ev == "msg":
            frm = str(m.get("from") or "").lower()
            # A Meshtastic reply (reply_id) answers one of the owner's messages: conversation, never a
            # command, even "?" (review 2026-12-13).
            if (not m.get("dm") or m.get("emoji") or m.get("reply_id") or m.get("via") == "feed"
                    or not NODE_ID.match(frm) or frm == (self.me or {}).get("id")
                    or not self.core.is_command(m.get("text") or "")):
                return False
            try:
                self._on_dm(frm, m.get("text") or "", int(m.get("ch") or 0), time.time())
            except Exception:                   # noqa: BLE001 - still claimed: a command's words (S's mail)
                log.exception("BBS: a command failed")   # must never fall into the chat (review 2026-12-13)
                self._note(f"{self.core.label(frm)}: a command failed; see the log")
            return True
        if ev == "status":
            return False                        # _share_tick reads the engine's own
        self._on_bridge(m)
        return False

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
            eng = self._eng if self.shared else None
            if eng is not None:                 # the Mesh node's: outside its chat (mesh.py send_raw)
                ref = eng.raw_ref()
            else:
                self._ref += 1
                ref = self._ref
            self._by_ref[ref] = item            # before the write: its "sent" may come back first
            try:
                if eng is not None:
                    await eng.send_raw(ref, item["text"], item["ch"], item["to"])
                else:
                    self.proc.stdin.write((json.dumps({"cmd": "send", "ref": ref, "text": item["text"],
                                                       "ch": item["ch"], "to": item["to"]}) + "\n").encode())
                    await self.proc.stdin.drain()
            except (OSError, ConnectionError, ValueError) as e:
                self._by_ref.pop(ref, None)
                self._note(f"send to {self.core.label(item['to'])} failed: {e}")
                continue
            self.sent_t.append(now)
            self.emit({"queue": len(self.queue), "hour": self._hour_used(now)})
            await asyncio.sleep(SEND_GAP_S)

    def _live(self):
        if self.shared:
            return self._eng is not None and self._eng._live()
        return self.connected and self.proc is not None and self.proc.returncode is None

    # --- pages

    def _note(self, line):
        rec = {"t": time.time(), "line": line}
        self.activity.appendleft(rec)
        log.info("%s", line)
        self.emit({"activity": rec})

    def snapshot(self):
        return {"connected": self.connected, "error": self.error, "me": self.me,
                "port": "the Mesh node (shared)" if self.shared else self.opts["port"],
                "commands_only": self.cfg["commands_only"],
                "queue": len(self.queue), "hour": self._hour_used(time.time()), "hour_max": HOUR_MAX,
                "activity": list(self.activity)[:40],
                "skeds": self._sked_view(),
                **({"summary": self.core.summary()} if self.core else {})}

    def _sked_view(self):
        now, out = time.time(), []
        for p in self._rf_peers():
            w, st = p["winlink"], self.rf_state.get(p["name"], {})
            nxt = self.next_sked(p, now)
            out.append({"peer": p["name"], "call": w["call"], "role": w["role"], "attended": not w["unattended"],
                        "url": w["url"].split("?")[0], "skeds": [self._hm(m) for m in w["skeds"]],
                        "next": nxt, "last_ok": st.get("last_ok"), "missed": st.get("missed"),
                        "held": self.core.rf_counts(p["name"])[0] if self.core else 0,
                        "released": self.core.rf_counts(p["name"])[1] if self.core else 0})
        return out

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
        elif verb == "held":
            self.emit({"held": self.core.rf_held()}, ws)      # the words, to this operator's page only
            return
        elif verb == "release":
            n = self.core.rf_release("all" if m.get("id") == "all" else str(m.get("id") or ""))
            self._note(f"station: released {n} radio mail(s)")
            self.emit({"held": self.core.rf_held()}, ws)
        elif verb == "sked_now":
            p = next((x for x in self._rf_peers() if x["name"] == m.get("peer")), None)
            if p is None:
                self.notice("BBS: no Winlink peer by that name.", "warn", ws)
                return
            now = self.clock()
            self._note(f"station: sked with {p['name']} now")
            await self._sked_prep(p, "now", now)
            await self._sked_go(p, "now", now)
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
        out += [f"bbs: Winlink sked with {p}: missed {st['missed']}" for p, st in sorted(self.rf_state.items())
                if st.get("missed")]
        now = time.time()
        for p in (self.fed or {}).get("peers", []) if self.core else []:
            seen = self.last_seen.get(p["name"], getattr(self, "_fed_t0", now))
            if p["addr"] is None and now - seen > DIALIN_LATE_S:
                waiting = len(self.core.outbox_for(p["name"], 50))
                if waiting:
                    out.append(f"bbs: post office {p['name']} hasn't checked in for {int((now - seen) // 60)} min "
                               f"({waiting} mail waiting for it)")
        out += [f"bbs: post office {what} failing ({why})" for what, why in sorted(self.loop_errors.items())]
        if self.core and self.core.offline:
            out.append(f"bbs: mail offline ({self.core.offline})")
        if not self.connected and time.time() - self.down_t > DOWN_GRACE_S:
            out.append(f"bbs: node not connected for {int((time.time() - self.down_t) // 60)} min"
                       + (f" ({self.error})" if self.error else ""))
        return out


ADDON = Bbs
