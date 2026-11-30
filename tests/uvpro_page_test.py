"""The UV-PRO add-on on the page (headless Chromium), against tests/fake_uvpro_bridge.py.

Single-radio page: tab and view, status strip, CHIRP memory table and
editor (asks before on-air changes, sends only what changed), CSV export and
import preview, the Radio pane, settings and beacon forms, Switch off/on.
Station page: tab, the Shack card, own view; with "label", the radio's name
everywhere, its chip in the rig bar (channel, frequency, band, RSSI, ON AIR;
no STOP TX with no HF radio) and the card's frequency. Auto relay warning. Borrow mode:
"With packet" between borrows, editor on the last read, inexact channel locked.

    CHROME=/path/to/chromium python3 tests/uvpro_page_test.py
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from cdp_browser import Browser  # noqa: E402
from testkit import wait_for  # noqa: E402
import testkit  # noqa: E402

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CHROME = (os.environ.get("CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
          or (MAC_CHROME if os.path.exists(MAC_CHROME) else None))
WEB = testkit.free_port()
CDP = WEB + 1000
TMP = tempfile.mkdtemp(prefix="uvpropage-")
CMD_LOG = os.path.join(TMP, "commands.jsonl")
STATE = os.path.join(TMP, "addons.json")
fails = 0

ADDONS = {"uvpro": {"enabled": True, "address": "00:11:22:33:44:55", "python": sys.executable,
                    "bridge": os.path.join(ROOT, "tests", "fake_uvpro_bridge.py"), "calls": ["N9ABC", "N0CALL"]}}


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))


def wait_port(p):
    for _ in range(600):
        try:
            socket.create_connection(("127.0.0.1", WEB), timeout=0.2).close()
            return p
        except OSError:
            time.sleep(0.1)
    p.kill()
    print(p.stdout.read())
    raise SystemExit("server did not start")


def start_server(addons=ADDONS, **env_extra):
    path = os.path.join(TMP, "addons-cfg.json")
    with open(path, "w") as f:
        json.dump(addons, f)
    env = dict(os.environ, FAKE_UVPRO_LOG=CMD_LOG, **env_extra)
    return wait_port(subprocess.Popen(
        [sys.executable, "server.py", "--sim", "--no-audio", "--listen", str(WEB), "--rigctl-port", "0",
         "--addons", path, "--addons-state", STATE],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))


def start_station(addons=ADDONS, **env_extra):
    path = os.path.join(TMP, "station.json")
    with open(path, "w") as f:
        json.dump({"name": "test", "radios": [], "addons": addons, "addons_state": STATE}, f)
    env = dict(os.environ, FAKE_UVPRO_LOG=CMD_LOG, **env_extra)
    return wait_port(subprocess.Popen(
        [sys.executable, "station.py", "--config", path, "--listen", str(WEB),
         "--rigctl-host", "127.0.0.1", "--rigctl-port", str(WEB + 2000)],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True))


def stop(p):
    p.terminate()
    try:
        p.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()


def commands():
    try:
        with open(CMD_LOG) as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


if not CHROME:
    raise SystemExit("no chromium found (set CHROME=)")

TEXT = "(s) => (document.querySelector(s)?.textContent || '')"
VISIBLE = "(s) => { const e = document.querySelector(s); return !!e && !e.closest('[hidden]') && e.offsetParent !== null; }"
P = ".addon-uvpro"
FIELD = ("(sel, l) => [...document.querySelectorAll(sel + ' label')].find((x) => x.textContent.startsWith(l))")


b = Browser(CHROME, CDP)


def set_field(form, label, value, ev="input"):
    b.js(f"(() => {{ const i = ({FIELD})({json.dumps(form)}, {json.dumps(label)}).querySelector('input,select'); "
         f"if (i.type === 'checkbox') i.checked = {json.dumps(value)}; else i.value = {json.dumps(value)}; "
         f"i.dispatchEvent(new Event({json.dumps(ev)})); }})()")


def wait_cmd(n, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        c = commands()
        if len(c) > n:
            return c[-1]
        time.sleep(0.05)
    return None


try:
    server = start_server()
    try:
        b.goto(f"http://127.0.0.1:{WEB}/#/uvpro")
        b.wait("document.querySelector('#conn b')?.textContent === 'Connected'")
        check("tab bar has UV-PRO", bool(b.wait("[...document.querySelectorAll('#rr-nav .st-tab')]"
                                                ".some((t) => t.textContent.includes('UV-PRO'))")), True)
        check("view: the panel shows", bool(b.wait(f"({VISIBLE})('{P}')")), True)
        check("view: the radio's panels are hidden",
              b.js("[...document.querySelectorAll('main.grid > .panel:not(.addon)')].every((p) => p.offsetParent === null)"), True)
        check("strip: Connected", b.wait(f"({TEXT})('{P} .uv-conn') === 'Connected' && 'Connected'"), "Connected")
        check("strip: A channel", "2M CALL" in b.wait(f"({TEXT})('{P} .uv-items')"), True)
        check("strip: battery", "87%" in b.js(f"({TEXT})('{P} .uv-items')"), True)
        check("strip: no self-keying warning", b.js(f"!!document.querySelector('{P} .uv-selfkey')"), False)
        rows = f"[...document.querySelectorAll('{P} .uv-mem tbody tr[data-id]:not(.uv-vfo)')]"
        cols = f"[...document.querySelectorAll('{P} .uv-mem thead th')].map((t) => t.textContent)"
        check("table: CHIRP's columns", b.wait(cols),
              ["Loc", "Name", "Frequency", "Duplex", "Offset", "Tone Mode", "Tone / DTCS", "Mode", "Power", "Skip", "Tune"])
        check("table: four memories", b.wait(f"{rows}.length === 4 && {rows}.map((r) => r.children[1].firstChild.textContent.trim())"),
              ["2M CALL", "RPT", "APRS", "NOAA"])
        check("table: RPT as CHIRP shows it", b.js(f"[...{rows}[1].children].slice(0, 10).map((c) => c.textContent.trim())"),
              ["2", "RPT", "146.940000", "-", "0.600000", "Tone", "100.0", "FM", "High", ""])

        n = len(commands())
        b.js(f"{rows}[2].querySelector('button[data-ab=channel_a]').click()")
        c = wait_cmd(n)
        check("A button tunes A", c and (c["cmd"], c["values"]), ("settings", {"channel_a": 2}))

        b.js(f"{rows}[1].click()")
        check("editor opens on the row", b.wait(f"({VISIBLE})('{P} .uv-editor') && ({TEXT})('{P} .uv-ed-title')"),
              "Location 2: RPT")
        ED = f"{P} .uv-ed-form"
        LAB = (f"(l) => [...document.querySelectorAll('{ED} label')]"
               ".find((x) => x.firstChild.firstChild.textContent.trim() === l)")
        def ed_set(label, value, ev="change"):
            b.js(f"(() => {{ const i = ({LAB})({json.dumps(label)}).querySelector('input,select'); "
                 f"if (i.type === 'checkbox') i.checked = {json.dumps(value)}; else i.value = {json.dumps(value)}; "
                 f"i.dispatchEvent(new Event({json.dumps(ev)})); }})()")
        check("editor: Frequency, Duplex, Offset editable",
              b.js(f"['Frequency', 'Duplex', 'Offset'].map((l) => ({LAB})(l)?.querySelector('input,select')?.value)"),
              ["146.940000", "-", "0.600000"])
        check("editor: no frequency input anywhere", b.js(f"document.querySelectorAll('{ED} input[type=number]').length"), 0)
        check("editor: Tone Mode Tone shows Tone, not ToneSql/DTCS",
              b.js(f"['Tone', 'ToneSql', 'DTCS Code'].map((l) => !!({LAB})(l))"), [True, False, False])
        check("editor: Save disabled before an edit", b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').disabled"), True)
        ed_set("Name", "RPT2", "input")
        n = len(commands())
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        c = wait_cmd(n)
        check("plain edit: only the name went", c and (c["cmd"], c["id"], c["values"]), ("channel", 1, {"name": "RPT2"}))
        b.wait(f"!({LAB})('Name').classList.contains('dirty')")

        ed_set("Tone Mode", "TSQL")
        check("Tone Mode TSQL: ToneSql shown, Tone hidden", b.js(f"['Tone', 'ToneSql'].map((l) => !!({LAB})(l))"), [False, True])
        ed_set("ToneSql", "100.0")
        b.js("window.confirm = (q) => { window.asked = q; return true; }")
        b.js("window.asked = null")
        n = len(commands())
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        c = wait_cmd(n)
        check("Tone 100.0 -> TSQL 100.0 (TX tone unchanged): no question", b.js("window.asked"), None)
        check("  the radio gets the RX tone only", c and c["values"], {"rx_sub_audio": "100.0"})
        b.wait(f"!({LAB})('Tone Mode').classList.contains('dirty')")
        ed_set("ToneSql", "103.5")
        b.js("window.confirm = (q) => { window.asked = q; return false; }")
        n = len(commands())
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        time.sleep(0.5)
        check("TSQL 100.0 -> 103.5 (TX tone changes): asks; no: nothing sent", len(commands()), n)
        check("  the question shows the tones", "Tone: TSQL 100.0 → TSQL 103.5" in (b.js("window.asked") or ""), True)
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-revert').click()")

        b.js("window.confirm = () => false")
        b.wait(f"!({LAB})('Tone Mode').classList.contains('dirty')")
        ed_set("Power", "Low")
        n = len(commands())
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        time.sleep(0.5)
        check("power change, answer no: nothing sent", len(commands()), n)
        b.js("window.confirm = (q) => { window.asked = q; return true; }")
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        c = wait_cmd(n)
        check("power change, answer yes: sent", c and c["values"], {"power": "low"})
        check("  the question names the change", "Power: High → Low" in (b.js("window.asked") or ""), True)

        ed_set("Frequency", "147.000000", "input")
        b.js("window.confirm = (q) => { window.asked = q; return true; }")
        n = len(commands())
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        c = wait_cmd(n)
        check("frequency edit: asks, names the change", "Frequency: 146.940000 → 147.000000" in (b.js("window.asked") or ""), True)
        check("  the radio gets RX and TX (Duplex - kept)",
              c and {k: round(v, 6) for k, v in c["values"].items()}, {"rx_freq": 147.0, "tx_freq": 146.4})
        b.wait(f"!({LAB})('Frequency').classList.contains('dirty')")
        ed_set("Frequency", "146.94", "input")
        n = len(commands())
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        wait_cmd(n)
        ed_set("Frequency", "146.9.4", "input")
        check("frequency edit: not a number disables Save",
              b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').disabled"), True)
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-revert').click()")

        # CHIRP CSV export and import
        b.js(f"document.querySelector('{P} .uv-export').click()")
        exp = b.wait("window.lastExport")
        check("export: CHIRP CSV header", (exp or "").split("\n")[0][:40], "Location,Name,Frequency,Duplex,Offset,To")
        csv_text = (exp or "").replace("2,RPT2,", "2,RPT3,").replace("1,2M CALL,146.520000", "1,2M CALL,146.550000")
        n = len(commands())
        b.js("(() => { const i = document.querySelector('.addon-uvpro .uv-import-file'); const dt = new DataTransfer(); "
             f"dt.items.add(new File([{json.dumps(csv_text)}], 'radio.csv', {{ type: 'text/csv' }})); i.files = dt.files; "
             "i.dispatchEvent(new Event('change')); })()")
        check("import: preview shown", bool(b.wait(f"({VISIBLE})('{P} .uv-import')")), True)
        check("  summary", b.wait(f"({TEXT})('{P} .uv-import-sum').includes('to change') && ({TEXT})('{P} .uv-import-sum')"),
              "2 to change · 2 the same · 0 refused")
        check("  the moved frequency is an on-air change",
              "Frequency: 146.520000 → 146.550000" in b.js(f"[...document.querySelectorAll('{P} .uv-imp-change td')].map((t) => t.textContent).join(' ')"), True)
        time.sleep(0.3)
        check("  preview wrote nothing", len(commands()), n)
        b.js("window.confirm = (q) => { window.asked = q; return true; }")
        b.js(f"document.querySelector('{P} .uv-import-apply').click()")
        wait_for(lambda: len(commands()) >= n + 2, 5)
        check("import apply: asked, the two changes written",
              ("Frequency" in (b.js("window.asked") or ""), sorted((c["id"], sorted(c["values"])) for c in commands()[n:])),
              (True, [(0, ["rx_freq", "tx_freq"]), (1, ["name"])]))
        check("  preview closes", bool(b.wait(f"!({VISIBLE})('{P} .uv-import')")), True)

        b.js(f"document.querySelector('{P} .uv-panes .chip[data-v=settings]').click()")
        FM = f"{P} .uv-form-form"
        check("settings: squelch value", b.wait(f"({FIELD})('{FM}', 'Squelch')?.querySelector('input').value"), "3")
        set_field(FM, "Squelch", "12")
        check("settings: out of range disables Save",
              b.js(f"document.querySelector('{P} .uv-form-foot .uv-save').disabled"), True)
        check("  and says why", "0–9" in b.js(f"({TEXT})('{P} .uv-form-foot .wl-dim')"), True)
        b.js(f"document.querySelector('{P} .uv-form-foot .uv-revert').click()")

        b.js(f"document.querySelector('{P} .uv-panes .chip[data-v=beacon]').click()")
        check("beacon: callsign is a choice of the calls",
              b.wait(f"[...({FIELD})('{FM}', 'Callsign').querySelectorAll('option')].map((o) => o.value)"),
              ["N0CALL", "N9ABC"])

        # the Radio pane
        R = f"{P} .uv-radio"
        b.js(f"document.querySelector('{P} .uv-panes .chip[data-v=radio]').click()")
        check("radio: VFO A and B", b.wait(f"[...document.querySelectorAll('{R} .uv-vfo-row b')].map((x) => x.textContent)"),
              ["VFO A", "VFO B"])
        b.js("window.confirm = (q) => { window.asked = q; return true; }")
        n = len(commands())
        b.js(f"(() => {{ const i = document.querySelector('{R} .uv-vfo-row .uv-vfo-f'); i.value = '147.42'; "
             f"document.querySelector('{R} .uv-vfo-row .uv-vfo-tune').click(); }})()")
        c = wait_cmd(n)
        check("radio: VFO A tune asks, then goes to record 251",
              ("147.42" in (b.js("window.asked") or ""), c and c["id"], c and round(c["values"]["rx_freq"], 6)),
              (True, 251, 147.42))
        check("radio: volume slider at the radio's 8", b.wait(f"document.querySelector('{R} .uv-vol')?.value"), "8")
        n = len(commands())
        b.js(f"(() => {{ const v = document.querySelector('{R} .uv-vol'); v.value = '11'; v.dispatchEvent(new Event('change')); }})()")
        c = wait_cmd(n)
        check("radio: volume 11 sent", c and (c["cmd"], c["values"]), ("volume", {"level": 11}))
        check("radio: strip shows the volume", b.wait(f"({TEXT})('{P} .uv-items').includes('🔊 11') && 'yes'"), "yes")
        n = len(commands())
        b.js(f"(() => {{ const s = document.querySelector('{R} .uv-region'); s.value = '1'; "
             f"document.querySelector('{R} .uv-region-go').click(); }})()")
        c = wait_cmd(n)
        check("radio: region switch asks, then sent", ("TRAVEL" in (b.js("window.asked") or ""), c and c["values"]),
              (True, {"region": 1}))
        n = len(commands())
        b.js(f"document.querySelector('{R} .uv-fm-on').click()")
        c = wait_cmd(n)
        check("radio: FM on", c and (c["cmd"], c["values"]), ("fm", {"on": True}))
        check("radio: strip shows FM", b.wait(f"({TEXT})('{P} .uv-items').includes('FM 91.5') && 'yes'"), "yes")
        n = len(commands())
        b.js(f"(() => {{ document.querySelector('{R} .uv-path').value = 'wide2-1'; document.querySelector('{R} .uv-path-save').click(); }})()")
        c = wait_cmd(n)
        check("radio: APRS path asks, upper-cased", ("WIDE2-1" in (b.js("window.asked") or ""), c and c["values"]),
              (True, {"path": "WIDE2-1"}))
        b.js("window.confirm = () => false")
        n = len(commands())
        b.js(f"document.querySelector('{R} .uv-pwr').click()")
        time.sleep(0.5)
        check("radio: power off, answer no: nothing sent", len(commands()), n)

        b.js("window.confirm = () => true")
        b.js(f"document.querySelector('{P} .addon-power').click()")
        check("switched off: message shown", bool(b.wait(f"({VISIBLE})('{P} .addon-msg') && "
                                                         f"({TEXT})('{P} .addon-msg').includes('switched off')")), True)
        check("switched off: content hidden", b.js(f"({VISIBLE})('{P} .addon-body')"), False)
        check("switched off: tab dimmed", b.js("[...document.querySelectorAll('#rr-nav .st-tab')]"
                                                ".find((t) => t.textContent.includes('UV-PRO')).classList.contains('off')"), True)
        b.js(f"document.querySelector('{P} .addon-power').click()")
        check("switched on: connected again",
              b.wait(f"({VISIBLE})('{P} .addon-body') && ({TEXT})('{P} .uv-conn') === 'Connected' && 'yes'"), "yes")

        b.js("location.hash = '#/radio'")
        check("radio view hides the add-on", bool(b.wait(f"!({VISIBLE})('{P}')")), True)
    finally:
        stop(server)

    station = start_station()
    try:
        b.goto(f"http://127.0.0.1:{WEB}/")
        check("station: UV-PRO tab", bool(b.wait("[...document.querySelectorAll('#st-nav .st-tab')]"
                                                 ".some((t) => t.textContent.includes('UV-PRO'))")), True)
        check("station: the Shack card", bool(b.wait("[...document.querySelectorAll('#st-cards .st-card')]"
                                                     ".some((c) => c.textContent.includes('UV-PRO') && c.textContent.includes('87%'))")), True)
        b.js("location.hash = '#/uvpro'")
        check("station: the panel in its own view", bool(b.wait(f"({VISIBLE})('#view-addon-uvpro {P} .uv-mem')")), True)
        check("station: the panel spans the view", b.js(
            "(() => { const p = document.querySelector('#view-addon-uvpro .panel.addon'), g = p.parentElement;"
            " return p.getBoundingClientRect().width > 0.9 * (g.clientWidth - 44); })()"), True)
        check("station: channels listed",
              b.wait("document.querySelectorAll('#view-addon-uvpro .uv-mem tbody tr[data-id]:not(.uv-vfo)').length"), 4)
    finally:
        stop(station)

    # A UV-50PRO (2026-11-28): its own name, and a chip in the rig bar like
    # the HF radios', which shows only (no tuning, no focus, no STOP TX).
    tx_flag = os.path.join(TMP, "tx")
    station = start_station({"uvpro": {**ADDONS["uvpro"], "label": "UV-50PRO"}}, FAKE_UVPRO_TX=tx_flag)
    CHIP = "document.querySelector('#rig-bar .rb-aux[data-addon=\"uvpro\"]')"
    try:
        # The rig bar draws on animation frames, which a page the browser
        # counts as hidden never gets (it is, after the CSV download above).
        b.call("Page.bringToFront")
        b.goto(f"http://127.0.0.1:{WEB}/")
        check("label: the tab is named UV-50PRO", bool(b.wait("[...document.querySelectorAll('#st-nav .st-tab')]"
                                                             ".some((t) => t.textContent.includes('UV-50PRO'))")), True)
        check("rig bar: shown with no HF radio", b.wait(f"!document.querySelector('#rig-bar').hidden && !!{CHIP} && 'yes'"), "yes")
        check("rig bar: the chip's name", b.js(f"{CHIP}.querySelector('.rb-name b').textContent"), "UV-50PRO")
        check("rig bar: channel, frequency, mode, band", b.wait(
            f"(() => {{ const c = {CHIP}; const t = (s) => c.querySelector(s).textContent;"
            " return t('.rb-ch') === '2M CALL' && /^146\.520/.test(t('.rb-f')) && t('.rb-band') === '2 m'"
            " && [t('.rb-ch'), t('.rb-f'), t('.rb-mode'), t('.rb-band'), t('.rb-lvl')]; })()"),
            ["2M CALL", b.js(f"{CHIP}.querySelector('.rb-f').textContent"), "FM", "2 m", "RSSI 0"])
        check("rig bar: not the focus, no tuning, no STOP TX", b.js(
            f"[{CHIP}.classList.contains('focus'), !!{CHIP}.querySelector('button, input'),"
            " !!document.querySelector('#rig-bar .rb-stop')]"), [False, False, False])
        check("rig bar: the name opens the tab", b.js(f"{CHIP}.querySelector('a.rb-name').getAttribute('href')"), "#/uvpro")
        # The chip gives way when the bar is full (2026-11-30): a part that
        # does not fit is left out whole, the name stays, the chip stays one
        # row high. SEEN: is this part drawn inside the chip's box?
        SEEN = (f"((q) => {{ const c = {CHIP}.getBoundingClientRect(), e = {CHIP}.querySelector(q).getBoundingClientRect(); "
                "return e.width > 0 && e.top >= c.top && e.bottom <= c.bottom + 1 && e.right <= c.right + 1; })")
        PARTS = [".rb-name", ".rb-ch", ".rb-f", ".rb-mode", ".rb-band", ".rb-meter", ".rb-lvl"]
        check("rig bar: with room, every part of the chip shows", [b.js(f"{SEEN}('{q}')") for q in PARTS], [True] * 7)
        b.call("Emulation.setDeviceMetricsOverride", width=300, height=800, deviceScaleFactor=1, mobile=False)
        b.wait("innerWidth === 300")
        check("rig bar: with no room the level and meter are left out whole; the name, channel and frequency stay",
              b.wait(f"!{SEEN}('.rb-lvl') && [{', '.join(f'{SEEN}({q!r})' for q in PARTS)}]"),
              [True, True, True, True, True, False, False])     # at 300 px the mode and band still fit
        check("  the chip is still one row high, inside the bar",
              b.js(f"(() => {{ const c = {CHIP}.getBoundingClientRect(), r = document.querySelector('#rig-bar').getBoundingClientRect(); "
                   "return [Math.round(c.height), c.right <= r.right, document.documentElement.scrollWidth <= innerWidth]; })()"),
              [28, True, True])
        # As far as it goes: the room another entry leaves it while that radio
        # transmits can be little more than its name's width.
        b.js(f"{CHIP}.style.flex = '0 0 0'")
        check("  squeezed to its least, it is its name and nothing else, whole",
              b.wait(f"!{SEEN}('.rb-ch') && [{SEEN}('.rb-name'), {SEEN}('.rb-ch'), {SEEN}('.rb-f'), Math.round({CHIP}.getBoundingClientRect().height)]"),
              [True, False, False, 28])
        b.js(f"{CHIP}.style.flex = ''")
        check("Shack card: the frequency, big", bool(b.wait(
            "[...document.querySelectorAll('#st-cards .st-card')].some((c) => c.textContent.includes('UV-50PRO')"
            " && /^146\\.520/.test(c.querySelector('.mc-big .mc-f')?.textContent || '')"
            " && c.querySelector('.mc-meter span')?.textContent === 'RSSI 0')")), True)
        open(tx_flag, "w").close()
        b.js("document.querySelector('#view-addon-uvpro .uv-refresh').click()")
        check("transmitting: the chip says ON AIR", b.wait(
            f"{CHIP}.classList.contains('tx') && !{CHIP}.querySelector('.rb-air').hidden && "
            f"{CHIP}.querySelector('.rb-lvl').textContent"), "TX")
        check("transmitting: the Shack's on-air line names it", bool(b.wait(
            "document.querySelector('#mc-air')?.textContent.includes('UV-50PRO transmitting')")), True)
        check("transmitting, no room: ON AIR is beside the name, kept before the frequency",
              b.js(f"[{SEEN}('.rb-air'), {CHIP}.querySelector('.rb-air').getBoundingClientRect().left < "
                   f"{CHIP}.querySelector('.rb-ch').getBoundingClientRect().left || !{SEEN}('.rb-ch')]"), [True, True])
        b.js(f"{CHIP}.style.flex = '0 0 0'")
        check("  squeezed to its least while transmitting: the name and ON AIR both stay",
              b.wait(f"!{SEEN}('.rb-f') && [{SEEN}('.rb-name'), {SEEN}('.rb-air')]"), [True, True])
        b.js(f"{CHIP}.style.flex = ''")
        b.call("Emulation.clearDeviceMetricsOverride")
        b.wait("innerWidth > 300")
        check("rig bar: with room again, every part is back", b.wait(f"{SEEN}('.rb-lvl') && [{', '.join(f'{SEEN}({q!r})' for q in PARTS)}]"), [True] * 7)
        os.remove(tx_flag)
        b.js("document.querySelector('#view-addon-uvpro .uv-refresh').click()")
        check("back to receive", b.wait(f"!{CHIP}.classList.contains('tx') && {CHIP}.querySelector('.rb-air').hidden && 'yes'"), "yes")
    finally:
        stop(station)

    # auto relay on digipeats by itself and blocked every change (2026-10-17)
    server = start_server(FAKE_UVPRO_SETTINGS='{"auto_relay_en": true}')
    try:
        b.goto(f"http://127.0.0.1:{WEB}/#/uvpro")
        b.wait("document.querySelector('#conn b')?.textContent === 'Connected'")
        check("auto relay on: strip warns",
              b.wait(f"({TEXT})('{P} .uv-selfkey')"), "⚠ Auto relay on: transmits by itself")
    finally:
        stop(server)

    # borrow mode; nothing listens at "hub", so the add-on uses the radio without lending
    borrow = {"uvpro": {**ADDONS["uvpro"], "hub": f"http://127.0.0.1:{WEB + 3000}", "idle_s": 1}}
    server = start_server(borrow, FAKE_UVPRO_INEXACT="2")
    try:
        b.goto(f"http://127.0.0.1:{WEB}/#/uvpro")
        check("borrow: strip says With packet after the read",
              b.wait(f"({TEXT})('{P} .uv-conn') === 'With packet' && 'yes'"), "yes")
        check("borrow: when it was read", "read " in b.js(f"({TEXT})('{P} .uv-items')"), True)
        check("borrow: Read radio offered, Give back hidden",
              b.js(f"[({TEXT})('{P} .uv-refresh'), document.querySelector('{P} .uv-giveback').hidden]"), ["Read radio", True])
        rows = f"[...document.querySelectorAll('{P} .uv-mem tbody tr[data-id]:not(.uv-vfo)')]"
        check("borrow: inexact channel locked", b.js(f"{rows}.map((r) => !!r.querySelector('.uv-lock'))"),
              [False, False, True, False])
        NAME = f"[...document.querySelectorAll('{P} .uv-ed-form label')].find((x) => x.textContent.startsWith('Name')).querySelector('input')"
        b.js(f"{rows}[2].click()")
        check("borrow: locked channel's editor is disabled", b.wait(f"{NAME}.disabled && 'yes'"), "yes")
        b.js(f"{rows}[0].click()")
        check("borrow: editor works on the last read", b.wait(f"!{NAME}.disabled && 'yes'"), "yes")
        n = len(commands())
        b.js(f"(() => {{ const i = {NAME}; i.value = 'LENT'; i.dispatchEvent(new Event('input')); }})()")
        b.js(f"document.querySelector('{P} .uv-ed-foot .uv-save').click()")
        c = wait_cmd(n, timeout=10)
        check("borrow: Save reaches the radio", c and (c["cmd"], c["values"]), ("channel", {"name": "LENT"}))
        check("borrow: back to With packet after", b.wait(f"({TEXT})('{P} .uv-conn') === 'With packet' && "
                                                         f"({TEXT})('{P} .uv-mem').includes('LENT') && 'yes'"), "yes")
    finally:
        stop(server)
finally:
    b.close()

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
