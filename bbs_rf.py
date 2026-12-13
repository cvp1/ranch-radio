"""BBS mail between post offices over Winlink (addons/bbs.py hands these to
Pat; bbs_core.py acts on what comes back). Pure: stdlib only, no I/O.

The internet lane (bbs_fed.py) seals every frame. Over amateur radio that is
not allowed: 47 CFR 97.113(a)(4) bars "messages encoded for the purpose of
obscuring their meaning". So a batch goes as one ordinary Winlink message, in
the clear, that anyone listening can read:

    subject  RRBBS v1 ranch>town 3
    body     a plain intro line, then for each mail a readable line
             ("From BASE (!0000beef) at ranch to !0000cafe, 12-13 08:02: Feed")
             and one JSON line holding the mail's fields, also in the clear:
             RRBBS1 {"id", "frm", "frm_short", "to", "subject", "body", "t", "tag"}

The tag is HMAC-SHA256, in hex, over the mail's fields, under a key derived
from the pair's 32-byte post-office key. It hides nothing (every field it
covers is right there in the clear); it lets the receiving post office refuse
mail from a station using a peer's callsign without its key. Whether a clear
authentication tag counts as "obscuring" has no FCC ruling we found (SPEC.md
section 8; checked 2026-12-13): it is flagged there, not settled.

The mail's id is its outbox id, the same id the internet lane uses as the
frame id, so mail that arrives both ways is kept once (bbs_core.fed_seen).
"""

import hashlib
import hmac
import json
import re
import time

PREFIX = "RRBBS v1"
LINE = "RRBBS1 "
ID = re.compile(r"^[0-9a-f]{32}$")
BATCH_MAX = 50                       # mails in one Winlink message
SUBJECT = re.compile(r"^RRBBS v1 ([A-Za-z0-9_-]{1,16})>([A-Za-z0-9_-]{1,16}) (\d{1,3})$")
FIELDS = ("id", "frm", "frm_short", "to", "dest_po", "subject", "body", "t")   # dest_po "": for the receiver


class RfError(Exception):
    """A batch that isn't ours to take: wrong post offices, or not a batch."""


def rf_key(pair_key):
    """The tag key: derived, so the tag never uses the sealing key itself."""
    return hmac.digest(pair_key, b"bbs-rf|v1", "sha256")


def _tag(key, frm_po, to_po, m):
    data = json.dumps([frm_po.lower(), to_po.lower()] + [m[k] for k in FIELDS],
                      ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.new(key, data, hashlib.sha256).hexdigest()


def render(key, frm_po, to_po, mails, now=None):
    """(subject, body) of one Winlink message carrying MAILS (dicts with
    FIELDS) from FRM_PO to TO_PO. An empty batch is fine: it is the sked's
    "still here"."""
    mails = list(mails)[:BATCH_MAX]
    now = time.time() if now is None else now
    lines = [f"Ranch Radio BBS mail from the {frm_po} post office to {to_po}: "
             f"{len(mails) or 'no'} message{'' if len(mails) == 1 else 's'}, "
             f"sent {time.strftime('%Y-%m-%d %H:%M', time.localtime(now))}.",
             "Sent in the clear over amateur radio; anyone listening can read it.", ""]
    for m in mails:
        when = time.strftime("%m-%d %H:%M", time.localtime(m["t"]))
        who = f"{m['frm_short']} ({m['frm']})" if m.get("frm_short") else m["frm"]
        to = f"{m['to']}@{m['dest_po']}" if m.get("dest_po") else m["to"]
        lines.append(f"From {who} at {frm_po} to {to}, {when}: {m['subject']}")
        rec = {k: m.get(k, "") for k in FIELDS}
        rec["tag"] = _tag(key, frm_po, to_po, rec)
        lines.append(LINE + json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
        lines.append("")
    return f"{PREFIX} {frm_po}>{to_po} {len(mails)}", "\n".join(lines)


def is_batch(subject):
    return isinstance(subject, str) and subject.startswith(PREFIX + " ")


def parse(key, subject, body, frm_po, to_po):
    """(mails, bad): the mails whose tags check out, as dicts with FIELDS,
    and how many lines didn't. RfError if the subject isn't a batch from
    FRM_PO to TO_PO, or the count doesn't match what came."""
    m = SUBJECT.match(subject or "")
    if not m or m.group(1).lower() != frm_po.lower() or m.group(2).lower() != to_po.lower():
        raise RfError("not a batch from this peer to us")
    mails, bad = [], 0
    for line in (body or "").splitlines():
        if not line.startswith(LINE):
            continue
        try:
            rec = json.loads(line[len(LINE):])
            ok = (isinstance(rec, dict) and all(k in rec for k in FIELDS)
                  and all(isinstance(rec[k], str) for k in FIELDS if k != "t")
                  and isinstance(rec["t"], (int, float)) and not isinstance(rec["t"], bool)
                  and ID.match(rec["id"]) and isinstance(rec.get("tag"), str)
                  and hmac.compare_digest(rec["tag"], _tag(key, frm_po, to_po, rec)))
        except ValueError:
            ok = False
        if ok:
            mails.append({k: rec[k] for k in FIELDS})
        else:
            bad += 1
    if len(mails) + bad != int(m.group(3)):
        bad += abs(int(m.group(3)) - len(mails) - bad)       # lines lost or added on the way: said, not guessed at
    return mails, bad
