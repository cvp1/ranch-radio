"""The BBS's mail sealed at rest (bbs_core.py keeps it, addons/bbs.py loads
the key). Pure: stdlib only, no I/O but the key file.

What it guards against: a copy of the mailbox file read without the key (a
backup, a synced folder, a disk image). What it can't: the BBS itself reads
every mail, because Meshtastic delivers a DM decrypted to the node it was
sent to and the BBS must send it on as a new DM. Mail that even the BBS
can't read needs a protocol built for it (Reticulum/LXMF), not this.

The construction (2026-12-13), chosen to keep Ranch Radio's core free of a
compiled crypto package: encrypt-then-MAC, both from HMAC-SHA256.
    k_enc, k_mac, key id = HMAC(key, label) for three fixed labels
    keystream block i    = HMAC(k_enc, nonce || i)            (PRF in counter mode)
    tag                  = HMAC(k_mac, "v1" || len(ad) || ad || nonce || ct)
with a fresh 16-byte random nonce per seal and AD naming the field and the
row it belongs to (so a sealed body can't be moved to another row or
column unnoticed). Stored as "v1." + base64(nonce || ct || tag). The "v1"
is there so a later version (AES-GCM, say) can read v1 and write its own.
"""

import base64
import hmac
import os
import secrets
import stat

KEY_BYTES = 32
NONCE_BYTES = 16
TAG_BYTES = 32
PREFIX = "v1."


class SealError(Exception):
    """A key that can't be had, or a sealed value that won't open."""


class Sealer:
    def __init__(self, key):
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise SealError(f"a key is {KEY_BYTES} bytes")
        self._enc = hmac.digest(key, b"ranch-radio bbs v1 enc", "sha256")
        self._mac = hmac.digest(key, b"ranch-radio bbs v1 mac", "sha256")
        self.key_id = hmac.digest(key, b"ranch-radio bbs v1 id", "sha256")[:8].hex()

    def _stream(self, nonce, n):
        out = bytearray()
        i = 0
        while len(out) < n:
            out += hmac.digest(self._enc, nonce + i.to_bytes(8, "big"), "sha256")
            i += 1
        return bytes(out[:n])

    def _tag(self, ad, nonce, ct):
        return hmac.digest(self._mac, b"v1" + len(ad).to_bytes(4, "big") + ad + nonce + ct, "sha256")

    def seal(self, text, ad):
        """TEXT (str) sealed, bound to AD (bytes): a str to store."""
        pt = text.encode()
        nonce = os.urandom(NONCE_BYTES)
        ct = bytes(a ^ b for a, b in zip(pt, self._stream(nonce, len(pt))))
        return PREFIX + base64.b64encode(nonce + ct + self._tag(ad, nonce, ct)).decode()

    def open(self, sealed, ad):
        """What seal() was given; SealError if it isn't ours, was changed, or
        belongs to another row (AD)."""
        if not isinstance(sealed, str) or not sealed.startswith(PREFIX):
            raise SealError("not sealed")
        try:
            raw = base64.b64decode(sealed[len(PREFIX):], validate=True)
        except ValueError as e:
            raise SealError("damaged") from e
        if len(raw) < NONCE_BYTES + TAG_BYTES:
            raise SealError("damaged")
        nonce, ct, tag = raw[:NONCE_BYTES], raw[NONCE_BYTES:-TAG_BYTES], raw[-TAG_BYTES:]
        if not hmac.compare_digest(tag, self._tag(ad, nonce, ct)):
            raise SealError("damaged, or sealed with another key")
        pt = bytes(a ^ b for a, b in zip(ct, self._stream(nonce, len(ct))))
        try:
            return pt.decode()
        except UnicodeDecodeError as e:
            raise SealError("damaged") from e


def load_key(path, create=False):
    """The key in PATH (64 hex digits). Missing and CREATE: a new one is
    written there (mode 600, never over an existing file). SealError saying
    why there is no key, never a guess."""
    path = os.path.expanduser(path)
    try:
        with open(path, encoding="ascii") as f:
            text = f.read().strip()
    except FileNotFoundError:
        if not create:
            raise SealError(f"key file {path} is missing") from None
        return _create(path)
    except (OSError, UnicodeDecodeError) as e:
        raise SealError(f"key file {path} can't be read: {e}") from None
    try:
        key = bytes.fromhex(text)
    except ValueError:
        key = b""
    if len(key) != KEY_BYTES:
        raise SealError(f"key file {path} isn't {KEY_BYTES * 2} hex digits")
    return key


def key_file_open_to_others(path):
    """True when someone besides the owner may read the key file."""
    try:
        return bool(os.stat(os.path.expanduser(path)).st_mode & (stat.S_IRWXG | stat.S_IRWXO))
    except OSError:
        return False


def _create(path):
    try:
        os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as e:
        raise SealError(f"can't create key file {path}: {e}") from None
    key = secrets.token_bytes(KEY_BYTES)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(key.hex() + "\n")
    return key
