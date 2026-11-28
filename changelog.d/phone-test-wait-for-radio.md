### Fixed

- CI: `phone_remote_page_test` no longer fails at random on "Radio opens the focus radio". It clicked the station's Radio tab as soon as the station's hub was connected, which on a slow runner was before the radio had joined, when the tab is still a placeholder. It now waits for the tab to link to the radio. This failure had turned main red on 2026-11-27 and 2026-11-28.
