"""CW transmit rules, pure (stdlib only): where a license class may send CW,
how long a message keys, and the text a radio's keyer is handed. The radio
server checks every CW message through here before anything is sent
(server.py cw_send); nothing here touches a radio.

Privileges: 47 CFR 97.305(a), "a CW emission on any frequency authorized to
the control operator", so CW goes wherever the class may transmit at all
(97.301), read from the eCFR 2026-11-29 (current to 2026-11-25). US
(Region 2) values, kHz. 60 m is its four channels plus 5351.5-5366.5; CW
there sits on the centre frequency (97.303(h)(3)). An unknown class is
treated as General, as listen_plan does for data (a General's privileges
are a subset of Advanced's and Extra's; a Technician's are not, and a
Technician station must say so in the host file).

A signal is not one frequency: CW occupies about +-100 Hz around the carrier
(more at speed), so a message is allowed only when the carrier is at least
EDGE_HZ inside a segment.
"""
import cw_morse

EDGE_HZ = 500        # a CW carrier this far inside the band edge, at least

_GENERAL = (
    (135.7, 137.8), (472, 479), (1800, 2000), (3525, 3600), (3800, 4000),
    (7025, 7125), (7175, 7300), (10100, 10150), (14025, 14150), (14225, 14350),
    (18068, 18168), (21025, 21200), (21275, 21450), (24890, 24990), (28000, 29700),
    (50000, 54000), (144000, 148000), (222000, 225000), (420000, 450000),
)
_ADVANCED = (
    (135.7, 137.8), (472, 479), (1800, 2000), (3525, 3600), (3700, 4000),
    (7025, 7300), (10100, 10150), (14025, 14150), (14175, 14350),
    (18068, 18168), (21025, 21200), (21225, 21450), (24890, 24990), (28000, 29700),
    (50000, 54000), (144000, 148000), (222000, 225000), (420000, 450000),
)
_EXTRA = (
    (135.7, 137.8), (472, 479), (1800, 2000), (3500, 4000), (7000, 7300), (10100, 10150),
    (14000, 14350), (18068, 18168), (21000, 21450), (24890, 24990), (28000, 29700),
    (50000, 54000), (144000, 148000), (222000, 225000), (420000, 450000),
)
_TECH = (
    (3525, 3600), (7025, 7125), (21025, 21200), (28000, 28500),
    (50000, 54000), (144000, 148000), (222000, 225000), (420000, 450000),
)
_NOVICE = ((3525, 3600), (7025, 7125), (21025, 21200), (28000, 28500), (222000, 225000))
# 60 m: Extra, Advanced and General only; CW on the channel centres, or anywhere in the 15 kHz.
_SIXTY_CENTRES_KHZ = (5332.0, 5348.0, 5373.0, 5405.0)
_SIXTY_BAND = (5351.5, 5366.5)

PRIVILEGES = {"extra": _EXTRA, "advanced": _ADVANCED, "general": _GENERAL,
              "technician": _TECH, "novice": _NOVICE}
SIXTY_M = {"extra", "advanced", "general"}


def privilege_refusal(hz, license_class="general"):
    """None when a CW carrier at hz is inside this class's privileges (EDGE_HZ
    in from either edge), else why not, in a sentence."""
    cls = license_class if license_class in PRIVILEGES else "general"
    if not isinstance(hz, (int, float)) or hz <= 0:
        return "the radio's frequency isn't known"
    khz = hz / 1000
    edge = EDGE_HZ / 1000
    if cls in SIXTY_M:
        if any(abs(khz - c) <= 0.05 for c in _SIXTY_CENTRES_KHZ):
            return None
        lo, hi = _SIXTY_BAND
        if lo + edge <= khz <= hi - edge:
            return None
    for lo, hi in PRIVILEGES[cls]:
        if lo + edge <= khz <= hi - edge:
            return None
    bands = list(PRIVILEGES[cls]) + ([_SIXTY_BAND] if cls in SIXTY_M else [])
    near = min(bands, key=lambda b: min(abs(khz - b[0]), abs(khz - b[1])))
    return (f"{khz:.3f} kHz is outside a {cls.title()} licensee's privileges for CW "
            f"(nearest: {near[0]:g}-{near[1]:g} kHz, keeping {EDGE_HZ} Hz in from the edges)")


def duration_s(text, wpm):
    """Seconds a message keys at wpm (PARIS timing, no Farnsworth)."""
    return cw_morse.units(text) * 1.2 / wpm
