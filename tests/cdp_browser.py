"""Headless Chromium for the page tests, over the DevTools protocol."""
import asyncio
import ctypes
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

import aiohttp

# How long Chrome gets to open its DevTools port. Chromium starts slowly on a
# loaded 2-CPU runner, and slowest the first time on a fresh one: 30 s was
# not enough twice in one morning (2026-11-30, two pull requests' CI: the
# shard's first test was a page test, Chrome was still running at 30 s with
# the port not yet open, and the test failed at 35 s before loading a page;
# both passed on a re-run). The simulators these tests start get 60 s. A
# ceiling on a positive wait: a healthy start returns in about a second, a
# Chrome that exits still fails at once, and one that never opens the port
# fails here, later, with the same report (cdp_browser_test).
START_S = 90
CEILING_S = 30       # Browser.wait with no timeout of its own
TAIL_LINES, TAIL_BYTES = 20, 4000  # how much of Chrome's stderr a failure shows


def tail(path, lines=TAIL_LINES, cap=TAIL_BYTES):
    """The last lines of a file, at most cap bytes; "" when there is none."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - cap))
            text = f.read().decode(errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


# A test that dies without running its finally: never calls close(), and Chrome,
# in its own session for _stop's killpg, outlives it with nothing left to stop
# it. run_all.sh's `timeout 300` does exactly that: Python's default SIGTERM
# exits at once. 13 orphans on one laptop, 2026-12-01 (10 from one evening's
# suite runs three days earlier, two of them rc 124): 12.8 GB of Chrome, 3.4 GB
# of profiles on a tmpfs /tmp, the host swapping. Two layers:
#   SIGTERM (timeout, a killed shell) becomes SystemExit, so finally: runs and
#     close() stops Chrome and removes its profile;
#   on Linux the kernel sends Chrome SIGTERM when the thread that started it
#     dies, so a SIGKILL or a crash still takes Chrome with it (the profile is
#     left; it is only files).
def _sigterm(signum, _frame):
    signal.signal(signum, signal.SIG_DFL)   # a second SIGTERM kills at once
    sys.exit(128 + signum)


def _exit_on_sigterm():
    """Turn SIGTERM into SystemExit, unless the test chose its own handling.
    Only the main thread can set a handler, and it is the one that gets it."""
    if threading.current_thread() is threading.main_thread() \
            and signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:
        signal.signal(signal.SIGTERM, _sigterm)


_PR_SET_PDEATHSIG = 1
# Resolved here, not in the forked child: dlopen there can deadlock on a lock
# another thread held at fork (most page tests serve pages from a thread).
_prctl = ctypes.CDLL(None, use_errno=True).prctl if sys.platform == "linux" else None


def _die_with_parent(parent):
    """A preexec_fn: Chrome gets SIGTERM when the thread that forked it ends.
    That is the thread, not the process, so only the main thread asks for it;
    a Browser started from a worker would otherwise die with the worker."""
    def preexec():
        _prctl(_PR_SET_PDEATHSIG, signal.SIGTERM)
        if os.getppid() != parent:      # the parent died before prctl took hold
            os._exit(1)
    return preexec


class Browser:
    def __init__(self, chrome, cdp_port, size="1500,1400", extra=()):
        self.dir = tempfile.mkdtemp(prefix="page-chrome-")
        # Chrome's own stderr, kept so a failed start can say why (it went to
        # DEVNULL before, and CI's "chromium did not start" said nothing more).
        self.err_path = os.path.join(self.dir, "chrome-stderr.log")
        self._err = open(self.err_path, "wb")
        _exit_on_sigterm()
        main = threading.current_thread() is threading.main_thread()
        self.proc = subprocess.Popen(
            # --mute-audio: the page tests play simulator audio (Listen, the
            # audio scope); headless Chrome still sends it to the host's
            # speakers without this (2026-11-19). Web Audio keeps running.
            # --use-mock-keychain: a test started by hand under a scratch HOME has no
            # login keychain, and macOS put a keychain error window on the desktop
            # for each Chrome (2026-12-22). run_all.sh's RR_REAL_HOME hid that.
            [chrome, "--headless=new", "--mute-audio", "--use-mock-keychain", f"--remote-debugging-port={cdp_port}", f"--user-data-dir={self.dir}",
             "--no-first-run", "--no-default-browser-check", f"--window-size={size}", *extra, "about:blank"],
            # its own process group: Chrome's helpers (the network service)
            # outlive the browser process and kept writing into the profile
            # after close removed it (1 close in 12 on Linux, 2026-11-20)
            stdout=subprocess.DEVNULL, stderr=self._err, env=self._env(), start_new_session=True,
            preexec_fn=_die_with_parent(os.getpid()) if _prctl and main else None)
        page = self._wait_for_page(cdp_port, START_S)
        self.loop = asyncio.new_event_loop()
        self.n = 0
        self.ws = self.loop.run_until_complete(self._open(page["webSocketDebuggerUrl"]))
        self.call("Runtime.enable")
        self.call("Page.enable")

    def _wait_for_page(self, cdp_port, timeout):
        """The first page target, once the DevTools port answers with one.
        Fails at once if Chrome exits, and on timeout says how far it got;
        either way with Chrome's exit code and the tail of its stderr."""
        end, last = time.monotonic() + timeout, "the DevTools port never answered"
        while True:
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=2))
                page = next((t for t in targets if t.get("type") == "page"), None)
                if page:
                    return page
                last = f"the DevTools port answered with no page ({len(targets)} target(s))"
            except (OSError, ValueError) as e:
                last = f"the DevTools port never answered (last: {type(e).__name__}: {e})"
            rc = self.proc.poll()
            if rc is not None:
                self._fail(f"chromium did not start: it exited with code {rc} after "
                           f"{timeout - (end - time.monotonic()):.1f} s; {last}")
            if time.monotonic() >= end:
                self._fail(f"chromium did not start: still running after {timeout} s, "
                           f"port {cdp_port}; {last}")
            time.sleep(0.1)

    def _stop(self):
        """Stop Chrome and every helper in its group, then remove the profile.
        Bounded: a few seconds, then SIGKILL; the removal is retried while a
        late helper write recreates part of it."""
        for sig, grace in ((signal.SIGTERM, 5), (signal.SIGKILL, 2)):
            try:
                os.killpg(self.proc.pid, sig)
            except (ProcessLookupError, PermissionError):
                break
            try:
                self.proc.wait(grace)
            except subprocess.TimeoutExpired:
                continue
            end = time.monotonic() + grace          # the helpers, after the browser
            while time.monotonic() < end:
                try:
                    os.killpg(self.proc.pid, 0)
                except (ProcessLookupError, PermissionError):
                    break
                time.sleep(0.05)
            else:
                continue
            break
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)
        if not self._err.closed:
            self._err.close()
        end = time.monotonic() + 2
        while True:
            shutil.rmtree(self.dir, ignore_errors=True)
            if not os.path.exists(self.dir) or time.monotonic() > end:
                break
            time.sleep(0.1)

    def _fail(self, why):
        self._err.flush()
        err = tail(self.err_path)
        self._stop()
        raise SystemExit(f"{why}\n--- chrome stderr (tail) ---\n{err or '(empty)'}\n--- end ---")

    @staticmethod
    def _env():
        # macOS Chrome hangs on its first navigation under run_all.sh's scratch
        # HOME; its profile is --user-data-dir either way.
        real = os.environ.get("RR_REAL_HOME")
        return {**os.environ, "HOME": real} if real and sys.platform == "darwin" else None

    async def _open(self, url):
        self.sess = aiohttp.ClientSession()
        return await self.sess.ws_connect(url, max_msg_size=0)

    async def _call(self, method, params):
        self.n += 1
        n = self.n
        await self.ws.send_str(json.dumps({"id": n, "method": method, "params": params or {}}))
        while True:
            m = json.loads((await self.ws.receive(timeout=15)).data)
            if m.get("id") == n:
                return m

    def call(self, method, **params):
        return self.loop.run_until_complete(self._call(method, params))

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        res = r.get("result", {})
        if "exceptionDetails" in res:
            return f"JS error: {res['exceptionDetails'].get('exception', {}).get('description')}"
        return res.get("result", {}).get("value")

    def goto(self, url):
        """Navigate and wait for the new document (or, for a hash change in the
        same document, the new URL); callers still wait for their own app state."""
        if "#" in url and self.js("location.href.split('#')[0]") == url.split("#")[0]:
            self.call("Page.navigate", url=url)
            self.wait(f"location.href === {json.dumps(url)}", 10)
            return
        self.js("window.__rr_old = 1")
        self.call("Page.navigate", url=url)
        self.wait("!window.__rr_old && document.readyState === 'complete'")

    def wait(self, expr, timeout=None):
        """The value of expr as soon as it is true. With a timeout: None once
        it has passed. Without one: something the page must reach, so CEILING_S
        without it raises and names expr. (2026-12-22: such waits returned
        None that nobody looked at; seven tests sat out 30 s each on a
        condition that could never hold, and passed.)"""
        end = time.time() + (CEILING_S if timeout is None else timeout)
        while True:
            v = self.js(expr)
            if isinstance(v, str) and v.startswith("JS error"):
                v = None
            if v or v == {}:         # an element comes back by value as {}: it is there
                return v or True
            if time.time() >= end:
                break
            time.sleep(0.05)
        if timeout is None:
            raise AssertionError(f"the page never reached this in {CEILING_S} s: {expr}")
        return v

    def screenshot(self, path):
        import base64
        r = self.call("Page.captureScreenshot", format="png", captureBeyondViewport=True)
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["result"]["data"]))

    def close(self):
        try:
            self.loop.run_until_complete(self.sess.close())
        finally:
            self._stop()
