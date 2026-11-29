### Added

- **A UV-PRO or UV-50PRO in the rig bar and the Shack, like the HF radios.**
  The `uvpro` add-on gets a chip in the station's rig bar with its channel,
  frequency, mode, band, an RSSI meter and ON AIR while it transmits. Its
  Shack card shows the frequency large and a meter, as the HF radios' cards
  do. The chip only shows the radio. It never becomes the focus radio, the
  bar can't tune it, and STOP TX all HF doesn't reach it: the packet hub's
  Off is still the way to stop it. A station with only this radio shows the
  bar without STOP TX. A new `"label"` (for example `"UV-50PRO"`) names the
  radio on its tab, card and chip; the default is still `UV-PRO`.
