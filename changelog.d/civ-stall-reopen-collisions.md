### Fixed

- A CI-V radio that goes quiet with its USB port still open no longer leaves the page on "Radio not responding" until a restart: after 10 s of silence the radio server reopens the port, waiting longer each time (up to a minute) while the radio stays silent. It never reopens while its own transmission is on the air or queued, or during an ATU tune it started.

### Added

- CI-V collision handling: the radio server waits for the radio to finish a frame before starting its own, counts the radio's jammer code (`FC FC`) and logs collisions at most once a minute, and sends a PTT frame a collision hit once more. A jammed key-down is not resent after STOP TX, or when another frame is already queued behind it. `/healthz` shows `civ_reopens` and `civ_collisions`.
