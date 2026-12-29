"""macOS audio: the radio's sound card comes back under a new CoreAudio id.

PortAudio reads the device list once. When the card was unplugged and plugged
in, every open used the old id and failed, so Listen was silent until the
server was restarted (2026-12-28). Runs audio.AudioBridge against a stand-in
sounddevice that keeps its list from the last _initialize(), as PortAudio
does, and refuses a stream used after _terminate():

  1. the card changes id while nobody listens: Listen still gets audio
  2. it changes id while someone listens: the stream stalls, then recovers
  3. playback with no listener: the first write after the change is played
  4. playback while listening: capture reopens the card and both work
  5. the card is gone: one warning, not one per retry; back when it returns

    python3 tests/audio_stale_device_test.py
"""
import asyncio
import logging
import os
import sys
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import audio  # noqa: E402

NAME = "USB Audio CODEC"
fails = 0


def check(name, got, want=True):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"), flush=True)


class Fake(types.ModuleType):
    """The Mac has one card, `live` (None: unplugged). `seen` is PortAudio's copy."""

    def __init__(self):
        super().__init__("sounddevice")
        self.live = self.seen = 1
        self.gen = self.rereads = 0
        self.played = []
        fake = self

        class Stream:
            def __init__(self, device, blocksize, callback, **_kw):
                if fake.seen != fake.live:
                    raise RuntimeError("Error opening stream: Internal PortAudio error [PaErrorCode -9986]")
                self.id, self.gen, self.n, self.cb = fake.seen, fake.gen, blocksize * 2, callback
                self.on = False

            def start(self):
                self.on = True
                threading.Thread(target=self.run, daemon=True).start()

            def run(self):
                while self.on and self.gen == fake.gen:
                    if self.id == fake.live:     # a lost card just stops calling
                        self.tick()
                    time.sleep(0.02)

            def stop(self):
                if self.gen != fake.gen:
                    raise SystemError("stream used after _terminate(): PortAudio would crash here")
                self.on = False

            def close(self):
                self.stop()

            def __enter__(self):
                self.start()
                return self

            def __exit__(self, *_exc):
                self.close()

        class RawInputStream(Stream):
            def tick(self):
                self.cb(b"\1\0" * (self.n // 2), self.n // 2, None, None)

        class RawOutputStream(Stream):
            def tick(self):
                out = bytearray(self.n)
                self.cb(out, self.n // 2, None, None)
                if any(out):
                    fake.played.append(self.id)

        self.RawInputStream, self.RawOutputStream = RawInputStream, RawOutputStream

    def query_devices(self):
        return [] if self.seen is None else [{"name": NAME, "max_input_channels": 2, "max_output_channels": 2}]

    def _terminate(self):
        self.gen += 1

    def _initialize(self):
        self.rereads += 1
        self.seen = self.live


class Count(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, r):
        self.lines.append(r.getMessage())


def bridge():
    sd = sys.modules["sounddevice"] = Fake()
    return sd, audio.AudioBridge(NAME)


async def hears(q, within=2.0):
    while not q.empty():
        q.get_nowait()
    try:
        return len(await asyncio.wait_for(q.get(), within)) == audio.CHUNK
    except asyncio.TimeoutError:
        return False


async def until(f, within=2.0):
    end = time.monotonic() + within
    while time.monotonic() < end and not f():
        await asyncio.sleep(0.02)
    return bool(f())


async def main():
    audio.MACOS, audio.STALL_S = True, 0.5
    warned = Count()
    audio.log.addHandler(warned)

    sd, a = bridge()
    q = a.subscribe()
    check("0. a card that never changed: audio, no reread", (await hears(q), sd.rereads), (True, 0))
    await a.stop()

    sd, a = bridge()
    sd.live = 2
    q = a.subscribe()
    check("1. new id before Listen: audio comes", await hears(q))
    check("1. the error is cleared", await until(lambda: a.error is None))
    await a.stop()

    sd, a = bridge()
    q = a.subscribe()
    await hears(q)
    sd.live = 3
    await asyncio.sleep(0.1)
    check("2. new id while listening: audio comes back", await hears(q))
    await a.stop()

    sd, a = bridge()
    sd.live = 4
    check("3. playback alone: the write is taken", await a.play(b"\1\0" * 320))
    check("3. and played on the new card", await until(lambda: 4 in sd.played))
    await a.stop()

    sd, a = bridge()
    q = a.subscribe()
    await hears(q)
    check("4. a player is open while listening", await a.play(b"\1\0" * 320))
    sd.live = 5
    check("4. playback reaches the new card", await until(lambda: 5 in sd.played or asyncio.ensure_future(
        a.play(b"\1\0" * 320)) and False, 3))
    check("4. and Listen still has audio", await hears(q))
    await a.stop()

    sd, a = bridge()
    sd.live = None
    warned.lines.clear()
    nap = asyncio.sleep
    asyncio.sleep = lambda s, *r: nap(min(s, 0.05), *r)     # retries every 0.05 s here, not 3
    try:
        q = a.subscribe()
        check("5. no card: no audio", await hears(q, 0.6), False)
        check("5. it kept trying", sd.rereads > 3)
        check("5. and said each reason once", len(warned.lines), len(set(warned.lines)))
        check("5. the reason is kept", bool(a.error))
        sd.live = 6
        check("5. the card is plugged in: audio comes", await hears(q))
    finally:
        asyncio.sleep = nap
    await a.stop()


asyncio.run(main())
print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
