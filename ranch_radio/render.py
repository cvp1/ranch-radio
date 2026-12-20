"""Render a host file into the files that host installs.

    artifacts(host) -> [Artifact]

An Artifact is one installed file: where it goes (relative to the home
directory), its format (plist, systemd, json) and its content. Comparison is
by meaning, not bytes: a plist as a dict, station.json as JSON, a systemd
unit as its keys (Description and comments ignored; Exec* lines in order).
"""

import json
import os
import plistlib
import re
from dataclasses import dataclass

HEADER = "# Rendered by ranch-radio from hosts/{host}.json. Edit that file, then `ranch-radio install`.\n"
UNIT_DIR = ".config/systemd/user"
STATION_JSON = ".config/radio-remote/station.json"
AGENTS = "Library/LaunchAgents"
WIREPLUMBER_CONF = ".config/wireplumber/wireplumber.conf.d/51-ranch-radio-audio.conf"
# Below the laptop's own sinks and sources (1000-2100), so a radio's sound
# card never wins the desktop default, even from WirePlumber's history of
# past defaults (stored priority + 20000 - position).
RADIO_AUDIO_PRIORITY = 100
# The station (station.py) fronts every radio on both OSes: the page, Pat, Mesh,
# the packet tab, the add-ons and the Modules tab. On a Mac it is a launchd agent.
STATION_LABEL = "org.ranch-radio.station"
STATION_LOG = "~/Library/Logs/ranch-radio-station.log"
MAC_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
ARDOP_STATE = "~/.local/state/radio-remote/ardop"
STOP_STATE = "~/.local/state/radio-remote/stop-tx"    # <radio id>.json: the radio's STOP TX
# The daily update check (ranch-radio update --scheduled). On unless the host
# file says "updates": false; it applies updates only with "apply": true.
UPDATE_LABEL = "org.ranch-radio.update"
UPDATE_SERVICE = "ranch-radio-update.service"
UPDATE_TIMER = "ranch-radio-update.timer"
UPDATE_AT = "10:00"
UPDATE_LOG = "~/Library/Logs/ranch-radio-update.log"
# The Winlink page's VARA HF modem toggle runs here (vara_switch.py; a Mac with Mercury HF set up).
VARA_SWITCH_LABEL = "org.ranch-radio.vara-switch"
VARA_SWITCH_LOG = "~/Library/Logs/ranch-radio-vara-switch.log"
# The packet hub, and Direwolf when it is the hub's modem ("tnc": "direwolf").
PACKET_LABEL = "org.ranch-radio.packet-hub"
DIREWOLF_LABEL = "org.ranch-radio.direwolf"
DIREWOLF_SERVICE = "direwolf.service"
DIREWOLF_PTY = "/tmp/kisstnc"            # Direwolf -p makes this link to its KISS pseudo-terminal
# The JS8 engine (js8_engine.py -> jf8call), one per radio with a js8_port.
JS8_LABEL = "org.ranch-radio.js8"
JS8_STATE = "~/.local/state/radio-remote/js8"
ORDERED_KEYS = re.compile(r"^(Exec|Environment)")


@dataclass
class Artifact:
    module: str          # catalog name: ic7300, station, winlink, ...
    path: str            # relative to $HOME
    fmt: str             # plist | systemd | json | text
    content: object      # dict for plist/json, str for systemd

    def text(self):
        if self.fmt == "plist":
            return plistlib.dumps(self.content).decode()
        if self.fmt == "json":
            return json.dumps(self.content, indent=2) + "\n"
        return self.content


class HostError(ValueError):
    pass


# A frame carrying one of these is never gated to APRS-IS (igate.NO_GATE, APRS spec): it doesn't
# hop, so it rides after the hops and doesn't count against the two. tnc_hub.py applies the same rule.
APRS_NO_GATE = ("NOGATE", "RFONLY")


def aprs_path_ok(path):
    """At most 2 hops, plus at most one no-gate marker, last."""
    if not isinstance(path, list) or not all(isinstance(x, str) for x in path):
        return False
    marks = [i for i, x in enumerate(path) if x.upper() in APRS_NO_GATE]
    return len(path) - len(marks) <= 2 and (not marks or marks == [len(path) - 1])


# ---------------------------------------------------------------- value rules
#
# Host-file values end up on command lines: a Linux unit's ExecStart is one
# space-joined line, the hub's --mycall/--tnc are raw words, wait_audio puts
# the sound card names inside sh -c '...', and install prints launchd labels
# into commands meant for pasting. A newline, a space or a shell character in
# any of them could add a directive or an argument (review 2026-10-21, Grok:
# ardop_logs with a newline, mycall "N0CALL --tx", a label with ";"). So every
# string is checked here, before anything renders.

CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# One command-line word: no whitespace, quotes, backslash, shell or systemd
# specials, and not an option (leading "-").
TOKEN = re.compile(r"[^\s'\"\\;&|`$<>(){}*?!#%\[\]-][^\s'\"\\;&|`$<>(){}*?!#%\[\]]*")
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
CALL = re.compile(r"[A-Za-z0-9]{3,7}(-[0-9]{1,2})?")
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
TEXT = re.compile(r"[^-].*")              # free text passed as one argv element (no shell)
CLOCK = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
USB_ID = re.compile(r"[0-9A-Fa-f]{4}:[0-9A-Fa-f]{4}")
GRID = re.compile(r"[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?")
PTT_MODE = re.compile(r"off|serial")

# (path, rule): "*" is every element of a list or every value of an object.
RULES = [
    (("host",), SLUG), (("python",), TOKEN), (("repo",), TOKEN), (("call",), CALL),
    (("radios", "*", "id"), SLUG), (("radios", "*", "rig"), SLUG), (("radios", "*", "device"), TOKEN),
    (("radios", "*", "rigctld"), TOKEN),
    (("radios", "*", "audio_in"), TOKEN), (("radios", "*", "audio_out"), TOKEN),
    (("radios", "*", "audio_device"), TEXT),
    (("radios", "*", "codec_db"), TOKEN), (("radios", "*", "voice_codec_db"), TOKEN),
    (("radios", "*", "js8_codec_db"), TOKEN),
    (("radios", "*", "codec_mixer"), TOKEN), (("radios", "*", "winlink_mode"), TOKEN),
    (("radios", "*", "rigctl_host"), TOKEN), (("radios", "*", "tls_names", "*"), TOKEN),
    (("radios", "*", "log"), TOKEN), (("radios", "*", "path"), TOKEN), (("radios", "*", "label"), LABEL),
    (("radios", "*", "jtdx_profile"), TOKEN),
    (("winlink", "pat"), TOKEN), (("winlink", "pat_config"), TOKEN), (("winlink", "ardopcf"), TOKEN), (("winlink", "ardop_logs"), TOKEN),
    (("winlink", "ardopcf", "bin"), TOKEN), (("winlink", "ardopcf", "label"), LABEL),
    (("winlink", "ardopcf", "audio_in"), TEXT), (("winlink", "ardopcf", "audio_out"), TEXT),
    (("winlink", "ardopcf", "hostcommands"), TEXT),
    (("winlink", "xara", "bin"), TOKEN), (("winlink", "xara", "label"), LABEL), (("winlink", "xara", "call"), CALL),
    (("winlink", "xara", "audio_in"), TEXT), (("winlink", "xara", "audio_out"), TEXT),
    (("winlink", "xara", "log"), TOKEN), (("winlink", "xara", "state"), TEXT),
    (("winlink", "vara_modem"), TOKEN),
    (("winlink", "mercury", "bin"), TOKEN), (("winlink", "mercury", "call"), CALL),
    (("winlink", "mercury", "audio_in"), TEXT), (("winlink", "mercury", "audio_out"), TEXT),
    (("winlink", "mercury", "ini"), TEXT), (("winlink", "mercury", "log"), TOKEN),
    (("packet", "tnc"), TOKEN), (("packet", "mycall"), CALL), (("packet", "allow_calls", "*"), CALL),
    (("packet", "url"), TOKEN), (("packet", "agwpe"), TOKEN),
    (("packet", "name"), LABEL), (("packet", "title"), TEXT),
    (("packet", "pat_http", "pat"), TOKEN), (("packet", "pat_http", "addr"), TOKEN),
    (("packet", "label"), LABEL),
    (("packet", "direwolf", "usb"), USB_ID), (("packet", "direwolf", "audio"), TEXT),
    (("packet", "direwolf", "ptt"), PTT_MODE), (("packet", "direwolf", "bin"), TOKEN),
    (("packet", "direwolf", "label"), LABEL),
    (("packet", "direwolf", "igate", "login"), CALL), (("packet", "direwolf", "igate", "passcode"), TOKEN),
    (("packet", "direwolf", "igate", "server"), TOKEN),
    (("packet", "igate", "login"), CALL), (("packet", "igate", "passcode"), TOKEN),
    (("packet", "igate", "server"), TOKEN), (("packet", "igate", "comment"), TEXT),
    (("packet", "digi", "call"), CALL),
    (("packet", "aprs", "owned_calls", "*"), CALL), (("packet", "aprs", "path", "*"), CALL),
    (("mesh", "port"), TOKEN), (("mesh", "keys", "*"), TOKEN), (("mesh", "python"), TOKEN),
    (("mesh", "bridge"), TOKEN), (("mesh", "log"), TOKEN),
    (("mesh", "feed"), TOKEN), (("mesh", "feed_cred"), TOKEN),
    (("mesh", "uplink"), TOKEN), (("mesh", "uplink_cred"), TOKEN), (("mesh", "uplink_channels", "*"), TOKEN),
    (("station", "tls_names", "*"), TOKEN), (("station", "label"), LABEL), (("station", "path"), TOKEN),
    (("station", "peers", "*", "name"), SLUG), (("station", "peers", "*", "url"), TOKEN),
    (("station", "peers", "*", "pin_sha256"), TOKEN), (("station", "peers", "*", "token_file"), TOKEN),
    (("integrations", "macos-widget", "label"), LABEL), (("integrations", "macos-widget", "app"), TOKEN),
    (("updates", "at"), CLOCK), (("updates", "label"), LABEL),
    (("auth", "mode"), TOKEN), (("auth", "token_file"), TOKEN),
    (("logsync", "udp", "group"), TOKEN), (("logsync", "udp", "bind"), TOKEN), (("logsync", "udp", "iface"), TOKEN),
    (("logsync", "udp", "relay"), TOKEN), (("logsync", "forward", "*"), TOKEN), (("logsync", "call"), CALL),
    (("logsync", "ledger"), TOKEN), (("logsync", "wavelog", "url"), TOKEN), (("logsync", "wavelog", "key_file"), TOKEN),
    (("logsync", "wavelog", "v2_key_file"), TOKEN),
    (("logsync", "qrz", "key_file"), TOKEN), (("logsync", "qrz", "url"), TOKEN),
    (("logsync", "lotw", "tqsl"), TOKEN), (("logsync", "lotw", "location"), TEXT), (("logsync", "lotw", "login"), TOKEN),
    (("logsync", "lotw", "password_file"), TOKEN), (("logsync", "lotw", "url"), TOKEN),
    (("wavelog_cat", "url"), TOKEN), (("wavelog_cat", "key_file"), TOKEN), (("wavelog_cat", "radios", "*"), LABEL),
    (("wavelog_cat", "qsy", "station_url"), TOKEN), (("wavelog_cat", "qsy", "origins", "*"), TOKEN),
    (("js8", "bin"), TOKEN), (("js8", "label"), LABEL), (("js8", "call"), CALL), (("js8", "grid"), GRID),
    (("js8", "audio_in"), TEXT), (("js8", "audio_out"), TEXT),
    (("addons", "map", "history"), TOKEN),   # the Map tab's History page (addons/map.py): a file path
    (("addons", "*"), None),     # add-on names: checked below
]
PORTS = [("radios", "*", "web"), ("radios", "*", "rigctl"), ("radios", "*", "lane"), ("radios", "*", "js8_port"),
         ("winlink", "pat_port"), ("winlink", "lane_port"), ("winlink", "ardop_port"),
         ("winlink", "ardopcf", "port"), ("winlink", "xara", "port"), ("winlink", "xara", "lane_port"),
         ("winlink", "mercury", "port"), ("winlink", "mercury", "broadcast_port"), ("winlink", "mercury", "lane_port"),
         ("station", "rigctl_port"), ("logsync", "udp", "port")]
BOOLS = [("radios", "*", "tx"), ("radios", "*", "https"), ("radios", "*", "auto_tune"), ("radios", "*", "codec_save"),
         ("packet", "tx"), ("packet", "igate", "observe"), ("station", "https"), ("addons", "*", "enabled"),
         ("updates", "apply"), ("mesh", "feed_tx"), ("mesh", "uplink_map"), ("logsync", "adopt_wavelog"), ("js8", "pskreporter")]

# APRS messaging (plan 2026-11-07, 3.7): packet.aprs caps -> the hub's flags,
# with their bounds. The hub's overall runaway cap (300/min) bounds the UI total.
HUB_OVERALL_PER_MIN = 300
APRS_CAPS = {"ui_total_per_min": ("--max-ui-total-per-min", int, 1, HUB_OVERALL_PER_MIN),
             "ack_reserve": ("--ack-reserve", int, 0, HUB_OVERALL_PER_MIN),
             "msg_per_min": ("--max-msg-per-min", int, 1, 60),
             "ack_per_min": ("--max-ack-per-min", int, 1, 60),
             "airtime_s_per_min": ("--max-airtime-s-per-min", (int, float), 1, 60),
             "ack_airtime_reserve_s": ("--ack-airtime-reserve-s", (int, float), 0, 60),
             "txdelay_ms": ("--aprs-txdelay-ms", int, 0, 2000)}
APRS_MODES = ("off", "send", "full")
APRS_KEYS = {"messaging", "owned_calls", "firmware_acks", "path", "probe", *APRS_CAPS}


def _validate_aprs(h, pk):
    """packet.aprs: refuse what the hub would refuse, before anything renders."""
    host = h["host"]
    ap = pk.get("aprs")
    if ap is None:
        return
    if not isinstance(ap, dict):
        raise HostError(f"{host}: packet.aprs must be an object")
    unknown = set(ap) - APRS_KEYS
    if unknown:
        raise HostError(f"{host}: packet.aprs: unknown key(s) {', '.join(sorted(unknown))}")
    mode = ap.get("messaging", "off")
    if mode not in APRS_MODES:
        raise HostError(f"{host}: packet.aprs.messaging = {mode!r}: one of {', '.join(APRS_MODES)}")
    fa = ap.get("firmware_acks")
    if fa is not None and not isinstance(fa, bool):
        raise HostError(f"{host}: packet.aprs.firmware_acks = {fa!r}: true, false or null (not yet known)")
    allow = {c.split("-")[0].upper() for c in (pk.get("allow_calls") or [pk.get("mycall", "")])}
    owned = ap.get("owned_calls", [pk.get("mycall")])
    if not isinstance(owned, list) or not owned:
        raise HostError(f"{host}: packet.aprs.owned_calls must be a list of call-SSIDs")
    for c in owned:
        if not isinstance(c, str) or c.split("-")[0].upper() not in allow:
            raise HostError(f"{host}: packet.aprs.owned_calls {c!r} is not admitted by packet.allow_calls "
                            f"({', '.join(sorted(allow))})")
    path = ap.get("path")
    if path is not None and not aprs_path_ok(path):
        raise HostError(f"{host}: packet.aprs.path must be a list of at most 2 hops, optionally ending in NOGATE or "
                        f"RFONLY, like [\"WIDE1-1\", \"WIDE2-1\"] or [\"WIDE1-1\", \"WIDE2-1\", \"NOGATE\"]")
    for k, (_, typ, lo, hi) in APRS_CAPS.items():
        if k in ap:
            v = ap[k]
            if isinstance(v, bool) or not isinstance(v, typ) or not lo <= v <= hi:
                raise HostError(f"{host}: packet.aprs.{k} = {v!r}: {lo} to {hi}")
    total = ap.get("ui_total_per_min", 12)
    if not ap.get("ack_reserve", 4) < total:
        raise HostError(f"{host}: packet.aprs.ack_reserve must be below ui_total_per_min ({total})")
    if not ap.get("ack_airtime_reserve_s", 3) < ap.get("airtime_s_per_min", 15):
        raise HostError(f"{host}: packet.aprs.ack_airtime_reserve_s must be below airtime_s_per_min")
    pr = ap.get("probe")
    if pr is not None:
        if not isinstance(pr, dict) or set(pr) - {"target", "text"}:
            raise HostError(f"{host}: packet.aprs.probe is {{\"target\": CALL, \"text\": \"...\"}}")
        t = pr.get("target")
        if not isinstance(t, str) or not CALL.fullmatch(t):
            raise HostError(f"{host}: packet.aprs.probe.target = {t!r}: a callsign")
        text = pr.get("text", "")
        if not isinstance(text, str) or len(text) > 63 or any(not (" " <= ch <= "~") or ch in "|~{}" for ch in text):
            raise HostError(f"{host}: packet.aprs.probe.text: up to 63 printable ASCII characters, no | ~ {{ }} "
                            f"(a 3-character token is added)")


def _at(d, path, where=()):
    """(where, value) for every value at path; "*" fans out over lists and objects."""
    if not path:
        yield where, d
        return
    k, rest = path[0], path[1:]
    if k == "*":
        items = enumerate(d) if isinstance(d, list) else d.items() if isinstance(d, dict) else ()
        for i, v in items:
            yield from _at(v, rest, where + (i,))
    elif isinstance(d, dict) and k in d:
        yield from _at(d[k], rest, where + (k,))


def _where(where):
    return ".".join(str(w) for w in where)


def _strings(d, where=()):
    if isinstance(d, str):
        yield where, d
    elif isinstance(d, dict):
        for k, v in d.items():
            yield where + (k,), k
            yield from _strings(v, where + (k,))
    elif isinstance(d, list):
        for i, v in enumerate(d):
            yield from _strings(v, where + (i,))


def _validate_port(host, where, v, is_rigctl=False):
    """Validate TCP port number constraints, permitting port 0 strictly for rigctl."""
    if not isinstance(v, int) or isinstance(v, bool):
        raise HostError(f"{host}: {_where(where)} = {v!r}: must be an integer")
    if is_rigctl:
        if not (0 <= v < 65536):
            raise HostError(f"{host}: {_where(where)} = {v!r}: must be between 0 and 65535")
    else:
        if not (1 <= v < 65536):
            raise HostError(f"{host}: {_where(where)} = {v!r}: must be a valid port number (1-65535)")
    return v


def check_values(h):
    """Refuse any value that could break out of the line it is rendered into."""
    host = h.get("host", "?")
    for where, v in _strings(h):
        if CONTROL.search(v):
            raise HostError(f"{host}: {_where(where)}: control character (newline, tab, NUL) not allowed")
    for path, rule in RULES:
        if rule is None:
            continue
        for where, v in _at(h, path):
            if isinstance(v, dict) and path[-1] == "ardopcf":
                continue                  # a Mac's ardopcf is a block; its fields have their own rules
            if not isinstance(v, str) or not rule.fullmatch(v):
                raise HostError(f"{host}: {_where(where)} = {v!r}: not allowed here "
                                f"(one word: no spaces, quotes or shell characters, not starting with -)")
    for name in (h.get("addons") or {}):
        if not SLUG.fullmatch(name):
            raise HostError(f"{host}: add-on name {name!r} not allowed")
    for path in PORTS:
        for where, v in _at(h, path):
            is_rigctl = "rigctl" in path[-1] if path else False
            _validate_port(host, where, v, is_rigctl=is_rigctl)
    for path in BOOLS:
        for where, v in _at(h, path):
            if not isinstance(v, bool):
                raise HostError(f"{host}: {_where(where)} = {v!r}: must be true or false")
    for where, v in _at(h, ("radios", "*", "tx_timeout")):
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0):
            raise HostError(f"{host}: {_where(where)} = {v!r}: must be a number of seconds")
    # An amplifier the radio drives (server.py --amp/--max-drive-watts): every
    # power set stops at max_drive_watts, keying refuses above it, a keyed radio
    # measured over it is unkeyed. A typo here must fail the render, never
    # leave the amp unguarded, so the block is checked whole.
    for where, v in _at(h, ("radios", "*", "amp")):
        if not isinstance(v, dict) or set(v) - {"name", "max_drive_watts"}:
            raise HostError(f"{host}: {_where(where)} = {v!r}: an object with name and max_drive_watts")
        name, w = v.get("name"), v.get("max_drive_watts")
        if not isinstance(name, str) or not LABEL.fullmatch(name):
            raise HostError(f"{host}: {_where(where)}.name = {name!r}: the amplifier's name, one word (e.g. XPA125B)")
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not 0 < w <= 100:
            raise HostError(f"{host}: {_where(where)}.max_drive_watts = {w!r}: watts over 0 (e.g. 2.5)")
    # The control operator's class, for typed CW (cw_tx.py: where it may be
    # sent). Absent: General, as for Winlink's data sub-bands.
    for where, v in _at(h, ("radios", "*", "license_class")):
        if v not in ("extra", "advanced", "general", "technician", "novice"):
            raise HostError(f"{host}: {_where(where)} = {v!r}: one of extra, advanced, general, technician, novice")


SAFE_WORD = re.compile(r"[A-Za-z0-9_@%+=:,./~-]+")


def sd_word(w):
    """One ExecStart word, quoted the systemd way only when it needs it.
    check_values already refuses unsafe values; this keeps a word one word
    even so (and leaves today's units byte-for-byte as they are)."""
    w = str(w)
    if SAFE_WORD.fullmatch(w):
        return w
    return '"' + w.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$").replace("%", "%%") + '"'


def exec_line(argv):
    return " ".join(sd_word(w) for w in argv)


# ---------------------------------------------------------------- loading

def load(path):
    with open(path) as f:
        h = json.load(f)
    validate(h)
    return h


def validate(h):
    for k in ("host", "os", "repo", "python", "radios"):
        if k not in h:
            raise HostError(f"{h.get('host', '?')}: missing {k!r}")
    check_values(h)
    if h["os"] not in ("macos", "linux"):
        raise HostError(f"{h['host']}: os must be macos or linux, not {h['os']!r}")
    ids, ports = set(), {}
    for r in h["radios"]:
        for k in ("id", "name", "device"):
            if k not in r:
                raise HostError(f"{h['host']}: a radio is missing {k!r}")
        if r["id"] in ids:
            raise HostError(f"{h['host']}: radio id {r['id']!r} twice")
        ids.add(r["id"])
        # Two radios on one port would key the wrong transmitter: refuse.
        for k in ("web", "rigctl", "lane", "js8_port"):
            if k in r:
                p = r[k]
                if k == "rigctl" and p == 0:
                    continue
                if p in ports:
                    raise HostError(f"{h['host']}: port {p} is both {ports[p]} and {r['id']}.{k}")
                ports[p] = f"{r['id']}.{k}"
    au = h.get("auth")
    if au is not None:
        # The page's operator/read-only split (webguard.AuthPolicy). The token
        # itself never goes in a rendered file or on a command line: only
        # the path of the file holding it.
        if not isinstance(au, dict) or set(au) - {"mode", "token_file"}:
            raise HostError(f"{h['host']}: auth takes mode and token_file")
        if au.get("mode", "open") not in ("open", "readonly-lan"):
            raise HostError(f"{h['host']}: auth.mode is open or readonly-lan, not {au.get('mode')!r}")
        if au.get("mode") == "readonly-lan" and not au.get("token_file"):
            raise HostError(f"{h['host']}: auth.mode readonly-lan needs auth.token_file (a file only you can read)")
    st = h.get("station") or {}
    st_rigctl = st.get("rigctl_port")
    if st_rigctl and st_rigctl > 0 and st_rigctl in ports:
        raise HostError(f"{h['host']}: station.rigctl_port {st_rigctl} conflicts with {ports[st_rigctl]}")
    for r in h["radios"]:
        # A mixer's lowest step can be mute (the Digirig: -37 dB is off), and a
        # muted codec keys the radio at 0 W: refuse levels below codec_min_db.
        if r.get("voice_codec_db") and not r.get("codec_mixer") and h["os"] == "linux":
            raise HostError(f"{h['host']}: {r['id']}.voice_codec_db needs codec_mixer (CARD:CONTROL)")
        if r.get("js8_codec_db") and not r.get("codec_mixer") and h["os"] == "linux":
            raise HostError(f"{h['host']}: {r['id']}.js8_codec_db needs codec_mixer (CARD:CONTROL)")
        if r.get("js8_codec_db") and not r.get("lane"):
            # The codec flags ride with the radio's Winlink lane (render below).
            raise HostError(f"{h['host']}: {r['id']}.js8_codec_db needs the radio's lane (the codec block)")
        if r.get("codec_save") and not (r.get("codec_db") or r.get("voice_codec_db") or r.get("js8_codec_db")):
            raise HostError(f"{h['host']}: {r['id']}.codec_save without codec_db: nothing to save")
        lo, hi = r.get("codec_min_db"), r.get("codec_max_db")
        if lo is not None and hi is not None and hi < lo:
            raise HostError(f"{h['host']}: {r['id']}.codec_max_db {hi} is below codec_min_db {lo}")
        if lo is None and hi is None:
            continue
        for key in ("codec_db", "voice_codec_db", "js8_codec_db"):
            for part in str(r.get(key) or "").split(","):
                try:
                    db = float(part.rpartition("=")[2])
                except ValueError:
                    continue                 # server.py reports a malformed table
                if lo is not None and db < lo:
                    raise HostError(f"{h['host']}: {r['id']}.{key} {part.strip()!r} is below "
                                    f"codec_min_db {lo} (the mixer's next step down is mute)")
                if hi is not None and db > hi:
                    raise HostError(f"{h['host']}: {r['id']}.{key} {part.strip()!r} is above "
                                    f"codec_max_db {hi} (the radio's ceiling)")
    if h["radios"] and "station" not in h:
        raise HostError(f"{h['host']}: a host's radios are served through the station; add "
                        f"\"station\": {{\"https\": true}}")
    for r in h["radios"]:
        if "web" not in r:
            raise HostError(f"{h['host']}: {r['id']} needs \"web\", its page's port on this machine behind "
                            f"the station (7301 for the first radio)")
        if r["web"] == 7300:
            raise HostError(f"{h['host']}: {r['id']}.web 7300 is the station's port")
        if r.get("https") or r.get("tls_names"):
            raise HostError(f"{h['host']}: {r['id']}: https and tls_names belong to \"station\" now (it serves "
                            f"the page; the radio's own page is on loopback)")
    for u in (h.get("manual_restart") or {}):
        if not isinstance(h["manual_restart"][u], str) or not h["manual_restart"][u].strip():
            raise HostError(f"{h['host']}: manual_restart {u!r} needs the reason")
    pk = h.get("packet") or {}
    if pk.get("tnc") == "direwolf":
        dw = pk.get("direwolf")
        if not isinstance(dw, dict) or not dw.get("usb") or not dw.get("audio"):
            raise HostError(f"{h['host']}: packet.tnc \"direwolf\" needs a packet.direwolf block with "
                            f"\"usb\" (the cable's VID:PID) and \"audio\" (its sound card)")
        td = dw.get("txdelay")
        if td is not None and (not isinstance(td, int) or isinstance(td, bool) or not 10 <= td <= 2000):
            raise HostError(f"{h['host']}: packet.direwolf.txdelay = {td!r}: milliseconds, 10 to 2000")
        ig = dw.get("igate")
        if ig is not None and (not isinstance(ig, dict) or not ig.get("login") or not ig.get("passcode")):
            raise HostError(f"{h['host']}: packet.direwolf.igate needs \"login\" (callsign-SSID) and "
                            f"\"passcode\" (a file holding the APRS-IS passcode)")
    elif pk.get("direwolf"):
        raise HostError(f"{h['host']}: packet.direwolf is set but packet.tnc isn't \"direwolf\"")
    ig = pk.get("igate")
    if ig is not None:
        if not isinstance(ig, dict) or not ig.get("login") or not ig.get("passcode"):
            raise HostError(f"{h['host']}: packet.igate needs \"login\" (callsign-SSID) and "
                            f"\"passcode\" (a file holding the APRS-IS passcode)")
        if (pk.get("direwolf") or {}).get("igate"):
            raise HostError(f"{h['host']}: packet.igate and packet.direwolf.igate are both set: "
                            f"keep one, or every packet goes to APRS-IS twice")
        bm = ig.get("beacon_min")
        if bm is not None:
            if not isinstance(bm, int) or isinstance(bm, bool) or not (bm == 0 or 10 <= bm <= 120):
                raise HostError(f"{h['host']}: packet.igate.beacon_min = {bm!r}: minutes, 10 to 120 (0: none)")
            if bm and not pk.get("position"):
                raise HostError(f"{h['host']}: packet.igate.beacon_min needs packet.position (what it beacons)")
    dg = pk.get("digi")
    if dg is not None:
        if not isinstance(dg, dict) or not dg.get("call"):
            raise HostError(f"{h['host']}: packet.digi needs \"call\" (the digipeater's callsign-SSID)")
        if pk.get("tnc") == "direwolf":
            raise HostError(f"{h['host']}: packet.digi is the hub's; with Direwolf as the modem, use Direwolf's DIGIPEAT")
        v = dg.get("viscous_s", 5)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not 0 <= v <= 30:
            raise HostError(f"{h['host']}: packet.digi.viscous_s = {v!r}: seconds, 0 to 30")
        m = dg.get("max_per_min", 6)
        if not isinstance(m, int) or isinstance(m, bool) or not 1 <= m <= 30:
            raise HostError(f"{h['host']}: packet.digi.max_per_min = {m!r}: 1 to 30")
    _validate_aprs(h, pk)
    u = h.get("updates", True)
    if u is not True and u is not False and not isinstance(u, dict):
        raise HostError(f"{h['host']}: updates must be false or an object like "
                        f"{{\"at\": \"10:00\", \"apply\": false}}")
    for name, opts in (h.get("addons") or {}).items():
        if not isinstance(opts, dict):
            raise HostError(f"{h['host']}: add-on {name!r} needs an object")
    _validate_xara(h, ports)
    _validate_mercury(h, ports)
    _validate_js8(h, ports)
    listen_plan(h)
    listen_hf_plan(h)
    _validate_directory(h)
    _validate_license_lookup(h)
    _validate_peers(h)
    _validate_logsync(h)
    _validate_wavelog_cat(h)
    _validate_antennas(h)


def _validate_antennas(h):
    """antennas (antennas.py: which antenna each radio's mechanical switch is
    on, as the operator says): checked the way the station reads it."""
    if "antennas" not in h:
        return
    a = _feature("antennas")
    try:
        a.check_block(h["antennas"], {r.get("id") for r in h.get("radios") or []})
    except ValueError as e:
        raise HostError(f"{h['host']}: {e}") from None


def _validate_wavelog_cat(h):
    """wavelog_cat (wavelog_cat.py: each radio's frequency to Wavelog, its
    spot clicks back): checked the way the station reads it."""
    if "wavelog_cat" not in h:
        return
    import importlib
    try:
        b = _wavelog_cat_block(h)
        importlib.import_module("wavelog_cat").check_block(b)
        ids = {r.get("id") for r in h.get("radios") or []}
        missing = sorted(set(b.get("radios") or {}) - ids)
        if missing:
            raise ValueError(f"wavelog_cat.radios names no radio in this host file: {missing}")
    except ValueError as e:
        raise HostError(f"{h['host']}: {e}") from None
    except Exception as e:
        raise HostError(f"{h['host']}: wavelog_cat: not a valid block ({type(e).__name__})") from None


def _wavelog_cat_block(h):
    """The station's wavelog_cat block: the host file's, with logsync.wavelog's
    url and key_file when it names none (one Wavelog, one key file)."""
    b = h.get("wavelog_cat")
    if not isinstance(b, dict):
        return b
    b = dict(b)
    wl = (h.get("logsync") or {}).get("wavelog") if isinstance(h.get("logsync"), dict) else None
    for f in ("url", "key_file"):
        if f not in b and isinstance(wl, dict) and wl.get(f):
            b[f] = wl[f]
    return b


def _validate_logsync(h):
    """logsync (the logbook sync, logsync.py): checked the way the station
    reads it, so a host file the station would refuse never renders."""
    if "logsync" not in h:
        return
    # The repo root, loaded by name (stdlib only): render sits under the radio
    # server (levels.py), and a static import would make every logsync change
    # select the transmit-safety tests. logsync_test covers this wiring.
    import importlib
    try:
        importlib.import_module("logsync_config").check_block(_logsync_block(h))
    except ValueError as e:
        raise HostError(f"{h['host']}: {e}") from None
    except Exception as e:                   # a malformed block is a refusal, never a crash in the radio's save
        raise HostError(f"{h['host']}: logsync: not a valid block ({type(e).__name__})") from None


def _logsync_block(h):
    """The station's logsync block: the host file's, with the host's own
    callsign when the block names none (QRZ's User-Agent carries it)."""
    b = dict(h["logsync"]) if isinstance(h.get("logsync"), dict) else h.get("logsync")
    if isinstance(b, dict) and "call" not in b and h.get("call"):
        b["call"] = h["call"]
    return b


def _validate_directory(h):
    """winlink.directory (the P2P directory the Peer picker reads): absent
    means on with the default URL; false switches it off; an object names
    an https URL and refresh_hours (1 to 168), and on the maintainer's
    station `maintain`, the path of the directory repo clone it publishes from."""
    w = h.get("winlink") or {}
    if "directory" not in w:
        return
    pd = _feature("p2p_directory_config")
    try:
        pd.config(w["directory"])
        pd.maintain(w["directory"])
    except pd.DirectoryError as e:
        raise HostError(f"{h['host']}: {e}") from None


def _validate_license_lookup(h):
    """winlink.license_lookup (the license class of Pat's MyCall, for the HF
    data sub-bands): absent means on with callook.info; false switches it off
    (General privileges); an object names a url with {call} in it. And
    winlink.license_class, the class the operator states (no lookup then)."""
    w = h.get("winlink") or {}
    if "license_lookup" not in w and "license_class" not in w:
        return
    lc = _feature("license_class")
    try:
        if "license_lookup" in w:
            lc.config(w["license_lookup"])
        if "license_class" in w:
            lc.fixed(w["license_class"])
    except lc.LicenseConfigError as e:
        raise HostError(f"{h['host']}: {e}") from None


def _validate_peers(h):
    """station.peers: the other stations whose radios this one may use
    (station_peers.py); each https one pinned."""
    st = h.get("station")
    if not isinstance(st, dict) or "peers" not in st:
        return
    pc = _feature("station_peers_config")
    try:
        pc.check_peers(st["peers"], h["host"])
    except pc.PeerError as e:
        raise HostError(f"{h['host']}: {e}") from None


def _feature(name):
    """A station feature's stdlib-only checker at the repo root (listen_plan,
    p2p_directory_config, license_class), loaded by name. The radio server reaches render
    (levels.py), so a static import would tie every transmit-safety test to a
    Winlink feature change; the feature's own tests cover this wiring, and
    tests/affected_test.py keeps both the seam and the stdlib-only rule."""
    import importlib
    return importlib.import_module(name)


def js8_radios(h):
    """The radios that get a JS8 engine: a js8 block on the host, and a
    js8_port on the radio. A js8_port with no block (left by `remove`) is idle."""
    if not isinstance(h.get("js8"), dict):
        return []
    return [r for r in h["radios"] if r.get("js8_port")]


def _validate_js8(h, ports):
    """js8 (the JS8 engine, js8_engine.py): a callsign and grid, the radio's
    own rigctl port to key through, and its sound card. A Mac names one card
    in the block (one radio, as xara); Linux uses each radio's PipeWire nodes."""
    j = h.get("js8")
    if j is None:
        return
    host = h["host"]
    if not isinstance(j, dict):
        raise HostError(f"{host}: js8 must be an object")
    if not j.get("bin"):
        raise HostError(f"{host}: js8 is missing 'bin' (the Ranch Radio build of jf8call)")
    if not (j.get("call") or h.get("call")):
        raise HostError(f"{host}: js8 needs \"call\" (or the host's \"call\"): jf8call sends it in every frame")
    if not j.get("grid"):
        raise HostError(f"{host}: js8 is missing 'grid' (4 or 6 characters, e.g. FN31)")
    rs = js8_radios(h)
    if not rs:
        raise HostError(f"{host}: js8 is on but no radio has a js8_port (its engine's private WebSocket port)")
    for r in rs:
        if r.get("rigctl", 4532) == 0:
            raise HostError(f"{host}: {r['id']}.js8_port: the radio's rigctl port is off (0); the engine keys only "
                            f"through it (STOP TX, --no-tx and the transmit time limit apply there)")
    if h["os"] == "macos":
        for k in ("audio_in", "audio_out"):
            if not j.get(k):
                raise HostError(f"{host}: js8 is missing {k!r} (the radio's sound card, e.g. \"USB Audio CODEC\")")
        if len(rs) > 1:
            raise HostError(f"{host}: js8 on a Mac runs one engine (one sound card in the block); "
                            f"js8_port is on {', '.join(r['id'] for r in rs)}")
    else:
        for r in rs:
            if not (r.get("audio_in") and r.get("audio_out")):
                raise HostError(f"{host}: {r['id']}.js8_port needs the radio's audio_in and audio_out "
                                f"(the engine listens and plays on the radio's own card)")
    w = h.get("winlink") or {}
    taken = {}
    for k in ("pat_port", "lane_port", "ardop_port"):
        if isinstance(w.get(k), int):
            taken[w[k]] = f"winlink.{k}"
    x = w.get("xara")
    if isinstance(x, dict):
        for k in ("port", "lane_port"):
            if isinstance(x.get(k), int):
                taken[x[k]] = f"winlink.xara.{k}"
        if isinstance(x.get("port"), int):
            taken[x["port"] + 1] = "winlink.xara.port + 1"
    a = w.get("ardopcf")
    if isinstance(a, dict) and isinstance(a.get("port"), int):
        taken[a["port"]] = taken[a["port"] + 1] = "winlink.ardopcf.port"
    taken.update(_mercury_ports(h))
    for r in rs:
        p = r["js8_port"]
        if p in taken:
            raise HostError(f"{host}: port {p} is both {taken[p]} and {r['id']}.js8_port")
        if p == 7300:
            raise HostError(f"{host}: {r['id']}.js8_port 7300 is the station's port")


def js8_argv(h, r, py, repo, pth):
    """One radio's engine: js8_engine.py run, keyed through the radio's rigctl."""
    j = h["js8"]
    linux = h["os"] == "linux"
    ai, ao = (r["audio_in"], r["audio_out"]) if linux else (j["audio_in"], j["audio_out"])
    a = [py, f"{repo}/js8_engine.py", "run", "--bin", pth(j["bin"]),
         "--config-dir", pth(f"{JS8_STATE}/{r['id']}"),
         "--rigctl", f"127.0.0.1:{r.get('rigctl', 4532)}", "--ws-port", str(r["js8_port"]),
         "--call", (j.get("call") or h["call"]).upper(), "--grid", j["grid"],
         "--audio-in", ai, "--audio-out", ao]
    if linux:
        a.append("--pulse")
    if j.get("pskreporter"):
        a.append("--pskreporter")
    return a


XARA_HF = (500, 2300, 2750)


def _validate_xara(h, ports):
    """winlink.xara (VARA HF): macOS only for now, a known bandwidth, a drive
    level that never goes above the codec's (<= 0 dB), and ports no radio uses."""
    x = (h.get("winlink") or {}).get("xara")
    if x is None:
        return
    host = h["host"]
    if not isinstance(x, dict):
        raise HostError(f"{host}: winlink.xara must be an object")
    if h["os"] != "macos":
        raise HostError(f"{host}: winlink.xara (VARA HF) ships on macOS only in this version")
    if not any(r.get("lane") for r in h["radios"]):
        raise HostError(f"{host}: winlink.xara needs a radio with a Winlink lane (Pat's QSY for VARA goes through it)")
    for k in ("label", "bin", "port", "lane_port", "audio_in", "audio_out", "call", "hf", "drive_db", "log", "state"):
        if k not in x:
            raise HostError(f"{host}: winlink.xara is missing {k!r}")
    if x["hf"] not in XARA_HF or isinstance(x["hf"], bool):
        raise HostError(f"{host}: winlink.xara.hf = {x['hf']!r}: one of {', '.join(map(str, XARA_HF))} (Hz)")
    d = x["drive_db"]
    if isinstance(d, bool) or not isinstance(d, (int, float)) or not -60 <= d <= 0:
        raise HostError(f"{host}: winlink.xara.drive_db = {d!r}: a number of dB, -60 to 0")
    w = h.get("winlink") or {}
    taken = dict(ports)
    for k in ("pat_port", "lane_port", "ardop_port"):
        if isinstance(w.get(k), int):
            taken.setdefault(w[k], f"winlink.{k}")
    a = w.get("ardopcf")
    if isinstance(a, dict) and isinstance(a.get("port"), int):
        for p in (a["port"], a["port"] + 1):
            taken.setdefault(p, "winlink.ardopcf.port")
    mine = {x["lane_port"]: "winlink.xara.lane_port", x["port"]: "winlink.xara.port",
            x["port"] + 1: "winlink.xara.port + 1 (its data port)"}
    if len(mine) < 3:
        raise HostError(f"{host}: winlink.xara.lane_port {x['lane_port']} overlaps its own command/data ports")
    for p, what in mine.items():
        if p in taken:
            raise HostError(f"{host}: port {p} is both {taken[p]} and {what}")


VARA_MODEMS = ("xara", "mercury")


def vara_modem(h):
    """The modem behind Pat's varahf on this host (plan winlink-mercury 2.1):
    winlink.vara_modem, "xara" when unset (as before Mercury)."""
    return (h.get("winlink") or {}).get("vara_modem", "xara")


def vara_active(h):
    """The VARA block that runs now ("xara" or "mercury" and its block), or
    (None, None) when the host has no VARA modem for the selected backend."""
    w = h.get("winlink") or {}
    m = vara_modem(h)
    b = w.get("xara" if m == "xara" else "mercury")
    return (m, b) if isinstance(b, dict) else (None, None)


def _mercury_ports(h):
    """{port: what} for winlink.mercury's listeners and lane (whatever the backend)."""
    m = (h.get("winlink") or {}).get("mercury")
    if not isinstance(m, dict):
        return {}
    out = {}
    if isinstance(m.get("port"), int):
        out[m["port"]] = "winlink.mercury.port"
        out[m["port"] + 1] = "winlink.mercury.port + 1 (its data port)"
    for k in ("broadcast_port", "lane_port"):
        if isinstance(m.get(k), int):
            out[m[k]] = f"winlink.mercury.{k}"
    return out


def host_listeners(h, ports):
    """{port: what} for every listener this host runs besides Mercury: the
    radios' ports (ports, from validate), the station (7300) and its rigctl
    port, Pat's HTTP, the lanes, ardopcf (+1), xara (+1) and its lane, the
    packet hub's (HTTP 7310, AGW 8000, KISS 8001, control 8002, or the host
    file's url/agwpe) and the logbook sync's UDP intake."""
    taken = dict(ports)
    taken.setdefault(7300, "the station's page")
    for r in h["radios"]:
        if "rigctl" not in r:
            taken.setdefault(4532, f"{r['id']}.rigctl (4532, the default)")
    st = h.get("station") or {}
    if isinstance(st.get("rigctl_port"), int) and st["rigctl_port"] > 0:
        taken.setdefault(st["rigctl_port"], "station.rigctl_port")
    w = h.get("winlink") or {}
    if w:
        taken.setdefault(w.get("pat_port", 8095) if isinstance(w.get("pat_port", 8095), int) else 8095,
                         "winlink.pat_port (Pat's HTTP)")
    for k in ("lane_port", "ardop_port"):
        if isinstance(w.get(k), int):
            taken.setdefault(w[k], f"winlink.{k}")
            if k == "ardop_port":
                taken.setdefault(w[k] + 1, "winlink.ardop_port + 1")
    a = w.get("ardopcf")
    if isinstance(a, dict) and isinstance(a.get("port"), int):
        for p in (a["port"], a["port"] + 1):
            taken.setdefault(p, "winlink.ardopcf.port")
    x = w.get("xara")
    if isinstance(x, dict):
        for k, p in (("port", x.get("port")), ("lane_port", x.get("lane_port"))):
            if isinstance(p, int):
                taken.setdefault(p, f"winlink.xara.{k}")
        if isinstance(x.get("port"), int):
            taken.setdefault(x["port"] + 1, "winlink.xara.port + 1 (its data port)")
    pk = h.get("packet") or {}
    if pk.get("tnc"):
        for p, what in ((7310, "the packet hub's HTTP"), (8000, "the packet hub's AGW"),
                        (8001, "the packet hub's KISS"), (8002, "the packet hub's control")):
            taken.setdefault(p, what)
    for k in ("url", "agwpe"):
        v = pk.get(k)
        if isinstance(v, str):
            tail = v.rstrip("/").rpartition(":")[2]
            if tail.isdigit():
                taken.setdefault(int(tail), f"packet.{k}")
    u = (h.get("logsync") or {}).get("udp") or {}
    if isinstance(u.get("port"), int):
        taken.setdefault(u["port"], "logsync.udp.port")
    return taken


def mercury_ini_rel(ini):
    """winlink.mercury.ini as a path relative to the home folder, or None
    when it isn't one: "~/" then a normalized relative path (no "..", ".",
    empty part or trailing "/"). Install writes there and -C names the same
    file (panel M1 #10: "~//x" rendered as /x)."""
    if not isinstance(ini, str) or not ini.startswith("~/"):
        return None
    rel = ini[2:]
    parts = rel.split("/")
    if not rel or any(p in ("", ".", "..") for p in parts) or os.path.normpath(rel) != rel or os.path.isabs(rel):
        return None
    return rel


MERCURY_KEYS = ("bin", "call", "audio_in", "audio_out", "port", "broadcast_port", "lane_port", "ini", "log")


def _validate_mercury(h, ports):
    """winlink.mercury (Mercury HF, plan winlink-mercury M1) and
    winlink.vara_modem: macOS only, a radio with a lane, its INI under the
    home folder (render writes it), and ports that overlap nothing this host
    listens on. Mercury replaces a -p outside 1..65534 or a -b outside
    1..65535 with its defaults without failing (mercury_engine.c:177-181):
    those are refused here, so the agent never listens where nobody looks."""
    host = h["host"]
    w = h.get("winlink") or {}
    vm = w.get("vara_modem", "xara")
    if vm not in VARA_MODEMS:
        raise HostError(f"{host}: winlink.vara_modem = {vm!r}: one of {', '.join(VARA_MODEMS)}")
    m = w.get("mercury")
    if vm == "mercury" and not isinstance(m, dict):
        raise HostError(f"{host}: winlink.vara_modem is mercury but winlink.mercury is not set up")
    if m is None:
        return
    if not isinstance(m, dict):
        raise HostError(f"{host}: winlink.mercury must be an object")
    if h["os"] != "macos":
        raise HostError(f"{host}: winlink.mercury (Mercury HF) ships on macOS only in this version")
    lanes = [r["id"] for r in h["radios"] if r.get("lane")]
    if not lanes:
        raise HostError(f"{host}: winlink.mercury needs a radio with a Winlink lane (Pat's QSY goes through it)")
    if len(lanes) > 1:
        # One Mercury, one lane on 127.0.0.1:lane_port: only one radio server
        # could bind it (panel M1 #5).
        raise HostError(f"{host}: winlink.mercury runs one Mercury on one radio, but {', '.join(lanes)} all have a "
                        f"Winlink lane; this version takes one")
    for k in MERCURY_KEYS:
        if k not in m:
            raise HostError(f"{host}: winlink.mercury is missing {k!r}")
    unknown = set(m) - set(MERCURY_KEYS)
    if unknown:
        raise HostError(f"{host}: winlink.mercury: unknown key(s) {', '.join(sorted(unknown))}")
    if not 1 <= m["port"] <= 65534:
        raise HostError(f"{host}: winlink.mercury.port = {m['port']}: 1 to 65534 (its data port is +1); "
                        f"Mercury would listen on 8300 instead, silently")
    if not 1 <= m["broadcast_port"] <= 65535:
        raise HostError(f"{host}: winlink.mercury.broadcast_port = {m['broadcast_port']}: 1 to 65535; "
                        f"Mercury would listen on 8100 instead, silently")
    if mercury_ini_rel(m["ini"]) is None:
        raise HostError(f"{host}: winlink.mercury.ini = {m['ini']!r}: a file under ~/ (render writes it there), "
                        f"no '..', '.', or '//' in it")
    mine = {}
    for p, what in _mercury_ports(h).items():
        if p in mine:
            raise HostError(f"{host}: port {p} is both {mine[p]} and {what}")
        mine[p] = what
    if len(mine) < 4:
        raise HostError(f"{host}: winlink.mercury's port, port + 1, broadcast_port and lane_port must be four ports")
    taken = host_listeners(h, ports)
    for p, what in mine.items():
        if p in taken:
            raise HostError(f"{host}: port {p} is both {taken[p]} and {what}")


def listen_plan(h):
    """The host's Winlink listen window (winlink.listen), checked: VHF/UHF
    packet (ax25+agwpe) only, in a data sub-band, never 144.390, max_hours
    0.25 to 12. None when the block is absent (the feature stays hidden)."""
    w = h.get("winlink") or {}
    if "listen" not in w:
        return None
    lp = _feature("listen_plan")
    try:
        return lp.ListenPlan.from_block(w["listen"])
    except lp.ListenError as e:
        raise HostError(f"{h['host']}: {e}") from None


def listen_hf_plan(h):
    """The host's attended HF listen plan (winlink.listen_hf), checked:
    ARDOP or VARA HF channels whose whole signal is in an HF data sub-band,
    on a host whose radio has that modem. None when the block is absent."""
    w = h.get("winlink") or {}
    if "listen_hf" not in w:
        return None
    lp = _feature("listen_plan")
    try:
        plan = lp.HfListenPlan.from_block(w["listen_hf"])
    except lp.ListenError as e:
        raise HostError(f"{h['host']}: {e}") from None
    if not any(r.get("lane") for r in h.get("radios", [])):
        raise HostError(f"{h['host']}: winlink.listen_hf needs a radio with a Winlink lane")
    if any(c.modem == "varahf" for c in plan.channels):
        if vara_modem(h) == "mercury":
            # Mercury's station ID covers armed sessions (M0); an answered
            # listen is not in this version.
            raise HostError(f"{h['host']}: winlink.listen_hf has a VARA HF channel, and VARA HF is Mercury "
                            f"on this host: listening over Mercury is not in this version")
        if not isinstance(w.get("xara"), dict):
            raise HostError(f"{h['host']}: winlink.listen_hf has a VARA HF channel but winlink.xara is not set up")
    return plan


# ---------------------------------------------------------------- paths

def _unit_path(p):
    """~ -> %h for a systemd user unit."""
    return "%h" + p[1:] if p.startswith("~") else p


def _abs(p, home):
    return home + p[1:] if p.startswith("~") else p


def systemd_escape_path(p):
    """systemd-escape --path, for the device names we use."""
    parts = [x for x in p.strip("/").split("/") if x]
    out = []
    for part in parts:
        s = ""
        for i, ch in enumerate(part):
            if (ch.isalnum() and ch.isascii()) or ch in ":_" or (ch == "." and i > 0):
                s += ch
            else:
                s += "\\x%02x" % ord(ch)
        out.append(s)
    return "-".join(out)


# ---------------------------------------------------------------- server.py

def updates(h):
    """The host's update check: {"at", "apply", "label"}, or None when "updates": false."""
    u = h.get("updates", True)
    if u is False:
        return None
    u = u if isinstance(u, dict) else {}
    return {"at": u.get("at", UPDATE_AT), "apply": bool(u.get("apply", False)), "label": u.get("label", UPDATE_LABEL)}


def hub_argv(h, py, repo, pth):
    """The packet hub's command line (tnc_hub.py), either OS."""
    p = h["packet"]
    tnc = DIREWOLF_PTY if p["tnc"] == "direwolf" else p["tnc"]
    argv = [py, f"{repo}/tnc_hub.py", "--tnc", tnc, "--mycall", p["mycall"]]
    if p.get("allow_calls"):
        argv += ["--allow-calls", ",".join(p["allow_calls"])]
    if p.get("tx"):
        argv += ["--tx"]                 # transmit allowed (off unless the host file says so)
    pos = p.get("position")
    if pos:                              # this station on the APRS map; distances from it
        argv += ["--lat", str(pos["lat"]), "--lon", str(pos["lon"])]
    if p["tnc"] == "direwolf":
        argv += ["--control-port", "0"]  # the radio-control channel is the UV-PRO's alone
    if p.get("title"):
        argv += ["--title", p["title"]]  # the hub page's heading (else "UV-PRO Packet")
    ig = p.get("igate")
    if ig:                               # receive-only iGate in the hub, for any modem
        argv += ["--igate-login", ig["login"], "--igate-passcode-file", pth(ig["passcode"])]
        if ig.get("server"):
            argv += ["--igate-server", ig["server"]]
        if ig.get("beacon_min"):         # its position to APRS-IS only, as an RX-only iGate
            argv += ["--igate-beacon-min", str(ig["beacon_min"])]
            if ig.get("comment"):
                argv += ["--igate-comment", ig["comment"]]
    dg = p.get("digi")
    if dg:                               # fill-in digipeater (digi.py); transmits only with "tx"
        argv += ["--digi", dg["call"]]
        if "viscous_s" in dg:
            argv += ["--digi-viscous", str(dg["viscous_s"])]
        if "max_per_min" in dg:
            argv += ["--max-digi-per-min", str(dg["max_per_min"])]
    ap = p.get("aprs") or {}
    mode = ap.get("messaging", "off")
    if mode != "off":                    # APRS messaging (aprs_msg.py); transmits only with "tx"
        argv += ["--aprs-messaging", mode]
        if ap.get("owned_calls"):
            argv += ["--aprs-owned-calls", ",".join(ap["owned_calls"])]
        if "firmware_acks" in ap:
            argv += ["--aprs-firmware-acks", {True: "true", False: "false", None: "null"}[ap["firmware_acks"]]]
        if ap.get("path"):
            argv += ["--aprs-path", ",".join(ap["path"])]
        pr = ap.get("probe") or {}
        if pr.get("target"):             # the round-trip probe (aprs_probe.py), from the page only
            argv += ["--aprs-probe-target", pr["target"]]
            if pr.get("text"):
                argv += ["--aprs-probe-text", pr["text"]]
    for k, (flag, _, _, _) in APRS_CAPS.items():
        if k in ap:
            argv += [flag, str(ap[k])]
    if ig and ig.get("observe", mode != "off"):
        argv += ["--igate-observe"]      # read APRS-IS for our own calls (receive only)
    argv += auth_args(h, pth)
    return argv


def direwolf_argv(h, py, repo, pth):
    """direwolf_tnc.py's command line: Direwolf as the hub's modem."""
    p = h["packet"]
    d = p["direwolf"]
    argv = [py, f"{repo}/direwolf_tnc.py", "--usb", d["usb"], "--audio", d["audio"],
            "--mycall", p["mycall"], "--ptt", d.get("ptt", "off")]
    if d.get("bin"):
        argv += ["--direwolf", pth(d["bin"])]
    if d.get("txdelay"):
        argv += ["--txdelay", str(d["txdelay"])]
    ig = d.get("igate")
    if ig:
        argv += ["--igate-login", ig["login"], "--igate-passcode-file", pth(ig["passcode"])]
        if ig.get("server"):
            argv += ["--igate-server", ig["server"]]
    return argv


def server_args(h, r, pth):
    """The server.py arguments for radio r: the radio alone, behind the
    station (its page on loopback at r["web"]), with its rigctl port and its
    Winlink lane (the lane, codec level and station ID are the radio's). Pat,
    Mesh, the packet tab, the add-ons and the Modules tab are the station's
    (station_json), on both OSes."""
    a = []
    linux = h["os"] == "linux"
    if r.get("rig"):
        a += ["--rig", r["rig"]]
    if r.get("rigctld"):
        a += ["--rigctld", r["rigctld"]]
    a += ["--port", r["device"]]
    if r.get("audio_in") and r.get("audio_out"):
        a += ["--audio-device", f"pipewire:{r['audio_in']},{r['audio_out']}"]
    elif r.get("audio_device"):
        a += ["--audio-device", r["audio_device"]]
    if r.get("tx_timeout"):
        a += ["--tx-timeout", str(r["tx_timeout"])]
    if r.get("license_class"):
        a += ["--license-class", r["license_class"]]
    if r.get("amp"):
        a += ["--amp", r["amp"]["name"], "--max-drive-watts", f"{r['amp']['max_drive_watts']:g}"]
    a += ["--stop-state", pth(f"{STOP_STATE}/{r['id']}.json")]   # STOP TX survives a restart
    if r.get("tx") is False:                    # receive only (init, until there's a callsign)
        a += ["--no-tx"]
    if r.get("auto_tune"):
        a += ["--auto-tune"]
    a += ["--host", "127.0.0.1", "--listen", str(r["web"])]      # behind the station: page on loopback
    if linux:
        a += ["--rigctl-host", r.get("rigctl_host", "0.0.0.0")]
    elif r.get("rigctl_host"):
        a += ["--rigctl-host", r["rigctl_host"]]
    if r.get("rigctl") is not None:
        a += ["--rigctl-port", str(r["rigctl"])]
    w = h.get("winlink")
    if r.get("lane"):
        a += ["--winlink-rigctl-port", str(r["lane"])]
        x = (w or {}).get("xara")
        if isinstance(x, dict):                     # VARA HF: xara's own lane and log
            # (also with Mercury selected: xara's lane then listens to refuse
            # every key, plan winlink-mercury 2.1)
            a += ["--winlink-vara-log", pth(x["log"]), "--winlink-vara-rigctl-port", str(x["lane_port"]),
                  "--winlink-vara-port", str(x["port"]), "--winlink-vara-label", x["label"]]
        m = (w or {}).get("mercury")
        if isinstance(m, dict) and vara_modem(h) == "mercury":
            # Mercury HF behind Pat's varahf: its own lane, the station's CW ID
            # (Mercury sends none), and the ports its listeners are checked on.
            a += ["--winlink-vara-modem", "mercury", "--winlink-mercury-rigctl-port", str(m["lane_port"]),
                  "--winlink-mercury-call", m["call"].upper(), "--winlink-mercury-port", str(m["port"]),
                  "--winlink-mercury-broadcast-port", str(m["broadcast_port"])]
        if r.get("codec_db"):
            a += ["--winlink-codec-db", r["codec_db"]]
        if r.get("codec_mixer"):
            a += ["--winlink-codec-mixer", r["codec_mixer"]]
        if r.get("voice_codec_db"):
            a += ["--voice-codec-db", r["voice_codec_db"]]
        if r.get("js8_codec_db"):
            a += ["--js8-codec-db", r["js8_codec_db"]]
        if r.get("codec_min_db") is not None:
            a += ["--codec-min-db", f"{r['codec_min_db']:g}"]
        if r.get("codec_max_db") is not None:
            a += ["--codec-max-db", f"{r['codec_max_db']:g}"]
        if r.get("codec_save"):
            a += ["--codec-save", f"{h['host']}:{r['id']}"]
        logs = (w or {}).get("ardop_logs", ARDOP_STATE)
        a += ["--winlink-ardop-log", pth(logs + f"/{r['id']}" if linux else logs)]
        if r.get("winlink_mode"):
            a += ["--winlink-mode", r["winlink_mode"]]
    a += auth_args(h, pth)
    return a


def auth_args(h, pth):
    """--auth-mode/--auth-token-file for the radio server and the hub (the
    station reads the same from station.json). Nothing when open."""
    au = h.get("auth") or {}
    if au.get("mode", "open") == "open":
        return []
    return ["--auth-mode", au["mode"], "--auth-token-file", pth(au["token_file"])]


# ---------------------------------------------------------------- systemd

def unit(host, sections):
    out = [HEADER.format(host=host)]
    for name, items in sections:
        out.append(f"\n[{name}]\n")
        out += [f"{k}={v}\n" for k, v in items]
    return "".join(out)


def parse_unit(text):
    """{section: {key: [values]}} without comments, blank lines or Description.
    Values keep their order for Exec*/Environment keys; others are sorted."""
    d, sec = {}, None
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = d.setdefault(line[1:-1], {})
            continue
        k, _, v = line.partition("=")
        if sec is None or k == "Description":
            continue
        sec.setdefault(k.strip(), []).append(v.strip())
    for s in d.values():
        for k, v in s.items():
            if not ORDERED_KEYS.match(k):
                v.sort()
    return d


def _linux(h):
    # systemd doesn't expand ~ (init writes ~/ranch-radio/.venv/bin/python): %h it.
    host, py, repo = h["host"], _unit_path(h["python"]), _unit_path(h["repo"])
    arts = []
    for r in h["radios"]:
        rid = r["id"]
        # A network radio (OpenX6X00's TCI server: "device" is host[:port]) has no
        # device unit to bind to; its server starts with the session and reconnects.
        dev = systemd_escape_path(r["device"]) + ".device" if r["device"].startswith("/dev/") else None
        binds = [("BindsTo", dev), ("After", dev)] if dev else []
        wanted = [("WantedBy", dev if dev else "default.target")]
        svc, sock = f"{rid}-remote.service", f"{rid}-remote.socket"
        pre = []
        if r.get("lane"):
            logs = (h.get("winlink") or {}).get("ardop_logs", ARDOP_STATE)
            pre = [("ExecStartPre", f"/usr/bin/mkdir -p {_unit_path(logs)}/{rid}")]
        if r.get("audio_in") and r.get("audio_out"):
            pre.append(("ExecStartPre", wait_audio(r)))
        argv = exec_line([py, f"{repo}/server.py"] + server_args(h, r, _unit_path))
        unit_deps = [("Description", r.get("description", f"Ranch Radio: {r['name']}")),
                     ("After", "network-online.target sound.target pipewire.service wireplumber.service"),
                     ("Wants", "pipewire.service wireplumber.service")] + binds
        if r.get("rigctl") and r["rigctl"] > 0:
            unit_deps += [("Wants", sock), ("After", sock)]
        arts.append(Artifact(rid, f"{UNIT_DIR}/{svc}", "systemd", unit(host, [
            ("Unit", unit_deps),
            ("Service", pre + [("ExecStart", argv),
                               ("Restart", "on-failure"), ("RestartSec", "5"),
                               ("NotifyAccess", "main"),
                               ("FileDescriptorStoreMax", "16"), ("FileDescriptorStorePreserve", "restart"),
                               ("RuntimeDirectory", f"{rid}-remote"), ("RuntimeDirectoryPreserve", "restart"),
                               ("TimeoutStopSec", "10")]),
            ("Install", wanted)])))
        if r.get("rigctl") and r["rigctl"] > 0:
            arts.append(Artifact(rid, f"{UNIT_DIR}/{sock}", "systemd", unit(host, [
                ("Unit", [("Description", f"rigctl port ({r['rigctl']}) for Ranch Radio ({r['name']}), "
                                          "held across server restarts")] + binds),
                ("Socket", [("ListenStream", f"0.0.0.0:{r['rigctl']}")]),
                ("Install", wanted)])))
        for name, lines in (r.get("dropins") or {}).items():
            body = HEADER.format(host=host) + "[Service]\n" + "".join(l + "\n" for l in lines)
            arts.append(Artifact(rid, f"{UNIT_DIR}/{svc}.d/{name}", "systemd", body))

    for r in js8_radios(h):
        rid = r["id"]
        arts.append(Artifact("js8", f"{UNIT_DIR}/{rid}-js8.service", "systemd", unit(host, [
            ("Unit", [("Description", f"Ranch Radio: JS8 engine for {r['name']} (jf8call, keyed through its rigctl)"),
                      ("After", f"{rid}-remote.service"), ("BindsTo", f"{rid}-remote.service")]),
            ("Service", [("ExecStart", exec_line(js8_argv(h, r, py, repo, _unit_path))),
                         ("Restart", "on-failure"), ("RestartSec", "10"), ("TimeoutStopSec", "10")]),
            ("Install", [("WantedBy", f"{rid}-remote.service")])])))

    rules = wireplumber_rules(h)
    if rules:
        arts.append(Artifact("audio", WIREPLUMBER_CONF, "text", rules))

    st = h["station"]
    argv = [py, f"{repo}/station.py", "--config", f"%h/{STATION_JSON}"]
    if st.get("https"):
        argv += ["--https", "--tls-name", "%l"]
        for n in st.get("tls_names", []):
            argv += ["--tls-name", n]
    if st.get("rigctl_port") is not None:
        argv += ["--rigctl-port", str(st["rigctl_port"])]
    arts.append(Artifact("station", f"{UNIT_DIR}/station.service", "systemd", unit(host, [
        ("Unit", [("Description", "Ranch Radio station: one page (7300), the shared rigctl port (4532), "
                                  "Winlink and Mesh"),
                  ("After", "network-online.target sound.target pipewire.service"),
                  ("Wants", "pipewire.service")]),
        ("Service", [("ExecStart", " ".join(argv)), ("Restart", "on-failure"), ("RestartSec", "5"),
                     ("TimeoutStopSec", "15")]),
        ("Install", [("WantedBy", "default.target")])])))
    arts.append(Artifact("station", STATION_JSON, "json", station_json(h)))

    p = h.get("packet")
    if p and p.get("tnc"):
        argv = hub_argv(h, py, repo, _unit_path)
        tnc_val = p.get("tnc", "")
        is_dw = tnc_val == "direwolf"
        is_tcp = is_dw or (isinstance(tnc_val, str) and tnc_val.startswith("tcp:"))
        desc = ("Packet hub (APRS + Winlink, Direwolf on a USB sound card cable)" if is_dw else
                "Packet hub (APRS + Winlink over network KISS TNC)" if is_tcp else
                "UV-PRO packet hub (APRS + Winlink over the radio's Bluetooth KISS TNC)")
        after = (DIREWOLF_SERVICE if is_dw else "network-online.target") if is_tcp \
            else "bluetooth.target network-online.target"
        wants = (DIREWOLF_SERVICE if is_dw else "network-online.target") if is_tcp else "bluetooth.target"
        if is_dw:
            arts.append(Artifact("packet", f"{UNIT_DIR}/{DIREWOLF_SERVICE}", "systemd", unit(host, [
                ("Unit", [("Description", "Direwolf: the packet hub's modem on the USB sound card cable "
                                          "(no network ports; waits for the cable)")]),
                ("Service", [("ExecStart", exec_line(direwolf_argv(h, py, repo, _unit_path))),
                             ("Restart", "always"), ("RestartSec", "10"), ("TimeoutStopSec", "15")]),
                ("Install", [("WantedBy", "default.target")])])))
        svc = [("ExecStart", exec_line(argv)), ("Restart", "on-failure"), ("RestartSec", "5"),
               ("TimeoutStopSec", "10")]
        if not is_tcp:
            # Keep the Bluetooth link to the radio across restarts and
            # stops: the UV-PRO refuses a new KISS link until it is
            # power-cycled (2026-10-19). The hub parks the socket here.
            svc += [("FileDescriptorStoreMax", "1"), ("FileDescriptorStorePreserve", "yes")]
        svc.append(("NotifyAccess", "main"))
        unit_name = "uvpro-hub.service" if (isinstance(tnc_val, str) and tnc_val.startswith("bt:")) else "packet-hub.service"
        arts.append(Artifact("packet", f"{UNIT_DIR}/{unit_name}", "systemd", unit(host, [
            ("Unit", [("Description", desc), ("After", after), ("Wants", wants)]),
            ("Service", svc),
            ("Install", [("WantedBy", "default.target")])])))
        ph = p.get("pat_http")
        if ph:
            arts.append(Artifact("packet", f"{UNIT_DIR}/pat-http.service", "systemd", unit(host, [
                ("Unit", [("Description", f"Pat Winlink web UI (http://{ph['addr']}), via the packet hub"),
                          ("After", unit_name), ("Wants", unit_name)]),
                ("Service", [("ExecStart", f"{_unit_path(ph['pat'])} http --addr {ph['addr']}"),
                             ("Restart", "on-failure"), ("RestartSec", "5")]),
                ("Install", [("WantedBy", "default.target")])])))

    u = updates(h)
    if u:
        what = "check for updates and apply them" if u["apply"] else "check for updates and say so"
        arts.append(Artifact("updates", f"{UNIT_DIR}/{UPDATE_SERVICE}", "systemd", unit(host, [
            ("Unit", [("Description", f"Ranch Radio: {what} (ranch-radio update --scheduled)")]),
            # oneshot, no [Install]: only the timer starts it. RANCH_RADIO_UPDATE_JOB:
            # what it runs (a rollback's older code too) never restarts it.
            ("Service", [("Type", "oneshot"), ("Environment", "RANCH_RADIO_UPDATE_JOB=1"),
                         ("ExecStart", exec_line([py, f"{repo}/ranch-radio", "update", host, "--scheduled"]))])])))
        arts.append(Artifact("updates", f"{UNIT_DIR}/{UPDATE_TIMER}", "systemd", unit(host, [
            ("Unit", [("Description", f"Ranch Radio: {what}, daily at {u['at']}")]),
            ("Timer", [("OnCalendar", f"*-*-* {u['at']}:00"), ("Persistent", "true")]),
            ("Install", [("WantedBy", "timers.target")])])))
    return arts


def wait_audio(r):
    """ExecStartPre: wait up to 20 s for the radio's sound card in PipeWire.

    The unit starts when the serial port appears; the sound card on the same
    adapter can come a second later, and the mixer steps and ardopcf then
    miss it (linux-station, 2026-10-17). "-": a missing card never blocks the radio.
    """
    return ("-/bin/sh -c 'for i in $$(seq 40); do "
            f"pactl get-sink-volume {r['audio_out']} >/dev/null 2>&1 && "
            f"pactl get-source-volume {r['audio_in']} >/dev/null 2>&1 && exit 0; "
            "sleep 0.5; done; echo sound card not in PipeWire after 20 s >&2'")


def wireplumber_rules(h):
    """WirePlumber rules that pin each radio sound card's node names.

    Replugged quickly, a card can come back as "<name>.2" while WirePlumber
    still holds the old name; the radio server, ardopcf and remote-audio
    tunnels name the card, so they then miss it (G90, linux-station, 2026-10-17).
    Rules apply after WirePlumber's renaming, so matching the name with any
    suffix and setting it back undoes it. The low priority keeps the card
    from becoming the desktop default, where desktop sounds would go on air.
    """
    rules = []
    for r in h["radios"]:
        if not (r.get("audio_in") and r.get("audio_out")):
            continue
        for what, name in (("transmit", r["audio_out"]), ("receive", r["audio_in"])):
            rules.append(
                f"  # {r['name']} {what} audio\n"
                "  {\n"
                f'    matches = [ {{ node.name = "~{name}*" }} ]\n'
                "    actions = {\n"
                "      update-props = {\n"
                f'        node.name = "{name}"\n'
                f"        priority.session = {RADIO_AUDIO_PRIORITY}\n"
                "      }\n"
                "    }\n"
                "  }\n")
    if not rules:
        return None
    return (HEADER.format(host=h["host"])
            + "# WirePlumber reads this at start: systemctl --user restart wireplumber.\n"
            + "monitor.alsa.rules = [\n" + "".join(rules) + "]\n")


def station_json(h):
    """The station's config (station.py --config), both OSes. A radio's
    "modems" says which HF modems its lane has (ARDOP; VARA HF when xara is
    set up on the host), and "vara_port" xara's command port, which Pat's
    varahf.addr must name before a VARA session is let through."""
    linux = h["os"] == "linux"
    backend, vb = vara_active(h)
    has_mercury = isinstance((h.get("winlink") or {}).get("mercury"), dict)
    radios = []
    for r in h["radios"]:
        e = {"id": r["id"], "name": r["name"], "device": r["device"]}
        if linux:
            e["unit"] = f"{r['id']}-remote.service"
        for k in ("web", "rigctl", "lane", "audio_in", "audio_out", "jtdx_profile"):
            if k in r:
                e[k] = r[k]
        e.setdefault("rigctl", 4532)        # server.py's default when the host file names none
        if r.get("lane"):
            e["modems"] = ["ardop"] + (["varahf"] if vb else [])
            if vb:
                e["vara_port"] = vb["port"]        # Pat's varahf.addr must name it
            if backend == "xara":
                e["vara_log"] = vb["log"]          # the session record's speed level is read from it
            if has_mercury and vb:
                # The page's label (and the RMS list's tag) follow the backend;
                # a host without Mercury renders as before.
                e["vara_backend"] = vara_modem(h)
        radios.append(e)
    d = {"name": h["host"], "radios": radios}
    if h.get("packet"):
        d["packet"] = {k: h["packet"][k] for k in ("url", "agwpe", "name", "title") if k in h["packet"]}
        tnc = h["packet"].get("tnc")
        if isinstance(tnc, str) and (tnc.startswith("tcp:") or tnc == "direwolf") and "name" not in d["packet"]:
            d["packet"]["name"] = "KISS TNC"      # not the UV-PRO, which the page assumes when unnamed
    if h.get("winlink"):
        d["winlink"] = dict(h["winlink"])
    if h.get("mesh"):
        d["mesh"] = dict(h["mesh"])
    if h.get("logsync"):
        d["logsync"] = _logsync_block(h)
    if h.get("wavelog_cat"):
        d["wavelog_cat"] = _wavelog_cat_block(h)
    if h.get("antennas"):
        d["antennas"] = h["antennas"]
    if js8_radios(h):
        d["js8"] = {"radios": {r["id"]: r["js8_port"] for r in js8_radios(h)}}
    if h.get("addons"):
        d["addons"] = h["addons"]
    peers = (h.get("station") or {}).get("peers")
    if peers:
        d["peers"] = _feature("station_peers_config").check_peers(peers, h["host"])
    d["host_file"] = h["host"]                  # the station page's Modules tab
    au = h.get("auth") or {}
    if au.get("mode", "open") != "open":
        d["auth"] = {"mode": au["mode"], "token_file": au["token_file"]}
    return d


# ---------------------------------------------------------------- launchd

def _macos(h, home):
    pth = lambda p: _abs(p, home)  # noqa: E731
    repo, py = pth(h["repo"]), pth(h["python"])
    arts = []
    for r in h["radios"]:
        log = pth(r.get("log", h["repo"] + "/server.log"))
        d = {"KeepAlive": True, "Label": r["label"], "ProcessType": "Interactive",
             "ProgramArguments": [py, f"{repo}/server.py"] + server_args(h, r, pth),
             "RunAtLoad": True, "StandardErrorPath": log, "StandardOutPath": log,
             "WorkingDirectory": repo}
        if r.get("path"):
            d["EnvironmentVariables"] = {"PATH": r["path"]}
        arts.append(Artifact(r["id"], f"{AGENTS}/{r['label']}.plist", "plist", d))

    st = h.get("station")
    if st is not None:
        label = st.get("label", STATION_LABEL)
        log = pth(STATION_LOG)
        argv = [py, f"{repo}/station.py", "--config", pth("~/" + STATION_JSON)]
        if st.get("https"):
            argv += ["--https"]
            for n in st.get("tls_names", []):
                argv += ["--tls-name", n]
        # The shared rigctl port is off unless the host file asks: on a Mac the
        # radio's own port is what JTDX has always used, with no relay to restart.
        argv += ["--rigctl-port", str(st.get("rigctl_port", 0))]
        arts.append(Artifact("station", f"{AGENTS}/{label}.plist", "plist", {
            "KeepAlive": True, "Label": label, "ProcessType": "Interactive",
            "ProgramArguments": argv, "RunAtLoad": True,
            "StandardErrorPath": log, "StandardOutPath": log, "WorkingDirectory": repo,
            "EnvironmentVariables": {"PATH": st.get("path", MAC_PATH)}}))
        arts.append(Artifact("station", STATION_JSON, "json", station_json(h)))

    w = h.get("winlink") or {}
    a = w.get("ardopcf")
    if isinstance(a, dict):
        logs = pth(w["ardop_logs"])
        arts.append(Artifact("winlink", f"{AGENTS}/{a['label']}.plist", "plist", {
            "KeepAlive": True, "Label": a["label"], "ProcessType": "Interactive",
            "ProgramArguments": [pth(a["bin"]), "--logdir", logs, "--hostcommands", a["hostcommands"],
                                 str(a["port"]), a["audio_in"], a["audio_out"]],
            "RunAtLoad": True, "StandardErrorPath": f"{logs}/console.log",
            "StandardOutPath": f"{logs}/console.log"}))

    x = w.get("xara")
    if isinstance(x, dict) and vara_modem(h) == "xara":
        # xara keys the radio through its own lane on the radio's server (it
        # may key only while a VARA session is armed there). KeepAlive: xara
        # exits on a refused key or a keyer fault and must come back;
        # ThrottleInterval bounds a crash loop to one start per 10 s.
        console = pth("~/Library/Logs/ranch-radio-xara-console.log")
        arts.append(Artifact("vara", f"{AGENTS}/{x['label']}.plist", "plist", {
            "KeepAlive": True, "Label": x["label"], "ProcessType": "Interactive", "RunAtLoad": True,
            "ThrottleInterval": 10,
            "ProgramArguments": [pth(x["bin"]), "--call", x["call"], "--hf", str(x["hf"]),
                                 "--audio", "coreaudio", "--capture", x["audio_in"], "--playback", x["audio_out"],
                                 "--radio", "--ptt", f"rigctld:127.0.0.1:{x['lane_port']}",
                                 "--addr", "127.0.0.1", "--port", str(x["port"]), "--kiss-port", "off",
                                 "--drive-db", f"{x['drive_db']:g}", "--log", pth(x["log"]), "--quiet",
                                 "--state-dir", pth(x["state"])],
            "StandardErrorPath": console, "StandardOutPath": console}))

    m = w.get("mercury")
    if isinstance(m, dict) and vara_modem(h) == "mercury":
        # Mercury HF (plan winlink-mercury 2.4): the patched build's listeners
        # on loopback only (MERCURY_BIND_ADDR), no websocket (no -G/-U), PTT
        # through its own lane, pinned INI. KeepAlive and the throttle as xara.
        mt = _feature("mercury_tnc")
        console = pth("~/Library/Logs/ranch-radio-mercury-console.log")
        arts.append(Artifact("mercury", f"{AGENTS}/{mt.LABEL}.plist", "plist", {
            "KeepAlive": True, "Label": mt.LABEL, "ProcessType": "Interactive", "RunAtLoad": True,
            "ThrottleInterval": 10, "EnvironmentVariables": dict(mt.BIND_ENV),
            "ProgramArguments": mt.agent_argv(pth(m["bin"]), pth("~/" + mercury_ini_rel(m["ini"])),
                                              m["audio_in"], m["audio_out"],
                                              m["port"], m["broadcast_port"], m["lane_port"], pth(m["log"])),
            "StandardErrorPath": console, "StandardOutPath": console}))
        arts.append(Artifact("mercury", mercury_ini_rel(m["ini"]), "text",
                             mt.ini_text(m["call"].upper(), m["port"], m["broadcast_port"], m["lane_port"])))
    if isinstance(m, dict) and st is not None:
        # The Winlink page's VARA HF modem toggle (ranch_radio/vara_switch.py):
        # the switch restarts the station, so it runs here, outside it. One
        # shot: no RunAtLoad (install loads it, nothing starts), no KeepAlive
        # (a switch that stopped is never re-run on its own); the station
        # kickstarts it for one planned, approved request. Either backend.
        log = pth(VARA_SWITCH_LOG)
        arts.append(Artifact("mercury", f"{AGENTS}/{VARA_SWITCH_LABEL}.plist", "plist", {
            "Label": VARA_SWITCH_LABEL, "ProcessType": "Interactive", "RunAtLoad": False, "KeepAlive": False,
            "ProgramArguments": [py, f"{repo}/ranch-radio", "vara-switch-job"], "WorkingDirectory": repo,
            "EnvironmentVariables": {"PATH": st.get("path", MAC_PATH)},
            "StandardErrorPath": log, "StandardOutPath": log}))

    for r in js8_radios(h):
        # KeepAlive: a refused start (not the Ranch Radio build) exits and is
        # retried, loudly in its log, once per ThrottleInterval.
        label = h["js8"].get("label", JS8_LABEL)
        log = pth(f"~/Library/Logs/ranch-radio-js8-{r['id']}.log")
        arts.append(Artifact("js8", f"{AGENTS}/{label}.plist", "plist", {
            "KeepAlive": True, "Label": label, "ProcessType": "Interactive", "RunAtLoad": True,
            "ThrottleInterval": 10, "ProgramArguments": js8_argv(h, r, py, repo, pth),
            "WorkingDirectory": repo, "EnvironmentVariables": {"PATH": MAC_PATH},
            "StandardErrorPath": log, "StandardOutPath": log}))

    wd = (h.get("integrations") or {}).get("macos-widget")
    if wd:
        app = pth(wd["app"])
        name = os.path.splitext(os.path.basename(app))[0]
        arts.append(Artifact("macos-widget", f"{AGENTS}/{wd['label']}.plist", "plist", {
            "Label": wd["label"], "LimitLoadToSessionType": "Aqua", "ProcessType": "Interactive",
            # The radio agent it switches: its label, from this host file.
            "ProgramArguments": [f"{app}/Contents/MacOS/{name}"] + [r["label"] for r in h["radios"][:1]],
            "RunAtLoad": True}))

    p = h.get("packet")
    if p and p.get("tnc"):
        env = {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"}
        hub_log = pth("~/Library/Logs/ranch-radio-packet-hub.log")
        arts.append(Artifact("packet", f"{AGENTS}/{p.get('label', PACKET_LABEL)}.plist", "plist", {
            "Label": p.get("label", PACKET_LABEL), "KeepAlive": True, "RunAtLoad": True,
            "ProcessType": "Interactive", "ProgramArguments": hub_argv(h, py, repo, pth),
            "WorkingDirectory": repo, "EnvironmentVariables": env, "ThrottleInterval": 10,
            "StandardOutPath": hub_log, "StandardErrorPath": hub_log}))
        if p["tnc"] == "direwolf":
            d = p["direwolf"]
            dw_log = pth("~/Library/Logs/ranch-radio-direwolf.log")
            arts.append(Artifact("packet", f"{AGENTS}/{d.get('label', DIREWOLF_LABEL)}.plist", "plist", {
                "Label": d.get("label", DIREWOLF_LABEL), "KeepAlive": True, "RunAtLoad": True,
                "ProcessType": "Interactive", "ProgramArguments": direwolf_argv(h, py, repo, pth),
                "WorkingDirectory": repo, "EnvironmentVariables": env, "ThrottleInterval": 10,
                "StandardOutPath": dw_log, "StandardErrorPath": dw_log}))

    u = updates(h)
    if u:
        hh, mm = (int(x) for x in u["at"].split(":"))
        log = pth(UPDATE_LOG)
        # No RunAtLoad: loading it (install, update) never starts an update.
        arts.append(Artifact("updates", f"{AGENTS}/{u['label']}.plist", "plist", {
            "Label": u["label"], "ProcessType": "Background",
            "ProgramArguments": [py, f"{repo}/ranch-radio", "update", h["host"], "--scheduled"],
            "StartCalendarInterval": {"Hour": hh, "Minute": mm},
            "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
                                     "RANCH_RADIO_UPDATE_JOB": "1"},
            "StandardErrorPath": log, "StandardOutPath": log}))
    return arts


def artifacts(h, home=None):
    validate(h)
    if h["os"] == "linux":
        return _linux(h)
    return _macos(h, home or os.path.expanduser("~"))


# ---------------------------------------------------------------- comparing

def same(art, installed_bytes):
    """Does the installed file mean what the artifact means?"""
    try:
        if art.fmt == "plist":
            return plistlib.loads(installed_bytes) == art.content
        if art.fmt == "json":
            return json.loads(installed_bytes) == art.content
        if art.fmt == "text":
            return installed_bytes.decode() == art.content
        return parse_unit(installed_bytes.decode()) == parse_unit(art.content)
    except Exception:
        return False


def installed_states(h, home):
    """(artifact, installed path, state) for each file h renders, against home:
    same | differs | missing | linked."""
    from pathlib import Path
    for art in artifacts(h, home=str(home)):
        p = Path(home) / art.path
        if p.is_symlink():
            # A unit linked into a checkout (systemctl --user link) reads the
            # same as the render whenever that checkout is on this branch, so
            # "same" would compare the repo with itself (linux-station, 2026-10-16).
            # It is not installed: a pull or a branch switch rewrites it live.
            yield art, p, "linked"
        elif not p.exists():
            yield art, p, "missing"
        else:
            try:
                yield art, p, "same" if same(art, p.read_bytes()) else "differs"
            except OSError:
                yield art, p, "differs"
