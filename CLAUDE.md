# Ranch Radio — agent brief

Read this before touching code. It is the map the README does not give:
where things live, the rules that bite, and how to run only what you changed.
The README is for operators; CONTRIBUTING.md is the pull-request flow.

## What this is

A browser control panel for amateur radio transceivers on a LAN, plus optional
modules (Winlink, Meshtastic, MeshCore, APRS packet, handheld control). Python
3.12+, aiohttp, plain JS, no build step. Two hosts in the wild: a Mac with one
radio, a Linux station with several; both run the same two processes: one
`server.py` per radio (loopback, behind the station) and one `station.py` (the
page at 7300). Changes reach a radio only when the operator runs
`ranch-radio update --apply` there; nothing pulls on its own.

## The map

| Layer | Files | Role |
|---|---|---|
| Rig control | `radio.py` `rigs.py` `civ.py` `qmx.py` `hamlib_rig.py` `tci.py` `sim.py` | state model, rig profiles (`rigs.PROFILES`), CAT backends, the simulator; `tci.py`: a network radio's TCI server (OpenX6X00 on a Xiegu X6200), control and audio on one WebSocket, its `audio` standing in for `AudioBridge` |
| Radio server | `server.py` (`Station`) `rigctl_server.py` `audio.py` `tx_audio.py` `codec_level.py` `station_id.py` `mercury_id.py` `cw_id.py` `modem_status.py` `webguard.py` `logcap.py` `winlink_tail.py` | one process per radio: its page, WebSocket, audio, rigctl port, the Winlink lane and TX gates, the modems' status from their logs; `winlink_tail.py` holds a Winlink transmit armed until the modem's station ID is out (split from `winlink.py` so this process doesn't load the Winlink stack); `mercury_id.py`: the station's own CW ID on Mercury HF's lane (Mercury sends none), rendered by `cw_id.py` (pure); `vara_fence.py`: the VARA backend switch's fence and pending state, read here and by the station (stdlib only); `mercury_tnc.py`: Mercury HF's listeners, checked loopback-only before every Mercury arm and by doctor, and its pinned INI (stdlib only: render reads it) |
| Station | `station.py` (`Station`) `station_peers.py` `station_peers_config.py` | one per host, both OSes: the page, Pat (sessions arm a radio's lane over its WebSocket: `RemoteLane`), Mesh, packet tab, add-ons, Modules; Linux adds a shared rigctl port. `station_peers.py`: other stations' radios on the LAN (`station.peers`), listed as `<radio>@<peer>` and proxied through that station with its certificate pinned, never this station's rigctl port, Winlink or JS8 radio; `station_peers_config.py`: their host-file check (stdlib only, because `ranch_radio/render.py` checks it); `antennas.py`: which HF antenna each radio's mechanical coax switch is on, as the operator says (host file `antennas`): its state and flip log, the MY_ANTENNA logsync stamps on JTDX QSOs, the model's advice file (stdlib only: render checks the block; the station loads it by name) |
| Packet | `tnc_hub.py` `ax25*.py` `aprs*.py` `digi.py` `igate*.py` `bt_rfcomm.py` `direwolf_tnc.py` | the APRS/Winlink packet hub and its TNCs |
| Winlink | `winlink.py` `vara_chat.py` `pat_config.py` `listen_plan.py` `license_class.py` `p2p_directory.py` `p2p_directory_config.py` `p2p_intake.py` `ardop/` | runs Pat; the lane and codec level above are core. `license_class.py`: the FCC license class of Pat's MyCall (callook.info, host file `winlink.license_lookup`, or stated in `winlink.license_class`), which picks the HF data sub-bands a connect may use (`listen_plan.HF_DATA_BY_CLASS`; unknown is General; stdlib only, because render checks the block). `p2p_directory*.py`: the read-only P2P directory behind the Peer picker, and its host-file block (stdlib only, because `ranch_radio/render.py` checks it); `p2p_intake.py`: the maintainer's listing requests from Pat's inbox; `vara_chat.py`: the VARA Chat tab's engine (add-on `varachat`), which takes xara from Pat while chat mode is on and keys only through the radio's VARA lane (`station.RemoteLane.open`); `ardop/`: the ARDOP modem build and patches; `mercury/`: the one patch Mercury HF is built with (its listeners on loopback), pinned in `mercury/UPSTREAM` |
| Mesh | `mesh.py` `mesh_convs.py` `mesh_bridge.py` `mesh_feed.py` `mesh_uplink.py` `meshcore_bridge.py` `mesh_stats.py` `mesh_scan.py` | Meshtastic and MeshCore bridges (own venvs); `mesh_uplink.py` carries a node's own MQTT uplink to a community broker (client proxy; uplink only, listed channels only); `mesh_convs.py` keeps the Mesh tab's conversation state (archive, mute, pin, read) and its delete trash; `mesh_stats.py` adds up what the node hears for the Health view (pure, no I/O); `mesh_scan.py` lists the radios in USB and Bluetooth reach for the tab's "Find radios" (the nodes' venv; opens nothing); `bbs_core.py` the BBS add-on's mailbox, bulletins, command language and new-mail notices (pure: stdlib and its SQLite file; `addons/bbs.py` runs it on a node of its own through `mesh_bridge.py`, or with `"node": "mesh"` on the Mesh add-on's node through `mesh.py`'s taps and `send_raw`, answering only whole commands); `bbs_seal.py` seals its mail at rest (stdlib HMAC-SHA256: encrypt-then-MAC; the BBS still reads every mail, a copy of the file without the key can't; on Windows, `WINDOWS`, the key must be in the user's profile instead of mode 600); `bbs_fed.py` the frames BBSes pass mail in between post offices (pure: stdlib; sealed per pair with `bbs_seal`; `addons/bbs.py` carries them on its own TCP listener, not a station route); `bbs_rf.py` the same mail as a Winlink message on a sked, in the clear (97.113(a)(4)) with a per-pair HMAC tag (pure: stdlib; the add-on hands it to `winlink.PatEngine` and keys nothing itself: a sked's session and window go through `connect()` and `listen_start()`) |
| Logbook sync | `logsync.py` `logsync_config.py` `logsync_udp.py` `logsync_ledger.py` `logsync_adif.py` `logsync_settings.py` `logsync_cty.py` `logsync_refdata.py` `logsync_needs.py` `logsync_roster.py` `logsync_rose.py` `rose_heard.py` `grid_geo.py` `grid_targets.py` `qso_lookup.py` | the station's JTDX -> Wavelog/QRZ/LoTW uploads and pulls; the Logbook tab shows its status and edits `logsync_settings.py`. What's still needed (new DXCC, band, grid) for the roster and map: `logsync_needs.py`, from `logsync_cty.py` (callsign -> DXCC) and `logsync_refdata.py` (cached cty.csv and LoTW users); `logsync_roster.py`: who JTDX hears now; `logsync_rose.py`: the Rose tab's index, every QSO as a bearing and distance from its MY_GRIDSQUARE with the SNR you were given, in cells by band, mode, sector and month (stdlib only); `rose_heard.py`: the Rose tab's heard layer, PSKReporter's reports of your signal (from the Propagation add-on's poll) counted into a small SQLite store in the same cells, by day then month; `grid_geo.py`: Maidenhead grid maths (lat/lon, great-circle distance and bearing, the rose's sectors and rings), shared by the roster and both rose layers, importing nothing of the station's; `grid_targets.py`: the grid sets the Grids tab counts against; `qso_lookup.py`: the QSO tab's QRZ XML lookup, POTA spot match and hand-logged ADIF record (stdlib only) |
| JS8 | `js8_engine.py` `js8_bridge.py` `js8/` | `js8_engine.py`: one jf8call engine per radio, keyed through that radio's rigctl port (it transmits); `js8_bridge.py`: the station's client for each engine, which also arms JS8 transmit from the page; `js8/`: the jf8call build and patches |
| DMR handhelds | `opengd77.py` `opengd77_mem.py` `opengd77_screen.py` `opengd77_font.py` `rfoundry.py` `qdmr.py` `qdmr_yaml.py` | OpenGD77 radios over USB, which have no CAT: identity and screen over the CPS protocol, settings and channels written to flash (`opengd77_mem.py`, pure), screen text read with the firmware's own fonts (`opengd77_font.py`, generated); `rfoundry.py`: the same radios on RadioFoundry firmware, its debug link (live view, screen, receive-side RADIO requests; never PTT or KEY), picked by the USB manufacturer; `qdmr.py` and `qdmr_yaml.py` read and write codeplugs with qdmr's dmrconf |
| Imaging | `picture.py` `sstv.py` `wefax.py` | the Imaging add-on's decoders, pure and numpy-only (the core never imports them): `picture.py` the tone discriminator, sample buffer, pixel sampler and PNG writer; `sstv.py` VIS header to slant-corrected colour picture (Martin, Scottie, Robot, PD), timed by folding every line, and pictures with no header found by the same fold (`find_headerless`); `wefax.py` HF radiofax, start/stop tones, phasing (line start; the period is nominal plus the host file's `clock_ppm`). Tested against independently encoded signals (`tests/imaging_synth.py`) |
| CW | `cw_morse.py` `cw_heard.py` `cw_received.py` `cw_skimmer.py` `cw_activity.py` `cw_keyer.py` `cw_tx.py` | sending: `cw_keyer.py` the radio server's CW sending (a typed message through the radio's own keyer, CI-V 17, behind can_key, CW mode, break-in not off (16 47, polled on the IC-7300), the license class's privileges and the time limit; the page's power set for the message and put back once receiving; stopped and said when the radio answers NG or doesn't key within KEY_WAIT_S; every unkey and STOP TX stops the keyer first), `cw_tx.py` its rules (47 CFR 97.301/97.305 privileges by class, a message's length; stdlib only). The CW add-on's receive side: `cw_morse.py` the Morse table with prosigns (<AR> <SK> <KN> ...), text to tokens and back (stdlib only; the radio server loads it to send); `cw_heard.py` what decoded text says: callsigns and how often each was heard, the sender after DE, a CQ, a name (stdlib only; the add-on's alone, so receive-side parsing never touches the radio server); `cw_received.py` what the panel has received, kept per frequency across the skimmer's channels coming and going: every over heard there with its time, capped (pure, stdlib only; the add-on's alone); `cw_skimmer.py` every CW signal in a radio's receive audio found and decoded at once, each with its own speed, pitch and SNR (pure, numpy-only; the core never imports it); `cw_activity.py` where CW is keyed across the scope's span, told from carriers, FT8 and voice (pure, stdlib only). Tested against independently keyed signals (`tests/cw_synth.py`, `tests/cw_scope_synth.py`). `cw_id.py` (the Mercury lane's CW ID, at most 20 WPM) is the radio server's |
| Wavelog CAT | `wavelog_cat.py` | the station's radio frequency/mode to Wavelog, and Wavelog's spot clicks back (`/wavelog/qsy/`, Origin-pinned); replaces WaveLogGate |
| Add-ons | `addons/<name>.py` + `static/addons/<name>.js` `halow_ap.py` `halow_mesh.py` | switchable modules; contract in `addons/__init__.py`. `halow_ap.py` is the HaLow add-on's access-point side: one fixed read script over SSH, and the exact command each change runs; `halow_mesh.py` its OpenMANET side: each node's own mesh view (`ubus call mesh11s get_topology`), read through the gate, put together so every link has both directions where both ends were read (pure, read-only) |
| Ops | `ranch_radio/` | the `ranch-radio` CLI: host file, render, doctor, install, drift, update, add/remove, init, status/stop/restart (idle only), logs, backup, vara-backend (xara or Mercury HF behind Pat's varahf); `ranch_radio/vara_switch.py`: the Winlink page's modem toggle (plan on the page, run by the one-shot `org.ranch-radio.vara-switch` agent outside the station it restarts, progress on disk), `ranch_radio/pat_edit.py`: the two Pat config keys it writes (dated backup, read back); `ranch_radio/post_office.py`: `ranch-radio post-office` (setup, invite, join, check: the BBS post office's host-file block and pair keys, without hand edits) |
| Web | `static/` | `index.html` (radio page), `station.html`, `packet.html`, `compass.html` (the antenna compass: the model's patterns and the measured `heard_file` from `antennas.compass()`, GET `/compass/data`); `nav.js` groups, `addons.js` registry, `modules.js`; `static/ui/`: the pages' pure decision functions (classic scripts on `globalThis.RRUI`, no DOM at load), unit-tested by `tests/ui/*.test.js` through `tests/ui_decisions_test.py` |
| Tests | `tests/` | standalone scripts, `tests/run_all.sh` runs them; `tests/code_map_test.py` fails when a root module or folder is missing from this table |
| The rest | `linux/` `macos/` `tools/` `examples/` `docs/` `changelog.d/` | OS extras (udev rules, Omarchy, the macOS web app and widget); maintainer tools (`tools/render_golden.py`, `tools/changelog_fold.py`, firmware and fixture helpers); example host files and Direwolf configs; README images; changelog fragments |

`ranch_radio/catalog.py` describes every module in prose; `ranch_radio/manifest.py`
says what each needs in a form `doctor` checks. Both are hand-maintained.

## The host file is the one source of truth

`~/.config/ranch-radio/hosts/<host>.json` (outside the checkout; `ranch_radio/paths.py`).
`render.py` turns it into launchd plists or systemd units, `install` writes them,
`drift` compares, `doctor` checks what the machine lacks. Never write a rendered
file by hand. Example host files: `examples/hosts/`.

## Rules that bite

- **The station orchestrates; the radio server keys.** Winlink sessions (Pat),
  listen windows, Mesh, the packet tab, the Modules tab and the host's add-ons are
  the station's, on both OSes. The radio server owns everything that touches the
  transmitter: the lane, arming, codec level, station ID, STOP TX. A session
  reaches a radio over `station.RemoteLane` (its WebSocket: `winlink_arm` with
  the scheme and QSY, `winlink_end`); between sessions `station.RadioWatch` reads
  the radio's lane state for the panel. Do not add orchestration to `server.py`
  (its `--addons` is for panel add-ons on a radio's own page only); do not move a
  TX gate into `station.py`.
- **Tests that need Pat use `tests/winlink_test_lib.start()`**, which runs a
  simulated radio behind a station and routes server.py-style flags to the right
  process (`split_flags`). Radio-side messages (`winlink_arm`, `tx_stop`) go to
  the radio's page (`L.RWEB`); sessions and the mailbox to the station's (`L.WEB`).
- **Render is the only way a host gets its processes.** `render.py` emits the
  station agent/unit, `station.json` and one agent/unit per radio from the host
  file; `tests/fixtures/render-golden.json` pins the examples' output and
  `tools/render_golden.py` refreshes it on a deliberate change only.
- **No transmitting in tests.** The suite drives fakes (`tests/fake_*.py`). Anything
  that changes how or when a radio keys needs a test proving it stays safe
  (`civ_safety_test`, `tx_stop_test`, `tx_state_test`, `winlink_lane_test`).
- **Receive-only by default.** No callsign, no TX. Every transmission has a time
  limit. STOP TX latches and, like the hub's Off, survives a restart (an unreadable
  state file starts stopped). Don't loosen any of these.
- **Nothing personal in the tree.** `tests/public_hygiene_test.py` is required: no
  real host files, no home paths but `/Users/you` or `/home/you`, no LAN addresses
  but `192.168.1.x`, no logs, captures or certificates. Example callsigns are
  `N0CALL` / `N9ABC`; example hosts are `mac-shack` / `linux-station`.
- **An add-on that breaks must not take the server down.** Import or start
  failures show as "not loaded" with the reason; the radio runs on.
- **Headless pages, CORS and Host checks** live in `webguard.py`. Every new HTTP
  route goes through `authorised`.
- **Operator or read-only** (`webguard.AuthPolicy`, host file `auth`): every
  WebSocket command a read-only page may send is in a `READONLY_OK` set
  (server.py, station.py), and every mutating HTTP route is closed to it by
  `auth_guard`. A new command is operator-only unless it only stops. A
  connection this host makes to its own radio sends `auth.bearer_headers()`.
- **Pages run under `webguard.CSP`**: no inline `<script>`, no `on*=` attributes,
  no `eval` (`tests/xss_hygiene_test.py`). Text from the air goes through `esc()`
  or `textContent`. A page test that evals inside a frame calls
  `Page.setBypassCSP` (see `operate_page_test`).
- **Legacy name.** State and config paths still say `radio-remote`
  (`~/.config/radio-remote/`, `~/.local/state/radio-remote/`). Keep them; a rename
  needs a migration.

## Adding an add-on (five touchpoints)

`ranch-radio new-addon NAME --label "Label" --title "What it does" [--group tools] [--css]`
writes the first three and prints the other two:

1. `addons/NAME.py` — an `Addon` subclass, `ADDON = ...`; check `opts` in
   `__init__` and raise `ValueError` naming the field.
2. `static/addons/NAME.js` — `addons.register(NAME, {mount, hello, event, off, tab, card})`.
3. `tests/NAME_addon_test.py` — loads it in the registry; fails until 4 and 5 exist.
4. `ranch_radio/catalog.py` — a `MODULES` entry (kind `addon`).
5. `ranch_radio/manifest.py` — a `MANIFESTS` entry (`family: addon`, `block: ("addons", NAME)`,
   a template, `ASK` fields with `rules`, `needs`).

Then the README's Modules table (a short row, and the full one in the roll-up under
it), and a `changelog.d/<branch>.md` fragment. The README is kept at INFO level: each
section says what an operator needs first, and the detail sits in a `<details>` roll-up
below it; put new detail in a roll-up, not in the open. An add-on that
owns a device runs in one process only (`addons/__init__.py`). Groups are
`radios`, `messaging`, `mesh`, `tools` (`static/nav.js`). The bar's `operate`
group is the station page's own (`static/station.js` `MODES`: one view per
operating mode, the focus radio beside that mode's add-ons): an add-on joins
a mode there, never by naming that group.

## Running tests

```sh
python3 tests/affected.py                  # which runs your change touches (vs main)
python3 tests/affected.py --run            # run just those
python3 tests/<name>_test.py               # one test, directly
python3 tests/public_hygiene_test.py       # required, seconds
uvx ruff check .                           # the linter CI runs (pyproject.toml)
bash tests/run_all.sh --full               # everything, serial, ~1 h (CI runs it on every push to main)
RR_SHARD=2/4 bash tests/run_all.sh         # one CI shard
bash tests/flake_hunt.sh                   # the suite at CI's CPU budget (Docker)
```

Page tests need Chrome or Chromium (`CHROME=`). The rigctl contract needs Hamlib.
Each run gets its own scratch `HOME`; a test must never read the real one.

Test style: a standalone script with a docstring that lists what it covers, a
`check(name, got, want)` function, fakes that behave like the hardware, and
`testkit.wait_for` instead of `sleep`. Ports come from `testkit.free_port()`.

- **After `location.reload()`, wait for the new page.** Until it unloads, the
  old page still matches whatever the test waits for, so the wait can pass at
  once and the next check reads the new page mid-load. Set a mark only the old
  page carries, and wait for it to be gone:
  `b.js("window.__beforeReload = true; location.reload()")`, then
  `b.wait("!window.__beforeReload && document.readyState === 'complete' && ...")`
  (`mesh_kept_page_test`, 2026-11-24). `b.wait` with a timeout of its own returns None once
  that passes; without one it raises after 30 s.
- **A flaky test: compare against main before blaming the branch or
  rerunning.** `ONLY="<test>" bash tests/flake_hunt.sh` on the branch, then the
  same on a worktree of `origin/main`, at CI's CPU budget. The same rate on
  both means the flake was already there.
- **A failed shard's test output is in its "Logs of failed tests" step.**
  `gh run view --log-failed` leaves that step out, because the step itself
  passes; read the job's full log (`gh run view <run> --job <id> --log`).

- **A pull request runs only what its files can affect** (`tests/ci/plan.py`, from
  `tests/affected.py`), and asks for a Mac only when the installer, the updater,
  launchd or audio is touched (no merge waits for it: run those on a Mac first, see
  CONTRIBUTING.md); every push to main runs everything. So a test
  affected.py doesn't pick can go red on main after the merge: look at main's run,
  and add the missing edge to affected.py.

## Conventions

- Comments carry the **why**, often with the date and host it was learned on.
  Keep that; it is the project's memory.
- Anything an operator would notice gets a changelog line, in `changelog.d/<branch>.md`, never
  `CHANGELOG.md` itself (parallel PRs all editing its top conflicted and re-ran CI; see
  `changelog.d/README.md`). `tools/changelog_fold.py --apply` folds the fragments in.
- One concern per pull request; CI must be green; merge with a merge commit.
- New Python dependencies go in `requirements.txt` with a reason in the PR,
  and each one, with what it pulls in, gets an exact pin in `constraints.txt`
  (`constraints_test` checks).
  Add-ons with heavy dependencies (meshtastic, benlink) get their own venv
  through `doctor --fix`, never the core one.
- `tests/ci/durations.json` is refreshed from a green CI run
  (`gh run view <id> --log | python3 tests/ci/shard.py refresh`) when a test's
  time changes a lot.
