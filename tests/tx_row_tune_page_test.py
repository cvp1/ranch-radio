"""TUNE sits beside the arm switch, on screen in every layout (headless Chromium).

TUNE was in the Levels toggle row; the station's Operate pane hides that row
until TX is armed, so a narrow pane showed no TUNE at all (operator report,
2026-12-15). It now sits in the TX panel's arm row, which every layout shows.
Against a simulated IC-7300:

  T1. the radio page: TUNE is in the arm row and visible; disabled while
      disarmed, and a click then sends no tune (the gate is unchanged)
  T2. the Operate pane layout (html.pane, Controls closed), disarmed: TUNE
      still visible (the Levels row is hidden, the control that it moved)
  T3. armed: TUNE enabled; a click sends exactly one `set tuner 2`

    python3 tests/tx_row_tune_page_test.py [screenshot-dir]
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
SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"\n     got:  {got!r}\n     want: {want!r}"), flush=True)


RECORDER = r"""(() => {
  window.__sent = [];
  const o = WebSocket.prototype.send;
  WebSocket.prototype.send = function (d) {
    try { const m = JSON.parse(d); if (m.t !== "ping") window.__sent.push(m); } catch {}
    return o.call(this, d);
  };
})();"""
VISIBLE = "(s) => { const e = document.querySelector(s); return !!e && !e.closest('[hidden]') && e.offsetParent !== null; }"
TUNES = "window.__sent.filter((m) => m.t === 'set' && m.k === 'tuner' && m.v === 2).length"


def shot(name):
    if SHOTS:
        b.screenshot(os.path.join(SHOTS, f"tx-row-tune-{name}.png"))


web, rig = testkit.free_port(), testkit.free_port()
env = dict(os.environ)
env.pop("CC_OBS_TOKENS_FILE", None)
p = subprocess.Popen([sys.executable, "server.py", "--sim", "--rig", "ic7300",
                      "--listen", str(web), "--host", "127.0.0.1",
                      "--rigctl-port", str(rig), "--rigctl-host", "127.0.0.1"],
                     cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
for _ in range(600):
    try:
        socket.create_connection(("127.0.0.1", web), timeout=0.2).close()
        break
    except OSError:
        time.sleep(0.1)
b = Browser(CHROME, testkit.free_port(), size="1500,1000")
try:
    b.call("Page.addScriptToEvaluateOnNewDocument", source=RECORDER)
    b.goto(f"http://127.0.0.1:{web}/")
    b.wait("document.querySelector('#conn b')?.textContent === 'Connected'")
    b.wait("!document.querySelector('#btn-arm').disabled")

    # T1. In the arm row, visible, disabled while disarmed; a click sends nothing.
    check("T1. TUNE is in the arm row", b.js("!!document.querySelector('.arm-row #t-tune')"), True)
    check("T1. TUNE is visible", b.js(f"({VISIBLE})('#t-tune')"), True)
    check("T1. disabled while disarmed", b.js("document.querySelector('#t-tune').disabled"), True)
    b.js("document.querySelector('#t-tune').click()")
    time.sleep(0.4)
    check("T1. a click while disarmed sends no tune", b.js(TUNES), 0)
    shot("radio-page")

    # T2. The Operate pane, Controls closed, disarmed: Levels hidden, TUNE shown.
    b.js("document.documentElement.classList.add('pane')")
    time.sleep(0.2)
    check("T2. pane: the Levels row is hidden (the control)", b.js(f"({VISIBLE})('#t-tuner')"), False)
    check("T2. pane: TUNE is still visible", b.js(f"({VISIBLE})('#t-tune')"), True)
    shot("pane")

    # T3. Armed: enabled, one click is one tune.
    b.js("document.querySelector('#btn-arm').click()")
    b.wait("!document.querySelector('#t-tune').disabled", 5)
    check("T3. armed: TUNE enabled", b.js("document.querySelector('#t-tune').disabled"), False)
    b.js("document.querySelector('#t-tune').click()")
    b.wait(f"{TUNES} >= 1", 5)
    time.sleep(0.3)
    check("T3. one click: exactly one set tuner 2", b.js(TUNES), 1)
    shot("pane-armed")
finally:
    b.close()
    p.terminate()
    out = p.communicate(timeout=10)[0]
check("no server traceback", "Traceback" in out, False)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
