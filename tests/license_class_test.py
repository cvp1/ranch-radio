"""license_class.py: the host-file blocks (lookup, and the stated class), the callsign inside what a station
sends, callook's answer, and the lookup's cache (an answer 24 h, a failure
10 min), with a fake get and clock. Pure; no network.
Run: python3 tests/license_class_test.py"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import license_class as lc  # noqa: E402

fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name:58} got {got!r}" + ("" if ok else f" want {want!r}"))


def raises(f, *a):
    try:
        f(*a)
    except lc.LicenseConfigError:
        return True
    return False


# --- the host file's winlink.license_lookup
check("absent: on, callook.info", lc.config(None), lc.DEFAULT_URL)
check("true: on", lc.config(True), lc.DEFAULT_URL)
check("false: off", lc.config(False), None)
check("a local test URL", lc.config({"url": "http://127.0.0.1:8123/{call}/json"}), "http://127.0.0.1:8123/{call}/json")
check("http:// off this machine: refused", raises(lc.config, {"url": "http://example.org/{call}"}), True)
check("no {call} in the URL: refused", raises(lc.config, {"url": "https://example.org/x"}), True)
check("an unknown setting: refused", raises(lc.config, {"url": lc.DEFAULT_URL, "cache": 1}), True)
check("a string: refused", raises(lc.config, "on"), True)

# --- the host file's winlink.license_class (the operator's own word)
check("license_class absent", lc.fixed(None), None)
check("license_class 'extra'", lc.fixed("extra"), "extra")
check("license_class 'Extra' (any case)", lc.fixed("Extra"), "extra")
check("license_class 'technician'", lc.fixed("technician"), "technician")
check("license_class 'wizard': refused", raises(lc.fixed, "wizard"), True)
check("license_class true: refused", raises(lc.fixed, True), True)

# --- the licensed call inside what a station sends
for sent, want in (("N9ABC", "N9ABC"), ("n9abc", "N9ABC"), ("N9ABC-5", "N9ABC"), ("N9ABC/P", "N9ABC"),
                   ("KH6/N9ABC", "N9ABC"), ("W1AW", "W1AW"), ("", None), ("P", None), (None, None)):
    check(f"base_call({sent!r})", lc.base_call(sent), want)


# --- callook's answer
def doc(status="VALID", oper="GENERAL", **kw):
    return json.dumps({"status": status, "type": "PERSON", "current": {"callsign": "N9ABC", "operClass": oper}, **kw})


for oper, want in (("EXTRA", "extra"), ("ADVANCED", "advanced"), ("GENERAL", "general"),
                   ("TECHNICIAN", "technician"), ("NOVICE", "novice"), ("", None), ("WIZARD", None)):
    check(f"parse operClass {oper!r}", lc.parse(doc(oper=oper)), want)
check("parse INVALID (not in the FCC database)", lc.parse('{"status": "INVALID"}'), None)
check("parse a club call (no class)", lc.parse(doc(oper="")), None)


# --- the lookup: cache, failures, the URL it asks
class Fake:
    def __init__(self):
        self.answer, self.asked, self.t = (200, doc(oper="EXTRA")), [], 1000.0

    async def get(self, url):
        self.asked.append(url)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def clock(self):
        return self.t


f = Fake()
look = lc.LicenseLookup("http://127.0.0.1:1/{call}/json", f.get, f.clock)
run = asyncio.run
check("Extra", run(look.lookup("N9ABC-5")), ("extra", "FCC"))
check("asked for the base call", f.asked, ["http://127.0.0.1:1/N9ABC/json"])
f.answer = (200, doc(oper="TECHNICIAN"))
check("kept: no second request inside 24 h", (run(look.lookup("N9ABC")), len(f.asked)), (("extra", "FCC"), 1))
f.t += lc.OK_S + 1
check("asked again after 24 h", run(look.lookup("N9ABC")), ("technician", "FCC"))

f.answer = OSError("http://127.0.0.1:1/secret")
cls, why = run(look.lookup("N0CALL"))
check("offline: unknown (General), the error's name only", (cls, why), (None, "offline (OSError)"))
f.answer = (200, doc(oper="GENERAL"))
n = len(f.asked)
check("a failure is kept 10 min", (run(look.lookup("N0CALL"))[0], len(f.asked)), (None, n))
f.t += lc.FAIL_S + 1
check("then asked again", run(look.lookup("N0CALL"))[0], "general")
f.answer = (503, "busy")
check("HTTP 503: unknown", run(look.lookup("K1ABC")), (None, "HTTP 503"))
f.answer = (200, "<html>not json</html>")
check("not JSON: unknown", run(look.lookup("K2ABC")), (None, "not callook's answer"))
f.answer = (200, "[1, 2]")
check("JSON, not an object: unknown", run(look.lookup("K3ABC")), (None, "not callook's answer"))
f.answer = (200, '{"status": "INVALID"}')
check("not listed: unknown", run(look.lookup("K4ABC")), (None, "not in the FCC database with a class"))
check("no callsign: unknown, nothing asked", (run(look.lookup("")), f.asked[-1].endswith("K4ABC/json")),
      ((None, "no callsign"), True))
check("lookup off: unknown", asyncio.run(lc.LicenseLookup(None, f.get).lookup("N9ABC")), (None, "lookup off"))

print(f"\n{'all passed' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
