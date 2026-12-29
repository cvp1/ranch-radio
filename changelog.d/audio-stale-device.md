### Fixed

- macOS: receive audio comes back by itself after the radio's USB sound card is unplugged and plugged in
  again. The server kept the card's old id and every Listen was silent until it was restarted. The page's
  voice and the station's CW ID reopen the card the same way. The radio page now says "No audio from the
  radio" when Listen is on and nothing arrives.
