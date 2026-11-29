"""Morse as text: the full character table with prosigns, both ways. Pure,
stdlib only (the CW add-on's skimmer decodes through it; the CW send path
will check its text through it).

Prosigns are written in angle brackets, the way CW programs show them:
<AR> end of message, <SK> end of contact, <KN> go ahead (only you),
<BT> break (the same sound as '='), <AS> wait, <BK> break-in, <HH> error.
Where a prosign and a character share a sound, decode picks what is sent
on the air: <AR> (not '+'), <KN> (not '('), <AS> (not '&'), but '=' for
<BT>, the way CW programs show a break.

heard() reads callsigns, the sender (after DE) and a CQ out of decoded text.
"""
import re

CHARS = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.",
    "H": "....", "I": "..", "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.",
    "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.", "S": "...", "T": "-", "U": "..-",
    "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....",
    "6": "-....", "7": "--...", "8": "---..", "9": "----.",
    ".": ".-.-.-", ",": "--..--", "?": "..--..", "/": "-..-.", "=": "-...-", "+": ".-.-.",
    "-": "-....-", "'": ".----.", "(": "-.--.", ")": "-.--.-", ":": "---...", ";": "-.-.-.",
    '"': ".-..-.", "@": ".--.-.", "!": "-.-.--", "&": ".-...",
}

PROSIGNS = {
    "AR": ".-.-.", "SK": "...-.-", "KN": "-.--.", "BT": "-...-", "AS": ".-...",
    "BK": "-...-.-", "HH": "........", "CT": "-.-.-", "SN": "...-.",
}

# Decode: characters first, then prosigns whose sound no character has.
DECODE = {code: ch for ch, code in CHARS.items()}
for _name, _code in PROSIGNS.items():
    DECODE.setdefault(_code, f"<{_name}>")
# Shared sounds: what a QSO sends (see the module docstring).
DECODE[".-.-."] = "<AR>"
DECODE["-.--."] = "<KN>"
# '&' and <AS> share one too; <AS> (wait) is the one heard in QSOs.
DECODE[".-..."] = "<AS>"
# Eight or more dits is the error sign however many were sent.
UNKNOWN = "•"          # shown for a sound with no meaning (a bullet)


def decode(code):
    """One character's elements ('.-') -> its text; UNKNOWN when none."""
    if not code:
        return ""
    if set(code) == {"."} and len(code) >= 8:
        return "<HH>"
    return DECODE.get(code, UNKNOWN)


def tokens(text):
    """Text -> [token]: single characters, ' ' for a word gap, and prosigns
    as '<AR>'. ValueError naming every character with no Morse."""
    out, bad, i = [], [], 0
    s = str(text or "").upper()
    while i < len(s):
        c = s[i]
        if c == "<":
            j = s.find(">", i)
            name = s[i + 1:j] if j > 0 else None
            if name in PROSIGNS:
                out.append(f"<{name}>")
                i = j + 1
                continue
            bad.append("<")
        elif c.isspace():
            if out and out[-1] != " ":
                out.append(" ")
        elif c in CHARS:
            out.append(c)
        else:
            bad.append(c)
        i += 1
    if bad:
        raise ValueError(f"no Morse for {''.join(sorted(set(bad)))!r}")
    while out and out[-1] == " ":
        out.pop()
    return out


def code_of(token):
    return PROSIGNS[token[1:-1]] if token.startswith("<") else CHARS[token]


def units(text):
    """The text's length in dit units (PARIS timing, no trailing gap)."""
    n, prev = 0, None
    for t in tokens(text):
        if t == " ":
            n += 7 - 3          # a word gap: the character gap after it makes 7
            prev = t
            continue
        if prev is not None:
            n += 3
        code = code_of(t)
        n += sum(1 if e == "." else 3 for e in code) + len(code) - 1
        prev = t
    return n


# --- what was said: calls, who is sending, a CQ ------------------------------


# A callsign: an optional country prefix and '/', 1-2 letters (or a digit and
# a letter, or a letter and a digit), a digit, 1-4 letters, an optional
# '/P', '/QRP', '/7' ... Not 5NN, 599, TU or QRZ (no letter-digit-letter shape).
CALL = re.compile(r"(?<![A-Z0-9/])(?:[A-Z0-9]{1,4}/)?(?:[A-Z]{1,2}|[0-9][A-Z]|[A-Z][0-9])[0-9][A-Z]{1,4}"
                  r"(?:/[A-Z0-9]{1,4})?(?![A-Z0-9/])")
DE = re.compile(r"\bDE\s+(" + CALL.pattern + r")")
NOT_CALLS = {"QRP", "QRZ", "QRL"}


def heard(text, tail=200):
    """What the last `tail` characters say: {"calls": every callsign, first
    heard first; "de": the last call sent after DE (the sender); "cq": that
    sender was calling CQ (a CQ before its DE, with no other DE between)}."""
    t = str(text or "")[-tail:].upper()
    calls = []
    for m in CALL.finditer(t):
        c = m.group(0)
        if c not in calls and c not in NOT_CALLS:
            calls.append(c)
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
    return {"calls": calls, "de": de, "cq": cq}
