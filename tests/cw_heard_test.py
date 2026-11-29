"""What a CW channel's text says (cw_heard.heard): the callsigns, how often
each was heard, who is sending (after DE), a CQ, and a name. The page fills
Their call and Their name from these, so a misread heard once must not look
like a call heard twice.

    python3 tests/cw_heard_test.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cw_heard  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"))


h = cw_heard.heard("CQ CQ DE N9ABC N9ABC K")
check("a CQ: the caller, after DE", (h["de"], h["cq"]), ("N9ABC", True))
check("  heard twice", h["counts"], {"N9ABC": 2})
h = cw_heard.heard("N5QQ DE W1XYZ R TNX RPT UR 559 559 NAME JIM QTH CT HW? N5QQ DE W1XYZ KN")
check("a QSO: the sender is the last DE", h["de"], "W1XYZ")
check("  both calls, first heard first", h["calls"], ["N5QQ", "W1XYZ"])
check("  each heard twice", h["counts"], {"N5QQ": 2, "W1XYZ": 2})
check("  the name sent", h["name"], "JIM")
check("NAME IS / NAME HR / OP", [cw_heard.heard(t)["name"] for t in ("NAME IS BOB", "NAME HR ANN BK", "OP SAM ES")],
      ["BOB", "ANN", "SAM"])
check("no name in NAME HR (nothing after)", cw_heard.heard("UR RST 579 NAME HR")["name"], None)
h = cw_heard.heard("AD UP TO JOHN <AR>WI6ODE K6 G VG K N T E EDE TTE")
check("a misread call (no DE): heard once", (h["de"], h["counts"]), (None, {"WI6ODE": 1}))
check("599, 5NN, QRZ are not calls", cw_heard.heard("UR 599 5NN QRZ TU")["calls"], [])
check("a portable call", cw_heard.heard("DE KH6/N9ABC/P K")["de"], "KH6/N9ABC/P")

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
