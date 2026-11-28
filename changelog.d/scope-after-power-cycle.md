### Fixed

- IC-7300: the spectrum comes back after the radio is switched off and on while its USB port stays open. The radio powers up with scope output off, and the server only turned it on when it opened the port, so the page sat on "Waiting for scope data…" until the server was restarted (seen 2026-11-28). When a silent radio answers again, the server now turns scope output back on and logs `radio answering again: scope output back on`.
