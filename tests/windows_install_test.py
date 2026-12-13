#!/usr/bin/env python3
"""windows/install.ps1 without Windows: the Windows PowerShell 5.1 traps it
must keep clear of (each one bit Corral Light's install-windows.ps1 on a real
box, 2026-12-11), and the order its checks run in. The CI job on
windows-latest parses it with PowerShell's own parser as well.

Covers:
  - plain ASCII, no CR (5.1 reads a BOM-less file in the local code page)
  - never `exit` (under `irm | iex` it closes the caller's window); Die throws
  - every native capture goes through Read-Native, which lowers
    ErrorActionPreference (5.1 turns a redirected stderr line into an error
    under "Stop", and the client logs to stderr)
  - no "" argument to a native program (5.1 drops it)
  - Start-Process -ArgumentList gets one string with each path quoted
  - user values are checked before anything uses them
  - receive-only unless -TxDevice: --tx-device is passed only when it is set
  - -TrustCert refuses a CA certificate and one not naming the station, and
    trusts only the pinned certificate

    python3 tests/windows_install_test.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / "windows" / "install.ps1").read_text(encoding="utf-8")
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'}  {name}" + ("" if ok else f"\n      got  {got!r}\n      want {want!r}"))


def code(text):
    """The script without comments and the header block."""
    text = re.sub(r"(?s)^<#.*?#>", "", text)
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


CODE = code(TEXT)

check("plain ASCII, no CR or control characters",
      [i for i, ch in enumerate(TEXT) if ord(ch) > 126 or (ord(ch) < 32 and ch not in "\n\t")], [])
check("never exit", re.findall(r"(?m)^\s*exit\b", CODE), [])
check("Die throws", 'throw "Ranch Radio client install stopped' in TEXT, True)

body = TEXT[TEXT.index("function Read-Native"):TEXT.index("function Find-Python")]
check("Read-Native lowers the error preference for the capture",
      ('$ErrorActionPreference = "Continue"' in body, "2>&1" in body), (True, True))
captures = [line for line in CODE.splitlines() if "2>&1" in line and "function Read-Native" not in line]
check("every 2>&1 capture is Read-Native's", [c for c in captures if "$Exe @ArgList" not in c], [])

native = [line for line in CODE.splitlines() if re.search(r"&\s*\$(VPy|PyExe|winget|Exe)\b", line)]
check("native calls found", len(native) > 4, True)
check('no "" argument to a native program', [line for line in native if '""' in line], [])

sp = re.findall(r"Start-Process[^\n]*-ArgumentList ([^\n]*?) -", CODE)
check("Start-Process gets one string, the path quoted by hand", sp, ['"`"$Client`" run"'])
check("the Startup shortcut runs the same command", '$RunLnk $VPyw "`"$Client`" run"' in CODE, True)

first_use = CODE.index("if ($Uninstall)")
for v in ("$Station -notmatch", "$Radio -notmatch", "$Ref -notmatch", "$ExpectSha256", "$Port -lt"):
    check(f"{v} checked before use", CODE.index(v) < first_use, True)

check("--tx-device only when -TxDevice is set",
      re.search(r'if \(\$TxDevice\) \{ \$pairArgs \+= @\("--tx-device", \$TxDevice\) \}', CODE) is not None, True)
check("--tx-device never passed otherwise", CODE.count('"--tx-device"'), 1)

trust = CODE[CODE.index("if ($TrustCert)"):]
check("-TrustCert refuses a CA certificate", "CertificateAuthority) { Die" in trust, True)
check("-TrustCert needs the station named in the certificate", "does not name $Station" in trust, True)
check("-TrustCert trusts only the pinned certificate", "$sha -ne $pinned" in trust, True)
# A CA-issued leaf (the station's LAN CA): only a CA held to the station's names.
for rule, text in (("the CA must be a CA", "-not $cbc.CertificateAuthority"),
                   ("pathlen 0", "$cbc.PathLengthConstraint -ne 0"),
                   ("critical Name Constraints", "-not $nc -or -not $nc.Critical"),
                   ("the CA self-signed", "$ca.Subject -ne $ca.Issuer"),
                   ("the pinned leaf chains to it", "ChainElements[1].Certificate.Thumbprint -ne $ca.Thumbprint")):
    check(f"-TrustCert CA rule: {rule}", text in trust, True)
check("the CA rules come before the import", trust.index("$nc.Critical") < trust.index("Import-Certificate"), True)
check("a self-signed leaf is trusted itself", "$cert.Subject -eq $cert.Issuer" in trust, True)
check("a re-run takes back only what an earlier run trusted", "$old -ne $anchor.Thumbprint" in trust, True)
check("-TrustCert imports to the user's store, not the machine's",
      ("Cert:\\CurrentUser\\Root" in trust, "LocalMachine" in CODE), (True, False))
check("uninstall removes only the certificate it added", "trusted-thumbprint.txt" in CODE, True)

print("FAIL" if fails else "ok", f"({fails} failed)" if fails else "")
sys.exit(1 if fails else 0)
