### Fixed

- **The Shack no longer draws a radio that isn't answering as if it were live.** When a radio's server is up and the radio is silent (switched off, the cable out), its card showed the last dial in the big digits with a full S-meter and its scope, and the on-air row could say ON AIR for it, because an app on rigctl can still move that dial and key it. The card now says **no answer** and names the last dial as that; the on-air row says the radio's state is not known, and why. The rig bar already said "no answer".
