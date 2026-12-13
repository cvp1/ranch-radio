### Added

- The BBS can share the Mesh add-on's node: `"node": "mesh"` in place of `"port"` runs it on the station's own Meshtastic node, with no second radio. On that node it answers only DMs that are a whole BBS command; a friend's ordinary message gets no reply and stays in the chat. The commands and the BBS's replies stay out of the chat and its log.
- `"commands_only": true` gives a BBS on a node of its own the same rule, with no welcome on first contact.
