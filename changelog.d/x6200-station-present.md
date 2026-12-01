### Fixed

- A network radio (a Xiegu X6200 on OpenX6X00, `device` set to `host:port`) is listed on the station page and offered to peer stations. The station looked for its `device` as a file, never found one, and left the radio out though its server was running.
