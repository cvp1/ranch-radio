### Added

- A radio can drive an amplifier with its drive capped: host file `radios[].amp`
  (`{"name": "XPA125B", "max_drive_watts": 2.5}`). Every power set stops at the cap;
  a power over it, turned up at the radio or not yet reported, is lowered and keying is
  refused until it reads back under; a keyed radio measuring over 1.4x the cap for half a
  second is unkeyed. The page names the amp and reads its meters as Drive and SWR in.
