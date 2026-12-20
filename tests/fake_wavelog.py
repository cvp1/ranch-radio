"""A fake Wavelog API for the logbook sync tests, after Wavelog's
application/controllers/Api.php and models/Logbook_model.php (read
2026-11-13, github.com/wavelog/wavelog):

  POST /index.php/api/qso  {key, station_profile_id, type: "adif", string}
      201 {"status": "created", "adif_count": 1, "adif_errors": 0, "messages": [""]}
      400 {"status": "abort", ..., "messages": ["", "Date/Time: ... Duplicate for N0CALL<br>"]}
          when a QSO with the same call, station call, band and mode is within
          15 minutes (import_check: +-15 min around the minute)
      401 {"status": "failed", "reason": "missing or wrong api key"}
  POST /index.php/api/get_contacts_adif  {key, station_id, fetchfromid}
      200 {"status": "successful", "lastfetchedid", "exported_qsos", "adif"}

  API v2 (application/libraries/api_v2/Qso_resource.php, read 2026-12-20),
  Authorization: Bearer <v2 token>:
  GET   /index.php/api/v2/qso?callsign&band&station_id&qso_since&qso_until
      200 {"data": [{"id", "station_id", "qso_date": "YYYY-MM-DD HH:MM:SS",
                     "mode", "submode", "call", "band", "rst_sent", "rst_rcvd", "gridsquare"}]}
  PATCH /index.php/api/v2/qso/<id>  {rst_sent, rst_rcvd, gridsquare}
      200 {"data": <the fresh QSO>}; 401 missing/wrong token; 403 no qso:write;
      400 a field outside the editable list; 404 no such QSO

Switches a test can flip: down (503), rate (429 for the next N),
v2_write (false: 403 on PATCH), ignore_patch (200 with the old fields: the
read-back must catch it), and records every call it got (without the key).
"""
import json
import re

from aiohttp import web

TAG = re.compile(r"<([A-Za-z0-9_]+):(\d+)(?::[A-Za-z])?>")


def fields(rec):
    out, pos = {}, 0
    while True:
        m = TAG.search(rec, pos)
        if not m:
            return out
        n = int(m.group(2))
        out[m.group(1).upper()] = rec[m.end():m.end() + n]
        pos = m.end() + n


def records(text):
    body = re.split(r"(?i)<eoh>", text, maxsplit=1)[-1]
    return [fields(r) for r in re.split(r"(?i)<eor>", body) if TAG.search(r)]


def minutes(f):
    d, t = f.get("QSO_DATE", "00000000"), (f.get("TIME_ON", "0000") + "00")[:4]
    import calendar
    import time
    return calendar.timegm(time.strptime(d + t, "%Y%m%d%H%M")) // 60


class FakeWavelog:
    V2_EDITABLE = {"rst_sent": "RST_SENT", "rst_rcvd": "RST_RCVD", "gridsquare": "GRIDSQUARE", "name": "NAME",
                   "comment": "COMMENT"}

    def __init__(self, key, station_id=1, v2_token=None):
        self.key, self.station_id, self.v2_token = key, station_id, v2_token
        self.v2_write = True
        self.ignore_patch = False
        self.patches = []                 # (id, body)
        self.qsos = []                    # [{"id", "f"}]
        self.next_id = 100
        self.calls = []                   # [(path, adif string or fetchfromid)]
        self.down = False
        self.rate = 0
        self.rights = "rw"                # the key's rights, as check_auth reports them
        self.profiles = [{"station_id": str(station_id), "station_profile_name": "Home", "station_gridsquare": "FN31PR",
                          "station_callsign": "N0CALL", "station_active": "1", "station_uuid": "0000"}]

    def add(self, f):
        self.next_id += 1
        self.qsos.append({"id": self.next_id, "f": dict(f)})
        return self.next_id

    def app(self):
        a = web.Application()
        a.router.add_post("/index.php/api/qso", self.qso)
        a.router.add_post("/index.php/api/get_contacts_adif", self.contacts)
        a.router.add_get("/index.php/api/check_auth/{key}", self.check_auth)
        a.router.add_get("/index.php/api/station_info/{key}", self.station_info)
        a.router.add_get("/index.php/api/v2/qso", self.v2_list)
        a.router.add_patch("/index.php/api/v2/qso/{id}", self.v2_patch)
        return a

    def _v2_auth(self, request):
        if self.down:
            return web.Response(status=503, text="down")
        if not self.v2_token or request.headers.get("Authorization") != f"Bearer {self.v2_token}":
            return web.json_response({"error": {"code": "unauthorized", "message": "Missing API token"}}, status=401)
        return None

    def _v2_qso(self, q):
        f = q["f"]
        d, t = f.get("QSO_DATE", "00000000"), (f.get("TIME_ON", "000000") + "000000")[:6]
        out = {"id": q["id"], "station_id": self.station_id,
               "qso_date": f"{d[:4]}-{d[4:6]}-{d[6:8]} {t[:2]}:{t[2:4]}:{t[4:6]}",
               "mode": f.get("MODE"), "submode": f.get("SUBMODE"), "call": f.get("CALL"), "band": f.get("BAND")}
        out.update({k: f.get(a) for k, a in self.V2_EDITABLE.items()})
        return out

    async def v2_list(self, request):
        bad = self._v2_auth(request)
        if bad is not None:
            return bad
        p = request.query
        self.calls.append(("v2_list", dict(p)))
        rows = [q for q in self.qsos
                if (not p.get("callsign") or q["f"].get("CALL") == p["callsign"].upper())
                and (not p.get("band") or q["f"].get("BAND", "").lower() == p["band"].lower())
                and (not p.get("qso_since") or q["f"].get("QSO_DATE", "") >= p["qso_since"].replace("-", ""))
                and (not p.get("qso_until") or q["f"].get("QSO_DATE", "") <= p["qso_until"].replace("-", ""))]
        return web.json_response({"data": [self._v2_qso(q) for q in rows], "meta": {"total": len(rows)}})

    async def v2_patch(self, request):
        bad = self._v2_auth(request)
        if bad is not None:
            return bad
        if not self.v2_write:
            return web.json_response({"error": {"code": "forbidden", "message": "Missing scope qso:write"}}, status=403)
        body = await request.json()
        qid = int(request.match_info["id"])
        self.patches.append((qid, body))
        q = next((q for q in self.qsos if q["id"] == qid), None)
        if q is None:
            return web.json_response({"error": {"code": "not_found", "message": "QSO not found"}}, status=404)
        if set(body) - set(self.V2_EDITABLE):
            return web.json_response({"error": {"code": "validation_error", "message": "No editable fields"}}, status=400)
        if not self.ignore_patch:
            for k, v in body.items():
                q["f"][self.V2_EDITABLE[k]] = v.upper() if k == "gridsquare" and isinstance(v, str) else v
        return web.json_response({"data": self._v2_qso(q)})

    # Api.php check_auth / station_info (as Wavelog answers: JSON, the key in the path)
    async def check_auth(self, request):
        if request.match_info["key"] != self.key:
            return web.json_response({"status": "failed", "reason": "missing or invalid api key"})
        return web.json_response({"status": "valid", "rights": self.rights})

    async def station_info(self, request):
        if request.match_info["key"] != self.key:
            return web.json_response({"status": "failed", "reason": "missing or invalid api key"}, status=401)
        return web.json_response(self.profiles)

    async def qso(self, request):
        if self.down:
            return web.Response(status=503, text="down")
        if self.rate:
            self.rate -= 1
            return web.json_response({"status": "failed", "reason": "rate limited"}, status=429)
        d = await request.json()
        self.calls.append(("qso", d.get("string")))
        if d.get("key") != self.key:
            return web.json_response({"status": "failed", "reason": "missing or wrong api key"}, status=401)
        if d.get("station_profile_id") != self.station_id:
            return web.json_response({"status": "failed", "reason": "station id does not belong to the API key owner."},
                                     status=401)
        errors, msgs, n = 0, [], 0
        for f in records(d.get("string") or ""):
            if not f.get("CALL"):
                continue
            n += 1
            dup = [q for q in self.qsos if q["f"].get("CALL") == f.get("CALL")
                   and q["f"].get("STATION_CALLSIGN") == f.get("STATION_CALLSIGN")
                   and q["f"].get("BAND", "").lower() == f.get("BAND", "").lower()
                   and q["f"].get("MODE") == f.get("MODE") and abs(minutes(q["f"]) - minutes(f)) <= 15]
            if dup:
                errors += 1
                msgs.append(f"Date/Time: {f.get('QSO_DATE')} {f.get('TIME_ON')} Callsign: {f.get('CALL')} "
                            f"Band: {f.get('BAND')} Duplicate for {f.get('STATION_CALLSIGN')}<br>")
            else:
                self.add(f)
        out = {"type": "adif", "string": "", "adif_count": n, "adif_errors": errors, "messages": [""] + msgs}
        if errors:
            return web.json_response({"status": "abort", **out}, status=400)
        return web.json_response({"status": "created", **out}, status=201)

    async def contacts(self, request):
        if self.down:
            return web.Response(status=503, text="down")
        d = await request.json()
        self.calls.append(("get_contacts_adif", d.get("fetchfromid")))
        if d.get("key") != self.key:
            return web.json_response({"status": "failed", "reason": "missing api key"}, status=401)
        start = int(d.get("fetchfromid") or 0)
        rows = [q for q in self.qsos if q["id"] > start]
        if not rows:
            return web.json_response({"status": "successful", "message": "No new QSOs available.",
                                      "lastfetchedid": start, "exported_qsos": 0, "adif": None})
        text = "Wavelog ADIF export\n<ADIF_VER:5>3.1.6\n<PROGRAMID:7>Wavelog\n<EOH>\n"
        for q in rows:
            text += " ".join(f"<{k}:{len(v)}>{v}" for k, v in q["f"].items()) + " <EOR>\n"
        return web.json_response({"status": "successful", "message": "Export successful",
                                  "lastfetchedid": max(q["id"] for q in rows), "exported_qsos": len(rows),
                                  "adif": text})


if __name__ == "__main__":
    import sys
    w = FakeWavelog(sys.argv[1] if len(sys.argv) > 1 else "test-key")
    web.run_app(w.app(), host="127.0.0.1", port=int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    print(json.dumps(w.qsos))
