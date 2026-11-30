"""What decoded CW text says: every callsign, how often each was heard,
the sender (the call after DE), a CQ, and a name (NAME JIM, OP JIM). Pure,
stdlib only; the CW add-on's alone (the radio server never loads it).

    heard("CQ CQ DE N9ABC N9ABC K")
    -> {"calls": ["N9ABC"], "counts": {"N9ABC": 2}, "de": "N9ABC", "cq": True, "name": None}
"""
import re

# A callsign: an optional country prefix and '/', 1-2 letters (or a digit and
# a letter, or a letter and a digit), a digit, 1-4 letters, an optional
# '/P', '/QRP', '/7' ... Not 5NN, 599, TU or QRZ (no letter-digit-letter shape).
CALL = re.compile(r"(?<![A-Z0-9/])(?:[A-Z0-9]{1,4}/)?(?:[A-Z]{1,2}|[0-9][A-Z]|[A-Z][0-9])[0-9][A-Z]{1,4}"
                  r"(?:/[A-Z0-9]{1,4})?(?![A-Z0-9/])")
DE = re.compile(r"\bDE\s+(" + CALL.pattern + r")")
# Contest code run together: at 25+ WPM a short word gap reads as a letter
# gap, so "CQ TEST K7GM" arrives as CQTESTK7GM and "TEST ED7W" as TESTED7W
# (2026-11-29, live on 7.057 MHz in a CW contest). A word is split only when
# every piece is one of these words, a whole callsign, or a number after
# 5NN/599 (the exchange: zone, state, serial); otherwise it is left as read.
CONTEST_WORDS = ("TEST", "5NN", "599", "CQ", "DE", "TU")
EXCHANGE = re.compile(r"[0-9]{1,4}")
WHOLE_CALL = re.compile(CALL.pattern.replace("(?<![A-Z0-9/])", "").replace("(?![A-Z0-9/])", ""))
NOT_CALLS = {"QRP", "QRZ", "QRL"}
# A name as a QSO sends it: NAME JIM, NAME IS JIM, NAME HR JIM, OP JIM.
NAME = re.compile(r"\b(?:NAME|OP|OPR)(?:\s+(?:IS|HR|HERE))?\s+([A-Z]{2,10})\b")
NOT_NAMES = {"IS", "HR", "HERE", "ES", "HW", "DE", "UR", "TNX", "FER", "QTH", "RST", "BK", "KN", "SK", "AR", "BT"}


def split_word(w):
    """One decoded word, split into contest words and callsigns when every
    piece is one ("CQTESTK7GM" -> "CQ TEST K7GM", "5NN5" -> "5NN 5"); the
    word itself when it is a callsign, a contest word, or no such split exists
    ("TESTED", "EE3E55NN5"). The split with the fewest pieces wins."""
    if len(w) < 4 or len(w) > 40 or w in CONTEST_WORDS or WHOLE_CALL.fullmatch(w):
        return w
    best = {0: []}                       # end index -> fewest pieces covering w[:end]
    for i in range(len(w)):
        if i not in best:
            continue
        prev = best[i][-1] if best[i] else ""
        ends = [i + len(k) for k in CONTEST_WORDS if w.startswith(k, i)]
        ends += [j for j in range(i + 3, min(len(w), i + 14) + 1) if WHOLE_CALL.fullmatch(w, i, j)]
        if prev in ("5NN", "599"):
            ends += [j for j in range(i + 1, min(len(w), i + 4) + 1) if EXCHANGE.fullmatch(w, i, j)]
        for j in ends:
            cand = best[i] + [w[i:j]]
            if j not in best or len(cand) < len(best[j]):
                best[j] = cand
    parts = best.get(len(w))
    return " ".join(parts) if parts and len(parts) > 1 else w


def split_text(text):
    """split_word on every word of text, spaces kept as they were."""
    return re.sub(r"[A-Z0-9/]+", lambda m: split_word(m.group(0)), str(text or ""))


def heard(text, tail=200):
    """What the last `tail` characters say: {"calls": every callsign, first
    heard first; "counts": how often each was heard (a call heard twice is
    rarely a misread); "de": the last call sent after DE (the sender);
    "cq": that sender was calling CQ (a CQ before its DE, with no other DE
    between); "name": the last name sent (NAME JIM, OP JIM), or None}."""
    t = split_text(str(text or "")[-tail:].upper())
    calls, counts = [], {}
    for m in CALL.finditer(t):
        c = m.group(0)
        if c in NOT_CALLS:
            continue
        if c not in calls:
            calls.append(c)
        counts[c] = counts.get(c, 0) + 1
    name = None
    for m in NAME.finditer(t):
        if m.group(1) not in NOT_NAMES:
            name = m.group(1)
    de = None
    cq = False
    last = None
    for m in DE.finditer(t):
        last = m
    if last is not None:
        de = last.group(1)
        before = t[:last.start()]
        prev_de = before.rfind(" DE ")
        cq = "CQ" in before[prev_de + 1 if prev_de >= 0 else 0:].split()
    return {"calls": calls, "counts": counts, "de": de, "cq": cq, "name": name}
