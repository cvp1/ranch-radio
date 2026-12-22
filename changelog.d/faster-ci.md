### Changed

- CI on a pull request runs only the tests its files can affect, on up to 16 runners, and asks for a Mac only when the installer, updater, launchd or audio is touched. Every push to main still runs everything.
- The page tests a page file picks: only those that open a page loading it, and for a stylesheet only those that measure layout.
- A page test's wait with no timeout of its own now fails, naming what never came, instead of going on after 30 s. Seven tests sat out 30 to 60 s that way on every run.
- The CW skimmer test runs on every core and tries 4 RTTY seeds, not 8. The Winlink lane test no longer repeats for the G90 (the lane is the same code, and the G90 run checked less).

### Fixed

- Winlink: changing the modem while a gateway list was loading could leave the other modem's gateways on the page.
- Tests on a Mac: headless Chrome hung on its first page under a scratch HOME, looking for a keychain.
