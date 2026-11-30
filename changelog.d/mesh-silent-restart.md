### Fixed

- A Meshtastic node whose link stays connected but passes nothing on (seen over Bluetooth) is reconnected once on its own after 20 minutes of silence. If it is still silent, /healthz reports it as before, counted from when the silence began, so the reconnect cannot hide a dead link.
