"""The Shack and a radio that isn't answering its server (2026-11-29), in
headless Chromium.

A radio server can be up while its radio is silent (switched off, the cable
out). What the server last had is then not what the radio is doing, and an
app on rigctl can still move that dial and key it. The Shack's card drew it
as live (a frequency, a full S-meter) and its on-air row could say ON AIR
for it, while the rig bar said "no answer".

Two simulated radios behind station.py; "not answering" is set at the
simulator's front panel (its connected flag), never by the page. Nothing
transmits: tx here is the simulator's state flag. Checks:
  1. answering: its card has the frequency, a meter and no tag; the on-air
     row says no HF radio is transmitting
  2. not answering: the card says "no answer", names the last dial as that,
     and draws no frequency, meter or scope; the on-air row says its state
     is not known, and why
  3. its server then says it is keyed (an app asked): the Shack does not say
     ON AIR for it, and its card is not the on-air one; the other radio,
     answering and keyed, is still ON AIR with Release TX
  4. switched off (it refuses everything; radio_off): the card's line
     and the rig bar say so, no meter; its own page "Radio off"
  5. answering again: the card is as it was

    python3 tests/shack_silent_radio_page_test.py [screenshot-dir]
"""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile

import aiohttp

os.environ["RANCH_RADIO_HOSTS"] = ""     # never this machine's own host files
os.environ["RANCH_RADIO_OFFLINE"] = "1"
os.environ.pop("CC_OBS_TOKENS_FILE", None)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from cdp_browser import Browser  # noqa: E402
import testkit  # noqa: E402

CHROME = (os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
          or next((p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                               "/Applications/Chromium.app/Contents/MacOS/Chromium") if os.path.exists(p)), None))
if not CHROME:
    raise SystemExit("no chromium found (set CHROME=)")
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
TMP = tempfile.mkdtemp(prefix="shack-silent-")

fp = testkit.free_port
WEB, SHARED, CDP = fp(), fp(), fp()
IC = {"web": fp(), "rigctl": fp(), "lane": fp()}
G90 = {"web": fp(), "rigctl": fp(), "lane": fp()}
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:70} got {got!r}" + ("" if ok else f" want {want!r}"), flush=True)


def _answers(port):
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
        return True
    except OSError:
        return False


def radio(rig, p):
    return subprocess.Popen(
        [sys.executable, "server.py", "--sim", "--rig", rig, "--host", "127.0.0.1",
         "--listen", str(p["web"]), "--rigctl-host", "127.0.0.1", "--rigctl-port", str(p["rigctl"]),
         "--winlink-rigctl-port", str(p["lane"]), "--addons-state", ""],
        cwd=ROOT, stdout=open(os.path.join(TMP, f"{rig}.log"), "w"), stderr=subprocess.STDOUT)


def stop(proc):
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()


def panel(port, d):
    """The simulator's front panel (server.py's sim_panel hook): a change made
    at the radio, past every app path."""
    async def go():
        async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{port}/ws") as ws:
            await ws.receive(timeout=5)
            await ws.send_str(json.dumps({"t": "sim_panel", "d": d}))
            await asyncio.sleep(0.2)
    asyncio.run(go())


cfg = {"name": "Test Station",
       "radios": [{"id": "ic7300", "name": "IC-7300", **IC}, {"id": "g90", "name": "G90", **G90}],
       "addons_state": os.path.join(TMP, "addons.json")}
cfg_path = os.path.join(TMP, "station.json")
with open(cfg_path, "w") as f:
    json.dump(cfg, f)

# A radio's card on the Shack, by its title.
CARD = ("((name) => { const c = [...document.querySelectorAll('#st-cards .mc-card')].find((e) => e.querySelector('.st-card-head b')?.textContent === name); "
        "if (!c) return null; return {cls: ['ok', 'warn', 'tx', 'off'].filter((k) => c.classList.contains(k)), tag: c.querySelector('.mc-tag')?.textContent || '', "
        "f: c.querySelector('.mc-f')?.textContent || '', meter: !!c.querySelector('.mc-meter'), scope: !!c.querySelector('.mc-scope-slot'), "
        "lines: [...c.querySelectorAll('.st-card-line')].map((e) => e.textContent)}; })")
AIR = "[...document.querySelectorAll('#mc-air .mc-air-row')].map((e) => e.textContent.replace(/\\s+/g, ' ').trim())"


def card(name, cond="true", timeout=10):
    b.wait(f"(() => {{ const c = {CARD}({json.dumps(name)}); return !!c && ({cond}); }})()", timeout)
    return b.js(f"{CARD}({json.dumps(name)})")


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"silent-{name}.png"))


ic = radio("ic7300", IC)
g90 = radio("g90", G90)
front = subprocess.Popen([sys.executable, "station.py", "--config", cfg_path, "--listen", str(WEB),
                          "--rigctl-port", str(SHARED)], cwd=ROOT,
                         stdout=open(os.path.join(TMP, "station.log"), "w"), stderr=subprocess.STDOUT)
b = Browser(CHROME, CDP, size="1500,1000")
try:
    for n, port in (("ic7300", IC["web"]), ("g90", G90["web"]), ("station", WEB)):
        assert testkit.wait_for(lambda: _answers(port), 60, 0.1), f"{n} did not start"
    b.call("Network.enable")
    b.call("Network.setBlockedURLs", urls=["https://*"])
    b.goto(f"http://127.0.0.1:{WEB}/#/home")
    assert b.wait("document.querySelectorAll('#st-cards .mc-card .mc-f').length === 2", 30), "the Shack never showed both radios"

    # 1. Answering.
    c = card("G90", "/^\\d+\\.\\d{3}\\.\\d{3}$/.test(c.f)")
    check("1. answering: the card has its frequency, a meter, a scope slot and no tag",
          (bool(c["f"]), c["meter"], c["scope"], c["tag"], c["cls"]), (True, True, True, "", ["ok"]))
    last = c["f"]
    check("  the on-air row: no HF radios transmitting", b.js(AIR), ["No HF radios transmitting"])

    # 2. Not answering.
    panel(G90["web"], {"connected": False})
    c = card("G90", "c.tag === 'no answer'")
    check("2. not answering: the card says so, with no frequency, meter or scope drawn as live",
          (c["tag"], c["cls"], c["f"], c["meter"], c["scope"]), ("no answer", ["warn"], "", False, False))
    check("  it names the last dial as that", c["lines"][:1], [f"The radio isn't answering its server · last dial {last}"])
    b.wait(f"{AIR}.some((t) => /Not known/.test(t))", 5)
    check("  the on-air row: not known for it, and why",
          b.js(AIR), ["Not known for G90 · the radio isn't answering"])
    check("  the other radio's card is untouched", (card("IC-7300")["cls"], bool(card("IC-7300")["f"])), (["ok"], True))
    shot("no-answer")

    # 3. Its server says it is keyed; the other radio really is.
    panel(G90["web"], {"tx": True})
    panel(IC["web"], {"tx": True})
    c7 = card("IC-7300", "c.cls.includes('tx')")
    air = b.js(AIR)
    check("3. keyed by its server's account while silent: no ON AIR for it, its card not the on-air one",
          ([t for t in air if "G90" in t], card("G90")["cls"], card("G90")["tag"]),
          (["Not known for G90 · the radio isn't answering"], ["warn"], "no answer"))
    check("  the radio that answers and is keyed is still ON AIR, with Release TX",
          (c7["cls"], c7["tag"], [t for t in air if t.startswith("ON AIR")][:1] != [],
           b.js("!!document.querySelector('#mc-air .mc-air-row button')")), (["tx"], "ON AIR", True, True))
    panel(IC["web"], {"tx": False})
    panel(G90["web"], {"tx": False})

    # 4. Switched off (2026-12-23): said as that, not as a fault.
    panel(G90["web"], {"radio_off": True, "smeter": 0})
    c = card("G90", "/switched off/.test(c.lines[0] || '')")
    check("4. switched off: a quiet card (no tag), no frequency, meter or scope", (c["tag"], c["cls"], c["f"], c["meter"], c["scope"]),
          ("", ["off"], "", False, False))
    check("  with the last dial", c["lines"][:1], [f"The radio is switched off · last dial {last}"])
    b.wait(f"{AIR}[0] === 'No HF radios transmitting'", 5)
    check("  the on-air row: it isn't transmitting", b.js(AIR), ["No HF radios transmitting"])
    check("  the rig bar says off", b.js("document.querySelector('#rig-bar .rb-rig[data-id=\"g90\"] .rb-f').textContent"), "off")
    shot("off")
    b.goto(f"http://127.0.0.1:{G90['web']}/")
    b.wait("document.querySelector('#conn b')?.textContent === 'Radio off'", 10)
    check("  its own page: Radio off, PTT dead, the scope says why",
          b.js("[document.querySelector('#conn b').textContent, document.querySelector('#ptt').disabled, document.querySelector('#scope-empty').textContent]"),
          ["Radio off", True, "The radio is off"])
    b.goto(f"http://127.0.0.1:{WEB}/#/home")

    # 5. Answering again.
    panel(G90["web"], {"connected": True, "radio_off": False})
    c = card("G90", "c.tag === '' && !!c.f")
    check("5. answering again: the card is as it was", (bool(c["f"]), c["meter"], c["tag"], c["cls"]), (True, True, "", ["ok"]))
    b.wait(f"{AIR}.length === 1 && {AIR}[0] === 'No HF radios transmitting'", 5)
    check("  and the on-air row", b.js(AIR), ["No HF radios transmitting"])
finally:
    b.close()
    stop(front)
    stop(ic)
    stop(g90)
    if fails:
        for n in ("ic7300", "g90", "station"):
            lp = os.path.join(TMP, f"{n}.log")
            if os.path.exists(lp):
                print(f"--- {n}.log\n" + open(lp).read()[-1200:])
    shutil.rmtree(TMP, ignore_errors=True)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
