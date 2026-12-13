### Added

- `ranch-radio post-office`: set up a BBS post office and link it to another without editing the host file or handling key files. `setup NAME` names it; `invite --addr HOST:PORT` prints a one-time code holding the link's key (hand it over in person or by a message app you trust); the other operator's `join CODE` writes their side and prints a reply code; your `join REPLY` finishes it; `check` tries each link live and says what's wrong in plain words. Host-file changes are dry runs until `--apply`.
- `./install.sh --no-radio` (`ranch-radio init --no-radio`): a station with no radio, for a machine that only runs add-ons such as a BBS post office.
- BBS post offices can run as a hub: `post-office setup NAME --relay` on the one with a public address, `--dial-only` on the rest. A dial-only post office opens no port; it checks in with the hub every minute, hands over its mail and collects what's waiting, and sends mail for any other post office through the hub. The station page says when a dial-in post office hasn't checked in.
- BBS post offices, after an independent review:
  - Winlink skeds:
    - An unattended ax25 sked now needs a frequency inside the VHF/UHF packet sub-bands (never HF, never APRS).
    - Radio mail stays queued until Pat has actually sent it, so a sked that never happens loses nothing.
    - Batches carry mail meant for post offices past the hub.
    - Radio mail more than 6 days old is refused.
    - One long session no longer delays another peer's sked.
  - Only your hub may pass on other post offices' mail or directories.
  - Mail the hub can't deliver goes back to the post office it came from.
  - Mail refused while a mailbox's key is offline is taken on the retry instead of lost.
  - One address can't hold all of a public hub's connections.
  - Federation errors show on /healthz instead of stopping it silently.
