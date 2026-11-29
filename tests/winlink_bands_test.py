"""winlink.check_url's band gate: HF for every radio transport (ARDOP and VARA
HF: the General-class data sub-bands), VHF/UHF for packet only. Pure; no
servers. Run: python3 tests/winlink_bands_test.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from server import band_of  # noqa: E402
from winlink import check_url, without_freq  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))


def refused(url):
    return check_url(url, band_of) is not None


check("ARDOP on 80 m: allowed", refused("ardop:///N0DAJ?freq=3588.5"), False)
check("ARDOP off-band (14.400 MHz): refused", refused("ardop:///N0DAJ?freq=14400"), True)
check("packet on 2 m (N7RCC-10, 145.010): allowed", refused("ax25:///N7RCC-10?freq=145010"), False)
check("packet on 2 m via agwpe: allowed", refused("ax25+agwpe:///K7RDG-10?freq=144930"), False)
check("packet on 70 cm (441.300): allowed", refused("ax25:///K7ARC-10?freq=441300"), False)
check("packet on 1.25 m (223.400): allowed", refused("ax25:///W7XXX-10?freq=223400"), False)
check("packet on HF 30 m (10.147): allowed", refused("ax25:///W7XXX-10?freq=10147"), False)
check("packet off-band (150.000, business): refused", refused("ax25:///W7XXX-10?freq=150000"), True)
check("packet off-band (462.5625, GMRS): refused", refused("ax25:///W7XXX-10?freq=462562.5"), True)
check("ARDOP on 2 m: refused (HF rigs only)", refused("ardop:///W7XXX?freq=145010"), True)
check("packet with no freq: allowed", refused("ax25:///N7RCC-10"), False)

# HF ARDOP / VARA HF: freq= is the dial, the signal is centred 1.5 kHz above it,
# and all of it (+-1.5 kHz) must sit in a data sub-band at General privileges.
check("VARA HF on 20 m data (14105 dial): allowed", refused("varahf:///N9ABC?freq=14105"), False)
check("VARA HF on 20 m phone (14200): refused", refused("varahf:///N9ABC?freq=14200"), True)
check("ARDOP on 40 m phone (7200): refused", refused("ardop:///N9ABC?freq=7200"), True)
check("ARDOP below General 80 m data (3523): refused", refused("ardop:///N9ABC?freq=3523"), True)
check("VARA HF 80 m, top edge 3597 (to 3600): allowed", refused("varahf:///N9ABC?freq=3597"), False)
check("VARA HF 80 m, over the edge 3598: refused", refused("varahf:///N9ABC?freq=3598"), True)
check("VARA HF 17 m 18106 (to 18109): allowed", refused("varahf:///N9ABC?freq=18106"), False)
check("VARA HF 17 m 18108 (into phone): refused", refused("varahf:///N9ABC?freq=18108"), True)
check("VARA HF 12 m 24928 (into phone): refused", refused("varahf:///N9ABC?freq=24928"), True)
check("ARDOP on 60 m (channelised): refused", refused("ardop:///N9ABC?freq=5357"), True)
check("ARDOP on 30 m (10145): allowed", refused("ardop:///N9ABC?freq=10145"), False)
check("VARA HF with no freq: allowed (Pat keeps the dial)", refused("varahf:///N9ABC"), False)

# By license class (97.301, 97.307(f)(9)): Extra opens the bottom 25 kHz of
# 80/40/20/15 m; Advanced is General's data; Technician/Novice HF data is 10 m.


def refused_as(url, cls):
    return check_url(url, band_of, cls) is not None


check("Extra: 20 m 14010 (bottom 25 kHz): allowed", refused_as("varahf:///N9ABC?freq=14010", "extra"), False)
check("General: 20 m 14010: refused", refused_as("varahf:///N9ABC?freq=14010", "general"), True)
check("Advanced: 20 m 14010: refused (General's data)", refused_as("varahf:///N9ABC?freq=14010", "advanced"), True)
check("Extra: 80 m 3510: allowed", refused_as("ardop:///N9ABC?freq=3510", "extra"), False)
check("Extra: 40 m 7005: allowed", refused_as("ardop:///N9ABC?freq=7005", "extra"), False)
check("Extra: 15 m 21010: allowed", refused_as("varahf:///N9ABC?freq=21010", "extra"), False)
check("Extra: 20 m phone (14200): still refused", refused_as("varahf:///N9ABC?freq=14200", "extra"), True)
check("Extra: 60 m: still refused", refused_as("ardop:///N9ABC?freq=5357", "extra"), True)
check("Technician: 20 m 14105: refused", refused_as("varahf:///N9ABC?freq=14105", "technician"), True)
check("Technician: 10 m 28105: allowed", refused_as("varahf:///N9ABC?freq=28105", "technician"), False)
check("Novice: 40 m 7101: refused", refused_as("ardop:///N9ABC?freq=7101", "novice"), True)
check("unknown class string: General", refused_as("varahf:///N9ABC?freq=14010", "wizard"), True)
check("the refusal names the class",
      "at Technician privileges" in (check_url("varahf:///N9ABC?freq=14105", band_of, "technician") or ""), True)
check("packet is not class-checked here", refused_as("ax25:///W7XXX-10?freq=10147", "technician"), False)
check("the refusal names the sub-band rule",
      "data sub-bands" in (check_url("varahf:///N9ABC?freq=14200", band_of) or ""), True)

check("without_freq: drops freq only",
      without_freq("ardop:///N0DAJ?bw=2000MAX&freq=3588.5"), "ardop:///N0DAJ?bw=2000MAX")
check("without_freq: none to drop", without_freq("ax25:///N7RCC-10"), "ax25:///N7RCC-10")

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
