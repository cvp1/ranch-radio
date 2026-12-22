"""The CW skimmer (cw_skimmer.py) and its Morse table (cw_morse.py) against
signals keyed independently (tests/cw_synth.py). Offline; numpy.

Limits are about twice the worst case measured over the seeds used here
(2026-11-29), so a regression trips them and noise does not.

  Reading
  - one clean signal at 12, 20, 30 and 45 WPM: every character, word
    spaces included, from the first letter of the CQ; speed within 5 %
  - Farnsworth code (25 WPM characters at 10 WPM): words stay whole
  - a hand-sent fist (10 % and 15 % timing error, heavy dahs) in noise; slow fading
    (15 dB); 40 Hz drift; hard keying (1 ms edges) at 35 WPM
  - noise: at 6 dB SNR (in 500 Hz) near perfect; at 3 dB still readable
  - an operator who speeds up from 18 to 32 WPM is followed
  - three signals at once, each on its own channel with its own text, its
    frequency within 10 Hz (click-to-tune zero-beats on it)
  - prosigns <AR> <SK> <KN> <AS> as prosigns, <BT> as '=', eight dits <HH>
  - the same text however the audio is chunked (bit for bit)
  Not reading
  - band noise alone, a steady carrier, voice (SSB phone), a tone keyed at
    random lengths, and digital silence after noise (our own TX mutes the
    receiver): no channel says anything; CW beside voice is read alone
  - a weaker copy of a CW signal keyed in step with it (key clicks, an
    image): the signal is read once, whole; the copy is not
  - FSK (RTTY 170 Hz shift, from its start or joined mid-stream, clean and
    at 10 dB): its mark and space are not read as two CW stations; text of
    E I S H 5 T and bullets (what FSK leaked live) is not shown, real CW
    text is; two CW stations 170 Hz apart are both still read, and so is a
    weak one beside a strong one whose key-downs duck it (receiver AGC)
  - a channel nothing has keyed on for idle_s is dropped ("gone")
  Table
  - cw_morse agrees with cw_id.MORSE wherever both have the character;
    tokens() names every character with no Morse; PARIS is 50 units with
    its word gap
  - bad options are refused, named

    python3 tests/cw_skimmer_test.py
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import numpy as np  # noqa: E402

import cw_id  # noqa: E402
import cw_morse  # noqa: E402
import cw_skimmer as K  # noqa: E402
import cw_synth as S  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f": got {got!r}, want {want!r}"))
    if not ok:
        fails += 1


def run(x, chunk=320, **kw):
    """Feed audio; (texts by channel id, events, skimmer)."""
    sk = K.Skimmer(**kw)
    texts, events = {}, []
    p = S.pcm(x)
    for i in range(0, len(p), chunk):
        for e in sk.feed(p[i:i + chunk]):
            events.append(e)
            if e["event"] == "text":
                texts[e["id"]] = texts.get(e["id"], "") + e["text"]
    return texts, events, sk


def best(texts, want):
    return min((S.cer(t, want) for t in texts.values()), default=1.0)


def worst_over_seeds(make, want, seeds=(1, 2, 3, 4)):
    return max(best(run(make(s))[0], want) for s in seeds)


# The cases are independent and all CPU, so they run as PARTS processes, each
# with a share of them (2026-12-22: one after another they took 231 s on CI,
# the longest run of the suite). PART=2 runs one share alone.
PARTS = 4
if "PART" not in os.environ:
    kids = [subprocess.Popen([sys.executable, os.path.abspath(__file__)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env={**os.environ, "PART": str(i), "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"})
            for i in range(1, PARTS + 1)]
    bad = 0
    for i, k in enumerate(kids, 1):
        out = k.communicate()[0]
        print(f"# part {i} of {PARTS}\n{out}")
        bad += k.returncode != 0 or "PASS " not in out
    print(f"{'FAILED: ' + str(bad) + ' part(s)' if bad else 'all passed'}")
    sys.exit(1 if bad else 0)
PART = int(os.environ["PART"])

CQ = "CQ CQ DE N9ABC N9ABC K"
QSO = "N9ABC DE N0CALL GM OM UR RST 579 579 NAME BOB QTH AZ HW? <AR> N9ABC DE N0CALL <KN>"
A, B, C = "CQ CQ DE N9ABC N9ABC K", "TEST N0CALL N0CALL TEST", "VVV DE N9ABC BEACON"

# --- reading -----------------------------------------------------------------

if PART == 1:
    for wpm in (12, 20, 30, 45):
        texts, _ev, sk = run(S.audio(S.keying(CQ, wpm)))
        check(f"{wpm} WPM clean: one channel", len(texts), 1)
        got = next(iter(texts.values()), "")
        check(f"{wpm} WPM clean: every character from the first", got.strip(), CQ)
        ch = next(iter(sk.channels.values()), None)
        wpm_read = ch.wpm if ch else 0
        check(f"{wpm} WPM clean: speed within 5 % ({wpm_read})", abs(wpm_read / wpm - 1) <= 0.05, True)

    texts, _ev, _sk = run(S.audio(S.keying(CQ, 25, eff_wpm=10)))
    check("Farnsworth 25/10: words whole", " ".join(next(iter(texts.values()), "").split()), CQ)

    e = worst_over_seeds(lambda s: S.audio(S.keying(QSO, 18, jitter=0.10, dah=3.3, seed=s), snr_db=10, seed=s), QSO)
    check(f"hand-sent fist, 10 % timing, 10 dB: CER {e:.3f} <= 0.02", e <= 0.02, True)
    # 15 % is a sloppy fist: a dah now and then comes out under 2 dits (measured
    # worst 0.073 over 8 seeds, 2026-11-29: '9' read as <KN>).
    e = worst_over_seeds(lambda s: S.audio(S.keying(QSO, 18, jitter=0.15, dah=3.4, seed=s), snr_db=10, seed=s), QSO)
    check(f"hand-sent fist, 15 % timing, 10 dB: CER {e:.3f} <= 0.15", e <= 0.15, True)
if PART == 2:
    e = worst_over_seeds(lambda s: S.audio(S.keying(QSO, 22), snr_db=22, qsb_db=15, qsb_hz=0.1, seed=s), QSO)
    check(f"fading 15 dB over 10 s (22 dB at the peak): CER {e:.3f} <= 0.06", e <= 0.06, True)
    e = worst_over_seeds(lambda s: S.audio(S.keying(QSO, 22), snr_db=12, drift_hz=40, seed=s), QSO)
    check(f"40 Hz drift: CER {e:.3f} <= 0.03", e <= 0.03, True)
    e = worst_over_seeds(lambda s: S.audio(S.keying(QSO, 35), snr_db=12, edge_ms=1, seed=s), QSO)
    check(f"hard keying (1 ms edges) at 35 WPM: CER {e:.3f} <= 0.04", e <= 0.04, True)
    e = worst_over_seeds(lambda s: S.audio(S.keying(QSO, 25), snr_db=6, seed=s), QSO)
    check(f"6 dB SNR: CER {e:.3f} <= 0.03", e <= 0.03, True)
    e = worst_over_seeds(lambda s: S.audio(S.keying(QSO, 25), snr_db=3, seed=s), QSO)
    check(f"3 dB SNR: still readable, CER {e:.3f} <= 0.35", e <= 0.35, True)

if PART == 3:
    slow, fast = "CQ CQ DE N9ABC N9ABC K", "N9ABC DE N0CALL GM OM UR 599 TU"
    x = np.concatenate([S.audio(S.keying(slow, 18), tail_s=0.5), S.audio(S.keying(fast, 32), lead_s=0.5)])
    texts, _ev, _sk = run(x)
    got = next(iter(texts.values()), "")
    check("18 then 32 WPM: the slow part", got.startswith(slow), True)
    check("18 then 32 WPM: the fast part followed", got.rstrip().endswith("N0CALL GM OM UR 599 TU"), True)

    x = S.mix(S.audio(S.keying(A, 25), amp=0.1, pitch=700, snr_db=8),
              S.audio(S.keying(B, 30), amp=0.1, pitch=1100, seed=2),
              S.audio(S.keying(C, 18), amp=0.1, pitch=450, seed=3))
    texts, _ev, sk = run(x)
    by_text = {" ".join(t.split()).rstrip(" E"): sk.channels.get(cid) for cid, t in texts.items()}
    for want, hz in ((A, 700), (B, 1100), (C, 450)):
        ch = by_text.get(want)
        check(f"three at once: {want!r} on its own channel", ch is not None, True)
        check(f"three at once: {want!r} at {hz} Hz within 10 Hz", ch is not None and abs(ch.hz - hz) <= 10, True)
    check("three at once: no other channel says anything", len(texts), 3)

    texts, _ev, _sk = run(S.audio(S.keying("N9ABC <AR> <SK> <KN> <AS> = <HH> TU", 20)))
    check("prosigns", " ".join(next(iter(texts.values()), "").split()), "N9ABC <AR> <SK> <KN> <AS> = <HH> TU")

    x = S.audio(S.keying(QSO, 22), snr_db=8)
    ref = run(x, 320)[0]
    check("chunking: 20 ms vs 333 ms", run(x, 5333)[0], ref)
    check("chunking: 20 ms vs 10 ms", run(x, 160)[0], ref)

    # --- not reading -------------------------------------------------------------

    rng = np.random.default_rng(7)
    texts, _ev, _sk = run(rng.standard_normal(16000 * 20) * 0.05)
    check("band noise alone: nothing read", texts, {})
    # Voice (SSB phone in the passband): its harmonics key on and off with the
    # syllables, but not at a dit's and a dah's lengths, and all in step
    # (2026-11-29, live on 40 m LSB: twelve channels of E T I junk before the gate).
    for seed in (1, 2, 3, 4):
        x = S.voice(30, f0=110 + 30 * seed, seed=seed) + rng.standard_normal(16000 * 30) * 0.01
        texts, _ev, _sk = run(x)
        check(f"voice (seed {seed}): nothing read", texts, {})
    for seed in (1, 2):
        texts, _ev, _sk = run(S.random_keying(30, seed=seed))
        check(f"a tone keyed at random lengths (seed {seed}): nothing read", texts, {})
    texts, _ev, _sk = run(S.mix(S.voice(30, seed=5), S.audio(S.keying(CQ, 24), amp=0.15, pitch=2400, snr_db=None, seed=6)))
    # Beside a strong voice in the same passband the CW waits for a decoder slot
    # (voice harmonics take them first and give them up as they fail the CW
    # tests), so its first characters can be clipped and a voice harmonic in its
    # bin can add a stray letter after it ends. Measured 2026-11-29 over seeds
    # 5..9: 0.05..0.41 CER, the call read every time; one seed in five also let
    # a voice channel through ("N AE IT N"). Rare on the air (CW is not sent
    # under loud phone); voice alone, above, stays silent.
    got = [" ".join(t.split()) for t in texts.values()]
    check("CW beside voice: the CW's call and DE read", any("DE N9ABC N9ABC K" in g for g in got), True)
    check(f"  within 50 % ({best(texts, CQ):.2f})", best(texts, CQ) <= 0.5, True)
    x = np.zeros(16000 * 15)
    x[16000:16000 * 14] = 0.3 * np.sin(2 * np.pi * 1000 * np.arange(16000 * 13) / 16000)
    texts, _ev, _sk = run(x + rng.standard_normal(len(x)) * 0.01)
    check("a steady carrier: nothing read", texts, {})
    x = np.concatenate([rng.standard_normal(16000 * 6) * 0.05, np.zeros(16000 * 6)])
    texts, ev, _sk = run(x)
    check("noise then digital silence (our TX): nothing read, no channel",
          (texts, [e for e in ev if e["event"] == "new"]), ({}, []))

if PART == 4:
    # A ghost: a weaker copy of one CW signal keyed in step with it (its clicks,
    # an image) 180 Hz off. Live 2026-11-29 on 7.057 in a contest: one CQ on
    # three cards. In step like voice harmonics, but both keyed at CW's lengths:
    # only the copy goes dark (before, a copy within 20 dB hid the CQ as well).
    CONTEST = "CQ TEST K7GM K7GM CQ TEST K7GM TEST ED7W 5NN 5 TU K7GM TEST"
    for seed in (1, 2):
        k = S.keying(CONTEST, 29, seed=seed)
        texts, _ev, _sk = run(S.mix(S.audio(k, pitch=930, amp=0.2, snr_db=18, seed=seed),
                                    S.audio(k, pitch=1110, amp=0.2 * 10 ** (-12 / 20), seed=seed + 50)))
        got = [" ".join(t.split()) for t in texts.values()]
        check(f"a CW signal with a copy 180 Hz off, 12 dB down (seed {seed}): read once, whole",
              (len(got), any(CONTEST in g for g in got)), (1, True))
    for seed in (1, 2, 3):
        k = S.keying(CONTEST + " " + CONTEST, 29, jitter=0.05, seed=seed)
        texts, _ev, _sk = run(S.mix(S.audio(k, pitch=930, amp=0.2, snr_db=8, seed=seed),
                                    S.audio(k, pitch=750, amp=0.1, seed=seed + 50),
                                    S.audio(k, pitch=1110, amp=0.06, seed=seed + 60)))
        check(f"noisy copies on both sides, 8 dB SNR (seed {seed}): the signal is read ({best(texts, CONTEST + ' ' + CONTEST):.2f})",
              best(texts, CONTEST + " " + CONTEST) <= 0.15, True)

    # FSK: one carrier on two tones, keyed in opposite step (2026-11-29, live on
    # 14.105 MHz: two "32 WPM" channels 150 Hz apart reading E EEE EEEE I EI).
    for seed in range(1, 5):
        for lead in (0.0, 0.5):
            for snr in (None, 10):
                texts, _ev, _sk = run(S.fsk(20, seed=seed, snr_db=snr, lead_s=lead))
                check(f"RTTY (seed {seed}, {'joined mid-stream' if not lead else 'from its start'},"
                      f" {'clean' if snr is None else f'{snr} dB'}): nothing read", texts, {})
    ch = K.Channel(1, 10, 650.0, 1.0, 0.1, 0)
    for junk in ("E EEE EEEE I EI", "EE IE SE HI HS", "•••• T •E E• 5• •IEE"):
        ch.text = junk
        check(f"no Morse in it, not shown: {junk!r}", ch.junk(), True)
    for real in (CQ, QSO, B, C, "TEST DE K7XYZ K7XYZ", "5NN TU", "R R TU 73 SK E E"):
        ch.text = real
        check(f"real CW text is shown: {real!r}", ch.junk(), False)
    ch.text = "TEST"
    check("too little text to judge: shown", ch.junk(), False)
    two = (CQ, "N9ABC DE K7XYZ K7XYZ UR 599 599 TU")
    for seed in (1, 2):
        x = S.mix(S.audio(S.keying(two[0], 22, seed=seed), pitch=650, amp=0.1, snr_db=10, seed=seed),
                  S.audio(S.keying(two[1], 25, seed=seed + 9), pitch=480, amp=0.1, seed=seed + 9))
        texts, _ev, _sk = run(x)
        got = [" ".join(t.split()) for t in texts.values()]
        # Whole text, not CER: once the shorter one ends, its channel can pick up
        # a stray character from its neighbour ("K •9"), with or without the FSK
        # check (measured 2026-11-29); that is not this check's business.
        for want in (two[0], "N9ABC DE K7XYZ K7XYZ UR 599 599"):
            check(f"two CW stations 170 Hz apart (seed {seed}): {want!r} read", any(want in g for g in got), True)
    # AGC: a strong signal's key-downs pull the receiver's gain down, so a weak
    # neighbour's level falls as the strong one's rises: in opposite step, like
    # FSK, but far apart in level, which mark and space never are. Two channels
    # with power in exact opposite step, 187 Hz apart: paired level with level,
    # left alone 20 dB apart. (Audio with a simulated AGC was tried 2026-11-29:
    # ducking the waveform at keying speed wrecks the weak signal for any
    # decoder, FSK check or not, so it tests nothing here.)
    for db, want in ((0, True), (20, False)):
        sk = K.Skimmer()
        keyed = (np.arange(K.HISTORY) // 10) % 2 == 0
        spec = np.full((K.HISTORY, K.NFFT // 2 + 1), 1e-6, dtype=np.float32)
        spec[:, 9:12] += np.where(keyed, 1.0, 0.0)[:, None]
        spec[:, 12:15] += np.where(keyed, 0.0, 10 ** (-db / 10))[:, None]
        a, b = K.Channel(1, 10, 625.0, 1.0, 0.01, 0), K.Channel(2, 13, 812.5, 10 ** (-db / 20), 0.01, 0)
        sk.channels = {1: a, 2: b}
        sk.frame = K.HISTORY
        sk._fsk(spec)
        check(f"opposite-step power {db} dB apart: {'one FSK signal' if want else 'two signals (AGC)'}",
              (a.sync_until >= sk.frame, b.sync_until >= sk.frame), (want, want))

    texts, ev, sk = run(np.concatenate([S.audio(S.keying(CQ, 25), tail_s=0.2), np.zeros(16000 * 5)]), idle_s=3)
    check("idle: the channel is dropped", ([e["event"] for e in ev if e["event"] in ("new", "gone")], sk.channels),
          (["new", "gone"], {}))

    # --- the table ---------------------------------------------------------------

    check("cw_morse agrees with cw_id.MORSE", {c: cw_morse.CHARS[c] for c in cw_id.MORSE}, cw_id.MORSE)
    check("every character decodes to itself", all(cw_morse.decode(v) in (c, f"<{n}>")
                                                   for c, v in cw_morse.CHARS.items()
                                                   for n in [next((k for k, p in cw_morse.PROSIGNS.items() if p == v), c)]),
          True)
    check("PARIS: 50 units with its word gap", cw_morse.units("PARIS") + 7, 50)
    check("units: a word gap is 7", cw_morse.units("E E"), 1 + 7 + 1)
    check("tokens: prosigns and spaces", cw_morse.tokens("cq  de <ar> k "), ["C", "Q", " ", "D", "E", " ", "<AR>", " ", "K"])
    try:
        cw_morse.tokens("N9ABC # ~ <XX>")
        check("tokens: a character with no Morse is refused", False, True)
    except ValueError as err:
        check("tokens: every character with no Morse named", str(err), "no Morse for '#<>~'")
    check("an unknown sound shows as a bullet", cw_morse.decode("..--.-."), cw_morse.UNKNOWN)

    for kw, word in (({"rate": 8000}, "rate"), ({"max_channels": 0}, "max_channels"), ({"lo_hz": 900, "hi_hz": 800}, "lo_hz")):
        try:
            K.Skimmer(**kw)
            check(f"refused: {kw}", False, True)
        except ValueError as err:
            check(f"refused, named: {kw}", word in str(err), True)

    sk = K.Skimmer()
    ch = K.Channel(1, 11, 700.0, 1.0, 0.1, 0)
    ch._emit(["E"] * (K.TEXT_MAX + 50))
    check("text kept per channel is bounded", len(ch.text), K.TEXT_MAX)

print(f"\n{'FAILED: ' + str(fails) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
