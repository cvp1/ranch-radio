### Fixed

- **The rig bar keeps to one row while the focus radio transmits.** On the
  air its entry grows by ON AIR and Release TX, and in a window under 1280 px
  with four radios that pushed STOP TX onto a second row for the length of
  every transmission, moving the whole page down and back (a 1920 x 1080
  laptop at 1.5x scale is a 1256 px window). The other HF radios' entries now
  give way too, after a handheld's: each gives up its frequency (or the
  "offline" or "no answer" that stands there) and keeps its name. A radio
  that is on the air, latched by STOP TX or armed for Winlink never gives
  anything up. Measured on a four-radio station with ON AIR showing: one row
  from 1140 px up; it was two rows under 1280.
