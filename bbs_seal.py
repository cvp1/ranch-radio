"""The BBS's mail sealed at rest (bbs_core.py keeps it, addons/bbs.py loads
the key). Pure: stdlib only, no I/O but the key file.

What it guards against: a copy of the mailbox file read without the key (a
backup, a synced folder, a disk image), and a sealed value edited or moved
to another row unnoticed. What it can't: the BBS itself reads every mail,
because Meshtastic delivers a DM decrypted to the node it was sent to and
the BBS must send it on as a new DM. Nor can it tell a whole mailbox put
back from an older copy (that needs state kept outside the file). Mail that
even the BBS can't read needs a protocol built for it (Reticulum/LXMF).

The construction (2026-12-13), chosen to keep Ranch Radio's core free of a
compiled crypto package: encrypt-then-MAC, both from HMAC-SHA256.
    k_enc, k_mac, key id = HMAC(key, label) for three fixed labels
    keystream block i    = HMAC(k_enc, nonce || i)            (PRF in counter mode)
    tag                  = HMAC(k_mac, "v1" || len(ad) || ad || nonce || ct)
with a fresh 16-byte random nonce per seal and AD naming the mailbox, the
row, the field and the row's sender, recipient, time and urgency. The text
is padded to a multiple of PAD bytes inside the seal (its length rides
inside), so the stored size says little about the words. Stored as
"v1." + base64(nonce || ct || tag); "v1" so a later version (AES-GCM, say)
can read v1 and write its own. An independent review (2026-12-13) found no
break in the construction; its findings were in migration and key handling.
"""

import base64
import binascii
import hmac
import os
import secrets
import stat

KEY_BYTES = 32
NONCE_BYTES = 16
TAG_BYTES = 32
PAD = 32
PREFIX = "v1."
MAX_SEALED = 4096        # base64 chars: the largest field (600 bytes, padded) seals to under 900

# Windows (2026-12-13, for Mesh Station, whose state is under %LOCALAPPDATA%):
# a file there has no Unix owner or mode to check (every file reads 0o666-ish,
# and there is no os.geteuid), so a key is trusted by where it is instead: in
# the user's own profile, which Windows keeps other users out of. The same
# rule as Mesh Station's auth_policy() for its token file. addons/bbs.py reads
# this switch too, so a test can turn the Windows path on anywhere.
WINDOWS = os.name == "nt"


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
        raw = text.encode()
        if len(raw) > 0xFFFF:
            raise SealError("too long to seal")
        pt = len(raw).to_bytes(2, "big") + raw
        pt += bytes(-len(pt) % PAD)
        nonce = os.urandom(NONCE_BYTES)
        ct = bytes(a ^ b for a, b in zip(pt, self._stream(nonce, len(pt))))
        return PREFIX + base64.b64encode(nonce + ct + self._tag(ad, nonce, ct)).decode()

    def open(self, sealed, ad, limit=MAX_SEALED):
        """What seal() was given; SealError if it isn't ours, was changed, or
        belongs to another row (AD). LIMIT: the longest stored value taken."""
        if not isinstance(sealed, str) or not sealed.startswith(PREFIX):
            raise SealError("not sealed")
        text = sealed[len(PREFIX):]
        if len(text) > limit:            # bounded before decoding: a huge stored value is refused, not allocated
            raise SealError("damaged")
        try:
            raw = base64.b64decode(text, validate=True)
        except (ValueError, binascii.Error):
            raise SealError("damaged") from None
        if base64.b64encode(raw).decode() != text:        # one value, one spelling
            raise SealError("damaged")
        if len(raw) < NONCE_BYTES + TAG_BYTES + PAD or (len(raw) - NONCE_BYTES - TAG_BYTES) % PAD:
            raise SealError("damaged")
        nonce, ct, tag = raw[:NONCE_BYTES], raw[NONCE_BYTES:-TAG_BYTES], raw[-TAG_BYTES:]
        if not hmac.compare_digest(tag, self._tag(ad, nonce, ct)):
            raise SealError("damaged, or sealed with another key")
        pt = bytes(a ^ b for a, b in zip(ct, self._stream(nonce, len(ct))))
        n = int.from_bytes(pt[:2], "big")
        if n > len(pt) - 2:
            raise SealError("damaged")
        try:
            return pt[2:2 + n].decode()
        except UnicodeDecodeError:
            raise SealError("damaged") from None


def under_profile(path):
    """Windows only: SealError unless PATH, symlinks and junctions resolved,
    is inside the user's profile (fail closed)."""
    p = os.path.realpath(path)
    home = os.path.realpath(os.path.expanduser("~"))
    try:        # normcase: Windows names match whatever their case; another drive raises ValueError
        inside = os.path.normcase(os.path.commonpath([p, home])) == os.path.normcase(home)
    except ValueError:
        inside = False
    if not inside:
        raise SealError(f"key file {path} must be under the user's profile {home} (fail closed)")


def load_key(path, create=False):
    """(key, made): the key in PATH (64 hex digits), from a regular file only
    its owner may read (on Windows: one in the user's profile, see WINDOWS);
    made is True only when this call published it.
    Missing and CREATE: a new one is published there whole (never over an
    existing file; a creator that loses a race loads the winner's, made
    False). SealError saying why there is no key, never a guess."""
    path = os.path.expanduser(path)
    if WINDOWS:
        under_profile(path)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except FileNotFoundError:
        if not create:
            raise SealError(f"key file {path} is missing") from None
        return _create(path)
    except OSError as e:
        raise SealError(f"key file {path} can't be read: {e}") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SealError(f"key file {path} isn't a regular file")
        if not WINDOWS:             # Windows: no owner or mode bits to read; the profile check above stands in
            if st.st_uid != os.geteuid():
                raise SealError(f"key file {path} belongs to another user")
            if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
                raise SealError(f"key file {path} can be read by others (chmod 600 it)")
        text = os.read(fd, 4096).decode("ascii").strip()
    except (OSError, UnicodeDecodeError) as e:
        raise SealError(f"key file {path} can't be read: {e}") from None
    finally:
        os.close(fd)
    try:
        key = bytes.fromhex(text)
    except ValueError:
        key = b""
    if len(key) != KEY_BYTES:
        raise SealError(f"key file {path} isn't {KEY_BYTES * 2} hex digits")
    return key, False


def store_key(path, key):
    """Publish KEY (bytes, given: a post office's pair key from an invite) at
    PATH as _create does: (key, made). An existing file is never replaced:
    made is False and the key returned is the file's, so the caller compares."""
    if not isinstance(key, bytes) or len(key) != KEY_BYTES:
        raise SealError("a key is 32 bytes")
    return _create(os.path.expanduser(path), key)


def _create(path, key=None):
    """Write a new key to a private temp file, sync it, then link it into
    place: the name either doesn't exist or names a whole, synced key."""
    if WINDOWS:
        under_profile(path)
    d = os.path.dirname(path) or "."
    key = key or secrets.token_bytes(KEY_BYTES)
    tmp = os.path.join(d, f".{os.path.basename(path)}.{secrets.token_hex(6)}.tmp")
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        # O_BINARY (Windows only; 0 elsewhere, 2026-12-13): no "\r\n" for "\n", the same bytes on every OS
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as f:          # a buffered write: all of it or an error, never a short key
            f.write((key.hex() + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
        if len(open(tmp, "rb").read().strip()) != KEY_BYTES * 2:
            raise OSError("the key didn't write whole")
        try:
            os.link(tmp, path)                  # atomic, and never replaces an existing name
        except FileExistsError:
            return load_key(path)               # another start won the race: its key, not made here
        if not WINDOWS:
            # Windows (2026-12-13): a directory can't be opened to fsync
            # (os.open gives PermissionError, so no key was ever made), and
            # there is no portable directory fsync there. NTFS journals the
            # link itself; the key's own bytes were fsynced above.
            dfd = os.open(d, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
    except OSError as e:
        raise SealError(f"can't create key file {path}: {e}") from None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return key, True
