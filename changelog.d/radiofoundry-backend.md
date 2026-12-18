### Added

- **MD-UV390 on RadioFoundry firmware.** The OpenGD77 add-on now also drives the same radio running RadioFoundry (radiofoundry.org), found by its USB maker or set with `"firmware": "radiofoundry"`. There, what the radio is on is read from the radio itself, the screen comes over its debug link, and zone, channel and VFO changes are live (no restart), each read back before it's called done. OpenGD77's settings, memory backups and clock are refused with a notice on RadioFoundry, since that firmware would accept them and change nothing. Nothing in it keys the radio.
