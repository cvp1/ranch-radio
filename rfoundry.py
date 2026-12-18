"""RadioFoundry firmware over USB (TYT MD-UV380 / MD-UV390 and kin).

RadioFoundry (radiofoundry.org, MIT) replaces OpenGD77 on the same radios and
keeps its USB ID (1FC9:0094) and its CPS protocol, so opengd77.OpenGD77's
reads (radio info, VFOs, channel and zone tables) and qdmr's dmrconf work as
they do on OpenGD77. What it does not keep: the screen read (area 6 answers
'-'), the clock command (C 6 7 is acknowledged and ignored) and OpenGD77's
settings layout (its settings live in a store of its own, so a patch at
0x604B is acknowledged and changes nothing). Those three are why this backend
exists rather than the OpenGD77 one running unchanged.

What it adds is a debug link on the same port (docs/spec/debuglink.md in the
RadioFoundry tree, read 2026-12-18 at 2bb59fe): framed requests that read
the radio's live state as text (GET_VIEW), capture the screen (SCREENSHOT)
and queue radio requests the way its own UI does (RADIO: zone, channel,
VFO frequency, mode, tones). So a change here is live: no flash patch, no
restart.

  frame:  A5 5A cmd seq len16 payload crc16       (little endian)
  reply:  A5 5A cmd|0x80 seq len16 status payload crc16
  crc:    CRC-16/CCITT-FALSE over cmd..payload

Only what the page needs goes out (dl_refusal): PING, VERSION, GET_VIEW,
SCREENSHOT in its RGB565 form, and RADIO with the receive-side ops in
RADIO_OPS. Never PTT, KEY (it can press PTT or Emergency), the tone burst,
DTMF, the PA and test-TX ops, the USB personality or PPP switches (they
take the port away), CHIP_REG, STUB, REBOOT, or anything else. Nothing here
keys the radio.
"""

import fcntl
import glob
import os
import re
import struct
import subprocess
import termios
import time

from opengd77 import OpenGD77, OpenGD77Error, USB_ID, refusal as cps_refusal

MAKER_RF = "RadioFoundry"         # boards/mduv380/usb_mduv380.c .manufacturer
MAKER_GD77 = "www.opengd77.com"   # what OpenGD77 reports (mac-shack, 2026-12-18)

SYNC = b"\xa5\x5a"
PING, VERSION, SCREENSHOT, GET_VIEW, RADIO = 0x01, 0x02, 0x05, 0x09, 0x0A
ERROR_FRAME = 0xFF
REQ_MAX = 64                       # request payload bytes (debuglink.md 2)
REPLY_MAX = 1024
SHOT_CHUNK = 1000                  # RGB565 form: at most 1000 bytes a reply

STATUS = {0: "ok", 1: "unknown command", 2: "bad argument", 3: "busy", 4: "unavailable",
          5: "bad CRC", 6: "request too long", 7: "refused"}

VIEW_CORE, VIEW_CHANNEL, VIEW_LINK = 0, 1, 6

# RADIO ops (debuglink.md 3.8) the page may send, with their argument layout.
# Receive side only: where the radio is and what it listens to.
RADIO_OPS = {
    1: "<b",        # channel step in the zone
    2: "<H",        # position in the zone, 0-based
    3: "<H",        # zone index
    4: "<B",        # VFO mode on / off
    5: "<I",        # VFO frequency, Hz (simplex)
    6: "<b",        # VFO step
    7: "<b",        # power level step (a temporary change on a channel)
    8: "<b",        # squelch step
    9: "<B",        # bandwidth: 0 12.5 kHz, 1 25 kHz
    10: "<BBH",     # tone: which (1 TX, 2 RX, 3 both), type (0 none, 1 CTCSS x10, 2 DCS, 3 DCS inv), value
    11: "<B",       # monitor (open squelch)
    12: "",         # clear temporary changes
    31: "<BBB",     # mode (0 FM, 1 DMR), colour code, timeslot
}
OP_ZONE_POS, OP_ZONE, OP_VFO, OP_VFO_SET, OP_BW, OP_TONE, OP_MODE = 2, 3, 4, 5, 9, 10, 31
RADIO_GAP_S = 0.03                 # the radio takes one RADIO request per 20 ms; busy otherwise


class RadioFoundryError(OpenGD77Error):
    pass


def crc16(data, crc=0xFFFF):
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no xor out."""
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def frame(cmd, seq, payload=b""):
    body = struct.pack("<BBH", cmd, seq, len(payload)) + payload
    return SYNC + body + struct.pack("<H", crc16(body))


def dl_refusal(req):
    """Why this debug-link frame may not go to the radio, or None."""
    if len(req) < 8 or req[:2] != SYNC:
        return "not a debug-link frame"
    cmd, _seq, n = struct.unpack_from("<BBH", req, 2)
    if len(req) != 8 + n or n > REQ_MAX:
        return "malformed frame"
    body = req[6:6 + n]
    if struct.unpack_from("<H", req, 6 + n)[0] != crc16(req[2:6 + n]):
        return "bad CRC"
    if cmd in (PING, VERSION):
        return None
    if cmd == GET_VIEW:
        return None if n == 1 else "GET_VIEW takes one section byte"
    if cmd == SCREENSHOT:
        return None if n in (0, 6) else "only the RGB565 screenshot form is sent"
    if cmd == RADIO:
        if not n or body[0] not in RADIO_OPS:
            return f"RADIO op {body[0] if n else None} is not one the page sends"
        if n - 1 != struct.calcsize(RADIO_OPS[body[0]] or "<"):
            return f"RADIO op {body[0]}: wrong argument length"
        return None
    return f"debug command {cmd:#04x} is never sent"


def tone_arg(t):
    """The page's tone ("" | "100.0" | "D023N" | "D023I") -> RADIO op 10's
    (type, value): CTCSS in tenths of a Hz, DCS as the code's number (the view
    shows dcs:19 for D023, so the code is octal)."""
    t = (t or "").strip().upper()
    if not t:
        return 0, 0
    m = re.fullmatch(r"D([0-7]{3})([NI]?)", t)
    if m:
        return (3 if m.group(2) == "I" else 2), int(m.group(1), 8)
    m = re.fullmatch(r"(\d{2,3})\.(\d)", t)
    if m:
        v = int(m.group(1)) * 10 + int(m.group(2))
        if 600 <= v <= 2600:
            return 1, v
    raise ValueError(f"tone {t!r}")


def parse_text(b):
    """key=value lines -> dict (unknown keys kept; the protocol adds keys freely)."""
    out = {}
    for line in b.decode("ascii", "replace").splitlines():
        k, sep, v = line.partition("=")
        if sep:
            out[k.strip()] = v.strip()
    return out


def rgb565_le_to_be(b):
    """The debug link's RGB565 little endian -> the page's big-endian pixels."""
    out = bytearray(len(b) - len(b) % 2)
    out[0::2], out[1::2] = b[1::2], b[0:len(out):2]
    return bytes(out)


def _int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def now_from_view(core, layout=None):
    """GET_VIEW core -> the page's "what the radio is on" (the same keys
    opengd77_screen.state gives on OpenGD77, read here instead of seen)."""
    rx = _int(core.get("rx_hz"))
    out = {"mode": "vfo" if _int(core.get("vfo")) else "channel", "confirmed": True,
           "power": core.get("power_name") or None, "rx_hz": rx, "tx_hz": _int(core.get("tx_hz")),
           "rssi_dbm": _int(core.get("rssi_dbm"), None), "state": core.get("state"),
           "radio_mode": (core.get("mode") or "").upper() or None, "bar": [], "lines": []}
    if out["mode"] == "channel":
        name, zone = core.get("channel_name", ""), core.get("zone_name", "")
        out.update(zone=zone, number=_int(core.get("zone_pos")) + 1, channel=name, lines=[name])
        n = _int(core.get("channel_number"), None)
        if n:
            out["slot"] = n
    else:
        out["vfo_index"] = _int(core.get("vfo_index"))
        out["lines"] = [f"{rx / 1e6:.5f} MHz"] if rx else []    # the page finds the VFO by this frequency
    return out


def usb_maker(path=None, usb_id=USB_ID):
    """The USB manufacturer string of the radio with this ID (on this serial
    path, if given), or None. Read from the OS, so nothing goes to the radio:
    OpenGD77 says "www.opengd77.com", RadioFoundry "RadioFoundry"."""
    vid, pid = usb_id
    if os.path.isdir("/sys/class/tty"):                                  # Linux
        for tty in sorted(glob.glob("/sys/class/tty/ttyACM*")):
            if path and os.path.basename(path) != os.path.basename(tty):
                continue
            dev = os.path.realpath(os.path.join(tty, "device"))
            for d in (os.path.dirname(dev), os.path.dirname(os.path.dirname(dev))):
                try:
                    with open(os.path.join(d, "idVendor")) as f:
                        v = int(f.read(), 16)
                    with open(os.path.join(d, "idProduct")) as f:
                        p = int(f.read(), 16)
                    if (v, p) != (vid, pid):
                        continue
                    with open(os.path.join(d, "manufacturer")) as f:
                        return f.read().strip()
                except (OSError, ValueError):
                    continue
        return None
    try:
        out = subprocess.run(["/usr/sbin/ioreg", "-c", "IOUSBHostDevice", "-l", "-w0"],
                             capture_output=True, text=True, errors="replace", timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return _mac_maker(out, vid, pid, path)


def _mac_maker(ioreg_text, vid, pid, path=None):
    """Walk ioreg's tree as opengd77._mac_port does; the manufacturer of the
    USB device above a serial port with this ID (and path, if given)."""
    stack = []
    for line in ioreg_text.splitlines():
        col = line.find("+-o ")
        if col >= 0:
            while stack and stack[-1][0] >= col:
                stack.pop()
            stack.append((col, {}))
            continue
        m = re.search(r'"(idVendor|idProduct|IOCalloutDevice|USB Vendor Name|kUSBVendorString)" = (\d+|"[^"]*")',
                      line)
        if not m or not stack:
            continue
        stack[-1][1][m.group(1)] = m.group(2).strip('"')
        if m.group(1) == "IOCalloutDevice":
            dev = m.group(2).strip('"')
            if path and os.path.basename(path) != os.path.basename(dev):
                continue
            # Up the tree to the device: on macOS the interface nodes between it
            # and the port carry the same IDs but no vendor name (mac-shack,
            # 2026-12-18: AppleUSBACMData has idVendor/idProduct, only the
            # IOUSBHostDevice two levels up has "USB Vendor Name").
            for _, props in reversed(stack[:-1]):
                if "idVendor" in props and "idProduct" in props:
                    if (int(props["idVendor"]), int(props["idProduct"])) != (vid, pid):
                        break
                    name = props.get("USB Vendor Name") or props.get("kUSBVendorString")
                    if name:
                        return name
    return None


def firmware(path=None):
    """ "radiofoundry", "opengd77", or None (not found / not said)."""
    maker = usb_maker(path)
    if maker == MAKER_RF:
        return "radiofoundry"
    if maker is not None:
        return "opengd77"
    return None


class RadioFoundry(OpenGD77):
    """One RadioFoundry radio: the CPS reads of OpenGD77 (inherited) plus the
    debug link. Blocking; the add-on runs it in a thread."""

    def __init__(self, port, timeout=1.5):
        super().__init__(port, timeout)
        self._seq = 0
        self._radio_at = 0.0
        self.display = (160, 128)
        self.dtr = None

    def open(self):
        """Open as OpenGD77 does, then raise DTR. civ.open_serial drops DTR
        and RTS (on a CAT radio they can key it); RadioFoundry's TinyUSB
        stack takes a clear DTR as "no host", makes its 512-byte transmit
        buffer overwritable and stops waiting for room, so every reply over
        512 bytes arrives wrapped onto itself with a bad CRC (mac-shack,
        2026-12-18: the core view, 905 bytes, corrupt 3 of 3 with DTR clear,
        whole 3 of 3 with it set). On RadioFoundry DTR only means "a host is
        here" (hostlink.h: its drop ends hotspot mode); nothing keys on it.
        RTS stays clear."""
        super().open()
        try:
            fcntl.ioctl(self.fd, termios.TIOCMBIS, struct.pack("I", termios.TIOCM_DTR))
            self.dtr = True
        except OSError:                 # a pseudo-terminal (the tests' fake) has no modem lines
            self.dtr = False

    def _send(self, req):
        why = dl_refusal(req) if req[:2] == SYNC else cps_refusal(req)
        if why:
            raise RadioFoundryError(f"refused: {why}")
        if os.write(self.fd, req) != len(req):
            raise RadioFoundryError("short write to the radio")

    def request(self, cmd, payload=b""):
        """One debug-link request -> its reply payload after the status byte."""
        with self.lock:
            if self.fd is None:
                raise RadioFoundryError("not open")
            self._seq = (self._seq + 1) & 0xFF
            seq = self._seq
            try:
                self._send(frame(cmd, seq, payload))
                head = self._recv(6)
                if head[:2] != SYNC:
                    raise RadioFoundryError(f"not a debug-link reply ({head[:2].hex()}): is this RadioFoundry?")
                rcmd, rseq, n = struct.unpack_from("<BBH", head, 2)
                if n > REPLY_MAX + 1:
                    raise RadioFoundryError(f"reply of {n} bytes")
                rest = self._recv(n + 2)
                body = rest[:n]
                if struct.unpack_from("<H", rest, n)[0] != crc16(head[2:] + body):
                    raise RadioFoundryError("reply CRC mismatch")
                if rcmd == ERROR_FRAME:
                    raise RadioFoundryError(f"the radio could not decode the request: {STATUS.get(body[0], body[0])}")
                if rcmd != cmd | 0x80 or rseq != seq:
                    raise RadioFoundryError(f"reply to {rcmd & 0x7F:#04x}/{rseq}, not {cmd:#04x}/{seq}")
                if not body or body[0] != 0:
                    raise RadioFoundryError(f"command {cmd:#04x}: {STATUS.get(body[0], body[0]) if body else 'empty'}")
                return body[1:]
            except OpenGD77Error:
                self._drain()
                raise

    def ping(self, data=b"rr"):
        return self.request(PING, data) == data

    def version(self):
        v = parse_text(self.request(VERSION))
        m = re.match(r"(\d+)x(\d+)", v.get("display", ""))
        if m:
            self.display = (int(m.group(1)), int(m.group(2)))
        return v

    def view(self, section):
        return parse_text(self.request(GET_VIEW, bytes([section])))

    def radio(self, op, *args):
        """A RADIO op from RADIO_OPS, spaced as the radio asks."""
        fmt = RADIO_OPS.get(op)
        if fmt is None:
            raise RadioFoundryError(f"RADIO op {op} is not one the page sends")
        payload = bytes([op]) + (struct.pack(fmt, *args) if fmt else b"")
        wait = self._radio_at + RADIO_GAP_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        for _ in range(5):
            try:
                self.request(RADIO, payload)
                break
            except RadioFoundryError as e:
                if "busy" not in str(e):
                    raise
                time.sleep(RADIO_GAP_S)
        else:
            raise RadioFoundryError(f"RADIO op {op}: the radio stayed busy")
        self._radio_at = time.monotonic()

    def screen(self, tries=3):
        """The panel as big-endian RGB565 (the page's format), read twice
        until both reads agree (the RGB565 form has no frame count)."""
        last = None
        for _ in range(tries + 1):
            img, w, h = self._shot()
            if img == last:
                self.display = (w, h)
                return img
            last = img
        self.display = (w, h)
        return last

    def _shot(self):
        out, off, total, w, h = bytearray(), 0, None, 0, 0
        while total is None or off < total:
            r = self.request(SCREENSHOT, struct.pack("<IH", off, SHOT_CHUNK))
            w, h, _bpp, fmt = struct.unpack_from("<HHBB", r, 0)
            if fmt != 1:
                raise RadioFoundryError(f"screenshot format {fmt} (only RGB565 is read)")
            t, at = struct.unpack_from("<II", r, 10)
            if total is not None and t != total:
                raise RadioFoundryError("the screen changed size during the read")
            total = t
            chunk = r[18:]
            if at != off or not chunk:
                raise RadioFoundryError(f"screenshot chunk at {at}, asked {off}")
            out += chunk
            off += len(chunk)
        return rgb565_le_to_be(bytes(out[:total])), w, h
