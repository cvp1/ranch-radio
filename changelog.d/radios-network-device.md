### Fixed

- `ranch-radio radios` lists a network radio (`device` set to `host:port`) with an empty device instead of skipping it, and the Omarchy bar's `radio-server` reads an empty device as a radio with no node to wait for: it starts and restarts that radio's server and shows its state like any other.
