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

# Contest code run together (2026-11-29, live on 7.057 in a contest): split
# only when every piece is a contest word, a whole call, or an exchange number.
for raw, want in (("CQTESTK7GM", "CQ TEST K7GM"), ("TESTED7W", "TEST ED7W"), ("5NN5", "5NN 5"),
                  ("5NN14", "5NN 14"), ("CQTEST", "CQ TEST"), ("DEK7GM", "DE K7GM"),
                  ("K7GMTEST", "K7GM TEST"), ("TUK7GM", "TU K7GM")):
    check(f"split: {raw} -> {want}", cw_heard.split_word(raw), want)
for keep in ("TESTED", "EE3E55NN5", "CUTESTK7GM", "K7GM", "N9ABC", "DE", "TEST", "IRT4", "599AZ", "KH6/N9ABC/P"):
    check(f"left as read: {keep}", cw_heard.split_word(keep), keep)
once = cw_heard.split_text("CQTESTK7GM TESTED7W 5NN5 EE IE")
check("split_text: spaces kept, junk left", once, "CQ TEST K7GM TEST ED7W 5NN 5 EE IE")
check("  split twice is split once", cw_heard.split_text(once), once)
h = cw_heard.heard("CQTESTK7GM CQTESTK7GM TESTED7W")
check("calls heard through run-together contest code", h["counts"], {"K7GM": 2, "ED7W": 1})
check("a word too long to be code is left alone", cw_heard.split_word("CQ" * 30), "CQ" * 30)

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
