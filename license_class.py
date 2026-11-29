"""A US callsign's operator license class, from the FCC's license database
as callook.info serves it, so a Winlink connect may use the HF data
sub-bands of the class of the call the station logs in and identifies with
(Pat's MyCall), not only General's (listen_plan.HF_DATA_BY_CLASS). Stdlib
only: render.py checks the host-file block through config().

  Host file: winlink.license_lookup. Absent: on, callook.info. false: off
  (every call is treated as General, as before). An object: {"url": "..."}
  with {call} where the callsign goes (https://, or http:// on this machine).
  Or winlink.license_class ("extra", "advanced", "general", "technician",
  "novice"): the operator states the class and nothing is looked up. It
  wins over the lookup; it is the operator's word, so set it only for the
  class of the call Pat logs in with.

What a lookup can do: Amateur Extra opens the bottom of 80/40/20/15 m;
Technician and Novice close HF data except 10 m (28.0-28.3 MHz, 97.307(f)(9)).
What it can't: an unknown answer (offline, a call not in the FCC database
such as a club or foreign call, a malformed reply) is General, the table the
station used before there was a lookup. Answers are kept 24 hours, failures
10 minutes, in memory only.

    LicenseLookup(url, get, clock).lookup(call) -> (cls or None, why)
        cls: extra | advanced | general | technician | novice
        get(url) is a coroutine returning (status, text): the engine's
        aiohttp call, or a test's fake.
"""
import json
import re
import time

DEFAULT_URL = "https://callook.info/{call}/json"
CLASSES = {"EXTRA": "extra", "ADVANCED": "advanced", "GENERAL": "general",
           "TECHNICIAN": "technician", "NOVICE": "novice"}
NAMES = {"extra": "Amateur Extra", "advanced": "Advanced", "general": "General",
         "technician": "Technician", "novice": "Novice"}
OK_S = 24 * 3600           # a class found (or a call the FCC doesn't list)
FAIL_S = 600               # offline or a reply we can't read: try again after this
MAX_BYTES = 64 * 1024
CALL = re.compile(r"[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}[A-Z]")


class LicenseConfigError(ValueError):
    pass


def fixed(value):
    """The host file's winlink.license_class, checked: a class the operator
    states for this station's call (no lookup then), or None when absent."""
    if value is None:
        return None
    if not isinstance(value, str) or value.lower() not in NAMES:
        raise LicenseConfigError(f"winlink.license_class = {value!r}: one of {', '.join(NAMES)}")
    return value.lower()


def config(block):
    """The lookup URL template from the host file's winlink.license_lookup, or None when off."""
    if block is False:
        return None
    if block is None or block is True:
        return DEFAULT_URL
    if not isinstance(block, dict):
        raise LicenseConfigError("winlink.license_lookup must be false or an object")
    extra = sorted(set(block) - {"url"})
    if extra:
        raise LicenseConfigError(f"winlink.license_lookup.{extra[0]}: not a setting (use url)")
    url = block.get("url", DEFAULT_URL)
    if (not isinstance(url, str) or "{call}" not in url
            or not re.fullmatch(r"https://[^\s]+|http://(127\.0\.0\.1|localhost)(:\d+)?/[^\s]*", url)):
        raise LicenseConfigError(f"winlink.license_lookup.url = {url!r}: https:// (or http:// on this "
                                 "machine) with {call} where the callsign goes")
    return url


def base_call(call):
    """The licensed call inside what a station sends: N0CVP-5, N0CVP/P and
    KH6/N0CVP are all N0CVP's license. None when there is no callsign in it."""
    parts = [p for p in str(call or "").upper().split("-")[0].split("/") if CALL.fullmatch(p)]
    return max(parts, key=len) if parts else None


def parse(text):
    """callook's JSON -> a class, or None (no class: not listed, a club call)."""
    d = json.loads(text)
    if not isinstance(d, dict):
        raise ValueError("not an object")
    if d.get("status") != "VALID":
        return None
    cur = d.get("current")
    return CLASSES.get(str(cur.get("operClass") or "").upper()) if isinstance(cur, dict) else None


class LicenseLookup:
    def __init__(self, url, get, clock=time.monotonic):
        self.url, self.get, self.clock = url, get, clock
        self.cache = {}            # base call -> (until, cls, why)

    async def lookup(self, call):
        base = base_call(call)
        if base is None:
            return None, "no callsign"
        if self.url is None:
            return None, "lookup off"
        now = self.clock()
        hit = self.cache.get(base)
        if hit and now < hit[0]:
            return hit[1], hit[2]
        try:
            status, text = await self.get(self.url.replace("{call}", base))
        except Exception as e:      # the name only: an aiohttp error carries the URL
            return self._keep(base, now + FAIL_S, None, f"offline ({type(e).__name__})")
        if status != 200 or text is None or len(text) > MAX_BYTES:
            return self._keep(base, now + FAIL_S, None, f"HTTP {status}")
        try:
            cls = parse(text)
        except (ValueError, AttributeError):
            return self._keep(base, now + FAIL_S, None, "not callook's answer")
        return self._keep(base, now + OK_S, cls, "FCC" if cls else "not in the FCC database with a class")

    def _keep(self, base, until, cls, why):
        self.cache[base] = (until, cls, why)
        return cls, why
