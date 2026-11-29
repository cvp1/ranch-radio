### Changed

- **HF Winlink connects use the license class of the call that logs in.**
  The station looks up Pat's MyCall in the FCC license database (through
  callook.info, kept 24 hours) and checks an ARDOP or VARA HF connect against
  that class's data sub-bands (47 CFR 97.301, 97.305(c)): Amateur Extra may
  use the bottom 25 kHz of 80, 40, 20 and 15 m too (e.g. 14.000-14.025 MHz);
  Advanced and General as before; Technician and Novice only 10 m
  (28.0-28.3 MHz), since they may send only CW on 80, 40 and 15 m. When the
  class can't be found (offline, a club or non-US call) the station uses
  General's sub-bands, as before. The refusal names the class.
  **Host file:** `winlink.license_lookup` (absent: on; `false`: off, General
  for every call; `{"url": "...{call}..."}` for another lookup), or
  `winlink.license_class` (`"extra"`, `"advanced"`, `"general"`,
  `"technician"`, `"novice"`) to state the class yourself, with no lookup.
