### Changed

- Roster: a click on a callsign, or on a row, opens its call card and no longer asks JTDX to answer. Each row has its own **Reply** button ("Reply to N9ABC in JTDX"), enabled only for a decode on the current band and mode, under 60 s old, on a page that may operate; it is checked again when pressed, and the station still decides.
- The Shack's Now: a station opens its call card, with the Reply inside it; the chip itself sends nothing.
- The Roster's filters and alert stay put (and keep the keyboard) while JTDX's decodes update the table.

### Fixed

- A Roster filter checkbox lost keyboard focus on every update from JTDX.
- A blocked or corrupt saved Roster filter setting no longer stops the tab; the defaults are used and this visit's choices are kept.

### Security

- A Reply is not offered after the station's connection drops until fresh decodes arrive, nor on a read-only page.
