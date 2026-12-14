"""CI-V port reopen on silence, and collisions, against a fake radio (2026-12-14).

A Mac station's IC-7300 stopped answering with its USB port open: writes still
reached the radio (JTDX keyed and QSYed through rigctl), no byte came back,
and nothing reopened the port. Covers, with the real CivRadio in-process and
tests/fake_civ.py on a pseudo-terminal (no hardware, nothing keys):

  - a radio silent with the port open gets the port reopened, and answers again
  - while it stays silent the reopens back off (each wait longer, to the cap)
  - no reopen while our key-down is on the air; it comes after the unkey
  - a PTT frame the radio jams (FC FC) is sent again, once; collisions counted
  - a jammed key-down is NOT sent again once STOP TX has run
  - with no collision a PTT frame goes out exactly once

    .venv/bin/python tests/civ_reopen_test.py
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
KEY, UNKEY = b"\x00\x01", b"\x00\x00"


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:62} got {got!r}" + ("" if ok else f" want {want!r}"))
    return ok


async def until(pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.02)
    return bool(pred())


opens = []
_real_open = civ.open_serial


def counting_open(path, baud):
    opens.append(time.monotonic())
    return _real_open(path, baud)


civ.open_serial = counting_open


async def radio_on(fake):
    r = civ.CivRadio(rigs.get("ic7300"), fake.path)
    r.reopen_after_s, r.reopen_max_s = 0.5, 2.0
    await r.start()
    assert await until(lambda: r.state["connected"]), "radio never answered"
    return r


def ptt(fake, since):
    return [v for _, v in fake.ptt_frames(since)]


async def silence_and_backoff():
    fake = FakeCiv("ic7300").start()
    opens.clear()
    r = await radio_on(fake)
    fake.mute = True                       # the read side stalls
    check("silent radio: port reopened", await until(lambda: len(opens) >= 2), True)
    fake.mute = False                      # the reopen cleared it
    check("answers again after the reopen", await until(lambda: r.state["connected"]), True)
    check("one reopen counted", r.reopens, 1)

    # Stays silent: back off. The wait each reopen sets doubles to the cap
    # (asserted on the state: the watchdog's 1 s tick blurs sub-second gaps
    # on the clock), and no two reopens come closer than the pump's 2 s pause.
    fake.mute = True
    n = len(opens)
    seq, end = [], time.monotonic() + 30
    while len(opens) < n + 4 and time.monotonic() < end:
        w = r._reopen_backoff
        if w and w not in seq:
            seq.append(w)
        await asyncio.sleep(0.02)
    check("the wait doubles to the cap while silent", seq, [1.0, 2.0])
    gaps = [b - a for a, b in zip(opens[n:], opens[n + 1:])]
    check("three more reopens while silent", len(gaps) >= 3, True)
    check("never closer than the 2 s pause", min(gaps) >= 2.0, True)
    check("still capped after them", r._reopen_backoff, 2.0)
    await r.stop()
    fake.stop()


async def no_reopen_on_air():
    fake = FakeCiv("ic7300").start()
    opens.clear()
    r = await radio_on(fake)
    t = fake.mark()
    r._queue("tx", 0x1C, KEY)
    await until(lambda: ptt(fake, t) == [1])
    fake.mute = True
    await asyncio.sleep(2.0)               # 4x the reopen wait
    check("keyed and silent: port not reopened", len(opens), 1)
    r._queue("tx", 0x1C, UNKEY)
    check("unkey written", await until(lambda: ptt(fake, t) == [1, 0]), True)
    check("reopened after the unkey", await until(lambda: len(opens) >= 2), True)
    fake.mute = False
    await until(lambda: r.state["connected"])
    await r.stop()
    fake.stop()


async def collisions():
    fake = FakeCiv("ic7300").start()
    r = await radio_on(fake)

    t = fake.mark()
    r._queue("tx", 0x1C, KEY)
    await until(lambda: len(ptt(fake, t)) >= 1)
    await asyncio.sleep(0.4)
    check("no collision: key-down sent once", ptt(fake, t), [1])
    r._queue("tx", 0x1C, UNKEY)
    await until(lambda: ptt(fake, t) == [1, 0])

    t = fake.mark()
    fake.jam_ptt = 1
    r._queue("tx", 0x1C, KEY)
    check("jammed key-down sent again", await until(lambda: ptt(fake, t) == [1, 1]), True)
    check("collision counted", r.collisions >= 1, True)
    check("radio keyed after the resend", fake.state["tx"], 1)

    t = fake.mark()
    fake.jam_ptt = 1
    r._queue("tx", 0x1C, UNKEY)
    check("jammed unkey sent again", await until(lambda: ptt(fake, t) == [0, 0]), True)
    check("radio unkeyed after the resend", fake.state["tx"], 0)

    # STOP TX lands while a jammed key-down waits for its answer.
    t = fake.mark()
    fake.jam_ptt = 1
    real_write = r._write

    def write_then_stop(frame):
        real_write(frame)
        if civ.is_ptt_frame(frame) and frame[6] == 1:
            r.drop_pending_keys()
    r._write = write_then_stop
    r._queue("tx", 0x1C, KEY)
    await until(lambda: len(ptt(fake, t)) >= 1)
    await asyncio.sleep(0.4)
    r._write = real_write
    check("jammed key-down after STOP TX: not resent", ptt(fake, t), [1])
    check("radio not keyed", fake.state["tx"], 0)

    # STOP TX lands while the pump waits for the bus: the queued key-down
    # must still be droppable (taken off the queue only after the wait).
    real_idle = r._wait_bus_idle
    armed = {"on": False}

    async def busy_then_stop():
        if armed["on"]:
            armed["on"] = False
            await asyncio.sleep(0.01)
            r.drop_pending_keys()
        await real_idle()
    r._wait_bus_idle = busy_then_stop
    await asyncio.sleep(0.3)
    t = fake.mark()
    armed["on"] = True
    r._queue("tx", 0x1C, KEY)
    await asyncio.sleep(0.5)
    r._wait_bus_idle = real_idle
    check("STOP TX during the bus wait: key-down never written", ptt(fake, t), [])
    await r.stop()
    fake.stop()


async def main():
    await silence_and_backoff()
    await no_reopen_on_air()
    await collisions()


asyncio.run(main())
print("PASS" if not fails else f"FAIL ({fails})")
sys.exit(1 if fails else 0)
