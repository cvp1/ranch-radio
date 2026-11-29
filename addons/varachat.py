"""VARA Chat add-on: the station's VARA Chat tab (vara_chat.py does the work).

Chat mode takes xara (VARA HF) from Pat while it is on: Pat's VARA HF
connects and HF listen windows are refused until it is off again, and
chat transmits only through the radio's own VARA lane, armed while a call,
listen window or session runs. See vara_chat.py for every gate and limit.

Verbs (operator pages only; station.READONLY_OK has none of them):
mode_on, mode_off, connect {call}, listen {minutes}, send {text}, disconnect.

Options (the host file's addons block):

    "varachat": {"enabled": true, "session_max_min": 15, "idle_max_min": 10}
"""
import logging

import vara_chat

from . import Addon

log = logging.getLogger("addons.varachat")
VERBS = ("mode_on", "mode_off", "connect", "listen", "send", "disconnect")


class VaraChat(Addon):
    name = "varachat"
    label = "VARA Chat"
    title = "Keyboard chat over VARA HF (xara), one station at a time; pauses Pat's VARA HF while on"
    group = "messaging"
    css = True

    def __init__(self, host, opts):
        super().__init__(host, opts)
        self.session_max_s, self.idle_max_s = vara_chat.options(opts)
        self.chat = None

    def _engine(self):
        if self.chat is None:
            self.chat = vara_chat.Chat(self.host, self.emit, self.session_max_s, self.idle_max_s)
        return self.chat

    async def start(self):
        self._engine()

    async def stop(self):
        if self.chat is not None:
            await self.chat.stop_mode(None, "the VARA Chat module was switched off")

    def can_stop(self):
        if self.chat is not None and self.chat.link:
            return f"a chat link is {self.chat.link}; disconnect it first"
        return None

    def holds_vara(self):
        return self.chat.holds_vara() if self.chat is not None else None

    async def command(self, ws, verb, m):
        if verb not in VERBS:
            self.notice(f"VARA Chat: unknown command {verb!r}.", "warn", ws)
            return
        c = self._engine()
        try:
            if verb == "mode_on":
                await c.start_mode(ws)
            elif verb == "mode_off":
                await c.stop_mode(ws)
            elif verb == "connect":
                await c.connect(ws, m.get("call"))
            elif verb == "listen":
                await c.listen(ws, m.get("minutes", 10))
            elif verb == "send":
                await c.send(ws, m.get("text"))
            else:
                await c.disconnect(ws)
        except vara_chat.ChatError as e:
            self.notice(f"VARA Chat: {e}.", "warn", ws)

    def degraded(self):
        return []

    def snapshot(self):
        return self._engine().snapshot()


ADDON = VaraChat
