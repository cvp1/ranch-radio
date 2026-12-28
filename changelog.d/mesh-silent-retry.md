### Fixed

- Mesh: a node that stays connected but passes nothing on is now reconnected again and again, after
  20 minutes, then 20, 40 and every 60, until a packet arrives. It was tried only once, so a radio
  fixed later stayed cut off until someone restarted the bridge. `/healthz` keeps saying so throughout.
