### Added

- `ranch-radio post-office`: set up a BBS post office and link it to another without editing the host file or handling key files. `setup NAME` names it; `invite --addr HOST:PORT` prints a one-time code holding the link's key (hand it over in person or by a message app you trust); the other operator's `join CODE` writes their side and prints a reply code; your `join REPLY` finishes it; `check` tries each link live and says what's wrong in plain words. Host-file changes are dry runs until `--apply`.
- `./install.sh --no-radio` (`ranch-radio init --no-radio`): a station with no radio, for a machine that only runs add-ons such as a BBS post office.
