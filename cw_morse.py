"""Morse as text: the full character table with prosigns, both ways. Pure,
stdlib only (the CW add-on's skimmer decodes through it; the CW send path
will check its text through it).

Prosigns are written in angle brackets, the way CW programs show them:
<AR> end of message, <SK> end of contact, <KN> go ahead (only you),
<BT> break (the same sound as '='), <AS> wait, <BK> break-in, <HH> error.
Where a prosign and a character share a sound, decode picks what is sent
on the air: <AR> (not '+'), <KN> (not '('), <AS> (not '&'), but '=' for
<BT>, the way CW programs show a break.

What decoded text says (callsigns, the sender, a CQ, a name) is
cw_heard.py's: the radio server loads this module to send, and must not
restart on a change to receive-side parsing.
"""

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
