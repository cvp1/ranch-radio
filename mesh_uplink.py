"""The node's own MQTT uplink, carried by the bridge (Meshtastic "client proxy").

A node with no Wi-Fi (nRF52 boards: T114, RAK4631) can still uplink to a
community MQTT broker if the program holding its link carries the traffic.
With the node's MQTT module enabled and `proxy_to_client_enabled` set, the
firmware hands every message it would publish to the client as a
FromRadio.mqttClientProxyMessage {topic, data|text, retained}; the meshtastic
library turns that into the pubsub topic "meshtastic.mqttclientproxymessage".
This module publishes those messages to the broker, unchanged, and nothing else.

Uplink only, by design. It never subscribes, and anything the broker sends is
dropped: a community broker's traffic injected into the radio mesh is exactly
what community guidance asks gateways not to do (azmsh.net, "Downlink: OFF",
read 2026-11-30). The node decides what to uplink (each channel's
uplink_enabled, OK-to-MQTT on the sender); this module is a second gate:

  - the topic must sit under ROOT from the URL (the node's mqtt.root), or it
    is dropped;
  - ROOT/2/e|c|json/<channel>/... is forwarded only for channels named in
    `channels` (default: none, so nothing private leaves by a stray toggle);
  - ROOT/2/map/... (map reports) and ROOT/2/stat/... are forwarded unless
    map=False;
  - at most RATE_PER_MIN publishes a minute and QUEUE_MAX waiting; payloads
    over PAYLOAD_MAX bytes are dropped. Drops are counted and logged once per
    reason, never per packet.

URL: mqtt://HOST[:PORT]/ROOT or mqtts://HOST[:PORT]/ROOT (TLS, verified).
Credentials: a two-line file (user, password), read at each connect, never
logged. Standard library only, like mesh_feed.py, whose MQTT codec it reuses.
"""

import logging
import select
import socket
import ssl
import threading
import time
from collections import deque
from urllib.parse import urlparse

from mesh_feed import (DISCONNECT, KEEPALIVE_S, PINGREQ, RETRY_S, connect_packet,
                       publish_packet, read_cred, read_packet)

log = logging.getLogger("mesh_uplink")

QUEUE_MAX = 200
RATE_PER_MIN = 60
PAYLOAD_MAX = 1024
TOPIC_MAX = 200
CHANNEL_KINDS = ("e", "c", "json")
OTHER_KINDS = ("map", "stat")


def parse_url(url):
    """mqtt[s]://HOST[:PORT]/ROOT -> (host, port, tls, root)."""
    u = urlparse(url or "")
    if u.scheme not in ("mqtt", "mqtts") or not u.hostname:
        raise ValueError(f"uplink URL must be mqtt[s]://HOST[:PORT]/ROOT, not {url!r}")
    root = u.path.strip("/")
    if not root or "+" in root or "#" in (url or ""):    # "#" parses as a fragment: check the raw URL
        raise ValueError("uplink URL needs the node's MQTT root topic: mqtt://HOST/ROOT, e.g. mqtt://broker/msh/US/AZ")
    tls = u.scheme == "mqtts"
    return u.hostname, u.port or (8883 if tls else 1883), tls, root


def verdict(topic, root, channels, map_ok=True):
    """None when TOPIC may go to the broker, else the reason it may not."""
    if not isinstance(topic, str) or not topic or len(topic) > TOPIC_MAX:
        return "bad topic"
    if "+" in topic or "#" in topic:
        return "wildcard in topic"
    if not topic.startswith(root + "/"):
        return "outside the root"
    parts = topic[len(root) + 1:].split("/")
    if len(parts) < 2 or parts[0] != "2":
        return "not a Meshtastic v2 topic"
    kind = parts[1]
    if kind in CHANNEL_KINDS:
        if len(parts) < 3 or parts[2] not in channels:
            return "channel not allowed"
        return None
    if kind in OTHER_KINDS:
        return None if map_ok else "map reports off"
    return f"unknown kind {kind!r}"


class Uplink:
    """Publishes the node's proxy messages on its own thread; reconnects while
    the bridge runs. offer() never blocks the node's callbacks."""

    def __init__(self, url, cred=None, channels=(), map_ok=True, client_id=None):
        self.host, self.port, self.tls, self.root = parse_url(url)
        self.channels = frozenset(c for c in channels if c)
        self.map_ok = map_ok
        self.cred = cred
        self.client_id = (client_id or f"rr-{socket.gethostname().split('.')[0]}")[:23]
        self._q = deque(maxlen=QUEUE_MAX)
        self._sent_t = deque()            # monotonic times of recent publishes (rate cap)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sock = None
        self.connected = False
        self.forwarded = 0
        self.dropped = {}                 # reason -> count
        self._said = set()                # reasons already logged

    # --- from the bridge (pubsub thread)

    def offer(self, topic, payload, retained=False):
        """One proxy message from the node. True when queued."""
        if isinstance(payload, str):
            payload = payload.encode()
        why = verdict(topic, self.root, self.channels, self.map_ok)
        if why is None and not isinstance(payload, (bytes, bytearray)):
            why = "bad payload"
        if why is None and len(payload) > PAYLOAD_MAX:
            why = "payload too large"
        if why:
            self._drop(why, topic)
            return False
        with self._lock:
            if len(self._q) == self._q.maxlen:
                self._drop("queue full", topic)
            self._q.append((topic, bytes(payload), bool(retained)))
        return True

    def on_proxy(self, proxymessage, interface=None):
        """pubsub "meshtastic.mqttclientproxymessage" handler."""
        try:
            m = proxymessage
            payload = m.data if m.HasField("data") else (m.text or "")
            self.offer(m.topic, payload, m.retained)
        except Exception:
            log.exception("uplink: proxy message")

    def _drop(self, why, topic):
        self.dropped[why] = self.dropped.get(why, 0) + 1
        if why not in self._said:
            self._said.add(why)
            log.warning("uplink: dropped (%s): %s; further drops for this reason are counted, not logged",
                        why, str(topic)[:80])

    def stats(self):
        return {"connected": self.connected, "forwarded": self.forwarded, "dropped": dict(self.dropped)}

    # --- lifecycle

    def start(self):
        threading.Thread(target=self._run, name="mesh-uplink", daemon=True).start()

    def close(self, wait=2.0):
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.settimeout(wait)
                sock.sendall(DISCONNECT)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def _run(self):
        fails = 0
        while not self._stop.is_set():
            try:
                self._session()
                fails = 0
            except (OSError, ConnectionError, ValueError) as e:
                if self._stop.is_set():
                    return
                (log.warning if fails == 0 else log.info)(
                    "uplink: broker %s:%d: %s: %s", self.host, self.port, type(e).__name__, e)
                fails += 1
            finally:
                self.connected = False
                self._sock = None
            self._stop.wait(RETRY_S[min(fails, len(RETRY_S) - 1)])

    def _open(self):
        raw = socket.create_connection((self.host, self.port), timeout=10)
        if not self.tls:
            return raw
        return ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)

    def _rate_ok(self, now):
        while self._sent_t and now - self._sent_t[0] >= 60:
            self._sent_t.popleft()
        return len(self._sent_t) < RATE_PER_MIN

    def _session(self):
        user = password = None
        if self.cred:
            user, password = read_cred(self.cred)   # re-read: the vault may unlock later
        sock = self._open()
        try:
            sock.sendall(connect_packet(self.client_id, user, password))   # no will: we publish only the node's own
            kind, body = read_packet(sock)
            if kind >> 4 != 2 or len(body) < 2:
                raise ConnectionError("no CONNACK from the broker")
            if body[1] != 0:
                why = {4: "bad user name or password", 5: "not authorized"}.get(body[1], f"code {body[1]}")
                raise ConnectionError(f"broker refused the connection: {why}")
            self._sock = sock
            self.connected = True
            log.warning("uplink: connected to %s:%d%s as %s, root %s, channels %s", self.host, self.port,
                        " (TLS)" if self.tls else "", self.client_id, self.root,
                        ",".join(sorted(self.channels)) or "none")
            last_out = last_in = last_ping = time.monotonic()
            while not self._stop.is_set():
                now = time.monotonic()
                while self._rate_ok(now):
                    with self._lock:
                        item = self._q.popleft() if self._q else None
                    if item is None:
                        break
                    sock.sendall(publish_packet(*item))
                    self._sent_t.append(now)
                    self.forwarded += 1
                    if self.forwarded == 1:    # edge-triggered: proof it works live, once per run
                        log.warning("uplink: first message forwarded: %s", item[0][:80])
                    last_out = now
                if now - last_in > KEEPALIVE_S * 1.5:
                    raise ConnectionError("broker stopped answering")
                if now - last_ping >= KEEPALIVE_S / 2 and (now - last_out >= KEEPALIVE_S / 2
                                                            or now - last_in >= KEEPALIVE_S / 2):
                    sock.sendall(PINGREQ)
                    last_out = last_ping = now
                ready, _, _ = select.select([sock], [], [], 0.2)
                if ready:
                    read_packet(sock)          # PINGRESP, or a publish we never asked for: dropped
                    last_in = time.monotonic()
        finally:
            try:
                sock.close()
            except OSError:
                pass
