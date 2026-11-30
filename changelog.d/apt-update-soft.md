### Fixed

- **CI: a broken package repository on the runner no longer fails a job before
  any test runs.** `apt-get update` fails when any repository the runner image
  lists does not answer, including ones Hamlib never comes from: on 2026-11-30
  a shard died in setup on a 403 from one of them. The update is now tried
  twice and may fail with a warning; the install that follows still fails the
  job if a package can't be had.
