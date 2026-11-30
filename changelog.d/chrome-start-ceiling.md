### Fixed

- **Tests: a page test no longer fails because Chrome was slow to start.** The
  page tests gave Chrome 30 s to open its DevTools port. On a fresh CI runner
  the first launch can take longer, and a shard whose first test was a page
  test failed before loading a page (twice on 2026-11-30, passing on a
  re-run). The ceiling is 90 s; a Chrome that exits still fails at once.
