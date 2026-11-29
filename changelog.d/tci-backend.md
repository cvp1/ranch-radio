### Added

- Rig `openx6200`: a Xiegu X6200 running the OpenX6X00 firmware, driven over its TCI server on the LAN (`tci.py`). Frequency, mode (DATA as digu/digl), AGC and drive; S-meter, power and SWR; receive audio to the page and the page's microphone to the radio, all on the one WebSocket. No USB cable or sound card. `device` is the radio's `host[:port]` (50001 by default). Built from OpenX6X00's TCI server source and tested against a fake of it, not yet on a radio. The radio asks on its own screen before Ranch Radio's first transmission.
- On Linux, a radio whose `device` isn't under `/dev/` (a network radio) gets units that don't bind to a device, and `doctor` doesn't look for one.
