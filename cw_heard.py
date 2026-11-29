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
NOT_CALLS = {"QRP", "QRZ", "QRL"}
# A name as a QSO sends it: NAME JIM, NAME IS JIM, NAME HR JIM, OP JIM.
NAME = re.compile(r"\b(?:NAME|OP|OPR)(?:\s+(?:IS|HR|HERE))?\s+([A-Z]{2,10})\b")
NOT_NAMES = {"IS", "HR", "HERE", "ES", "HW", "DE", "UR", "TNX", "FER", "QTH", "RST", "BK", "KN", "SK", "AR", "BT"}


def heard(text, tail=200):
    """What the last `tail` characters say: {"calls": every callsign, first
    heard first; "counts": how often each was heard (a call heard twice is
    rarely a misread); "de": the last call sent after DE (the sender);
    "cq": that sender was calling CQ (a CQ before its DE, with no other DE
    between); "name": the last name sent (NAME JIM, OP JIM), or None}."""
    t = str(text or "")[-tail:].upper()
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
