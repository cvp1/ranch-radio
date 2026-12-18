"""A fake RadioFoundry MD-UV380/390 on a pseudo-terminal, for testing rfoundry.py.

The OpenGD77 fake (fake_opengd77.py) with RadioFoundry's differences
(RadioFoundry docs/spec/cps-protocol.md and debuglink.md, read 2026-12-18):
  - the CPS screen read (area 6) answers '-' ("screen capture ... not offered")
  - 'C' 6 7 (the clock) is acknowledged and does nothing
  - plus the debug link on the same port: A5 5A cmd seq len16 payload crc16,
    answered cmd|0x80 with a status byte; PING, VERSION, GET_VIEW (core),
    SCREENSHOT (RGB565 form, little endian, 1000-byte chunks) and RADIO
    (zone, zone position, VFO on/off, VFO frequency, mode, tone, bandwidth)
RADIO requests change the live state the way the radio core does, and
GET_VIEW reads it back. zone_shift makes the radio's zone index mean another
zone than the page's (to prove a change is read back, not assumed).
Every debug frame is kept in dl_requests as (cmd, payload).

Never connects to real hardware.
"""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_opengd77 import FakeOpenGD77  # noqa: E402
from rfoundry import crc16  # noqa: E402

SYNC = b"\xa5\x5a"


class FakeRadioFoundry(FakeOpenGD77):
    def __init__(self, revision="2bb59fe", **kw):
        super().__init__(revision=revision, **kw)
        self.dl_requests = []
        self.zone_shift = 0              # the radio's zone index n means the page's zone n + zone_shift
        self.ignore_radio = False        # acknowledge RADIO requests and do nothing
        self.state = {"vfo": 0, "vfo_index": 0, "zone_index": 0, "zone_pos": 0,
                      "vfo_hz": [146_520_000, 439_400_000], "vfo_mode": ["fm", "dmr"],
                      "bw": [1, 0], "power_name": "5W", "rssi_dbm": -121}

    # --- CPS differences
    def _answer(self, req):
        if req[1] == 6:                  # area 6: no screen capture over CPS
            return b"-"
        return super()._answer(req)

    def _command(self, req):
        if req[:2] == SYNC:
            return self._debug(req)
        if req[:3] == b"C\x06\x07":      # the clock: acknowledged, nothing done
            return b"-"
        return super()._command(req)

    def _length(self, buf):
        if buf[:1] == SYNC[:1]:
            if len(buf) < 6:
                return 10 ** 6
            return 8 + struct.unpack_from("<H", bytes(buf), 4)[0]
        return FakeOpenGD77._length(buf)

    # --- the debug link
    def _reply(self, cmd, seq, status, payload=b""):
        body = struct.pack("<BBH", cmd | 0x80, seq, 1 + len(payload)) + bytes([status]) + payload
        return SYNC + body + struct.pack("<H", crc16(body))

    def _debug(self, req):
        cmd, seq, n = struct.unpack_from("<BBH", req, 2)
        payload = req[6:6 + n]
        if struct.unpack_from("<H", req, 6 + n)[0] != crc16(req[2:6 + n]):
            body = struct.pack("<BBH", 0xFF, seq, 2) + bytes([5, cmd])
            return SYNC + body + struct.pack("<H", crc16(body))
        self.dl_requests.append((cmd, bytes(payload)))
        if cmd == 0x01:
            return self._reply(cmd, seq, 0, payload)
        if cmd == 0x02:
            return self._reply(cmd, seq, 0, b"proto=1\nview=8\ngit=2bb59fe\nboard=MD-UV380\n"
                                            b"features=FM,DMR,P25,NXDN,DEBUGLINK\ndisplay=160x128x16\n")
        if cmd == 0x09:
            if payload[:1] != b"\x00":
                return self._reply(cmd, seq, 0, b"section=other\n")
            return self._reply(cmd, seq, 0, self._core().encode())
        if cmd == 0x05:
            return self._shot(cmd, seq, payload)
        if cmd == 0x0A:
            return self._radio(cmd, seq, payload)
        return self._reply(cmd, seq, 1)

    def _zone(self, idx):
        i = idx + self.zone_shift
        return self.zones[i] if 0 <= i < len(self.zones) else {"name": "?", "slots": []}

    def _core(self):
        s = self.state
        lines = ["section=core", "view=8", "state=rx_idle", f"vfo={s['vfo']}", f"vfo_index={s['vfo_index']}",
                 f"power_name={s['power_name']}", f"rssi_dbm={s['rssi_dbm']}"]
        if s["vfo"]:
            k = s["vfo_index"]
            lines += [f"mode={s['vfo_mode'][k]}", f"rx_hz={s['vfo_hz'][k]}", f"tx_hz={s['vfo_hz'][k]}",
                      "channel_name=VFO " + "AB"[k]]
        else:
            z = self._zone(s["zone_index"])
            slot = z["slots"][s["zone_pos"]] if s["zone_pos"] < len(z["slots"]) else 0
            lines += ["mode=fm", "rx_hz=146520000", "tx_hz=146520000", f"zone_index={s['zone_index']}",
                      f"zone_pos={s['zone_pos']}", f"zone_name={z['name']}", f"channel_number={slot}",
                      f"channel_name={self.names.get(slot, '')}"]
        return "\n".join(lines) + "\n"

    def _shot(self, cmd, seq, payload):
        le = bytearray(len(self.screen))
        le[0::2], le[1::2] = self.screen[1::2], self.screen[0::2]
        off, length = struct.unpack("<IH", payload) if len(payload) == 6 else (0, 0)
        chunk = bytes(le[off:off + min(length, 1000)])
        head = struct.pack("<HHBB4BII", 160, 128, 16, 1, 0, 0, 0, 0, len(le), off)
        return self._reply(cmd, seq, 0, head + chunk)

    def _radio(self, cmd, seq, payload):
        op, args = payload[0], payload[1:]
        s = self.state
        if self.ignore_radio:
            return self._reply(cmd, seq, 0)
        if op == 3:
            s["zone_index"] = struct.unpack("<H", args)[0]
            s["zone_pos"] = 0
        elif op == 2:
            s["zone_pos"] = struct.unpack("<H", args)[0]
        elif op == 4:
            s["vfo"] = args[0]
        elif op == 5:
            s["vfo_hz"][s["vfo_index"]] = struct.unpack("<I", args)[0]
        elif op == 31:
            s["vfo_mode"][s["vfo_index"]] = ["fm", "dmr", "p25", "nxdn"][args[0]]
        elif op == 9:
            s["bw"][s["vfo_index"]] = args[0]
        elif op in (10, 1, 6, 7, 8, 11, 12):
            pass
        else:
            return self._reply(cmd, seq, 2)
        return self._reply(cmd, seq, 0)
