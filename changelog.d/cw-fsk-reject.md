### Changed

- CW tab: RTTY and other two-tone FSK signals no longer show up as a pair of
  "CW stations" full of E, I and T. The skimmer recognises a signal's mark and
  space by their power moving in opposite step, 100–1000 Hz apart and at the
  same level, and hides both; a channel whose recent text is almost all
  one-element sounds (E I S H 5 T) or unreadable characters is hidden too. A new
  channel waits one second before showing anything so the pair can be matched;
  its text is held, not lost.
