"""The scope comes back by itself (2026-12-22), against a fake radio.

An IC-7300 kept answering but sent no spectrum all day: scope output was asked
for only on opening the port and after a silence. With the real CivRadio
in-process and tests/fake_civ.py on a pseudo-terminal (nothing keys):

  - answering with no spectrum: scope on and output on are asked for again
  - while none comes the asks space out, to a cap
  - a spectrum frame ends that; the next silence is counted afresh
  - nothing is asked while a transmission of ours is on the air or queued
  - a radio without a scope is never asked

    .venv/bin/python tests/civ_scope_test.py
"""
import asyncio
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from fake_civ import FakeCiv  # noqa: E402
import civ  # noqa: E402
import rigs  # noqa: E402

fails = 0
ON = {b"\x10\x01", b"\x11\x01"}
civ.SCOPE_QUIET_S, civ.SCOPE_QUIET_MAX_S = 1.5, 3.0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:62} got {got!r}" + ("" if ok else f" want {want!r}"))


async def until(pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not pred():
        await asyncio.sleep(0.02)
    return bool(pred())


async def radio_on(rig):
    fake = FakeCiv(rig).start()
    r = civ.CivRadio(rigs.get(rig), fake.path)
    await r.start()
    assert await until(lambda: r.state["connected"]), "radio never answered"
    await asyncio.sleep(0.3)                    # the asks made on opening the port are out
    return fake, r


def asked(fake, since):
    with fake.lock:
        return {bytes(f.data) for f in fake.frames if f.t >= since and f.cmd == 0x27} & ON


async def comes_back():
    fake, r = await radio_on("ic7300")
    t = fake.mark()
    check("no spectrum: scope and its output asked for again", await until(lambda: asked(fake, t) == ON), True)
    check("  the next ask waits longer", r._scope_wait, 3.0)
    t = fake.mark()
    check("  and it does ask again", await until(lambda: asked(fake, t) == ON), True)
    check("  never longer than the cap", r._scope_wait, 3.0)
    fake._write_frame(b"\xfe\xfe\xe0" + bytes([r.addr]) + b"\x27\x00\x00\x02\x11\x10\x10\xfd")
    check("a spectrum frame: the wait starts over", await until(lambda: r._scope_wait == 1.5, 2), True)

    now = time.monotonic()
    r._scope_from = r._opened_at = now - 100
    check("due on receive", r._scope_due(now), True)
    r._scope_from, r._ptt_sent_on, r.state["tx"] = now - 100, True, True
    check("not due while transmitting", r._scope_due(now), False)
    r._ptt_sent_on = r.state["tx"] = False
    check("  and counted from the end of it", r._scope_due(now + 1), False)
    r._scope_from = now - 100
    r._ordered.append(("tx", b""))
    check("not due with a transmit frame queued", r._scope_due(now), False)
    r._ordered.clear()
    await r.stop()
    fake.stop()


async def no_scope():
    fake, r = await radio_on("g90")
    check("a radio without a scope: never due", (r.caps["scope"], r._scope_due(time.monotonic() + 1e4)), (False, False))
    await r.stop()
    fake.stop()


async def main():
    await asyncio.gather(comes_back(), no_scope())

asyncio.run(main())
print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
