### Added

- The Xiegu X6200 (OpenX6X00) shows the radio's own spectrum and waterfall, the same 100 kHz its screen shows, read from the radio's remote server (port 50002) beside TCI. Until that server answers, and again if its frames stop, the page draws the audio passband as before. The radio keeps its span: the page offers no span or CENTER/FIXED for it. This connection only ever sends `screen 0` and `panel 1`; it never works the radio.
- Theme "X6200 (OpenX6X00)": the radio's RF.Guru look (near-black, slate, gold), with the waterfall in the radio's own palette. A theme can now set the waterfall's colours (`--wf-stops`); the others keep the page's own.

### Fixed

- The X6200's waterfall no longer looks nothing like the radio's: it was a 3 kHz picture of the receive audio, not the radio's spectrum.
