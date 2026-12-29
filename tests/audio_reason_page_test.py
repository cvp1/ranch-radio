"""Why Listen or Mic is unavailable on the radio page (2026-12-12, UX build
PR 3), in headless Chromium against simulated IC-7300s.

The buttons were greyed with no word on why. A reason line beside them,
linked by aria-describedby, says what is known from the configuration:

  1. no audio on this station (server.py --no-audio): Listen and Mic are
     disabled, "Audio unavailable on this station" describes both
  2. receive only (--no-tx, with audio): Listen enabled with no reason;
     Mic disabled, described by "Receive only"
  3. audio and transmit allowed, a secure context (127.0.0.1): no reason
     line, nothing described, and no permission prompt at render (the page
     asked for no microphone)
  4. Listen on and nothing arriving: "No audio from the radio" describes
     Listen; gone when audio comes back, and when Listen is turned off

    python3 tests/audio_reason_page_test.py
"""
import os
import shutil
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import testkit  # noqa: E402
from cdp_browser import Browser  # noqa: E402

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = (os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
          or (MAC_CHROME if os.path.exists(MAC_CHROME) else None))
if not CHROME:
    raise SystemExit("no chromium found (set CHROME=)")
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"), flush=True)


# Every getUserMedia call, before the page's own scripts run.
WATCH = r"""(() => { window.__gum = 0; const md = navigator.mediaDevices;
  if (md && md.getUserMedia) { const o = md.getUserMedia.bind(md); md.getUserMedia = (c) => { window.__gum++; return o(c); }; } })();"""
STATE = """(() => {
  const why = (id) => { const b = document.getElementById(id), d = b.getAttribute('aria-describedby');
    const e = d && document.getElementById(d); return e && !e.hidden ? e.textContent : null; };
  const line = document.getElementById('audio-why');
  return {listen: [document.getElementById('btn-listen').disabled, why('btn-listen')],
          mic: [document.getElementById('btn-mic').disabled, why('btn-mic')],
          line: line && !line.hidden ? line.textContent : null};
})()"""


def radio(*flags):
    web, rig = testkit.free_port(), testkit.free_port()
    env = dict(os.environ)
    env.pop("CC_OBS_TOKENS_FILE", None)
    p = subprocess.Popen([sys.executable, "server.py", "--sim", "--rig", "ic7300", *flags, "--listen", str(web),
                          "--host", "127.0.0.1", "--rigctl-port", str(rig), "--rigctl-host", "127.0.0.1"],
                         cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", web), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    return p, web


procs = []
b = Browser(CHROME, testkit.free_port(), size="1500,1000")
try:
    b.call("Page.addScriptToEvaluateOnNewDocument", source=WATCH)
    for flags, want, name in (
            (["--no-audio"], {"listen": [True, "Audio unavailable on this station"],
                              "mic": [True, "Audio unavailable on this station"], "line": "Audio unavailable on this station"},
             "1. no audio"),
            (["--no-tx"], {"listen": [False, None], "mic": [True, "Receive only"], "line": "Receive only"}, "2. receive only"),
            ([], {"listen": [False, None], "mic": [False, None], "line": None}, "3. audio and transmit")):
        p, web = radio(*flags)
        procs.append(p)
        b.goto(f"http://127.0.0.1:{web}/")
        b.wait("document.querySelector('#conn b')?.textContent === 'Connected'")
        b.wait("typeof CFG === 'object' && 'audio' in CFG")
        check(f"{name}: Listen, Mic and the reason line", b.js(STATE), want)
        check(f"{name}: no microphone asked for at render", b.js("window.__gum"), 0)
    LISTEN = f"({STATE}).listen[1]"
    b.js("audio.SILENT_MS = 600; document.getElementById('btn-listen').click()")
    check("4. Listen on, audio arriving", b.wait("audio.level > 0 && 'yes'", 10), "yes")
    b.js("new Promise((r) => setTimeout(r, 2200))")
    check("4. no reason while audio arrives", b.js(LISTEN), None)
    MUTE = "audio.ws.onmessage = null"
    b.js(MUTE)
    check("4. nothing arrives: Listen says so", b.wait(LISTEN, 10), "No audio from the radio")
    b.js("audio.ws.close()")         # the page opens a new socket
    check("4. audio back: the reason goes", b.wait(f"{LISTEN} === null && 'gone'", 10), "gone")
    b.js(MUTE)
    b.wait(LISTEN, 10)
    b.js("document.getElementById('btn-listen').click()")
    check("4. Listen off: the reason goes", b.wait(f"{LISTEN} === null && 'gone'", 10), "gone")
finally:
    b.close()
    for p in procs:
        p.terminate()
        p.wait(10)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
