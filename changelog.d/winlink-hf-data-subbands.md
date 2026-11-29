### Fixed

- **HF Winlink connects are checked against the data sub-bands.** An ARDOP or
  VARA HF (and Mercury HF) connect URL's frequency had only to be inside an
  amateur band, so a gateway or peer typed on 14.200 MHz (phone) was dialled.
  Now the whole signal (the dial plus 0-3 kHz) must sit in an RTTY/data
  sub-band at General privileges (47 CFR 97.305(c)), the same table the
  attended HF listen window uses; 60 m (channelised) is refused. A URL with
  no frequency is unchanged: Pat keeps the radio's dial.
