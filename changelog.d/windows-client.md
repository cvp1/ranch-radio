### Added

- **A Windows client.** WSJT-X, JTDX, VarAC or VARA HF on a Windows PC can use
  a station's radio: `windows/install.ps1` sets up a small client that carries
  the radio's audio to a virtual audio cable (VB-CABLE), while the app tunes
  and keys over its own Hamlib NET rigctl to the station. The station's
  certificate is pinned at install and checked on every connect. The client
  is receive-only unless a second cable is named for transmit, and the radio
  server keeps every transmit gate (PTT over rigctl, the time limit, STOP TX).
  `-TrustCert` also lets Edge install the station's page as an app. See
  `windows/README.md`.
