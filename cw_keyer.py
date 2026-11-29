"""CW sending on the radio server: a typed message handed to the radio's own
keyer (the IC-7300's CI-V "send CW message"), behind every transmit gate.

The station orchestrates, the radio server keys (CLAUDE.md): the CW tab's
Send reaches here as {"t": "cw_send", "text", "wpm"} over the radio's
WebSocket, from an operator (a read-only page may send only cw_abort, which
only stops). Before anything is sent:

  - the rig can do it (Radio.send_cw: the IC-7300 and the simulator today)
  - Station.can_key: --no-tx, STOP TX, another operator transmitting, an
    ATU tune, a Winlink session arming, the radio's own split
  - the radio is in CW (or CW-R): the keyer sends nothing in other modes,
    and we never switch modes under an operator
  - the frequency is inside the license class's CW privileges (cw_tx), with
    EDGE_HZ to spare
  - the text has Morse for every character (cw_morse) and is at most
    MAX_CHARS long; at the speed asked it keys no longer than --tx-timeout

While it sends, a CwSender holds the transmitter (Station.ptt_owner): no
other key is admitted, and the safety loop ends it at its own length plus
SLACK_S whatever the radio says. Every way a transmission ends (STOP TX, an
unkey for any reason, the page that sent it closing, cw_abort) stops the
radio's keyer first (Radio.stop_cw), then releases the transmitter.
"""
import asyncio
import json
import logging
import time

import cw_morse
import cw_tx

log = logging.getLogger("cw_keyer")

MAX_CHARS = 200
WPM_RANGE = (6, 48)          # the IC-7300's keyer
SLACK_S = 3.0                # the keyer's own start-up and break-in delay, and our estimate's error


class CwSender:
    """The transmitter's owner while the radio's keyer sends one message.
    The safety loop reads keepalive_s and max_key_s (server.Station)."""

    lane = "cw"

    def __init__(self, ws, text, wpm, secs):
        self.ws, self.text, self.wpm, self.secs = ws, text, wpm, secs
        self.keepalive_s = self.max_key_s = secs + SLACK_S
        self.peer = "the CW keyer"
        self.lost_msg = f"the CW message ran past its {secs + SLACK_S:.0f} s"
        self.started = time.monotonic()


class Keyer:
    def __init__(self, station, license_class="general"):
        self.st = station
        self.license_class = license_class
        self.sending = None          # the CwSender while a message is out
        self._done = None            # its release task

    # --- what a page asks for

    def refusal(self, text, wpm):
        """(why not, or None; the text as sent; the speed; its seconds)."""
        r = self.st.radio
        if not callable(getattr(r, "send_cw", None)) or "cw_send" not in r.caps.get("features", []):
            return f"Sending CW isn't wired for the {r.caps.get('name', 'radio')} yet.", None, None, None
        try:
            toks = cw_morse.tokens(text)
        except ValueError as e:
            return f"Not sent: {e}.", None, None, None
        sent = "".join(toks)
        if not sent.strip():
            return "Nothing to send.", None, None, None
        if len(sent) > MAX_CHARS:
            return f"Not sent: {len(sent)} characters, at most {MAX_CHARS} a message.", None, None, None
        if not isinstance(wpm, int) or isinstance(wpm, bool) or not WPM_RANGE[0] <= wpm <= WPM_RANGE[1]:
            return f"Not sent: speed {wpm!r}, {WPM_RANGE[0]}..{WPM_RANGE[1]} WPM.", None, None, None
        s = r.state
        if s.get("mode") not in ("CW", "CW-R"):
            return f"Not sent: the radio is in {s.get('mode')}; put it in CW first.", None, None, None
        why = cw_tx.privilege_refusal(s.get("freq"), self.license_class)
        if why:
            return f"Not sent: {why}.", None, None, None
        secs = cw_tx.duration_s(sent, wpm)
        limit = self.st.args.tx_timeout
        if secs + SLACK_S > limit:
            return (f"Not sent: {secs:.0f} s at {wpm} WPM, over the {limit} s transmit limit; "
                    "send it in parts or faster."), None, None, None
        return None, sent, wpm, secs

    async def send(self, ws, text, wpm):
        why, sent, wpm, secs = self.refusal(text, wpm)
        if why is None and self.sending is not None:
            why = "A CW message is still going out; wait for it, or Stop."
        if why is None:
            sender = CwSender(ws, sent, wpm, secs)
            why = await self.st.can_key(sender)
        if why:
            self.st.notice(why, "warn", ws)
            self._tell(ws, {"state": "refused", "why": why})
            return False
        st = self.st
        st.ptt_owner, st.ptt_started, st.ptt_seen = sender, time.monotonic(), time.monotonic()
        self.sending = sender
        log.info("CW: sending %d characters at %d WPM (%.1f s) for %s", len(sent), wpm, secs, st._who(ws))
        try:
            await st.radio.send_cw(sent, wpm)
        except Exception as e:                          # noqa: BLE001 (any failure must release the key)
            log.exception("CW send failed")
            await self.stop(f"the radio refused the CW message ({type(e).__name__})")
            return False
        self._tell(None, {"state": "sending", "text": sent, "wpm": wpm, "secs": round(secs, 1),
                          "by": st._who(ws)})
        self._done = asyncio.ensure_future(self._release_after(sender, secs + 0.5))
        return True

    async def _release_after(self, sender, secs):
        await asyncio.sleep(secs)
        if self.sending is sender:
            self.sending = None
            if self.st.ptt_owner is sender:
                await self.st.unkey(own=True, by=sender)
            self._tell(None, {"state": "done", "text": sender.text})

    # --- every way it ends

    async def stop(self, reason=None):
        """Stop the radio's keyer and release the transmitter (idempotent)."""
        sender, self.sending = self.sending, None
        if self._done is not None and not self._done.done():
            self._done.cancel()
        stop = getattr(self.st.radio, "stop_cw", None)
        if callable(stop):
            await stop()
        if sender is not None:
            if self.st.ptt_owner is sender:
                await self.st.unkey(reason, by=sender, force=True)
            self._tell(None, {"state": "stopped", "why": reason or "stopped", "text": sender.text})

    async def owner_released(self, owner, reason):
        """The server released the transmitter from a CwSender (a limit, STOP
        TX): stop the keyer too, before anything else keys."""
        if owner is self.sending:
            self.sending = None
            if self._done is not None and not self._done.done():
                self._done.cancel()
            stop = getattr(self.st.radio, "stop_cw", None)
            if callable(stop):
                await stop()
            self._tell(None, {"state": "stopped", "why": reason or "released", "text": owner.text})

    async def page_closed(self, ws):
        if self.sending is not None and self.sending.ws is ws:
            await self.stop("the page that sent it closed")

    def snapshot(self):
        s = self.sending
        return {"sending": None if s is None else {"text": s.text, "wpm": s.wpm, "secs": round(s.secs, 1),
                                                   "left": round(max(0.0, s.secs - (time.monotonic() - s.started)), 1)},
                "wired": "cw_send" in self.st.radio.caps.get("features", []),
                "license_class": self.license_class, "max_chars": MAX_CHARS, "wpm_range": list(WPM_RANGE)}

    def _tell(self, ws, d):
        payload = json.dumps({"t": "cw", **d})
        if ws is None:
            self.st._broadcast(payload)
        else:
            asyncio.ensure_future(self.st._send(ws, payload))
