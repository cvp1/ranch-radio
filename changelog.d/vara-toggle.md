### Added

- The Winlink page can switch the VARA HF modem between xara and Mercury HF (a Mac with Mercury set up). Picking the other modem shows the plan first: its steps, the two edits to Pat's config, and anything busy right now by name ("IC-7300 has 1 rigctl client connected (JTDX, WSJT-X...)"), or doctor's build recipe when Mercury HF isn't built. Switch runs exactly that plan, refused if the host file, Pat's config or a radio changed since. The switch runs as its own one-shot agent (`org.ranch-radio.vara-switch`, loaded by install, started only by the page), because it restarts the station; the page reads its progress from disk and repaints after the restart, ending with "Mercury HF ready" / "VARA HF (xara) ready" or the switch's own stop line in the bell. Operator pages only.
- `ranch-radio vara-backend <xara|mercury> --apply --edit-pat` writes Pat's `varahf.addr` and `service_codes` (MERCURY added for Mercury HF, removed going back only if ranch-radio added it) before restarting Pat: a dated copy beside Pat's config first, temp + replace, read back; a write that doesn't read back puts the original back and stops with VARA HF still refused. Without the flag nothing changes.
- `ranch-radio doctor` checks the switch agent is installed on a Mac with Mercury HF.
- The switch is bound to what the page approved: the agent re-checks the host file, Pat's config and its two edits, the pending state and Mercury HF's build (executable, bind patch) under the host-file lock before it changes anything, and refuses with nothing changed if any of them moved. One switch at a time across pages; a request the agent never picked up expires on disk.
- Pat's config edit refuses duplicate keys and two spellings of a field Pat reads, refuses when Pat would still refuse VARA HF after the edit (checked at plan time), edits a symlink's target, and loses to an operator's save that lands mid-edit.

### Changed

- `ranch-radio update --apply` refuses while a VARA HF modem switch is queued, running or holding its fence, and the switch refuses while an update runs; a rollback never boots out the switch agent.
- The CLI's `vara-backend --apply` now takes the same exclusion as the page's switch (never during an update), and the switch's first idle check includes the station, before anything is booted out.
