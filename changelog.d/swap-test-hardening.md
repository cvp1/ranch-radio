### Fixed

- VARA HF modem switch: when a rolled-back Pat config edit is saved over by someone just after the original goes back, the message says their version stays, instead of advising a `cp` of the backup over it.
- The atomic-swap test now fails on Linux, as it does on macOS, if the swap call doesn't work, instead of skipping.
