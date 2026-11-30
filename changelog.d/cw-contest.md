### Changed

- CW tab: contest code sent fast enough that its word gaps read as letter gaps is split back into words: "CQTESTK7GM" shows as "CQ TEST K7GM", "TESTED7W" as "TEST ED7W", "5NN5" as "5NN 5". A word is split only when every piece is CQ, TEST, DE, TU, 5NN, 599, a whole callsign or the exchange number after 5NN; anything else ("TESTED", noise) is left as decoded. The callsigns under each card are found through the split, so a contest CQ no longer lists fragments like "TK7G".
- CW tab: a strong CW signal with a weaker copy of itself keyed in step (key clicks, an image) a few hundred hertz away now shows once, on its own card. Before, a copy within 20 dB was taken for voice and hid the signal as well, and a noisy copy could split one station across several cards.
