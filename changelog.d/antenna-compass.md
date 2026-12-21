### Added

- The antenna compass (`/compass`, from the antenna panel): every antenna's modeled pattern on a
  compass rose, by band and elevation, with antennas and up to four elevations toggled, a hover
  readout at any bearing, marked places and a table. Its data is the advice file's optional
  `patterns` block, served on `GET /compass/data`, never over the page's WebSocket.
