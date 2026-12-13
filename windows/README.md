# Ranch Radio on a Windows PC

Use a station's radio from WSJT-X, JTDX, VarAC or VARA HF on Windows. The
radio stays plugged into the station (a Mac or a Linux machine). This PC gets:

- **its audio**, through a virtual audio cable, from the small client here;
- **its tuning and PTT**, from the app's own Hamlib "NET rigctl" setting,
  straight to the station's rigctl port.

```
radio ──USB──> station (Ranch Radio) ──LAN──> Windows PC
                    /r/<radio>/audio  ──> rr_client.py ──> CABLE Input ──> app
                    rigctl :4532      <────────────────────────────────── app
```

The client is **receive-only** until you name a transmit cable. Even then the
station decides: it plays this PC's audio only while the app holds PTT over
rigctl, under the radio's time limit, and never while STOP TX is latched.

## Install

1. Install [VB-CABLE](https://vb-audio.com/Cable/) and restart. Receive needs
   only this one cable.
2. In PowerShell (a normal window, not admin):

   ```powershell
   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/cvp1/ranch-radio/main/windows/install.ps1))) -Station mac-shack
   ```

   It installs Python 3.12 if missing, shows the station certificate's
   SHA-256 for you to compare with the station's
   (`openssl x509 -in certs/cert.pem -noout -fingerprint -sha256` there), pins
   it, checks five seconds of audio and the radio's frequency, and starts the
   client at each sign-in.
3. Set up the app as the installer's last lines say. For WSJT-X or JTDX:
   **Radio:** Hamlib NET rigctl, server `mac-shack:4532`, PTT method CAT.
   **Audio input:** CABLE Output.

<details>
<summary><b>Options, transmit, the page as an app, removing it</b></summary>

| Option | What it does |
|---|---|
| `-Radio ic7300` | which radio, when the station has more than one |
| `-RigctlPort 4532` | that radio's rigctl port on the station |
| `-TxDevice "CABLE-A Output"` | transmit: the recording end of a **second** cable (VB-CABLE A+B or Hi-Fi Cable); the app's audio output goes to that cable's playback end |
| `-ExpectSha256 <hex>` | pair without a prompt, only if the certificate matches |
| `-TrustCert` | trust the station for this Windows user, so Edge shows it secure and offers *Apps > Install this site as an app*. A self-signed station certificate is trusted itself; one issued by the station's LAN CA (`certs/ca`) needs that CA, which is trusted only when it is limited to the station's own names (critical Name Constraints, pathlen 0), so it cannot vouch for any other site. Refused for a certificate that does not name the station. Restart Edge afterwards |
| `-Ref <branch>` | install another branch |
| `-Uninstall` | stop and remove the client and its shortcuts; settings and a kept token stay |

**A station in read-only LAN mode** (`auth.mode` in its host file) lets this
PC listen but drops its transmit audio. Keep the operator token in Windows
Credential Manager: `rr_client.py set-token` (the installer offers it). It is
never written to a file or a command line.

**Commands** (`%LOCALAPPDATA%\RanchRadio\venv\Scripts\python.exe
%LOCALAPPDATA%\RanchRadio\app\rr_client.py <command>`): `check`, `status`,
`devices`, `info`, `pair`, `set-token`, `clear-token`. The log is
`%LOCALAPPDATA%\RanchRadio\client.log`.

**A new certificate on the station** (it was remade): the client refuses it
and says so in the log. Run the installer again to pin the new one.

</details>
