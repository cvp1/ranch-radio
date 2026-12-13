### Fixed

- **The changelog fold works again.** Five changelog.d fragments had a bullet before any `###` heading, so `tools/changelog_fold.py` refused them all; they now have headings, and `tests/changelog_fold_test.py` checks every fragment in the tree parses.
