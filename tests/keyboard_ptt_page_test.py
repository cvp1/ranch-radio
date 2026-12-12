"""Space on a focused control is that control, not PTT (headless Chromium).

The radio page's keyboard PTT (Space) and its tuning keys (L, the arrows,
[ ]) belonged to the whole window except text fields, so Space on a focused
STOP TX button called pttDown() and, armed, keyed the radio (2026-12-12 UX
review). This covers, against a simulated IC-7300 with the page armed:

  1. Space with nothing focused (the body) keys: one `set tx true`, and the
     key-up releases it (`set tx false`).
  2. Space on the focused lock toggles the lock, and on the focused Listen
     button starts listening: zero `set tx true` from either.
  3. An arrow and L on the focused lock: no tune, no lock toggle from the
     window handler.
  5. The PTT button is the one control whose own key is PTT: Space on it
     focused keys, and the key-up releases.
  6. A real mouse click on the lock leaves it focused; Space then is PTT
     (a key, then a release) and the lock is not toggled a second time. So
     Space after clicking TUNE or ARM stays PTT, as before 2026-12-12,
     instead of tuning or disarming again. Once focus leaves and the lock is
     focused again without a pointer, Space is the lock's again.
  4. Space on the focused STOP TX: exactly one `tx_stop`, zero `set tx true`;
     the server latches it (the banner shows).

Real key events through CDP (Input.dispatchKeyEvent), and every message the
page sends recorded before the page's own scripts run.

    python3 tests/keyboard_ptt_page_test.py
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


RECORDER = r"""(() => {
  window.__sent = [];
  const o = WebSocket.prototype.send;
  WebSocket.prototype.send = function (d) {
    try { const m = JSON.parse(d); if (m.t !== "ping") window.__sent.push(m); } catch {}
    return o.call(this, d);
  };
})();"""
KEYS = {"Space": (" ", "Space", 32, " "), "ArrowUp": ("ArrowUp", "ArrowUp", 38, ""),
        "l": ("l", "KeyL", 76, "l"), "]": ("]", "BracketRight", 221, "]")}
TEXT = "(s) => (document.querySelector(s)?.textContent || '')"
VISIBLE = "(s) => { const e = document.querySelector(s); return !!e && !e.closest('[hidden]') && e.offsetParent !== null; }"


def key(name, phase):
    k, code, vk, text = KEYS[name]
    ev = {"type": phase, "key": k, "code": code, "windowsVirtualKeyCode": vk}
    if phase == "keyDown" and text:
        ev["text"] = text
    if phase == "keyDown" and not text:
        ev["type"] = "rawKeyDown"
    b.call("Input.dispatchKeyEvent", **ev)


def press(name):
    key(name, "keyDown")
    key(name, "keyUp")


def sent(since=0):
    return b.js(f"window.__sent.slice({since})")


def txs(msgs):
    return [m.get("v") for m in msgs if m.get("t") == "set" and m.get("k") == "tx"]


def focus(sel):
    b.js(f"document.querySelector({sel!r}).focus()")
    return b.js(f"document.activeElement === document.querySelector({sel!r})")


web, rig = testkit.free_port(), testkit.free_port()
env = dict(os.environ)
env.pop("CC_OBS_TOKENS_FILE", None)
p = subprocess.Popen([sys.executable, "server.py", "--sim", "--rig", "ic7300",
                      "--listen", str(web), "--host", "127.0.0.1",
                      "--rigctl-port", str(rig), "--rigctl-host", "127.0.0.1"],
                     cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
for _ in range(100):
    try:
        socket.create_connection(("127.0.0.1", web), timeout=0.2).close()
        break
    except OSError:
        time.sleep(0.1)
b = Browser(CHROME, testkit.free_port(), size="1500,1000")
try:
    b.call("Page.addScriptToEvaluateOnNewDocument", source=RECORDER)
    b.goto(f"http://127.0.0.1:{web}/")
    b.wait(f"({TEXT})('#conn b') === 'Connected'")
    b.wait("!document.querySelector('#btn-arm').disabled")
    b.js("document.querySelector('#btn-arm').click()")
    check("armed", b.js("document.querySelector('#btn-arm').getAttribute('aria-checked')"), "true")

    # 1. Space on the body keys and the key-up releases.
    b.js("document.activeElement && document.activeElement.blur()")
    n = len(sent())
    key("Space", "keyDown")
    b.wait("window.__sent.some((m) => m.t === 'set' && m.k === 'tx' && m.v === true)", 5)
    key("Space", "keyUp")
    b.wait("window.__sent.some((m) => m.t === 'set' && m.k === 'tx' && m.v === false)", 5)
    check("1. Space on the body: one key, then a release", txs(sent(n))[:1] + txs(sent(n))[-1:], [True, False])

    # 2. Space on the focused lock toggles it; no PTT.
    check("2. lock takes focus", focus("#btn-lock"), True)
    before = b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')")
    n = len(sent())
    press("Space")
    b.wait(f"document.querySelector('#btn-lock').getAttribute('aria-checked') !== {before!r}", 3)
    check("2. Space on the lock toggles it",
          b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')") != before, True)
    time.sleep(0.4)                     # a stray keyed message would arrive in this window
    check("2. Space on the lock: no set tx", txs(sent(n)), [])

    # 3. An arrow, ] and L on the focused lock: nothing from the window handler.
    lock_now = b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')")
    n = len(sent())
    for k in ("ArrowUp", "]", "l"):
        press(k)
    time.sleep(0.4)
    check("3. arrow / ] / L on the focused lock send nothing", sent(n), [])
    check("3. L on the focused lock leaves the lock alone",
          b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')"), lock_now)

    # 2b. Space on the focused Listen button is Listen.
    check("2b. Listen takes focus", focus("#btn-listen"), True)
    n = len(sent())
    press("Space")
    time.sleep(0.6)
    check("2b. Space on Listen: no set tx", txs(sent(n)), [])
    b.wait("document.querySelector('#btn-listen span').textContent === 'Listening'", 5)
    check("2b. Space on Listen starts listening", b.js("document.querySelector('#btn-listen span').textContent"), "Listening")

    # 5. The PTT button's own key is PTT: Space on the focused button keys and releases.
    check("5. PTT takes focus", focus("#ptt"), True)
    n = len(sent())
    key("Space", "keyDown")
    b.wait("window.__sent.slice(%d).some((m) => m.t === 'set' && m.k === 'tx' && m.v === true)" % n, 5)
    key("Space", "keyUp")
    b.wait("window.__sent.slice(%d).some((m) => m.t === 'set' && m.k === 'tx' && m.v === false)" % n, 5)
    check("5. Space on the focused PTT: a key, then a release", txs(sent(n))[:1] + txs(sent(n))[-1:], [True, False])

    # 6. A mouse click leaves a button focused; Space after it is still PTT.
    b.js("document.querySelector('#btn-lock').scrollIntoView({block: 'center'})")   # PTT's focus scrolled it away
    x, y = b.js("(() => { const r = document.querySelector('#btn-lock').getBoundingClientRect(); "
                "return [r.x + r.width / 2, r.y + r.height / 2]; })()")
    before = b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')")
    for t in ("mousePressed", "mouseReleased"):
        b.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
    b.wait(f"document.querySelector('#btn-lock').getAttribute('aria-checked') !== {before!r}", 3)
    after_click = b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')")
    check("6. the click toggled the lock", after_click != before, True)
    check("6. the clicked lock has focus", b.js("document.activeElement === document.querySelector('#btn-lock')"), True)
    n = len(sent())
    key("Space", "keyDown")
    b.wait("window.__sent.slice(%d).some((m) => m.t === 'set' && m.k === 'tx' && m.v === true)" % n, 5)
    key("Space", "keyUp")
    b.wait("window.__sent.slice(%d).some((m) => m.t === 'set' && m.k === 'tx' && m.v === false)" % n, 5)
    check("6. Space after a mouse click: a key, then a release", txs(sent(n))[:1] + txs(sent(n))[-1:], [True, False])
    check("6. Space after a mouse click leaves the lock as the click set it",
          b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')"), after_click)

    # 6b. Focus leaves the clicked lock and comes back without a pointer: Space is the lock's again.
    check("6b. Listen takes focus from the lock", focus("#btn-listen"), True)
    check("6b. the lock takes focus again", focus("#btn-lock"), True)
    n = len(sent())
    press("Space")
    b.wait(f"document.querySelector('#btn-lock').getAttribute('aria-checked') !== {after_click!r}", 3)
    check("6b. Space on the refocused lock toggles it",
          b.js("document.querySelector('#btn-lock').getAttribute('aria-checked')") != after_click, True)
    time.sleep(0.4)
    check("6b. Space on the refocused lock: no set tx", txs(sent(n)), [])

    # 4. Space on the focused STOP TX is STOP TX.
    check("4. STOP TX takes focus", focus("#tx-stop"), True)
    n = len(sent())
    press("Space")
    b.wait(f"({VISIBLE})('#tx-stop-banner')", 5)
    time.sleep(0.3)
    msgs = sent(n)
    check("4. Space on STOP TX: exactly one tx_stop", sum(m.get("t") == "tx_stop" for m in msgs), 1)
    check("4. Space on STOP TX: no set tx true", [v for v in txs(msgs) if v], [])
    check("4. latched by the server", b.js(f"({TEXT})('#tx-stop')"), "TX STOPPED · IC-7300 (simulator)")
finally:
    b.close()
    p.terminate()
    out = p.communicate(timeout=10)[0]
check("no server traceback", "Traceback" in out, False)

print("\nPASS" if not fails else f"\n{fails} FAILED")
sys.exit(1 if fails else 0)
