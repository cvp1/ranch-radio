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
  - break-in is not off (where the radio reports it: the IC-7300's 16 47).
    With break-in off the IC-7300 takes the message and never keys, with no
    error (2026-11-29), so that is refused here, saying how to fix it

The power the page asks for (watts, optional) is set on the radio just
before the message and the power it had is put back once the radio is
receiving again, unless someone changed it meanwhile. After sending, the
radio has KEY_WAIT_S to key (its transmit status) or the message is
stopped as not sent: a refused frame (an NG reply to 17) or a radio that
never keys is said, not shown as "sending".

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
KEY_WAIT_S = 2.5             # the radio must report transmitting this soon after a message starts
RESTORE_WAIT_S = 6.0         # how long to wait for receive before putting the power back
BKIN_OFF = ("Not sent: break-in is off on the radio, so a CW message would not key it. "
            "Set break-in to Semi (Set Semi in the CW tab, or BK-IN on the radio).")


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
        self._watch = None           # its "did the radio key" task
        self._power = None           # (the power it had, the power we set) until put back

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
        if s.get("bkin") == 0:
            return BKIN_OFF, None, None, None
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

    def power_level(self, watts):
        """Watts -> the radio's 0..255 power level, or (None, why not).
        None watts: leave the power as it is."""
        if watts is None:
            return None, None
        top = self.st.radio.caps.get("max_watts")
        if "power" not in self.st.radio.caps.get("levels", []) or not top:
            return None, "this radio's power can't be set from here; set it on the radio"
        # An amplifier behind the radio: the message may ask for no more than
        # its drive cap (radio.validate would lower it anyway; say so here).
        most = self.st.radio.caps.get("max_drive_watts") or top
        if not isinstance(watts, (int, float)) or isinstance(watts, bool) or not 1 <= watts <= most:
            return None, f"power {watts!r} W: 1..{most:g} W" + (
                f" (the {self.st.radio.caps.get('amp') or 'amplifier'}'s drive cap)" if most != top else "")
        return max(1, min(255, round(255 * watts / top))), None

    async def send(self, ws, text, wpm, watts=None):
        why, sent, wpm, secs = self.refusal(text, wpm)
        level = None
        if why is None:
            level, pwhy = self.power_level(watts)
            if pwhy:
                why = f"Not sent: {pwhy}."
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
        log.info("CW: sending %d characters at %d WPM (%.1f s)%s for %s", len(sent), wpm, secs,
                 f" at {watts} W" if level is not None else "", st._who(ws))
        ng_before = getattr(st.radio, "cw_ng", 0)
        try:
            if level is not None and st.radio.state.get("power") != level:
                if self._power is None:
                    self._power = (st.radio.state.get("power"), level)
                else:
                    self._power = (self._power[0], level)   # still owed from the last: keep the original
                await st.radio.set("power", level)        # queued ahead of the message's frames
            await st.radio.send_cw(sent, wpm)
        except Exception as e:                          # noqa: BLE001 (any failure must release the key)
            log.exception("CW send failed")
            await self.stop(f"the radio refused the CW message ({type(e).__name__})")
            return False
        self._tell(None, {"state": "sending", "text": sent, "wpm": wpm, "secs": round(secs, 1),
                          "by": st._who(ws)})
        self._done = asyncio.ensure_future(self._release_after(sender, secs + 0.5))
        self._watch = asyncio.ensure_future(self._check_keyed(sender, ng_before))
        return True

    async def _check_keyed(self, sender, ng_before):
        """Stop a message the radio refused (NG) or never keyed for."""
        r = self.st.radio
        t0 = time.monotonic()
        while self.sending is sender:
            if getattr(r, "cw_ng", 0) > ng_before:
                log.warning("CW: the radio refused the message (NG)")
                await self.stop("The radio refused the CW message (NG). Is it in CW, with break-in on?")
                return
            if r.state.get("tx"):
                return
            if time.monotonic() - t0 >= KEY_WAIT_S:
                log.warning("CW: the radio did not key within %.1f s", KEY_WAIT_S)
                await self.stop("The radio didn't key: nothing went out. Check break-in is on "
                                "(Semi) and the radio is in CW.")
                return
            await asyncio.sleep(0.1)

    async def _restore_power(self):
        """Put the power back once the radio is receiving, if it is still what
        we set (an operator's change since then stands). Never raised while
        the radio transmits: then it is left, and said."""
        owed, self._power = self._power, None
        if owed is None:
            return
        was, ours = owed
        r = self.st.radio
        t0 = time.monotonic()
        while r.state.get("tx") and time.monotonic() - t0 < RESTORE_WAIT_S:
            await asyncio.sleep(0.1)
        if r.state.get("power") != ours or was is None or was == ours:
            return
        if r.state.get("tx"):
            log.warning("CW: power left at %s (radio still transmitting); was %s", ours, was)
            self.st.notice("CW: the radio was still transmitting, so its power was left at the CW setting.", "warn")
            return
        await r.set("power", was)

    async def _release_after(self, sender, secs):
        await asyncio.sleep(secs)
        if self.sending is sender:
            self.sending = None
            if self.st.ptt_owner is sender:
                await self.st.unkey(own=True, by=sender)
            self._tell(None, {"state": "done", "text": sender.text})
            await self._restore_power()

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
        await self._restore_power()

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
            await self._restore_power()

    async def page_closed(self, ws):
        if self.sending is not None and self.sending.ws is ws:
            await self.stop("the page that sent it closed")

    def snapshot(self):
        s = self.sending
        return {"sending": None if s is None else {"text": s.text, "wpm": s.wpm, "secs": round(s.secs, 1),
                                                   "left": round(max(0.0, s.secs - (time.monotonic() - s.started)), 1)},
                "wired": "cw_send" in self.st.radio.caps.get("features", []),
                "license_class": self.license_class, "max_chars": MAX_CHARS, "wpm_range": list(WPM_RANGE),
                # The panel's watts slider tops out at the amp's drive cap, if any.
                "max_watts": self.st.radio.caps.get("max_drive_watts") or self.st.radio.caps.get("max_watts"),
                "power_settable": "power" in self.st.radio.caps.get("levels", [])}

    def _tell(self, ws, d):
        payload = json.dumps({"t": "cw", **d})
        if ws is None:
            self.st._broadcast(payload)
        else:
            asyncio.ensure_future(self.st._send(ws, payload))
