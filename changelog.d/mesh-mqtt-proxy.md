### Added

- A Meshtastic node with no Wi-Fi can feed a community map: with `"uplink"` in the host file's `mesh` block, the station carries the node's own MQTT uplink to that broker (the phone apps' "client proxy"). Uplink only, and only the channels listed in `"uplink_channels"`; nothing from the broker reaches the mesh.
