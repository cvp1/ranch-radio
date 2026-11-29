"""What the CW panel has received, per frequency (cw_received.Received).
The skimmer's channels end every time a station pauses for the other to
send, and their ids start over with every new skimmer; the text a page
shows must not go with them. A station that comes back on its frequency
carries on its card as a new over; a different station elsewhere is its
own card.

    python3 tests/cw_received_test.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cw_received  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


r = cw_received.Received()
u = r.add(1, 7_030_100, 700, " CQ CQ", wpm=22, snr_db=18, now=1000)
check("first text: a new thread, its first over, leading space gone", (u["id"], u["n"], u["text"], u["at"]), (1, 1, "CQ CQ", 1000))
u = r.add(1, 7_030_102, 702, " DE N9ABC", now=1001)
check("  more from the same channel: the same over", (u["id"], u["n"], u["text"]), (1, 1, " DE N9ABC"))
check("  the over holds it all", r.threads[1].overs, [{"at": 1000, "text": "CQ CQ DE N9ABC"}])
check("  speed and SNR kept from the last that said", (r.threads[1].wpm, r.threads[1].snr_db), (22, 18))

r.end(1)
check("its channel gone: the thread stays, quiet", (len(r.snapshot()), r.threads[1].ch), (1, None))

# The same station back on air, as a new channel (its own id), a few Hz off.
u = r.add(7, 7_030_130, 730, "K", now=1020)
check("a new channel within MATCH_HZ: carries the thread on as a new over", (u["id"], u["n"], u["at"]), (1, 2, 1020))
check("  both overs, oldest first", [o["text"] for o in r.threads[1].overs], ["CQ CQ DE N9ABC", "K"])

u = r.add(8, 7_030_140, 740, "N5QQ DE W1XYZ", now=1021)
check("another live channel there: its own thread (the first is being fed)", u["id"], 2)
u = r.add(9, 7_032_000, 2600, "TEST", now=1022)
check("2 kHz away: its own thread", u["id"], 3)
check("snapshot by frequency", [t["rf"] for t in r.snapshot()][0] <= [t["rf"] for t in r.snapshot()][-1], True)

# A new skimmer (a retune, our own transmission): ids start over at 0.
r.forget_channels()
u = r.add(1, 7_032_010, 2610, "AGN", now=1030)
check("after forget_channels, a reused id is a new over, not the old channel's", (u["id"], u["n"]), (3, 2))

# Without a dial (rf None) the pitch is matched instead.
q = cw_received.Received()
a = q.add(1, None, 700, "AB", now=1)
q.end(1)
b = q.add(2, None, 720, "CD", now=2)
c = q.add(3, None, 900, "EF", now=3)
check("no dial: matched by pitch", (a["id"], b["id"], b["n"], c["id"]), (1, 1, 2, 2))

# Bounded: overs per thread, characters per over, threads kept.
q = cw_received.Received()
for i in range(cw_received.MAX_OVERS + 5):
    q.add(i, 7_000_000, 700, f"O{i}", now=i)
    q.end(i)
check("overs per thread capped, the oldest go", (len(q.threads[1].overs), q.threads[1].overs[-1]["text"]),
      (cw_received.MAX_OVERS, f"O{cw_received.MAX_OVERS + 4}"))
q.add(500, 7_000_000, 700, "X" * (cw_received.OVER_MAX + 50), now=600)
check("an over capped at OVER_MAX, its newest kept", len(q.threads[1].overs[-1]["text"]), cw_received.OVER_MAX)
q = cw_received.Received()
for i in range(cw_received.MAX_THREADS + 3):
    q.add(i, 7_000_000 + 1000 * i, 700, "X", now=i)
    q.end(i)
check("threads capped, the longest quiet goes", (len(q.threads), min(q.threads)), (cw_received.MAX_THREADS, 4))
q.add(999, 8_000_000, 700, "LIVE", now=100)
q.add(1000, 9_000_000, 700, "LIVE2", now=101)
check("  a live thread is never the one dropped", 999 in {t.ch for t in q.threads.values()}, True)

q.clear()
check("clear: nothing kept", (q.snapshot(), q.live()), ([], []))

# tidy: finished words rewritten (the add-on passes cw_heard.split_text), the
# word still arriving left alone, and each update carries the whole over.
import cw_heard  # noqa: E402
q = cw_received.Received(tidy=cw_heard.split_text)
u1 = q.add(1, 7_057_000, 930, "CQTESTK7", now=1)
check("tidy: the word still arriving is left alone", (u1["over"], u1["text"]), ("CQTESTK7", "CQTESTK7"))
u2 = q.add(1, 7_057_000, 930, "GM TESTED7W 5NN", now=2)
check("  finished words split, the update carries the whole over",
      (u2["over"], u2["text"]), ("CQ TEST K7GM TEST ED7W 5NN", "GM TESTED7W 5NN"))
u3 = q.add(1, 7_057_000, 930, "5 ", now=3)
check("  a word finished across two adds is split once whole (5NN + 5)",
      (u3["over"], q.snapshot()[0]["overs"][-1]["text"]),
      ("CQ TEST K7GM TEST ED7W 5NN 5 ", "CQ TEST K7GM TEST ED7W 5NN 5 "))
check("no tidy: text as decoded", cw_received.Received().add(1, None, 700, "CQTEST K7GM", now=1)["over"], "CQTEST K7GM")

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
