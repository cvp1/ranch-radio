"""What each switchable module needs, in a form a program can check.

catalog.py says what a module is and where it ships on the operator's hosts (prose).
This file says what it takes to turn one on anywhere: where its block lives in
a host file, a starting block, the fields only the operator can supply, the
modules it leans on, and the things outside Python it needs on the machine.
`ranch-radio add`, `remove` and `doctor` read it; nothing else does.

Recipes ("auto" on a need): a shell command `doctor --fix` may run as you,
never as root: a venv, a pip install, the ardop build, brew. {repo}, {path}
(the need's resolved path), {dir} (its directory), {python} / {venv} (the
need's python and its venv), {host_python} and {pip} are filled in. {pip} is
how to install into the need's python (ranch_radio/pip.py: its own pip, or
uv's aimed at it when it is a venv without pip); a recipe using it is left
out when nothing can. A need with no recipe, or one needing root, is only
printed.

Per module:
    label     its short name on the page (the catalog's title is the long one)
    family    "addon": the page's process runs it (Addons.items: on/off/broken);
              "files": a service or desktop integration, known by its installed files
    block     where it lives in the host file: ("winlink",) or ("addons", "uvpro")
    os        the host OSes the renderer ships it on
    template  {os: block}; ASK marks a field the operator must give (--set)
    ask       {field: what to give}, shown when a field is missing
    with      {module: extra fields} merged in when that module is on the host
              (a field set to None is taken out of the block)
    requires  modules that must be on the host first
    radios    {field: "free_port"}: each radio gets one if it has none
    needs     machine checks, each one of:
                {"bin": NAME, "key": FIELD, "default": PATH}   an executable
                {"pymod": NAME, "key": FIELD, "default": PY}   importable by that python
                {"file": PATH} / {"files": FIELD}              present on disk
              plus "fix" (how to get it), "os" (only there), "level": "warn"
              (doesn't stop the module, only worth knowing)
"""

import re

ASK = "<required>"

# What the page may send for an ASK field (review 2026-10-21, Grok G1/G5):
# each rule is a type and, for strings, a full-match pattern. The page may set
# ASK fields only; everything else in a block comes from its template.
_CALL = r"[A-Z0-9]{3,7}(-[0-9]{1,2})?"
RULES = {
    "callsign": (str, re.compile(_CALL)),
    "callsign_list": (list, re.compile(_CALL)),
    "bt_addr": (str, re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}")),
    "tnc": (str, re.compile(r"bt:[0-9A-F]{2}(:[0-9A-F]{2}){5}|/dev/[A-Za-z0-9._-]+|tcp:[A-Za-z0-9.-]+:[0-9]{1,5}"
                            r"|direwolf")),
    "node_link": (str, re.compile(r"(/dev/[A-Za-z0-9._-]+|usb:[A-Za-z0-9]{1,40}|ble:[A-Za-z0-9_-]{1,40}|tcp:[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?)"
                                  r"(,(/dev/[A-Za-z0-9._-]+|usb:[A-Za-z0-9]{1,40}|ble:[A-Za-z0-9_-]{1,40}|tcp:[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?)){0,3}")),
    "audio_name": (str, re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,63}")),
    # A CoreAudio device UID (mercury -z), e.g. "AppleUSBAudioEngine:Burr-Brown
    # from TI:USB Audio CODEC:14200000:2,1": colons and commas, and the vendor
    # names inside USB UIDs have spaces (panel M1 #11).
    "coreaudio_uid": (str, re.compile(r"[A-Za-z0-9][A-Za-z0-9 :,._()-]{0,127}")),
    "http_url": (str, re.compile(r"https?://[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]{0,200})?")),
    "origin_list": (list, re.compile(r"https?://[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?")),
    "net_host": (str, re.compile(r"[A-Za-z0-9.-]{1,253}")),
    "grid": (str, re.compile(r"[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?")),
}


def check_ask(rule, value):
    """None if value fits the rule, else why not. Callsigns and addresses are
    upper-cased by the caller first (normalize)."""
    typ, pat = RULES[rule]
    if typ is list:
        if not isinstance(value, list) or not 1 <= len(value) <= 8:
            return "a list of 1 to 8 entries"
        bad = [v for v in value if not (isinstance(v, str) and pat.fullmatch(v))]
        return f"not allowed: {', '.join(map(repr, bad))}" if bad else None
    if not isinstance(value, str) or not pat.fullmatch(value):
        return f"{value!r} doesn't fit ({rule.replace('_', ' ')})"
    return None


def normalize(rule, value):
    if rule in ("callsign", "bt_addr") and isinstance(value, str):
        return value.strip().upper()
    if rule == "callsign_list":
        if isinstance(value, str):
            value = [v for v in re.split(r"[,\s]+", value) if v]
        if isinstance(value, list):
            return [v.strip().upper() if isinstance(v, str) else v for v in value]
    if rule == "origin_list":
        if isinstance(value, str):
            value = [v for v in re.split(r"[,\s]+", value) if v]
        if isinstance(value, list):
            return [v.strip().rstrip("/") if isinstance(v, str) else v for v in value]
    if rule == "tnc" and isinstance(value, str) and value.lower().startswith("bt:"):
        return "bt:" + value[3:].upper()
    return value.strip() if isinstance(value, str) else value

PAT_FIX = "install Pat (https://getpat.io) and set its path with --set pat=PATH"
# xara (VARA HF, unregistered build: its default features). No macOS release
# binary: built from the pinned tag. Manual only: the Rust toolchain is ~1 GB.
XARA_FIX = ("brew install rust && cargo install --locked --git https://github.com/x0rro/xara "
            "--tag v0.1.3 --root ~/.local xara")
# Mercury HF (plan winlink-mercury 1, 2.4): built from the pinned tag with this
# repo's one patch (its listeners on MERCURY_BIND_ADDR, which the agent sets to
# 127.0.0.1). Not the release .dmg: its signed command-line binary has no
# audio-input entitlement and cannot capture (Makefile:622). Manual only: the
# build is the operator's, and the first run needs a microphone grant.
MERCURY_FIX = ("git clone --depth 1 --branch v1.9.25 https://github.com/Rhizomatica/mercury ~/src/mercury && "
               "git -C ~/src/mercury apply ~/ranch-radio/mercury/0001-bind-addr-env.patch && "
               "make -C ~/src/mercury && mkdir -p ~/.local/bin && "
               "install -m 755 ~/src/mercury/mercury ~/.local/bin/mercury")
ARDOP_FIX = "build it from this repo: ardop/build.sh (see ardop/README.md)"
# The JS8 engine refuses any jf8call but the Ranch Radio build (js8_engine.MIN_RR):
# upstream 0.7.1 transmits ACKs and relay notices by itself.
JS8_FIX = ("build the Ranch Radio jf8call (0.7.1+rr.4 or later; see the README's JS8 section), install it "
           "there, then `python3 js8_engine.py check --bin PATH`")
# The benlink the UV-PRO bridge is tested against (CI and tests/ci/Dockerfile
# pin the same commit; tests/modules_test.py checks they agree). A newer
# benlink requires settings fields the bridge doesn't send.
BENLINK_PIP = "'benlink @ git+https://github.com/khusmann/benlink@c4b9d22112402ea193d376f412bc028d1778fdb4'"

MANIFESTS = {
    "winlink": {
        "label": "Winlink (HF mail over ARDOP)",
        "family": "addon",
        "block": ("winlink",),
        "os": ["macos", "linux"],
        "template": {
            "linux": {"pat": "~/.local/bin/pat", "pat_port": 8095, "lane_port": 4539,
                      "ardopcf": "~/.local/bin/ardopcf", "ardop_port": 8515,
                      "ardop_logs": "~/.local/state/radio-remote/ardop"},
            # A Mac's server runs Pat itself; ardopcf gets its own launchd agent.
            "macos": {"pat": "pat", "ardop_logs": "~/Library/Logs/ardopcf",
                      "ardopcf": {"label": "ranch-radio.ardopcf", "bin": "~/bin/ardopcf",
                                  "port": 8515, "audio_in": ASK, "audio_out": ASK,
                                  "hostcommands": "CONSOLELOG 2"}},
        },
        "rules": {"ardopcf.audio_in": "audio_name", "ardopcf.audio_out": "audio_name"},
        "ask": {"ardopcf.audio_in": "the radio's sound card name for ardopcf to listen on, e.g. \"USB Audio CODEC\"",
                "ardopcf.audio_out": "the radio's sound card name for ardopcf to play into"},
        # The transmit lane is core (server.py): each radio needs its port.
        "radios": {"lane": "free_port"},
        "needs": [
            {"bin": "pat", "key": "pat", "default": "pat", "fix": PAT_FIX},
            {"bin": "ardopcf", "key": "ardopcf", "default": "~/.local/bin/ardopcf", "fix": ARDOP_FIX,
             "auto": {"macos": "(brew list portaudio >/dev/null 2>&1 || brew install portaudio) && "
                               "bash {repo}/ardop/build.sh && mkdir -p {dir} && install -m 755 {repo}/ardop/build/ardopcf {path}",
                      "linux": "bash {repo}/ardop/build.sh && mkdir -p {dir} && install -m 755 {repo}/ardop/build/ardopcf {path}"}},
        ],
    },
    # VARA HF beside ARDOP (plan winlink-vara): its own module, nested in the
    # Winlink block, so Winlink without it stays complete (its ASK fields live
    # here only) and turning it off renders the host as before. macOS only in
    # this version; the Linux station is PR B.
    "vara": {
        "label": "Winlink over VARA HF (xara)",
        "family": "files",
        "block": ("winlink", "xara"),
        "os": ["macos"],
        "requires": ["winlink"],
        "template": {"macos": {"label": "ranch-radio.xara", "bin": "~/.local/bin/xara",
                               "port": 8300, "lane_port": 4534, "audio_in": ASK, "audio_out": ASK,
                               "call": ASK, "hf": 2300, "drive_db": -5,
                               "log": "~/Library/Logs/ranch-radio-xara.log",
                               "state": "~/Library/Application Support/ranch-radio/xara"}},
        "rules": {"audio_in": "audio_name", "audio_out": "audio_name", "call": "callsign"},
        "ask": {"audio_in": "the radio's sound card name for xara to listen on, e.g. \"USB Audio CODEC\" "
                            "(xara --list-devices)",
                "audio_out": "the radio's sound card name for xara to play into",
                "call": "your callsign (xara sends its CW ID with it)"},
        "needs": [{"bin": "xara", "key": "bin", "default": "~/.local/bin/xara", "fix": XARA_FIX}],
    },
    # Mercury HF behind Pat's varahf (plan winlink-mercury M1), nested in the
    # Winlink block like xara. Present is not running: winlink.vara_modem picks
    # the backend, and `ranch-radio vara-backend` switches it.
    "mercury": {
        "label": "Winlink over Mercury HF",
        "family": "files",
        "block": ("winlink", "mercury"),
        "os": ["macos"],
        "requires": ["winlink"],
        "template": {"macos": {"bin": "~/.local/bin/mercury", "call": ASK, "audio_in": ASK, "audio_out": ASK,
                               "port": 8340, "broadcast_port": 8342, "lane_port": 4535,
                               "ini": "~/Library/Application Support/ranch-radio/mercury/mercury.ini",
                               "log": "~/Library/Logs/ranch-radio-mercury.log"}},
        "rules": {"audio_in": "coreaudio_uid", "audio_out": "coreaudio_uid", "call": "callsign"},
        "ask": {"audio_in": "the radio's sound card for Mercury to listen on: its CoreAudio id (mercury -z)",
                "audio_out": "the radio's sound card for Mercury to play into: its CoreAudio id (mercury -z)",
                "call": "your callsign (the radio server sends it as Mercury's CW ID; Mercury sends none)"},
        "needs": [{"bin": "mercury", "key": "bin", "default": "~/.local/bin/mercury", "fix": MERCURY_FIX}],
    },
    # The JS8 engine (js8_engine.py -> jf8call): one per radio with a
    # js8_port, keyed only through that radio's rigctl port, TX disarmed at
    # every start. Linux takes each radio's own audio_in/audio_out.
    "js8": {
        "label": "JS8 (jf8call engine)",
        "family": "files",
        "block": ("js8",),
        "os": ["macos", "linux"],
        "template": {"macos": {"bin": "~/.local/bin/jf8call", "call": ASK, "grid": ASK,
                               "audio_in": ASK, "audio_out": ASK, "pskreporter": False},
                     "linux": {"bin": "~/.local/bin/jf8call", "call": ASK, "grid": ASK, "pskreporter": False}},
        "rules": {"call": "callsign", "grid": "grid", "audio_in": "audio_name", "audio_out": "audio_name"},
        "ask": {"call": "your callsign (jf8call sends it in every frame)",
                "grid": "your Maidenhead grid, 4 or 6 characters, e.g. FN31",
                "audio_in": "the radio's sound card name for jf8call to listen on, e.g. \"USB Audio CODEC\"",
                "audio_out": "the radio's sound card name for jf8call to play into"},
        "radios": {"js8_port": "free_port"},
        "needs": [{"bin": "jf8call", "key": "bin", "default": "~/.local/bin/jf8call", "fix": JS8_FIX}],
    },
    # The JS8 tab: relays the station's JS8 bridge (js8_bridge.py); it shows
    # nothing until the js8 module gives a radio an engine.
    "js8call": {
        "label": "JS8",
        "family": "addon",
        "block": ("addons", "js8call"),
        "os": ["macos", "linux"],
        "template": {"any": {"enabled": True}},
        "ask": {},
        "needs": [],
    },
    # The VARA Chat tab (vara_chat.py): xara's TNC while chat mode is on.
    "varachat": {
        "label": "VARA Chat",
        "family": "addon",
        "block": ("addons", "varachat"),
        "os": ["macos"],
        "requires": ["vara"],
        "template": {"any": {"enabled": True}},
        "ask": {},
        "needs": [],
    },
    # The BBS (bbs_core.py) on a Meshtastic node of its own; with the Mesh add-on
    # on the host it shares that node instead (addons/bbs.py "node": "mesh",
    # commands only), so there is no port to ask. A node of its own beside Mesh
    # is set by hand in the host file.
    "bbs": {
        "label": "BBS (mail and bulletins on a Meshtastic node)",
        "family": "addon",
        "block": ("addons", "bbs"),
        "os": ["macos", "linux"],
        "template": {"any": {"enabled": True, "port": ASK}},
        "with": {"mesh": {"port": None, "node": "mesh", "commands_only": True}},
        "rules": {"port": "node_link"},
        "ask": {"port": "the BBS's own node, not one the Mesh block uses: a serial device, usb:SERIAL "
                        "(a USB board by its serial number), ble:NODE_NAME, or tcp:HOST"},
        "needs": [
            {"pymod": "meshtastic", "key": "python", "default": "~/.local/share/venvs/meshtastic/bin/python",
             "auto": "{host_python} -m venv {venv} && {venv}/bin/pip install -q meshtastic",
             "fix": "python3 -m venv ~/.local/share/venvs/meshtastic && "
                    "~/.local/share/venvs/meshtastic/bin/pip install meshtastic"},
        ],
    },
    "mesh": {
        "label": "Mesh (Meshtastic node)",
        "family": "addon",
        "block": ("mesh",),
        "os": ["macos", "linux"],
        "template": {"any": {"port": ASK, "keys": []}},
        "rules": {"port": "node_link"},
        "ask": {"port": "the node: a serial device (/dev/meshtastic), usb:SERIAL (a USB board by its "
                        "serial number, whichever socket it is in), ble:NODE_NAME, or tcp:HOST "
                        "for a node on Wi-Fi (port 4403; no login, so a trusted LAN only); "
                        "several, comma-separated, are tried in order"},
        "needs": [
            {"pymod": "meshtastic", "key": "python", "default": "~/.local/share/venvs/meshtastic/bin/python",
             "auto": "{host_python} -m venv {venv} && {venv}/bin/pip install -q meshtastic",
             "fix": "python3 -m venv ~/.local/share/venvs/meshtastic && "
                    "~/.local/share/venvs/meshtastic/bin/pip install meshtastic"},
            {"files": "keys", "level": "warn",
             "fix": "a channel key file is missing or unreadable (a locked vault reads as missing)"},
        ],
    },
    "packet": {
        "label": "Packet hub (APRS, Winlink: UV-PRO, network TNC, or Direwolf on a USB cable)",
        "family": "files",
        "block": ("packet",),
        "os": ["linux", "macos"],
        # Transmit stays off until the operator turns it on (--set tx=true).
        "template": {os_name: {"url": "http://127.0.0.1:7310", "agwpe": "127.0.0.1:8000",
                               "tnc": ASK, "mycall": ASK, "tx": False} for os_name in ("linux", "macos")},
        "rules": {"tnc": "tnc", "mycall": "callsign"},
        "ask": {"tnc": "the radio's KISS TNC, e.g. tcp:direwolf.localdomain:8001, bt:00:11:22:33:44:55, "
                       "or direwolf (with a packet.direwolf block: a radio on a USB sound card cable)",
                "mycall": "your callsign"},
        "needs": [{"bin": "bluetoothctl", "default": "bluetoothctl", "level": "warn", "tnc": "bt:", "os": "linux",
                   "fix": "install BlueZ (needed for a Bluetooth TNC)"},
                  # macOS reaches the radio's RFCOMM channel through IOBluetooth (bt_rfcomm.py).
                  {"pymod": "IOBluetooth", "tnc": "bt:", "os": "macos",
                   "auto": "{pip} install -q pyobjc-framework-IOBluetooth",
                   "fix": "~/ranch-radio/.venv/bin/pip install pyobjc-framework-IOBluetooth (a Bluetooth TNC on a Mac)"},
                  {"bin": "direwolf", "key": "direwolf", "default": "direwolf", "tnc": "direwolf",
                   "fix": "install Direwolf (brew install direwolf, or your package manager)"}],
    },
    "uvpro": {
        "label": "UV-PRO / UV-50PRO control",
        "family": "addon",
        "block": ("addons", "uvpro"),
        # Both OSes: the bridge reaches the radio through the packet hub's control
        # port (tcp:), which the hub carries over BlueZ on Linux and IOBluetooth
        # on macOS. Without a hub, Linux has rfcomm:4 and macOS has ble.
        "os": ["linux", "macos"],
        "template": {os_name: {"enabled": True, "address": ASK, "calls": ASK} for os_name in ("linux", "macos")},
        "rules": {"address": "bt_addr", "calls": "callsign_list"},
        "ask": {"address": "the radio's Bluetooth address (UV-PRO or UV-50PRO)",
                "calls": "the calls its APRS beacon may use, as JSON: '[\"N0CALL\"]'"},
        # With the packet hub on the host, borrow the radio from it instead of
        # fighting it for the one Bluetooth link.
        "with": {"packet": {"hub": "http://127.0.0.1:7310", "control": "tcp:127.0.0.1:8002"}},
        "needs": [{"pymod": "benlink", "key": "python", "default": "~/.local/share/venvs/benlink/bin/python",
                   "auto": "{host_python} -m venv {venv} && {venv}/bin/pip install -q " + BENLINK_PIP,
                   "fix": "python3 -m venv ~/.local/share/venvs/benlink && "
                          "~/.local/share/venvs/benlink/bin/pip install " + BENLINK_PIP}],
    },
    "opengd77": {
        "label": "MD-UV390 (OpenGD77)",
        "family": "addon",
        "block": ("addons", "opengd77"),
        "os": ["macos", "linux"],
        "template": {"macos": {"enabled": True, "port": "auto", "label": "MD-UV390", "poll": 2,
                               "dmrconf": "/opt/homebrew/bin/dmrconf"},
                     "linux": {"enabled": True, "port": "auto", "label": "MD-UV390", "poll": 2,
                               "dmrconf": "/usr/bin/dmrconf"}},
        "needs": [
            {"bin": "dmrconf", "key": "dmrconf", "default": "dmrconf", "auto": {"macos": "brew install qdmr"},
             "fix": "install qdmr (macOS: brew install qdmr; Debian/Ubuntu: apt install qdmr)"},
            {"file": "/etc/udev/rules.d/99-opengd77.rules", "os": "linux", "level": "warn",
             "fix": "sudo cp linux/udev/99-opengd77.rules /etc/udev/rules.d/ && sudo udevadm control --reload"},
        ],
    },
    "propagation": {
        "label": "Propagation (space weather, bands heard)",
        "family": "addon",
        "block": ("addons", "propagation"),
        "os": ["macos", "linux"],
        # NOAA needs nothing; a skywatch InfluxDB is optional ("skywatch": {"url", "db"}).
        "template": {"macos": {"enabled": True}, "linux": {"enabled": True}},
        "needs": [],
    },
    "logbook": {
        "label": "Logbook (Wavelog in a tab)",
        "family": "addon",
        "block": ("addons", "logbook"),
        "os": ["macos", "linux"],
        # Or, by hand, "port" (+ "scheme", "path") for a logbook on the radio's
        # own machine, framed under the page's own name (addons/logbook.py).
        "template": {"any": {"enabled": True, "url": ASK}},
        "rules": {"url": "http_url"},
        "ask": {"url": "the logbook's address, e.g. https://192.168.1.20:8087/"},
        "needs": [],
    },
    "qso": {
        "label": "QSO (log a contact by hand: dial from the radio, QRZ lookup, POTA from the spots)",
        "family": "addon",
        "block": ("addons", "qso"),
        "os": ["macos", "linux"],
        # Logs into the logbook sync (the host's logsync block); without it the
        # tab says so and logs nothing. The QRZ login is set from the tab.
        "template": {"any": {"enabled": True}},
        "rules": {},
        "ask": {},
        "needs": [],
    },
    "map": {
        "label": "Map (who you hear, who hears you, what is on the air; grids, gray line, POTA)",
        "family": "addon",
        "block": ("addons", "map"),
        "os": ["macos", "linux"],
        # Needs the logbook sync (the host's logsync block). "pota": false
        # turns off the POTA spots (api.pota.app, fetched while the tab is on).
        # Who hears you comes from the propagation add-on's PSKReporter poll
        # (its "pskreporter": {"call"}); without it the map says what to set.
        "template": {"any": {"enabled": True}},
        "rules": {},
        "ask": {},
        "needs": [],
    },
    "grids": {
        "label": "Grids (the grid squares you still need, by mode and band)",
        "family": "addon",
        "block": ("addons", "grids"),
        "os": ["macos", "linux"],
        # Needs the logbook sync (the host's logsync block): worked and
        # confirmed come from its needs index, on the air from its roster.
        "template": {"any": {"enabled": True}},
        "rules": {},
        "ask": {},
        "needs": [],
    },
    "rose": {
        "label": "Rose (where you're worked, by compass bearing)",
        "family": "addon",
        "block": ("addons", "rose"),
        "os": ["macos", "linux"],
        # Needs the logbook sync (the host's logsync block): the QSOs come
        # from its rose index (logsync_rose), rebuilt as the ledger grows.
        # The Heard source counts the Propagation add-on's PSKReporter answers
        # (its "pskreporter": {"call"}) into ~/.local/state/radio-remote/rose-heard.db.
        "template": {"any": {"enabled": True}},
        "rules": {},
        "ask": {},
        "needs": [],
    },
    "halow": {
        "label": "HaLow (an OpenWrt Wi-Fi HaLow bridge: stations, health, settings, changes)",
        "family": "addon",
        "block": ("addons", "halow"),
        "os": ["macos", "linux"],
        # Reads the bridge over SSH with "key" (its public half in the bridge's
        # /etc/dropbear/authorized_keys); installs nothing there. Changes are
        # planned, shown and confirmed on the page (addons/halow.py).
        "template": {"any": {"enabled": True, "host": ASK, "key": "~/.config/radio-remote/halow_ed25519"}},
        "rules": {"host": "net_host"},
        "ask": {"host": "the bridge's address, e.g. 192.168.1.65"},
        "needs": [],
    },
    "roster": {
        "label": "Roster (who JTDX hears, by what you need)",
        "family": "addon",
        "block": ("addons", "roster"),
        "os": ["macos", "linux"],
        # Needs the logbook sync (the host's logsync block) in unicast relay
        # mode: its intake hears JTDX and answers it on the relay's path.
        "template": {"any": {"enabled": True}},
        "rules": {},
        "ask": {},
        "needs": [],
    },
    "cw": {
        "label": "CW (decoder and band activity)",
        "family": "addon",
        "block": ("addons", "cw"),
        "os": ["macos", "linux"],
        # Listens to the first radio unless "radio" names one; receive only.
        "template": {"any": {"enabled": True}},
        "rules": {},
        "ask": {},
        # numpy in the station's own Python, for cw_skimmer.py (loaded by
        # this add-on only; cw_activity.py, cw_heard.py, cw_received.py and cw_morse.py are stdlib).
        "needs": [{"pymod": "numpy", "fix": "pip install numpy (into the station's Python)",
                   "auto": "{pip} install -q numpy"}],
    },
    "imaging": {
        "label": "Imaging (SSTV and weather fax)",
        "family": "addon",
        "block": ("addons", "imaging"),
        "os": ["macos", "linux"],
        # Listens to the first radio unless "radio" names one; receive only.
        "template": {"any": {"enabled": True}},
        "rules": {},
        "ask": {},
        # numpy in the station's own Python: the decoders' one package. The
        # core never imports it (picture.py, sstv.py, wefax.py are loaded
        # by this add-on only).
        "needs": [{"pymod": "numpy", "fix": "pip install numpy (into the station's Python)",
                   "auto": "{pip} install -q numpy"}],
    },
    # The logbook sync (logsync.py): a station module, not an add-on. doctor
    # adds its own checks (doctor.logsync_checks): TQSL answers -v, the
    # credential files exist with mode 600, the UDP intake can bind.
    "logsync": {
        "label": "Logbook sync (JTDX to Wavelog, QRZ, LoTW)",
        "family": "files",
        "block": ("logsync",),
        "os": ["macos", "linux"],
        "template": {"any": {"udp": {"group": "224.0.0.1", "port": 2237},
                             "wavelog": {"url": ASK, "station_profile_id": 1,
                                         "key_file": "~/.config/ranch-radio/wavelog-key"}}},
        "rules": {"wavelog.url": "http_url"},
        "ask": {"wavelog.url": "your Wavelog's address, e.g. http://127.0.0.1:8086 (QRZ and LoTW are added by "
                               "hand: see the README's Logbook sync section)"},
        "needs": [],
    },
    # Wavelog CAT (wavelog_cat.py): a station module. Each radio's frequency and
    # mode to Wavelog's live QSO form, and Wavelog's spot clicks back to the
    # radio (qsy). With a logsync block it takes logsync.wavelog's url and key
    # file; without one, add "url" and "key_file" by hand.
    "wavelog_cat": {
        "label": "Wavelog CAT (the radio's frequency to Wavelog, its spot clicks back)",
        "family": "files",
        "block": ("wavelog_cat",),
        "os": ["macos", "linux"],
        "template": {"any": {"qsy": {"station_url": ASK, "origins": ASK}}},
        "rules": {"qsy.station_url": "http_url", "qsy.origins": "origin_list"},
        "ask": {"qsy.station_url": "this station's address as the browser opens it, e.g. https://192.168.1.21:7300",
                "qsy.origins": "your Wavelog's address as the browser opens it, e.g. https://192.168.1.21:8087"},
        "needs": [],
    },
    "macos-widget": {
        "label": "Menu bar widget",
        "family": "files",
        "block": ("integrations", "macos-widget"),
        "os": ["macos"],
        "template": {"macos": {"label": "ranch-radio.widget", "app": "~/Applications/ic7300-widget.app"}},
        "needs": [{"file": "~/Applications/ic7300-widget.app", "key": "app",
                   "fix": "build it: macos/widget/build.sh"}],
    },
    "omarchy-bar": {
        "label": "Omarchy bar",
        "family": "files",
        "block": ("integrations", "omarchy-bar"),
        "os": ["linux"],
        "template": {"linux": {}},
        "needs": [],
    },
}

# What every host needs, whatever it runs (doctor checks these first).
CORE = {
    "python": (3, 10),
    "pymods": ["aiohttp"],
    "audio": {"linux": [{"bin": "arecord", "default": "arecord",
                         "fix": "install alsa-utils (sudo pacman -S alsa-utils, or sudo apt install alsa-utils)"},
                        {"bin": "aplay", "default": "aplay",
                         "fix": "install alsa-utils (sudo pacman -S alsa-utils, or sudo apt install alsa-utils)"}],
              "macos": [{"pymod": "sounddevice", "fix": "pip install sounddevice (into the host's python)",
                         "auto": "{pip} install -q sounddevice"}]},
    "https": {"bin": "openssl", "default": "openssl", "fix": "install openssl"},
}


def template(name, os_name, present=()):
    """A starting block for module name on os_name, with extras for modules present."""
    m = MANIFESTS[name]
    t = m["template"].get(os_name, m["template"].get("any"))
    if t is None:
        return None
    block = _copy(t)
    for other, extra in (m.get("with") or {}).items():
        if other in present:
            for k, v in extra.items():
                if v is None:
                    block.pop(k, None)
                else:
                    block[k] = _copy(v)
    return block


def _copy(v):
    if isinstance(v, dict):
        return {k: _copy(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_copy(x) for x in v]
    return v


def fields(block, prefix=""):
    """Every settable (leaf) field of a block, dotted."""
    out = []
    for k, v in block.items():
        out += fields(v, f"{prefix}{k}.") if isinstance(v, dict) else [prefix + k]
    return out


def asked(block, prefix=""):
    """Dotted names of the fields in block still set to ASK."""
    out = []
    for k, v in block.items():
        if isinstance(v, dict):
            out += asked(v, f"{prefix}{k}.")
        elif v == ASK:
            out.append(prefix + k)
    return out
