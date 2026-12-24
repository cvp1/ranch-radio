### Added

- Antenna switch: a `by_band` rule picks each band's usual antenna when the radio settles on another band, marked **auto** on the chip and in the flip log; one set by hand stands until the next band change.

### Fixed

- A QSO made on another radio (the `rigs` map, by its `MY_RIG`) no longer gets the JTDX radio's antenna.
