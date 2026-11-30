### Changed

- **Operate fits a laptop screen.** Under 1500 px wide the mode's two panes
  were always one over the other beside the radio, whatever the height: on a
  1366 x 700 screen that left each 232 px, three Roster rows. Under 900 px
  high the radio now has one pane beside it at full height (509 px on that
  screen, and wider: 759 px against 599), and the pane's head has a tab for
  each of the mode's panes (Roster and Map, CW and QSO, QSO and Map). The
  choice is remembered per mode. Taller or wider windows are as before.

### Fixed

- **STOP TX no longer takes a second row of the rig bar on a laptop.** With
  four radios the bar did not fit 1366 px, and STOP TX wrapped under it on
  every view. A handheld's entry (the UV-PRO add-on's) now gives way first:
  what does not fit of it is left out whole (its level and meter, then band
  and mode, then its frequency), its name always stays, and ON AIR stays
  beside the name. So the bar also keeps to one row while the focus radio
  transmits and its own entry grows by ON AIR and Release TX (at 1280 px that
  had moved the page down and back with every transmission). The bar wraps
  only when even the name does not fit.
- **The Roster's table fits its pane.** Beside the radio and the Map in a
  1536 px window (a 388 px pane) the Need column ran off the edge: there the
  cells now sit closer and the bearing gives way. In a pane around 730 px
  (the laptop layout above) the raw message ran off instead: from 720 to
  840 px the message and its age are left out and the other eight columns
  show.
- **The station's name and the clock no longer break onto two lines** in a
  window around 1280 px wide, which made every view's header taller. The
  callsign beside the name shortens first.
