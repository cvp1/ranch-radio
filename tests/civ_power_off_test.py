"""A radio switched off with its USB port alive (2026-12-23), against a fake radio.

An IC-7300 switched off for some wiring still read as connected, its last
S-meter shown as live for hours: any frame made it connected, refusals (NG)
too. With the real CivRadio in-process and tests/fake_civ.py (nothing keys):

  - on, then refusing everything: off within a few seconds, meters cleared
  - no scope asks and no port reopens while it is off
  - a bare OK (as to a power-on) doesn't make it connected
  - on again: connected at its first data, the scope asked for at once
  - started with the radio off: off, never connected
  - a radio that refuses some commands but answers others stays connected
  - off, then silent: not answering, no longer said to be off

    .venv/bin/python tests/civ_power_off_test.py
"""
import asyncio
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from fake_civ import NG, OK, FakeCiv  # noqa: E402
import civ  # noqa: E402
import rigs  # noqa: E402

fails = 0
ON = {b"\x10\x01", b"\x11\x01"}
civ.SCOPE_QUIET_S, civ.SCOPE_QUIET_MAX_S = 60, 60      # only the asks this is about


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:66} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)


async def until(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not pred():
        await asyncio.sleep(0.02)
    return bool(pred())


def asked(fake, since):
    with fake.lock:
        return {bytes(f.data) for f in fake.frames if f.t >= since and f.cmd == 0x27} & ON


def said(r):
    return r.state["connected"], r.state["radio_off"]


async def switched_off(rig):
    fake = FakeCiv(rig).start()
    r = civ.CivRadio(rigs.get(rig), fake.path)
    await r.start()
    check(f"{rig}: on", (await until(lambda: r.state["connected"]), said(r)), (True, (True, False)))
    r._update(smeter=148)
    t = time.monotonic()
    fake.off = True
    check(f"{rig}: refuses everything: off", (await until(lambda: r.state["radio_off"]), said(r)), (True, (False, True)))
    check("  not before 3 s of it, and within 6", 2.5 <= time.monotonic() - t <= 6, True)
    check("  the last S-meter is not kept", r.state["smeter"], 0)
    t = fake.mark()
    fake._write_frame(b"\xfe\xfe\xe0" + bytes([r.addr, OK]) + b"\xfd")
    await asyncio.sleep(4)
    check("  still off after a bare OK and 4 s; no scope asks, no reopens", (said(r), asked(fake, t), r.reopens), ((False, True), set(), 0))
    t = fake.mark()
    fake.off = False
    check(f"{rig}: on again at its first answer", (await until(lambda: r.state["connected"], 3), said(r)), (True, (True, False)))
    if r.caps["scope"]:
        check("  and the scope asked for at once", await until(lambda: asked(fake, t) == ON, 3), True)
    fake.off = True
    await until(lambda: r.state["radio_off"])
    fake.mute = True
    check(f"{rig}: off, then silent: not answering, not said to be off", (await until(lambda: not r.state["radio_off"]), said(r)), (True, (False, False)))
    await r.stop()
    fake.stop()


async def starts_off():
    fake = FakeCiv("ic7300")
    fake.off = True
    fake.start()
    r = civ.CivRadio(rigs.get("ic7300"), fake.path)
    seen = []
    r.on_state(lambda d: seen.append(d.get("connected")))
    await r.start()
    check("started with the radio off: off, never connected",
          (await until(lambda: r.state["radio_off"]), said(r), True in seen), (True, (False, True), False))
    await r.stop()
    fake.stop()


async def refuses_some():
    fake = FakeCiv("ic7300")
    answer = fake._answer
    fake._answer = lambda f: answer(f) if f.cmd in (0x03, 0x15) else fake._send(NG)
    fake.start()
    r = civ.CivRadio(rigs.get("ic7300"), fake.path)
    await r.start()
    await until(lambda: r.state["connected"])
    lost = await until(lambda: not r.state["connected"], 6)
    check("refuses some commands, answers others: stays connected", (lost, said(r)), (False, (True, False)))
    await r.stop()
    fake.stop()


async def main():
    await asyncio.gather(switched_off("ic7300"), switched_off("g90"), starts_off(), refuses_some())

asyncio.run(main())
print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
