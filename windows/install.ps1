<#
Ranch Radio's Windows client: a station's radio in WSJT-X, JTDX, VarAC or
VARA HF on this PC. The station (a Mac or a Linux machine) keeps the radio;
this PC gets its audio through a virtual audio cable and tunes it over the
network (Hamlib NET rigctl). See windows/README.md.

  irm https://raw.githubusercontent.com/cvp1/ranch-radio/main/windows/install.ps1 | iex

With options (Windows PowerShell 5.1 or PowerShell 7, a normal - not admin - window):

  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/cvp1/ranch-radio/main/windows/install.ps1))) -Station mac-shack -Radio ic7300

  1. Python         3.12 or newer (winget installs it for you if missing)
  2. the client     windows\rr_client.py at -Ref, into %LOCALAPPDATA%\RanchRadio
  3. packages       a venv with aiohttp and sounddevice, at the repo's pins
  4. sound          checks the cable is there (VB-CABLE: "CABLE Input");
                    receive needs one cable, transmit a second (-TxDevice)
  5. pair           shows the station certificate's SHA-256 and pins it
  6. check          certificate, five seconds of audio, the rig's frequency
  7. Startup        the client runs hidden at each sign-in (started now too)
  8. Start menu     "Ranch Radio" opens the station's page
  -TrustCert        also trusts the station for this Windows user, so Edge
                    shows it secure and offers "Install this site as an app"
                    (W0): its own certificate when self-signed, else the LAN CA
                    that issued it, only when that CA is held to the station's
                    names (critical Name Constraints, pathlen 0)

Run it again any time: each step checks before it changes anything.
-Uninstall stops the client and removes it and its shortcuts; your
settings (%APPDATA%\RanchRadio) and a kept token stay (rr_client.py
clear-token removes the token).

Nothing here transmits. The radio server keeps every transmit gate; this
client is receive-only until -TxDevice names a second cable.

Notes for editors (Windows PowerShell 5.1 traps, learned on Corral Light's
install-windows.ps1, 2026-12-11):
  - Plain ASCII only: 5.1 reads a BOM-less file in the local code page.
  - Never pass "" to a native program (5.1 drops it); build the argument
    list instead.
  - Start-Process -ArgumentList does not quote; paths go in one string,
    each quoted by hand.
  - Die throws rather than exits: under 'irm | iex', exit closes the window.
#>
param(
    [string]$Station = "",
    [string]$Radio = "",
    [int]$Port = 7300,
    [int]$RigctlPort = 4532,
    [string]$RxDevice = "CABLE Input",
    [string]$TxDevice = "",
    [string]$ExpectSha256 = "",
    [string]$Ref = "main",
    [switch]$TrustCert,
    [switch]$Yes,
    [switch]$Uninstall
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$Repo = "cvp1/ranch-radio"
$AppDir = Join-Path $env:LOCALAPPDATA "RanchRadio"
$CodeDir = Join-Path $AppDir "app"
$Venv = Join-Path $AppDir "venv"
$Client = Join-Path $CodeDir "rr_client.py"
$CfgDir = Join-Path $env:APPDATA "RanchRadio"
$Cfg = Join-Path $CfgDir "client.json"
$RunLnk = Join-Path ([Environment]::GetFolderPath("Startup")) "Ranch Radio client.lnk"
$PageLnk = Join-Path ([Environment]::GetFolderPath("Programs")) "Ranch Radio.url"

function Say([string]$m)  { Write-Host "  $m" }
function Ok([string]$m)   { Write-Host "  + $m" -ForegroundColor Green }
function Warn([string]$m) { Write-Host "  ! $m" -ForegroundColor Yellow }
function Step([string]$m) { Write-Host ""; Write-Host "== $m" -ForegroundColor Cyan }
function Die([string]$m, [string]$hint = "") {
    Write-Host "  x $m" -ForegroundColor Red
    if ($hint) { Write-Host "    $hint" }
    throw "Ranch Radio client install stopped: $m"
}

function Read-Native {
    # A native program's stdout and stderr as one string. Under "Stop", 5.1
    # turns each redirected stderr line into a terminating error (the client
    # logs to stderr), so the preference is lowered for the capture only.
    param([string]$Exe, [string[]]$ArgList)
    $ErrorActionPreference = "Continue"
    $o = & $Exe @ArgList 2>&1 | ForEach-Object { "$_" } | Out-String
    $global:RR_LastExit = $LASTEXITCODE
    return $o
}

function Find-Python {
    # The py launcher first (it knows every installed version), then PATH.
    # Returns "exe|arg" as ONE string: a one-element array returned from a
    # function unrolls to its element, and $x[0] of a string is a character.
    $cands = @()
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { $cands += "$($py.Source)|-3" }
    $p = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($p -and $p.Source -notlike "*WindowsApps*") { $cands += "$($p.Source)|" }
    foreach ($c in $cands) {
        $exe, $pre = $c.Split("|")
        $al = @()
        if ($pre) { $al += $pre }
        $al += @("-c", "import sys; print('%d.%d' % sys.version_info[:2])")
        $v = (Read-Native $exe $al).Trim()
        if ($global:RR_LastExit -eq 0 -and $v -match '^3\.(\d+)$' -and [int]$Matches[1] -ge 12) { return $c }
    }
    return ""
}

function Stop-Client {
    $procs = @(Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -like "*rr_client.py*run*" })
    foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    return $procs.Count
}

function New-Shortcut([string]$Path, [string]$Target, [string]$Arguments, [string]$Description) {
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    $s.TargetPath = $Target
    $s.Arguments = $Arguments
    $s.WorkingDirectory = $CodeDir
    $s.WindowStyle = 7
    $s.Description = $Description
    $s.Save()
}

# -- input checks: these values reach a URL, a shortcut and a native program --
if ($Station -and $Station -notmatch '^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$') { Die "-Station '$Station' is not a host name or address" }
if ($Radio -and $Radio -notmatch '^[A-Za-z0-9_-]{1,32}$') { Die "-Radio '$Radio': letters, digits, - and _" }
if ($Ref -notmatch '^[A-Za-z0-9._/-]{1,100}$') { Die "-Ref '$Ref' is not a branch or tag name" }
if ($ExpectSha256 -and $ExpectSha256.Replace(":", "") -notmatch '^[0-9A-Fa-f]{64}$') { Die "-ExpectSha256: 64 hex digits" }
foreach ($d in @($RxDevice, $TxDevice)) { if ($d -match '["%]') { Die "a device name may not contain a quote or %" } }
if ($Port -lt 1 -or $Port -gt 65535 -or $RigctlPort -lt 1 -or $RigctlPort -gt 65535) { Die "ports are 1-65535" }

# -- uninstall -------------------------------------------------------------------
if ($Uninstall) {
    Step "Removing the Ranch Radio client"
    $n = Stop-Client
    if ($n) { Ok "stopped the running client" }
    foreach ($f in @($RunLnk, $PageLnk)) { if (Test-Path $f) { Remove-Item $f -Force; Ok "removed $f" } }
    $trusted = Join-Path $AppDir "trusted-thumbprint.txt"
    if (Test-Path $trusted) {
        $tp = (Get-Content $trusted -Raw).Trim()
        $c = Get-ChildItem Cert:\CurrentUser\Root | Where-Object { $_.Thumbprint -eq $tp }
        if ($c) { $c | Remove-Item; Ok "no longer trusting the station certificate $tp" }
    }
    if (Test-Path $AppDir) { Remove-Item $AppDir -Recurse -Force; Ok "removed $AppDir" }
    Say "Kept: $CfgDir (settings). A kept token: python rr_client.py clear-token before uninstalling, or Credential Manager > Windows Credentials > RanchRadio:<station>."
    return
}

if (-not $Station) { Die "name the station: -Station <its host name or address>" "e.g. -Station mac-shack  (the machine the radio is plugged into)" }

# -- 1. Python ---------------------------------------------------------------------
Step "1. Python 3.12+"
$Py = Find-Python
if (-not $Py) {
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) { Die "no Python 3.12+ and no winget" "Install Python 3.12 from python.org (tick 'Add to PATH'), then run this again." }
    if (-not $Yes) {
        $a = Read-Host "  Install Python 3.12 for this user with winget? [Y/n]"
        if ($a -and $a -notmatch '^[Yy]') { Die "Python is needed" }
    }
    & $winget.Source install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    $Py = Find-Python
    if (-not $Py) { Die "Python installed, but this window cannot see it yet" "Open a new PowerShell window and run this again." }
}
$PyExe, $PyPreArg = $Py.Split("|")
$PyPre = @()
if ($PyPreArg) { $PyPre += $PyPreArg }
Ok ("Python: " + $Py.Replace("|", " "))

# -- 2. the client -----------------------------------------------------------------
Step "2. The client ($Ref)"
New-Item -ItemType Directory -Force -Path $CodeDir | Out-Null
$here = $null
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "rr_client.py"))) { $here = $PSScriptRoot }
if ($here) {
    # Run from a checkout: install what is in it (a developer's branch).
    Copy-Item (Join-Path $here "rr_client.py"), (Join-Path $here "requirements.txt") $CodeDir -Force
    Copy-Item (Join-Path $here "..\constraints.txt") $CodeDir -Force
    Ok "from the checkout at $here"
} else {
    $zip = Join-Path $env:TEMP "ranch-radio-$PID.zip"
    $unz = Join-Path $env:TEMP "ranch-radio-$PID"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/$Repo/archive/$Ref.zip" -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $unz -Force
    $top = Get-ChildItem $unz | Select-Object -First 1
    Copy-Item (Join-Path $top.FullName "windows\rr_client.py"), (Join-Path $top.FullName "windows\requirements.txt"), (Join-Path $top.FullName "constraints.txt") $CodeDir -Force
    Remove-Item $zip, $unz -Recurse -Force
    Ok "downloaded $Repo at $Ref"
}

# -- 3. packages -------------------------------------------------------------------
Step "3. Packages"
$VPy = Join-Path $Venv "Scripts\python.exe"
$VPyw = Join-Path $Venv "Scripts\pythonw.exe"
if (-not (Test-Path $VPy)) { & $PyExe @PyPre -m venv $Venv; if ($LASTEXITCODE) { Die "python -m venv failed" } }
& $VPy -m pip install -q --disable-pip-version-check -r (Join-Path $CodeDir "requirements.txt") -c (Join-Path $CodeDir "constraints.txt")
if ($LASTEXITCODE) { Die "pip could not install the client's packages" }
Ok "aiohttp and sounddevice in $Venv"

# -- 4. sound ----------------------------------------------------------------------
Step "4. Virtual audio cable"
$devs = Read-Native $VPy @($Client, "devices")
if ($devs -like "*$RxDevice*") { Ok "receive goes to '$RxDevice'" }
else {
    Warn "no sound device named like '$RxDevice'. Install VB-CABLE (https://vb-audio.com/Cable/), restart, and run this again."
    Warn "The client still installs; it starts carrying audio once the cable is there."
}
if ($TxDevice) {
    if ($devs -like "*$TxDevice*") { Ok "transmit audio from '$TxDevice'" }
    else { Warn "no sound device named like '$TxDevice' (transmit needs a second cable)" }
} else { Say "transmit: off (receive-only; -TxDevice turns it on)" }

# -- 5. pair -----------------------------------------------------------------------
Step "5. Pair with $Station"
$pairArgs = @($Client, "pair", "--station", $Station, "--port", "$Port", "--rigctl-port", "$RigctlPort", "--rx-device", $RxDevice)
if ($Radio) { $pairArgs += @("--radio", $Radio) }
if ($TxDevice) { $pairArgs += @("--tx-device", $TxDevice) }
if ($ExpectSha256) { $pairArgs += @("--expect-sha256", $ExpectSha256) } elseif ($Yes) { $pairArgs += "--yes" }
& $VPy @pairArgs
if ($LASTEXITCODE) { Die "not paired" "Check the station is running and reachable: https://${Station}:$Port/" }

# -- 6. check ----------------------------------------------------------------------
Step "6. Check"
$out = Read-Native $VPy @($Client, "check")
Write-Host $out
if ($global:RR_LastExit) { Warn "the check did not pass (above); the client is installed and retries on its own" }
if ($TxDevice -and $out -like "*role readonly*") {
    Warn "the station gives this PC read-only: it hears, but its transmit audio is dropped"
    $a = "n"
    if (-not $Yes) { $a = Read-Host "  Keep the station's operator token now (Credential Manager)? [y/N]" }
    if ($a -match '^[Yy]') { & $VPy $Client set-token }
}

# -- 7. Startup ----------------------------------------------------------------------
Step "7. Run at sign-in"
$n = Stop-Client
New-Shortcut $RunLnk $VPyw "`"$Client`" run" "Ranch Radio client: the station's radio audio for this PC's apps"
Start-Process -FilePath $VPyw -ArgumentList "`"$Client`" run" -WorkingDirectory $CodeDir -WindowStyle Hidden
Start-Sleep -Seconds 3
$st = Read-Native $VPy @($Client, "status")
if ($global:RR_LastExit) { Warn "the client did not start: see $AppDir\client.log" } else { Ok ("running" + $(if ($n) { " (restarted)" } else { "" })) }

# -- 8. Start menu ---------------------------------------------------------------------
Step "8. Start menu"
Set-Content -Path $PageLnk -Encoding ASCII -Value @("[InternetShortcut]", "URL=https://${Station}:$Port/")
Ok "'Ranch Radio' opens https://${Station}:$Port/"

# -- W0: trust the certificate for Edge's "Install as app" -----------------------------
if ($TrustCert) {
    Step "Trust the station's certificate (this user)"
    $X509 = "System.Security.Cryptography.X509Certificates"
    $pem = Join-Path $CfgDir "station.pem"
    $caPem = Join-Path $CfgDir "station-ca.pem"
    $cert = New-Object "$X509.X509Certificate2" -ArgumentList $pem
    $bc = $cert.Extensions | Where-Object { $_ -is [System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension] }
    if ($bc -and $bc.CertificateAuthority) { Die "the station's certificate is a CA certificate; refusing to trust it" "Give the station a CA:FALSE certificate first." }
    $san = $cert.Extensions | Where-Object { $_.Oid.Value -eq "2.5.29.17" }
    $names = if ($san) { $san.Format($false) } else { "" }
    if ($names -notmatch ("(DNS Name=|IP Address=)" + [regex]::Escape($Station) + "(,|$)")) { Die "the certificate does not name $Station ($names)" }
    $sha = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($cert.RawData)).Replace("-", "").ToLower()
    $pinned = ((Get-Content $Cfg -Raw | ConvertFrom-Json).cert_sha256)
    if ($sha -ne $pinned) { Die "station.pem is not the pinned certificate; run this again" }

    # Windows anchors trust only at a self-signed certificate. A self-signed
    # leaf is trusted itself. A leaf issued by the station's LAN CA needs that
    # CA, and a CA trusted here could vouch for any site, so only one that is
    # limited to the station's own names is accepted: CA:TRUE, pathlen 0, a
    # critical Name Constraints extension, self-signed, and the pinned leaf
    # chaining to it (macos/install-webapp.sh's rule, 2026-10-14; the leaf
    # alone in Root left Edge saying not secure on GamePC, 2026-12-13).
    if ($cert.Subject -eq $cert.Issuer) {
        $anchor = $cert
        $anchorFile = $pem
        $what = "the station's certificate"
    } else {
        if (-not (Test-Path $caPem)) { Die "the station did not send the CA that issued its certificate" "Run this again; if it repeats, the station's cert.pem lacks its CA." }
        $ca = New-Object "$X509.X509Certificate2" -ArgumentList $caPem
        $cbc = $ca.Extensions | Where-Object { $_ -is [System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension] }
        $nc = $ca.Extensions | Where-Object { $_.Oid.Value -eq "2.5.29.30" }
        if (-not $cbc -or -not $cbc.CertificateAuthority) { Die "the certificate after the station's is not a CA" }
        if (-not $cbc.HasPathLengthConstraint -or $cbc.PathLengthConstraint -ne 0) { Die "the station's CA may issue other CAs (pathlen is not 0); refusing to trust it" }
        if (-not $nc -or -not $nc.Critical) { Die "the station's CA is not limited to the station's names (no critical Name Constraints); refusing to trust it" "Trusting it would let it vouch for any site." }
        if ($ca.Subject -ne $ca.Issuer) { Die "the station's CA is not self-signed; nothing here to anchor" }
        $chain = New-Object "$X509.X509Chain"
        $chain.ChainPolicy.RevocationMode = "NoCheck"
        $chain.ChainPolicy.VerificationFlags = "AllowUnknownCertificateAuthority"
        [void]$chain.ChainPolicy.ExtraStore.Add($ca)
        [void]$chain.Build($cert)
        if ($chain.ChainElements.Count -lt 2 -or $chain.ChainElements[1].Certificate.Thumbprint -ne $ca.Thumbprint) { Die "the station's certificate does not chain to the CA it sent" }
        $anchor = $ca
        $anchorFile = $caPem
        $what = "the station's LAN CA (limited to: " + $nc.Format($false).Replace("`r", " ").Replace("`n", " ") + ")"
    }
    $trusted = Join-Path $AppDir "trusted-thumbprint.txt"
    if (Test-Path $trusted) {
        # An earlier run trusted something else (the leaf, before 2026-12-13): take back only that.
        $old = (Get-Content $trusted -Raw).Trim()
        if ($old -and $old -ne $anchor.Thumbprint) {
            $c = Get-ChildItem Cert:\CurrentUser\Root | Where-Object { $_.Thumbprint -eq $old }
            if ($c) { Say "Removing what an earlier run trusted ($old); Windows may ask (Yes)."; $c | Remove-Item; Ok "removed $old" }
        }
    }
    Say "Trusting $what"
    Say "Windows will ask you to confirm (Security Warning: Yes)."
    Import-Certificate -FilePath $anchorFile -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
    Set-Content -Path $trusted -Encoding ASCII -Value $anchor.Thumbprint
    Ok "trusted; restart Edge, open https://${Station}:$Port/, then ... > Apps > Install this site as an app"
}

Write-Host ""
& $VPy $Client info
Write-Host ""
Ok "done. Status: & '$VPy' '$Client' status    Log: $AppDir\client.log"
