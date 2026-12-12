### Changed

- Operate works at every window size. Under 1100 px it used to send you to the
  Shack; now a narrower window shows the radio beside one of the mode's panes,
  and a phone shows one pane at a time. A row of buttons over the panes
  (Radio first) picks which, and replaces the tabs that were in each pane's
  head on a short laptop screen. The pane you pick is still remembered per mode.

### Fixed

- Holding PTT (Space) in the radio pane while the window narrows so that the
  radio pane hides now releases PTT: focus moves to the pane buttons, and the
  radio's page unkeys on losing focus as it does anywhere else.
