# Ranch Radio

A browser control panel for amateur radio transceivers on your local network.
Plug a radio into a Mac or a Linux machine, and any phone, tablet or laptop on
the LAN can tune it, see its spectrum, hear it and talk through it. A Linux
machine with several radios puts them all on one station page. Add-on modules
bring in Winlink, Meshtastic, APRS packet and handheld-radio control.

![The radio page: frequency, S-meter, band buttons with the decodes heard on each, space weather under them](docs/images/radio-page.png)

```
radio ──USB──> host (Ranch Radio) ──LAN──> browser(s)
       CAT serial + USB audio
```

No radio yet? [Try it without one](#try-it-without-a-radio): one command, a
simulated station on your own machine.

Each section starts with what you need to know. A line with a ▸ opens the detail.

## What you get

- **The radio on a page.** Frequency, spectrum and waterfall, meters, band,
  mode, filter, levels, DSP and the tuner.
- **Audio both ways.** Listen in the browser; push-to-talk with the device's
  microphone.
- **Apps keep working.** Each radio answers Hamlib's rigctl on its own port,
  so WSJT-X and JTDX share it with the page.
- **Propagation at a glance.** Space weather and each band's decodes under the
  band buttons, and a Propagation tab.
- **Packet.** APRS and Winlink packet through Direwolf, a network KISS TNC or
  a UV-PRO over Bluetooth. Transmit is off until you allow it.
- **One page for the station.** Every radio, Winlink, Mesh, packet and the
  add-ons behind one address, with STOP TX for every HF radio on every view,
  a bell for what needs you, and an **Operate** view for each mode you work.
- **Updates that don't interrupt you.** A radio in use is left alone until
  it's free.
- **Modules** you switch on per machine, from the page or the command line.

<details>
<summary><b>What each of those includes</b></summary>

- **The radio on a page.** A big tunable frequency display, the radio's own
  spectrum and waterfall (where it has one), S-meter and transmit meters,
  band, mode and filter, AF/RF/squelch/power, DSP toggles and the tuner.
- **Audio both ways.** Receive audio in the browser, and push-to-talk with the
  device's microphone, with a per-band transmit level.
- **Apps keep working.** Each radio answers Hamlib's rigctl protocol on its
  own port, so WSJT-X, JTDX and other apps share the radio with the page.
- **Propagation at a glance.** Under the band buttons: the K index, X-ray
  flare class and solar flux, and a badge on each band with the decodes heard
  in the last hour. A Propagation tab explains them (below).
- **Packet.** APRS and Winlink packet through Direwolf, a network KISS TNC or
  a UV-PRO over Bluetooth, with transmit off until you allow it. APRS
  messaging with acks and retries, a probe that proves a reply can reach
  the radio, and a watch on the local iGates that carry internet traffic
  onto the air.
- **One page for the station.** Every radio, Winlink, Mesh, the packet hub
  and the add-ons behind one address, on a Mac or on Linux, with a rig bar
  and STOP TX for every HF radio on every view, a bell that counts what
  needs you, and an **Operate** view for each mode you work (FT8, CW, Phone,
  Images) that puts the radio beside what that mode needs, on a desk
  monitor or a laptop (below). A station of one radio opens on that radio.
  On Linux a shared rigctl port follows the radio connected longest, as
  well as each radio's own.
- **Updates that don't interrupt you.** A radio that is transmitting, in a
  Winlink session or driven by JTDX or WSJT-X is left alone until it's free.
- **Modules** you switch on per machine, from a **Modules** tab on the page or
  the command line (below).

</details>

<p align="center"><img src="docs/images/phone.png" width="300" alt="The radio page on a phone"></p>

![An IC-7300's spectrum and waterfall on the radio page: FT8 signals on 20 m, the passband shaded at the tuned frequency](docs/images/waterfall.png)

## The station page

A station with more than one radio, or with Winlink, Mesh and packet, opens
on **the Shack** (called Mission Control before 2026-11-23): what's on the
air, what needs you, and every radio and service, on one screen at 1440x900
or larger.

![The Shack: the rig bar with STOP TX for all HF radios, what's on the air and what needs you, the Now row of needed stations, the radios, messaging, mesh and tools](docs/images/mission-control.png)

- **The rig bar** is on every view: each HF radio's frequency, mode and
  S-meter, and **STOP TX all HF** at its right.
- **The bell** counts what needs you, on every view.
- **The Shack's cards** open each radio, Winlink, Mesh and add-on. **Now**
  lists the stations on the air that you need.
- **Operate** puts the radio beside what the mode you are working needs.
  On a short laptop screen the radio pane keeps the waterfall in view:
  PO, SWR and ALC sit on one line each, Center, Fixed and 3D fold behind
  the button that names the scope mode, and the pane switch shares the band
  strip's row. On a phone the band chips swipe sideways, and the Roster's
  filters sit behind **Filters** (its label counts the ones on). A narrow
  Roster drops Distance first; the call card still shows it.
- **On a phone** the tabs move to the bottom. **On a spare screen,** `#/wall`
  is a read-only wall view.
- **Companion** (`#/home/companion`) fits a narrow window beside the
  program running the contact: the focus radio and where apps' CAT goes.
  With Rose on, the Shack and the Wall carry its one-line summary of where
  the station was heard.
- **Ranch** is an opt-in look in the palette menu (top right), after
  Midnight blue: warm dial figures on a dark teal ground, with a small
  compass mark beside the station's name. Midnight blue stays the default,
  your current choice is kept, and the waterfall keeps its own palette
  choice.

<details>
<summary><b>The rig bar, STOP TX all HF and the bell</b></summary>

- **The rig bar** sits under the top bar on every view. Each HF radio shows
  its frequency, mode, band and S-meter (watts in red while it's on the
  air). A radio's name opens its page and changes nothing else; **Use**
  beside another radio makes it the focus (the radio Operate, the bar's
  frequency and spots act on), and the focus radio is marked **Focus**. A
  focus chosen in another tab follows here. On the focus radio you can type
  a frequency, lock tuning, and start or stop **Listen** from any tab.
  When the bar is full the other entries give way so STOP TX stays on the
  same row: a handheld's entry shortens to its name first, then the other
  HF radios give up their frequency. A radio that is on the air, latched by
  STOP TX or armed for Winlink always keeps its whole entry.
- **STOP TX all HF** at the right of the bar sends every HF radio the same
  STOP TX its own page sends, then shows what each one confirmed. It reads
  TX STOPPED only when every radio reports the latch. Each radio page keeps
  its own STOP TX, named for that radio ("STOP TX · IC-7300"), and Resume
  stays there.
- **The bell** in the top bar is on every view. It counts what needs you
  (unread Winlink mail, a new Mesh message, a radio that went offline while
  you watched, a STOP TX still latched, the page losing its link to the
  station) and takes the colour of the worst of them; red and pulsing means
  act now. The count is in the browser tab's title too. Its panel lists each
  one with a link to where you deal with it, then every notice the page has
  shown, so one that came and went can be read again. A warning stays on
  screen nine seconds. **Desktop alerts** in the panel are off until you
  switch them on; on, something new raises a desktop notification while the
  page is not in front, in the page's own words (a count, a radio's name),
  never text from the air. Key **a** opens the panel.

</details>

<details>
<summary><b>The Shack:</b> a radio that isn't answering, Now and Log, keys</summary>

- **A radio that isn't answering says so.** When a radio's server is up but
  the radio itself is silent (switched off, its cable out), its card reads
  **no answer** and gives its last dial as that, not as where it is now. The
  rig bar says the same, the bell counts it, and the on-air row says that
  radio's state is not known instead of calling it on or off the air.
- **Now** lists up to five fresh stations JTDX decoded that you need (a new
  DXCC, band, mode or grid). A click opens that station's call card, which
  has a **Reply** button: the same Reply as the Roster's. Beside it, **Log** shows QSOs, DXCC and
  grids worked and confirmed.
- **Keys:** 1 to 9 open a card's tab, and 0 comes back.

</details>

**Operate** puts the focus radio beside what the mode you are working needs,
at any window size. There is one view per mode, for the add-ons the
station runs:

| Mode | Beside the radio |
|---|---|
| **FT8** | the Roster and the Map |
| **CW** | the CW panel (decoder and keyer) and the QSO log entry |
| **Phone** | the QSO log entry and the Map |
| **Images** | the SSTV and weather-fax pictures |

![The Operate tab in FT8: the band strip in one row, then the focus radio's compact page with its scope, the Roster of decoded stations and the Map](docs/images/operate.png)

<details>
<summary><b>How Operate follows the radio</b></summary>

Operate opens the view for the mode the radio is in and follows it when the
mode changes; picking a mode by name keeps that view. It changes what is on
screen only: it never retunes or keys a radio. The radio pane is its own page,
so Listen keeps playing as you switch tabs. **Controls** opens levels, TX
settings, filter and AGC. CW, QSO and Imaging are reached here instead of from
their own tabs while there is a focus radio; **Full page** in a pane's head opens
that add-on alone.

</details>

<details>
<summary><b>How the panes sit,</b> on a monitor and on a laptop</summary>

How the panes sit follows the window. At 1500 px wide or more the radio and
the mode's two panes are side by side. Narrower, the two panes go one over the
other beside the radio when the window is at least 1100 px wide and 900 px
high. On a shorter or narrower screen (a 1366 x 768 laptop, a tablet) the
radio has one pane beside it at full height, and a row of buttons over the
panes picks which: **Radio**, then the mode's own, as **Roster** and **Map** in
FT8. On a phone, one pane fills the screen and the same buttons switch
between the radio and the others. The pane you pick is remembered for each
mode; the radio's page stays loaded, so Listen keeps playing and a held PTT is
released when its pane goes out of sight.

![Operate on a 1366 x 700 laptop screen, in CW: the rig bar on one row, Radio, CW and QSO buttons over the panes, the focus radio's page on the left and the CW panel at full height beside it](docs/images/operate-laptop.png)

</details>

<details>
<summary><b>The band strip</b> (FT8 only)</summary>

**The band strip** is one row over FT8's panes, and only there: it counts FT8
decodes, so it has nothing to say beside CW, Phone or Images, or on the Shack.
Each band that has something shows its name, the decodes heard here in the
last hour, a tick and a count for the stations that reported hearing you, a
dot when a forecast path is open now, and how many stations you need; a quiet
band is just its name. Hover any of them for its source and detail. A source
that isn't set up or isn't answering says so once beside the row instead of
showing zero. A band's name tunes the focus radio there. **Key** explains the
marks and links to the Propagation tab, which has every band in full.

</details>

<details>
<summary><b>Spots on the scope, retune checks and call cards</b></summary>

- **Spots on the scope.** Each radio's spectrum names the stations JTDX
  decoded and the POTA activators the Map add-on has, most needed first. A
  click on a label tunes the focus radio to it.
- **Every retune goes through the same checks.** A locked radio, one
  transmitting or tuning, or one with a Winlink session armed sends nothing,
  and a note says why. On a station with auto-tune a band change transmits
  a tune carrier, and every control that can change band says so in its
  tooltip.
- **Call cards.** A callsign on the Roster, a station in the Shack's Now
  or on the Map shows what your logbook has with that call: recent QSOs,
  what's confirmed, and what it still needs. Opening one never sends a
  reply.

![A call card open over the Roster: two QSOs with JA5XYZ, one confirmed](docs/images/callcard.png)

</details>

<details>
<summary><b>On a phone, and the wall view</b></summary>

**On a phone** (700 px wide or less) the tabs move to a bar at the bottom,
clear of the iPhone home indicator, and the rig bar stays at the top. The
bar has what this station has, of Shack, Radio, Operate, Messages and Mesh,
at most four of them, then **More** with the rest and their unread count.
**On a spare screen,** `#/wall` (or `?wall` in the address) shows a
read-only wall view: a large map, a big UTC clock, the band strip, the
focus radio's waterfall and recent events. Only STOP TX and Exit wall take
input, and the screen is kept awake.

![The wall view: a large map of who you hear and who hears you, a big UTC clock, the focus radio's spectrum and waterfall, and the band strip](docs/images/wall.png)

</details>

<details>
<summary><b>Companion, beside another program</b></summary>

![Companion at 480 px beside another program, simulated data](docs/images/companion.png)

*Simulated: the fake station's two radios and invented reports, not a real
station.*

**Companion** is for a narrow browser window beside the program that runs
the contact (Nexus, JTDX, a logger). Open it from **Open Companion** on the
Shack (beside the focus radio's line, not inside a card) or under Tools, or
bookmark `#/home/companion`; the window keeps it across a reload, and
**Shack** (or key 0) leaves it. The rig bar, **STOP TX all HF** and the bell
stay above it, and **STOP TX all HF** stops every HF radio the station
drives, not only the focus radio. If Companion looks stuck, reload the
window: it reads everything fresh from the station and sends nothing.

Short windows show CAT routing above the spectrum. Above 760 px wide,
the reports and switch record sit beside the dial and spectrum. On touch
screens the rig bar wraps **ON AIR** and **Release TX** onto another line
when needed. **Release TX** unkeys that radio only.

It names the focus radio and the two places an app's CAT can point:

- **Fixed**: the focus radio's own rigctl port. An app set to it always
  reaches that radio.
- **Shared** (Linux): the station's shared port takes a *new* client to the
  radio connected longest, which may not be the focus radio; Companion says
  **Different radio** then. Changing focus never moves an app that is
  already connected, and Companion never claims one is.

**Use** beside another radio makes it the focus, for every window of this
browser, as in the rig bar; a radio's name opens its page without changing
the focus. Neither sends anything to a radio. Without a link to the station
the routes read unknown rather than what they last were.

Under the name, the focus radio's readings: **ON AIR**, **RX** or **TX
unknown**, the band and mode, the dial in MHz (a link to its page), the
S-meter or power with its unit, and whether page tuning is locked, plus
its spectrum. They come only from the radio's current connection: when it
closes, or before the new one says hello, Companion reads **TX unknown** and
withdraws the trace rather than show what it was. A spectrum that stops says
**Spectrum stopped**, and a radio without one says **No RF spectrum**.
Companion has no transmit control; **Open radio controls** goes to the
radio's own page, and a pending or partial **STOP TX** is said here too.

With the **Rose** add-on on, **Heard you · 24 h** draws where PSKReporter
heard this station on the focus radio's band (every mode, this UTC hour and
the 23 before), as a 16-direction rose with the same facts in words: the
busiest direction, the count, and that the reports are station-wide rather
than this radio's. It reads the Rose tab's own snapshot and leaves the tab's
choices alone. Off, unavailable or waiting each say so instead of a figure,
and after a reconnect the old count waits for the station's new one.

Below it is the antenna switch you last recorded for the focus radio, with
its age, and a warning when the band isn't one it is listed for. The
model's estimate sits apart, under its own heading, because it is modeled,
not measured. **Antenna panel** opens the rig bar's panel, where the record
is changed. If the station link drops, the record and estimate say
**cached · station offline**. Changes stay disabled until the station
sends a fresh snapshot. A radio that still has its own connection can
continue to show **ON AIR**.

The same heard summary appears as one line on the Shack, under what is on
the air, with **Open Rose** beside it, and on the Wall as plain text (no
input) when the screen is tall enough and there are reports on the band.
Both read the one figure Companion shows. Without Rose, neither shows
anything, not an empty box. The reports need the `propagation` add-on's
PSKReporter callsign and an internet link; the antenna line needs the
antenna switch (`antennas`).

If you tried **Ranch** and want the old look back, pick **Midnight blue**
in the palette menu; the choice is kept per browser.

</details>

<details>
<summary><b>Radios on other stations</b> (peers on the LAN)</summary>

**Radios on other stations.** A station can use the radios on any other
Ranch Radio station on the LAN. Name each one under `station.peers` in the
host file:

```json
"station": {"https": true, "peers": [
  {"name": "linux-station", "url": "https://linux-station.local:7300",
   "pin_sha256": "<what ranch-radio peer-pin prints>"}
]}
```

`ranch-radio peer-pin https://linux-station.local:7300` prints the other
station's certificate fingerprint. Check it against the same command run on
that station (with `https://localhost:7300`) before you trust it. A station's
certificate is self-signed, so the pin is what tells this station it is
talking to the right machine. A peer with `auth` on takes a `token_file`;
its token goes up only for this station's operator.

The other station's radios join the rig bar and the radio list as
`g90@linux-station`, each with its own full page, audio and WebSocket,
passed through that station. That station's radio server still keys its
radio: the transmit time limit, the STOP TX latch and Resume are its own.
**STOP TX all HF** reaches a peer's radios too. A peer's radio is never this
station's shared rigctl port, a Winlink radio or a JS8 radio, because those
need its sound card on this machine. Stations don't chain: each one lists
only its own radios to its peers.

</details>

## Supported radios

| Rig | Radio | Link | Status |
|---|---|---|---|
| `ic7300` | ICOM IC-7300 | CI-V over USB | **Tested** |
| `g90` | Xiegu G90 | CI-V (via a Digirig or similar) | **Tested** |
| `qmx` | QRP Labs QMX / QMX+ | Kenwood-style CAT over USB | **Tested** |
| `ic705` | ICOM IC-705 | CI-V over USB | Built from the CI-V reference |
| `ic7610` | ICOM IC-7610 | CI-V over USB | Built from the CI-V reference |
| `ic9700` | ICOM IC-9700 | CI-V over USB | Built from the CI-V reference |
| `ic7100` | ICOM IC-7100 | CI-V over USB | Built from the CI-V reference |
| `x6100` | Xiegu X6100 | CI-V | Built from the CI-V reference |
| `openx6200` | Xiegu X6200 on [OpenX6X00](https://openx6x00.org/) firmware | TCI over the network (no USB; `device` is the radio's `host[:port]`, 50001 by default); the spectrum from the radio's remote server on the same host, port 50002 | Built from OpenX6X00's TCI and remote server source |
| `hamlib` | anything `rigctl -l` lists | via rigctld | Generic |

"Tested" means run against the real radio. The page shows only the controls
a radio has.

## Try it without a radio

You need Python 3.12 or newer and git. Nothing is installed and no radio is
needed:

```sh
git clone https://github.com/cvp1/ranch-radio.git ~/ranch-radio
cd ~/ranch-radio && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -c constraints.txt
./ranch-radio demo
```

Open the address it prints: a station page with a simulated IC-7300 behind it.
Ctrl-C stops it. Nothing is installed and nothing can transmit.

<details>
<summary><b>What the demo shows, and what it leaves alone</b></summary>

It prints an address on this machine, `http://127.0.0.1:<port>/`. Open it:
a station page with a simulated IC-7300 behind it, and a Roster and Map of
made-up stations. Tune, change band and mode, open the spectrum. A simulated
radio cannot transmit, and a Roster Reply says it is the demo rather than
reaching JTDX. Ctrl-C stops it. The demo writes no host file, starts no
service and leaves your home directory alone: everything it runs lives in a
scratch directory it removes on exit. Ready for the real thing: install below.

</details>

## Install (macOS or Linux)

You need Python 3.12 or newer and git. Plug the radio in first.

```sh
git clone https://github.com/cvp1/ranch-radio.git ~/ranch-radio
cd ~/ranch-radio && ./install.sh --call YOURCALL
```

Then open `https://<this-machine>:7300/`. The certificate is self-signed; on a
Mac, `macos/install-webapp.sh` trusts it and installs the page as an app.

**Without `--call` the radio is receive-only.** To allow transmit later:
`ranch-radio init --force --call YOURCALL`, then `ranch-radio update --apply`.

**No radio, just a BBS post office?** `./install.sh --no-radio` sets up the station
alone, for add-ons; then `ranch-radio add bbs --set port=... --apply` and the
`post-office` commands below the Modules table's BBS row.

<details>
<summary><b>What install.sh does</b></summary>

`install.sh` is safe to run again. It:

1. Makes a Python venv (`.venv`) and puts `ranch-radio` on your PATH
   (`~/.local/bin`).
2. Runs `ranch-radio init`, which finds the radio's serial port, guesses the
   rig from its USB names, pairs its sound card on Linux, and writes this
   machine's host file to `~/.config/ranch-radio/hosts/<host>.json`. If it
   can't tell, it lists what it found: pass `--rig` and `--port`.
3. Runs `ranch-radio doctor --fix`, which installs what needs no root.
4. Installs and starts the services: a launchd agent on macOS, systemd user
   units on Linux.
5. Runs `ranch-radio doctor`, which lists anything left with its fix. Steps
   that need root, like joining the serial port's group, are printed for you.

</details>

### Linux Sound Card Node Stability & WirePlumber

On Linux the installer pins each radio's USB sound card by name, so a replug
or a reboot doesn't swap them.

<details>
<summary><b>How, and how to check the names</b></summary>

On Linux, Ranch Radio pairs USB audio sound cards via PipeWire. Replugging a device
or system reboot can cause dynamic ALSA enumeration shifts. Ranch Radio's installer
renders WirePlumber rules (`~/.config/wireplumber/wireplumber.conf.d/51-ranch-radio-audio.conf`)
from each radio's configured `audio_in` and `audio_out` node names, matching nodes
and enforcing persistent node naming and session priority.

Verify active sound card node names at any time with:
```sh
wpctl status
# or
pw-cli list-objects Node | grep -E 'node.name =|media.class ='
```

</details>

## Everyday commands

```sh
ranch-radio doctor            # what this machine's modules need, and whether it has it
ranch-radio update --check    # is there an update? (exit 2 when there is)
ranch-radio update            # what an update would pull and change (pulls nothing)
ranch-radio update --apply    # pull, install, restart what changed (never a radio in use)
ranch-radio update --apply --drop-rigctl   # restart a radio JTDX/WSJT-X is connected to anyway
ranch-radio add mesh          # switch a module on (dry run; --apply writes the host file)
ranch-radio remove mesh       # switch it off
ranch-radio modules           # every module and what it needs
ranch-radio where             # the host file this machine uses
ranch-radio install           # what the host file would install (--apply writes it)
ranch-radio start             # enable and start everything installed
ranch-radio drift             # installed files vs. the host file (--diff for details)
ranch-radio radios            # this station's radios, one line each
```

## Updates

`ranch-radio update --apply` is the one update command, and it is safe to run
any time. It leaves a radio in use alone, checks that every server serves
again, and puts the old code back by itself if one doesn't. A daily check
tells you when there is an update.

<details>
<summary><b>What an update checks, leaves alone and rolls back</b></summary>

- **Packages first.** It checks that the host's Python has what
  `requirements.txt` asks for, and installs it into the checkout's `.venv`
  (at the tested versions in `constraints.txt`). If
  the host runs another Python (a system one), it stops and says what to
  install, and the code goes back where it was. Nothing restarts.
- **Radios in use are left alone.** A radio that is transmitting, in a
  Winlink session, or has an app such as JTDX or WSJT-X connected to its
  rigctl port keeps running, and the update says which and why. A restart
  would drop the app's rig control, and JTDX then waits on an error dialog
  instead of reconnecting. The radio is restarted on the new code at the next
  update, and `--check` reports it until then. `--drop-rigctl` restarts a
  radio that only has a rigctl client, never one that is transmitting or in a
  Winlink session. A radio you switched off stays off.
- **Checked, and rolled back.** After restarting, every server that was serving
  must serve again within a minute. If one doesn't, the code goes back to the
  commit it came from, every file the update replaced is put back exactly as
  it was (files it added are moved aside and their agents stopped), the old
  code is restarted on them, and the update confirms those servers serve
  again. A rollback never re-renders: a host file edited for the new code
  isn't read by the old one. The same happens if the new code crashes before
  it can check itself. That commit is not tried again until a newer one lands
  (`--force` tries it anyway).
- **It knows what the servers run.** If the checkout moves without an update,
  for example by a hand `git pull`, `--check` says so. The next
  `update --apply` restarts the servers on it, with the same checks.

</details>

<details>
<summary><b>The daily check:</b> when it runs, applying by itself, turning it off</summary>

**The daily check.** Every host runs `ranch-radio update --scheduled` at 10:00:
a launchd agent on macOS, a systemd timer on Linux. It shows a desktop
notification once per new commit. To have it apply updates itself, with the
same checks and rollback, or to change the time, add to the host file:

```json
"updates": {"apply": true, "at": "10:00"}
```

`"updates": false` turns the daily check off. An installed job then does
nothing; to remove it, run `launchctl bootout gui/$(id -u)/org.ranch-radio.update`
on a Mac or `systemctl --user disable --now ranch-radio-update.timer` on Linux.
When nothing new has landed, the job leaves host-file edits for you to install
with `update --apply`. A code update installs everything the host file
renders. The job skips a run when no server is serving, because it would
have nothing to check the new code against. On a Mac its log
is `~/Library/Logs/ranch-radio-update.log`; on Linux,
`journalctl --user -u ranch-radio-update`.

</details>

## Modules

Switch one on with `ranch-radio add <module>` or from the page's **Modules**
tab. An add-on that is running is switched off (its device freed for other
apps) from **Settings** in its own head. Each row is the short version; the
full table is under it.

| Module | What it adds | Needs |
|---|---|---|
| `winlink` | Winlink email over HF (ARDOP), from the page | Pat; ardopcf |
| `vara` | Winlink over VARA HF beside ARDOP (macOS; xara) | `winlink`; xara |
| `mercury` | Winlink over Mercury HF beside ARDOP, in xara's place (macOS) | `winlink`; Mercury, built by you (`ranch-radio doctor` prints how) |
| `varachat` | Keyboard chat over VARA HF with one station (macOS) | `vara` |
| `js8` | A JS8 engine beside each radio, receive-first | jf8call (`js8/build.sh`) |
| `js8call` | The JS8 tab: activity, messages and stations; sending while armed | `js8` |
| `cw` | Morse decoded from a radio's audio, and sent (IC-7300) | numpy |
| `imaging` | SSTV pictures and HF weather fax, decoded from a radio's audio | numpy |
| `qso` | Log a phone or CW contact by hand, with a QRZ lookup | `logsync` |
| `logsync` | Every QSO JTDX logs, to Wavelog, QRZ and LoTW | their keys; TQSL |
| `roster` | Who JTDX hears now, coloured by what you still need; a call for details, Reply to answer | `logsync` |
| `map` | Who you hear, who hears you and what is on the air, on a map | `logsync` |
| `grids` | The grid squares you still need, by mode and band | `logsync` |
| `rose` | Where you're worked, by compass bearing | `logsync` |
| `logbook` | Your web logbook (Wavelog, Cloudlog) in a tab | a logbook with a web page |
| `wavelog_cat` | Radio frequency and mode to Wavelog; its spot clicks tune the radio | Wavelog's API key |
| `propagation` | Space weather and each band's activity, as badges and a tab | Internet for NOAA |
| `packet` | An APRS and Winlink packet hub; optional receive-only iGate | Direwolf, a network TNC, or Bluetooth |
| `uvpro` | UV-PRO / UV-50PRO control: channels, settings, beacon | `benlink`; the packet hub |
| `opengd77` | A TYT MD-UV390 on OpenGD77 or RadioFoundry: front panel, channels, codeplug | `dmrconf` (qdmr) |
| `mesh` | A Meshtastic node on the page: channels, messages, nodes, map, health | a node; the `meshtastic` package |
| `bbs` | A mailbox and bulletin board on a Meshtastic node of its own, reached by DM from any Meshtastic app; mail stored encrypted | a second node; the `meshtastic` package |
| `halow` | A Wi-Fi HaLow bridge or mesh: links, signal, health, controls | SSH to the bridge |
| `macos-widget` | A menu-bar on/off switch for the radio server | Xcode command-line tools |
| `macos-webapp` | Trusts the certificate and installs the page as an app (`macos/install-webapp.sh`) | a Mac |
| `omarchy-bar` | Bar toggle, tune button and JTDX launcher on Omarchy Linux | Omarchy |
| `remote-audio` | JTDX on another machine, with the radio's audio over the network (Linux) | PipeWire |

Three more modules are services a host gets from its host file rather than
switches: `station` (every radio on one page, Linux), `audio` (pinned
PipeWire sound card names, Linux) and `updates` (the daily check, under Updates).

Add one with `ranch-radio add <module>` or from the page's **Modules** tab;
either shows the change to the host file first. Then run
`ranch-radio doctor --fix` and `ranch-radio update --apply`. Each add-on also
has an on/off switch on the page.

<details>
<summary><b>Every module in full:</b> what each one does and needs, at length</summary>

| Module | What it adds | Needs |
|---|---|---|
| `winlink` | Winlink email over HF (ARDOP), from the page | Pat; ardopcf (built from `ardop/`) |
| `vara` | Winlink over VARA HF beside ARDOP, picked per session (macOS; xara, unregistered) | `winlink`; xara (built with cargo, below) |
| `js8` | A JS8 engine beside each radio (jf8call, JS8Call-compatible, headless), receive-first: TX disarmed at every start, keyed only through the radio's own rigctl port. The station's JS8 tab is the `js8call` module | jf8call built by `js8/build.sh` (below) |
| `js8call` | The JS8 tab: band activity by offset, complete messages and stations heard from each radio's JS8 engine; sending while armed (per radio, time-boxed, ended by STOP TX or closing the page), with every JS8 directed command in a Commands palette (`/`) and one-click answers to a station's queries; a red UNSAFE banner if an engine reports TX on unarmed | the `js8` module |
| `varachat` | The VARA Chat tab (Mac, with the `vara` module): keyboard chat over VARA HF through xara, with one station at a time. Chat mode pauses Pat's VARA HF while it is on; it transmits only through the radio's VARA lane, armed for a call, a listen window (up to 30 min) or a session (15 min by default, `session_max_min`; ended after `idle_max_min` with nothing typed), on the HF data sub-bands of your license class. Talks plain lines to another Ranch Radio station; not VarAC-compatible | the `vara` module |
| `mesh` | A Meshtastic node on the page: channels, conversations, replies and reactions, a Health view (traffic, channel load over 24 h, chatty nodes, hop limits, the main relay, the packet log), long messages in parts, a failed send sent again by itself (Cancel to stop it), nodes (telemetry, ask for position / telemetry / user info, ignore, remove), a map with neighbour links, hops, routers, distance rings and the list of who hears you and whom you hear, settings, reboot | a node over USB, Bluetooth or Wi-Fi (`tcp:HOST`; its port has no login, so a trusted LAN only); the `meshtastic` package; more than one node with `"radios"` (below) |
| `bbs` | A mailbox and bulletin board people reach by direct message to a Meshtastic node of its own, from any Meshtastic app. A node's first message gets a one-packet welcome with the basics. Commands stand alone (`?` lists them): mail (`L`, `R n`, `D n`, `S who subject / text`), bulletins (`B`, `B n`; anyone posts with `P board text`, up to 5 a day, and takes their own down with `X n`; `urgent` is sysops-only unless `posting` opens it), who is around (`W`). Mail waits on the host, and its recipient is told when their node is next heard, again until the notice is acked; urgent mail (sysops, `S!`) until it is read. It only answers, never broadcasts, at most 120 packets an hour. Mail is stored encrypted: a backup or copy of the database can't be read without the key, which is made on the first start (`key`, mode 600, and it must stay readable by its owner only; keep a copy, since mail can't be read without it). Who mailed whom, when, and whether it was read stay readable; that's what the notices run on. The BBS itself reads every mail, as it must to pass it on. If the key goes missing, mail goes offline and `/healthz` says why; bulletins keep working. The page shows who has mail (counts, never the words), the bulletins (post and delete as station) and what was asked lately. Several BBSes can pass mail between them over the network (`post_office`; set up and linked with `ranch-radio post-office setup NAME`, `invite --addr HOST:PORT`, `join CODE`, and `check`, which tries each link live; the invite code holds the link's key, so it goes in person or by a message app you trust): `S who@PO subject / text` sends to someone at another post office, by short name or `!id`; each pair shares a key file, and a mail that can't be delivered in 3 days comes back to its sender. The usual layout is a hub: one post office with a public address (`setup NAME --relay`) and the others `setup NAME --dial-only`, which open no port, check in with the hub every minute, and send mail for any post office through it (one hop; mail for a post office nobody knows comes straight back, saying why). A Tailscale or WireGuard name works as an `--addr` too; neither is needed. Licensed operators can also link post offices over Winlink on regular skeds, for when the internet is down: `SR who@PO subject / text` says the sender agrees to their mail going by ham radio, in the clear; the operator reads and releases it on the page (or names senders they vouch for), and at each sked the batch goes through Pat. VHF/UHF packet skeds run unattended, through the same listen window and session gates as the Winlink page; HF skeds remind the operator, who starts them | a node of its own, not one the `mesh` block uses (it refuses to start on a shared port); the `meshtastic` package; optional `sysops`, `members` (absent: anyone may use mail), `aliases`, `boards`, `posting` (who may post where: `everyone`, `members` or `sysops`), `key` (default `~/.config/radio-remote/bbs-mail.key`), `keep_read_days` (default 30), `post_office` (`name`, `listen` `HOST:PORT` (absent: dial-only), `relay` (a hub), `route` (the peer that carries mail for any other post office), `peers` `[{name, addr, key, poll}]` (no `addr`: that peer dials in; `poll` defaults on for a dial-only post office); each pair's 32-byte key file is made once and copied to the other end, mode 600; a peer's `winlink`: `call`, `url`, `role` `call` or `listen`, `skeds` (`HH:MM` list, default 08:00 12:00 17:00), optional `via`, `path`; the post office's `winlink`: `auto_release`, `lead_min` 10, `tail_min` 20, `attended_hours` 05:00-21:00 for HF; unattended skeds need `winlink.session_max`) |
| `packet` | An APRS and Winlink packet hub on Direwolf (a USB sound card cable such as an AIOC), a network KISS TNC, or a UV-PRO / UV-50PRO over Bluetooth (BlueZ on Linux, IOBluetooth on macOS); optional receive-only iGate | Direwolf, a network TNC, or Bluetooth |
| `uvpro` | UV-PRO / UV-50PRO control: channels, settings, beacon; a chip in the rig bar (channel, frequency, RSSI, ON AIR; shown only, not in STOP TX all HF). `"label": "UV-50PRO"` names it on the page | `benlink`; the packet hub on the same radio |
| `opengd77` | A TYT MD-UV390 on OpenGD77 firmware (front panel, channels, codeplug editor), or on RadioFoundry, found by its USB maker or set with `"firmware": "radiofoundry"`: what it is on read from the radio, the screen over its debug link, zone, channel and VFO changed live and read back; never PTT | `dmrconf` (qdmr) |
| `propagation` | Space weather (K index, X-ray, solar flux) under the band buttons; per-band decodes heard, who heard you and the next forecast openings, as badges and a Propagation tab | Internet for NOAA; optional skywatch InfluxDB and PSKReporter callsign |
| `logbook` | Your web logbook (Wavelog, Cloudlog) in a Logbook tab beside Propagation | a logbook with a web page |
| `qso` | Log a phone or CW contact by hand: frequency and mode from the radio, the call looked up on QRZ, the POTA park filled from the spots; QSOs wait in the logbook sync until Wavelog and QRZ can be reached | the logbook sync (`logsync`); a QRZ XML subscription for name and QTH (login set from the tab) |
| `logsync` | Every QSO JTDX logs, to Wavelog, QRZ and LoTW, with receipts and confirmations back; status on the Logbook tab | Wavelog's API key; QRZ's logbook key; TQSL with a password-free certificate |
| `grids` | The grid squares you still need, by mode and band: the 488 Lower-48 squares (ARRL's FFMA set) worked, confirmed and missing, the missing ones on the air now, and a World view by grid field | the logbook sync (`logsync`) |
| `rose` | Where you're worked, by compass bearing: every QSO in the logbook on a 16-point rose from the grid you were in, lobe length the count, colour the mean SNR you were given (data modes); by band, mode and the last 1, 3 or 12 months; QSOs per band and the farthest station each way; a Range view splits each direction into distance rings (regional, one F2 hop, two hops, long haul, beyond); a Heard source draws where PSKReporter says your signal was heard, counted by the station as reports come in | the logbook sync (`logsync`); Heard also needs the `propagation` add-on's PSKReporter callsign |
| `wavelog_cat` | Each radio's frequency and mode to Wavelog's live QSO form; Wavelog's spot clicks tune the radio (replaces WaveLogGate) | Wavelog's API key (the logsync one by default) |
| `halow` | An OpenWrt Wi-Fi HaLow (802.11ah) bridge, such as one carrying cameras: its radios and networks, every station's signal, rates and retries, a map of the bridge and its stations (which way each link is proven, and the dBm the bridge hears each at; places from the host file) and of an OpenMANET mesh (`mesh`: its gate and nodes, read through the gate; each link with the dBm each end hears the other at), the box's health, a DHCP guard (a bridge on the main LAN must not hand out addresses), services and log; reboot, disconnect, channel, power, network name, on/off and service restarts, each shown as its exact command and run only when you confirm | SSH to the bridge with a key in its `/etc/dropbear/authorized_keys`; nothing installed on it |
| `cw` | Morse on the air: every CW signal in a radio's receive audio decoded at once, each with its speed, SNR, the callsigns heard and whether it is a CQ (a click opens the call card); where CW is keyed across the radio's scope, told from carriers, FT8 and voice, also as labels on the scope; a click tunes the focus radio onto either in CW (zero-beat); a log of what each signal said. Sending (IC-7300): type and Enter, F1-F8 macros with {MYCALL} {CALL} {RST} {NAME} {NR}, speed, a repeated CQ that stops when answered, Esc stops; the radio server allows each message only in CW mode, inside the radio's `license_class` (host file `radios[].license_class`, default General) CW privileges, within its `tx_timeout`, never while STOP TX is on, and never with the radio's break-in off (it would take the message and not key: the tab shows break-in and offers Set Semi); each message is sent at the power set in the tab (default 25 W) and the radio's power put back after; a message the radio refuses or doesn't key for within 2.5 s is stopped and said; any unkey or STOP TX stops the radio's keyer | numpy in the station's Python (`ranch-radio doctor --fix`) |
| `imaging` | SSTV pictures (Martin, Scottie, Robot, PD: hams and the ISS) and HF weather-fax charts, decoded from a radio's receive audio and kept as PNGs, the one coming in shown as it arrives; SSTV slant-corrected from its sync pulses (and found even when its header was missed), fax lined up from its phasing; receive only (you tune) | numpy in the station's Python (`ranch-radio doctor --fix`) |
| `macos-widget` | A menu-bar on/off switch for the radio server | Xcode command-line tools |
| `omarchy-bar` | Bar toggle, tune button and JTDX launcher on Omarchy Linux | Omarchy |
| `remote-audio` | JTDX on another machine, with the radio's audio over SSH or WebSocket (Linux, set up by hand) | PipeWire |

</details>

<details>
<summary><b>Mesh:</b> finding radios, several nodes, a node that stays reachable, its clock</summary>

**Find radios.** The Mesh tab's "Find radios" lists the Meshtastic radios the
station can reach: USB serial devices and radios advertising on Bluetooth,
each with the `port` to give it in the host file (`usb:SERIAL`, `ble:NAME`)
and, for one the station already uses, whose it is. It lists and listens; it
opens nothing and adds nothing. A node a phone or the station is connected to
over Bluetooth is not advertising, and a node with a USB client attached has
its Bluetooth off, so neither shows; a node on Wi-Fi is named as `tcp:HOST`.

**More than one Meshtastic node.** The Mesh tab can show several nodes, for
example one on MediumFast slot 18 and a LongFast monitor on USB. List the
others under `radios`; each runs its own bridge and keeps its own history:

```json
"mesh": {"port": "ble:NODE_A", "label": "MF18",
         "radios": [{"label": "LF", "port": "/dev/cu.usbmodem1,/dev/cu.usbmodem2"}]}
```

**A node that stays reachable.** A node's `port` can be a list, tried in
order: `"usb:1A2B3C4D5E6F7A8B,ble:NODE_A"` is the node on its cable, and over
Bluetooth while the cable is out (a node with a battery keeps running when a
hub drops it). The bridge goes back to the cable when it is plugged in again.
Bluetooth takes over up to 15 minutes after the cable drops, not at once: the
node keeps its Bluetooth off while it thinks a USB client is still there. Bond
the node to the host over Bluetooth once, before you need it.
`usb:SERIAL` names a USB board by its serial number
(`python -m serial.tools.list_ports -v` shows it as `SER=`), so it is found in
whichever socket it sits; a Mac's `/dev/cu.usbmodemNNNN` is the socket's name
and changes with it.

A switcher beside "Mesh" picks which node the tab shows and which one a
message goes out on; another node's new messages count on its button. An
extra node takes the first one's keys unless it names its own, never its
MQTT feed, and has auto traceroute off unless its entry says `"auto_trace": true`.

**A community map for a node with no Wi-Fi.** A Meshtastic node uplinks to
an MQTT broker over its own Wi-Fi; an nRF52 board (T114, RAK4631) has none.
With `"uplink"` the station carries the node's uplink for it, the way the
phone apps do ("client proxy"):

```json
"mesh": {"port": "usb:1A2B3C4D5E6F7A8B", "uplink": "mqtt://broker.example/msh/US",
         "uplink_cred": "~/.config/ranch-radio/keys/uplink", "uplink_channels": ["MediumFast"]}
```

On the node, turn on the MQTT module with "Proxy to client" and the same root
topic, and uplink on each channel you list. Only the listed channels pass
(none by default), map reports pass unless `"uplink_map": false`, and nothing
from the broker ever reaches the mesh: there is no downlink. `mqtts://` uses
TLS. `uplink_cred` is two lines, user then password.

**The node's clock.** The station gives each node its own time when it
connects and every hour after, as the phone apps do: a node without GPS has
no clock of its own after a restart. Keep the station's clock right (NTP); a
Linux station that says its clock is not synchronised leaves the node alone.

</details>

<details>
<summary><b>Propagation:</b> the optional sources, the forecast, needed near you</summary>

The `propagation` add-on reads NOAA's public space weather feeds with no
setup. Two optional sources fill in the bands:

```json
"addons": {"propagation": {"enabled": true,
                           "skywatch": {"url": "http://192.168.1.20:8086", "db": "skywatch"},
                           "pskreporter": {"call": "N0CALL"},
                           "window_min": 60, "forecast_h": 12}}
```

When the skywatch database also has its propagation forecast
(`skywatch_forecast_window`), the tab lists the next openings: each band and
region forecast open in the next `forecast_h` hours, soonest first, with its
best chance. Only the newest forecast counts, so an opening a later forecast
withdrew never shows. Without that measurement the section doesn't appear.

A band with no decodes reads "no data", never closed: a receiver hears only
the band it's tuned to. A source that can't be reached reads "unknown", never
zero. PSKReporter is asked at most every 10 minutes.

**Needed near you.** Add `"near": true` to the `pskreporter` block and the
band strip over Operate's FT8 view gains a fourth fact on every band: how many stations you
still need (new DXCC or new grid, on that band or in that mode, the Roster's
strong levels) that receivers in your 4-character grid decoded in the last 15
minutes. So "15m: 3 need" shows while JTDX sits on 20 m; the tooltip names the
first five and why. `true` uses your station's grid (JTDX's, else the one
PSKReporter gives for your call); a grid such as `"near": "FN31"` names one.
It needs the logbook sync for the needs index; without it the count reads
unknown, not zero. It sends PSKReporter only that grid, which your own uploads
already publish. The two PSKReporter questions take turns, at least 5 minutes
apart, so each is refreshed every 10. It is display only: nothing answers,
tunes or transmits. A switch under the cells, "Need: DXCC only",
counts DXCC needs alone; each browser keeps its own choice.

![The Propagation tab: K index, X-ray and solar flux with what they mean, then each band's decodes, regions, best signal and who heard you](docs/images/propagation.png)

</details>

<details>
<summary><b>The Logbook tab</b> (your web logbook in a frame)</summary>

**The Logbook tab.** The `logbook` add-on shows your web logbook (Wavelog,
Cloudlog) in a tab beside Propagation, with a link to open it in its own tab.
The browser loads the logbook directly, with its own login, and only when the
tab is first opened; the radio's server never talks to it. Give its address,
or just its port when it runs on the radio's own machine:

```json
"addons": {"logbook": {"enabled": true, "url": "https://192.168.1.20:8087/"}}
"addons": {"logbook": {"enabled": true, "port": 8087}}
```

With `port` (and optional `"scheme"`, default https, and `"path"`) the frame
uses the same machine name as the page, so the browser counts it as the same
site and the logbook's login cookie holds inside the frame. A secure (https)
radio page can't frame a plain-http logbook: the tab then offers only the
link, so give the logbook an https front door. If the frame is blank, open
the logbook once in its own tab and accept its certificate.

</details>

<details>
<summary><b>Winlink: the mailbox</b></summary>

**The Winlink mailbox.** Open a message to read it (that marks it read in
Pat), then Reply, Reply all, Forward (its attachments go along), Archive or
Delete (a second click confirms) from the read pane; while a session runs the
outbox is Pat's, and the page and the server both refuse to change it.

</details>

<details>
<summary><b>Winlink packet through a UV-PRO</b></summary>

**Winlink packet through a UV-PRO.** With the `uvpro` add-on on and reaching
the radio through the packet hub's control port (`"control"`), a packet
gateway picked in the Winlink panel is tuned for you: after you confirm
Connect, the add-on selects a channel already on the gateway's frequency (FM
simplex) and turns dual watch off, and after the session it puts the radio
back on the channel it was on, so APRS and the iGate carry on. A radio with a
VFO uses VFO A when no channel has the frequency. A UV-50PRO has no VFO over
Bluetooth, so for other gateways name a spare channel the add-on may write
(its old contents go back afterwards):

```json
"addons": {"uvpro": {"enabled": true, "address": "00:11:22:33:44:55", "calls": ["N9ABC"],
                     "hub": "http://127.0.0.1:7310", "control": "tcp:127.0.0.1:8002",
                     "qsy_channel": 30}}
```

Without a channel to use, the connect is refused, saying why, rather than
dialing on whatever channel the radio is on. With the add-on off, or
borrowing the radio instead of using `"control"`, nothing is tuned: the
panel tells you which frequency the radio must already be on.

</details>

<details>
<summary><b>Winlink peer-to-peer (P2P),</b> the P2P directory and maintaining it</summary>

**Winlink peer-to-peer (P2P).** Mail between two stations with no gateway
and no internet. Switch the session panel from Gateway to Peer, pick the via
and type the other station's callsign: the frequency (kHz) for a radio via,
or its host:port and telnet password for telnet. Pat sends a peer only the
messages addressed to that station alone (or to an auxiliary address it
advertises); the session ends with "N sent, M left in the outbox", which is
not a warning. Tick **P2P only** in Compose for a message that must never go
via the Winlink servers: a gateway session leaves it in the outbox ("1 left
(P2P only)"), and its rows show a P2P badge. Packet URLs stay inside the
VHF/UHF data sub-bands (47 CFR 97.305(c): 2 m from 144.1 MHz) and never on
the APRS channel, 144.390 MHz. Another station calling yours is shown as
"Answering CALL"; the outbox is Pat's until it ends, and it is capped like
your own sessions.

**P2P directory.** In Peer mode the panel lists stations that asked to be
listed for P2P Winlink (a public directory; spec and "get listed" at
[cvp1.github.io/p2p-directory](https://cvp1.github.io/p2p-directory/)). Rows
this station can call come first, nearest first when Pat's config has a
`locator`; the rest are dimmed with the reason. A click fills the callsign,
the **dial** frequency (the directory publishes centre; VARA HF, ARDOP and
PACTOR dial 1.5 kHz below) and the via. It never connects: you still press
Connect and confirm. The station fetches the file at most every 6 hours and
keeps the last good copy, shown with its age when the directory can't be
reached. Turn it off with `"directory": false` in the host file's `winlink`
block, or point it elsewhere with `{"url": "https://…", "refresh_hours": 6}`.

**Maintaining the directory.** On the station that runs the directory, add
`"maintain": "~/p2p-directory"` (a clone of the directory repo that can push)
to that `directory` block. Listing requests in the Winlink inbox (subject
`P2PDIR listing`) then show above the directory in Peer mode: the station,
what it asks (list, confirm or remove), the exact text that will be
published, and the directory's own check of it. **Publish** writes the
listing, checks the whole directory with its build, commits and pushes, and
moves that station's request messages to the archive. The station then
fetches the directory again until the change is in (usually a minute or
two; it gives up after about 13 minutes and the normal refresh carries on),
and the list updates by itself. **Dismiss** only archives them. The callsign
is always the sender's; a message from an internet address can only be
dismissed. Nothing here replies to the station.

Below the requests, the published listings are named; click one to edit its
text (to fix a frequency, say). **Save to directory** checks it the same way,
commits `listings: edit CALL` and pushes; the listing's confirmed date stays.
If the listing changed after you opened it, the save is refused.

</details>

<details>
<summary><b>Winlink on HF:</b> attended listening, and the frequencies your license class allows</summary>

**Attended HF listening.** To be callable on HF while you are at the radio,
list channels in the host file and use **Listen on HF (attended)** in the
Winlink panel:

```json
"winlink": {"listen_hf": {"channels": [{"khz": 7102.5, "modem": "ardop"},
                                       {"khz": 10145, "modem": "ardop"}],
                          "max_minutes": 60, "presence_minutes": 15}}
```

`khz` is the centre frequency (as the P2P directory lists it); the radio goes
to the dial, 1.5 kHz below. The window is local control, so it is held to you
being there: closing the page ends it, so does leaving **I'm here** unanswered
for 2 minutes when asked, the time limit, or STOP TX. The radio's lane is
armed only for the window, and disarms by itself if the station stops.
Channels must fit an HF data sub-band at General privileges; ones inside a
47 CFR 97.221(b) segment are marked. Unattended HF listening is not offered.

**HF frequencies and your license class.** An ARDOP or VARA HF connect
must fit an HF data sub-band at the privileges of the call Pat logs in with
(its MyCall). The station looks that call up in the FCC license database
(through [callook.info](https://callook.info), kept 24 hours): Amateur Extra
also gets the bottom 25 kHz of 80, 40, 20 and 15 m; Technician and Novice get
10 m only (28.0-28.3 MHz). If the lookup can't answer (offline, a club or
non-US call), General's sub-bands apply. Turn the lookup off with
`"license_lookup": false` in the host file's `winlink` block (every call is
then General), or state the class yourself with `"license_class": "extra"`
(or `advanced`, `general`, `technician`, `novice`): then nothing is looked
up. Set it only to the class of the call Pat logs in with.

</details>

<details>
<summary><b>Winlink: listening for calls</b> on VHF/UHF packet (a listen window)</summary>

**Listening for calls (a listen window).** So that others can leave mail
at your station when the internet or the gateways are down, the Winlink
panel can answer stations that call yours, on one VHF/UHF packet
frequency, for a bounded time. It is offered only when the host file names
the frequency, a programmed FM simplex channel on the hub's radio inside
the 2 m (from 144.1 MHz), 1.25 m or 70 cm data sub-band, never 144.390:

```json
"winlink": {"pat": "pat", "listen": {"ax25+agwpe": {"mhz": 145.090, "max_hours": 4}}}
```

**Listen** (two clicks) tunes the radio there, relaunches Pat listening on
the packet hub and opens the hub's inbound window; APRS and the iGate are
off-frequency until it ends. **Stop listening**, the window's end (at most
`max_hours`, 0.25 to 12), the hub or an add-on going away, or the server
stopping close it in a fixed order: the hub's window, any session still up,
Pat, and only then the radio. Unattended VHF data under automatic control
is allowed in these sub-bands (47 CFR 97.221(b)), so closing the page does
not end it; the hub ends its own window at the same time whatever happens to
the server, and a server that crashed undoes the window when it starts
again. HF listening is not offered.

</details>

<details>
<summary><b>Winlink over VARA HF (xara), on a Mac:</b> build, set up, judge, drop</summary>

**Winlink over VARA HF (xara), on a Mac.** VARA HF is the HF mode most
Winlink gateways run; the `vara` module adds it beside ARDOP, picked per
session. The modem is [xara](https://github.com/x0rro/xara), an open VARA HF
modem, in its default (unregistered) build: its speed is capped at level 4,
so on a good path it can be slower than ARDOP 2000. That is expected and is
not by itself a reason to buy a licence. xara keys the radio itself, through
its own Winlink lane on the radio's server (port 4534 by default), and only
while a VARA session is armed from the page; during an ARDOP session the
VARA lane can't key, and the ARDOP lane can't during a VARA one. xara sends
its own CW ID at the end of every session for a US call; the page shows it
as "ID sent" (by xara) only when the lane saw that key end normally.

1. Build xara (no macOS release binary; the Rust toolchain is about 1 GB):
   `brew install rust && cargo install --locked --git https://github.com/x0rro/xara --tag v0.1.3 --root ~/.local xara`.
   `xara --list-devices` names the radio's sound card ("USB Audio CODEC").
2. In Pat's config (ranch-radio never writes it), by hand:
   `"varahf": {"addr": "localhost:8300", "rig": "ic7300", "ptt_ctrl": false, ...}`,
   where `hamlib_rigs.ic7300.address` is this radio's Winlink lane
   (`localhost:<lane>`): Pat moves the dial through it, and never keys for
   VARA. The server refuses a VARA session, naming the field, until all
   three are so; `ranch-radio doctor` says the same.
3. `ranch-radio add vara --set audio_in="USB Audio CODEC" --set audio_out="USB Audio CODEC" --set call=N0CALL`,
   then `ranch-radio doctor` and `ranch-radio update --apply`. macOS asks
   for the microphone once for xara (and again after each reinstall):
   allow it.
4. Set the transmit level with `drive_db` (xara's own, 0 or below), not the
   codec table: the codec table is ARDOP's.

Every session, ARDOP or VARA, leaves one `winlink session: {...}` line in the
server log (scheme, bandwidth, gateway, frequency, seconds, outcome, messages
and bytes, and xara's highest speed level). After a week of the trial, keep
VARA if it connects where ARDOP does not, or fails less often to the same
gateways; consider the licence only if sessions sit at level 4 with a good
signal; otherwise drop it.

A VARA connect while nothing is armed (Pat dialing on its own) is refused at
xara's first key; xara exits on a refused key, and launchd starts it again
after 10 s. Until Pat stops, that repeats; the server logs the refusal once
per 10 s.

**Drop VARA.** Install does not stop what it no longer renders, so:
`ranch-radio remove vara --apply`, then `ranch-radio update --apply`; then
`launchctl bootout gui/$(id -u)/ranch-radio.xara` and
`mv ~/Library/LaunchAgents/ranch-radio.xara.plist ~/.Trash/`. Check that no
`xara` process runs (`pgrep -x xara`), nothing listens on 8300, 8301 or the
VARA lane port (`lsof -nP -iTCP -sTCP:LISTEN`), and the Winlink panel's
modems are ARDOP only. With VARA off the server does not open the VARA lane,
so a xara left running can't key; `ranch-radio doctor` warns while one is
still there.

</details>

## Safety

- **Receive-only until you give a callsign** (`init --call`).
- **Every transmission has a time limit,** and the radio unkeys if the
  operator's browser goes quiet.
- **Winlink keys only during a session you armed,** and a session ends with a
  station ID.
- **STOP TX** ends any transmission and latches until you press Resume. It
  survives a restart, a crash or a reboot.
- **A handheld is retuned for Winlink only with APRS held,** and put back
  after.
- **An amplifier gets no more drive than its cap** (host file
  `radios[].amp`).
- **LAN only.** Pages from other sites can't reach the radio. There is no
  login: run it on a network you trust, or start the server with `--token`.

You are responsible for operating within your license.

<details>
<summary><b>How each of those is enforced</b></summary>

- **Receive-only until you give a callsign** (`init --call`).
- **Transmit limits.** Every transmission has a time limit (60 s in the host
  file `init` writes), and the radio unkeys if the operator's browser goes
  quiet.
- **Winlink.** The modem's rigctl lane keys only during an armed session, and
  sessions end with a station ID. A packet session through a UV-PRO is tuned
  only after you confirm Connect, never while a packet link is up, and is
  refused rather than sent out on the wrong channel. Pat is not started at
  all while its config would make it listen, beacon or run scheduled
  connects on its own (`listen`, `schedule`, `ax25.beacon.every`); the panel
  and `doctor` say what to clear. The packet hub answers another station's
  connect only inside an inbound window a listen window opens, so Pat's
  registration alone never makes the radio answer; a listen window is VHF/UHF
  packet only, in a data sub-band, bounded in time, and undone even after a
  crash.
- **STOP TX.** An always-visible switch on the radio page ends the radio's
  transmission and any tune, aborts Winlink, and latches until a page
  presses Resume. It survives a restart, a crash or a reboot: it is written
  to disk (`~/.local/state/radio-remote/stop-tx/<radio>.json`) before the
  page is told it worked, and an unreadable state file starts the radio with
  STOP TX on. The packet hub has its own **Off**, which survives a restart
  the same way.
- **Off-channel holds.** Before Winlink retunes a UV-PRO the packet hub is
  asked to hold APRS, and the retune is refused if it can't; the hold is
  released only after the radio is verified back on its channel, survives a
  hub restart, and can be released from the packet page.
- **Amplifier drive cap.** A radio that drives an amplifier says so in the
  host file: `"amp": {"name": "XPA125B", "max_drive_watts": 2.5}`. Every
  power set, from the page, the CW tab or a restore, stops at the cap. Where
  the radio's power can be read over CAT (an X6200 on OpenX6X00, Icoms), a
  power over it, turned up at the radio or not yet reported, is lowered (at
  most every 2 s, three times, then said) and keying is refused until it
  has read at or under the cap for a second. Keyed, a radio that measures
  more than 1.4 times the cap for half a second is unkeyed. The page names
  the amp, and its meters read **Drive** and **SWR in**: they are the
  radio's own, the amp's input, not the antenna's. On a radio whose power
  can't be read or set over CAT (a G90), set the drive by hand; only the
  measured trip guards it. Check the cap against the amp's manual (an
  XPA125B takes 5 W in at most).
- **LAN only.** The servers refuse requests from web pages on other sites
  (Host and Origin checks), so a page from the internet, open in a browser on
  your LAN, can't reach the radio. There is no login: run it on a network you
  trust, or start the server with `--token`.

</details>

## Packet hub

APRS and Winlink packet run through the packet hub, on a UV-PRO over
Bluetooth, a network KISS TNC, or Direwolf on a sound card cable. It is
receive-only until the host file says `"tx": true`.

### Network KISS TNC & Packet Hub

For packet radio (APRS & Winlink), Ranch Radio's packet hub can use a network
KISS TNC such as [Direwolf](https://github.com/wb2osz/direwolf) as well as a
Bluetooth TNC. Direwolf owns the sound card and modem; the hub connects to its
KISS-over-TCP port and adds the APRS store, the web page, transmit safety, and
AGWPE and KISS ports for Pat and other clients. A host with no radios of its own
can run it.

<details>
<summary><b>Set it up:</b> Direwolf, the host file, check it</summary>

**1. Direwolf.** Enable its KISS port in `direwolf.conf`:

```
MYCALL N9ABC-10
MODEM 1200
KISSPORT 8001
```

[`examples/direwolf/direwolf.conf`](examples/direwolf/direwolf.conf) is a complete
example with every transmitting line (beacon, digipeater, iGate) commented out.

**2. Host file.** Point the `"packet"` block at it with `tcp:<host>:<port>`:

```json
"packet": {"url": "http://127.0.0.1:7310", "agwpe": "127.0.0.1:8000",
           "tnc": "tcp:direwolf.local:8001", "mycall": "N9ABC",
           "allow_calls": ["N9ABC"], "tx": false}
```

[`examples/hosts/linux-direwolf.json`](examples/hosts/linux-direwolf.json) is a
whole host file. Then `ranch-radio install --apply` renders a dedicated
`packet-hub.service` systemd unit, with no Bluetooth, BlueZ or UV-PRO
dependency. The station dashboard shows the hub under its configured name (for
example `Packet (Direwolf)`).

**3. Check it.** The hub page is at `http://127.0.0.1:7310/`, and
`curl http://127.0.0.1:7310/api/status` shows `"radio": {"up": true}` once it
has connected. Received frames appear in the heard list and the APRS store.

</details>

<details>
<summary><b>Transmit, authentication, ports and reconnecting</b></summary>

- **Receive-only until you say so.** `"tx": false` (or leaving it out) never
  transmits. Set `"tx": true` to allow it. Every frame must come from one of
  `allow_calls` (any SSID); anything else is refused and logged.
- **No authentication.** Direwolf's KISS and AGWPE ports have none, and anyone who
  can reach the KISS port can transmit through your radio. Firewall it to the
  machine that runs Ranch Radio. The hub's own AGWPE and KISS ports bind to
  `127.0.0.1` by default.
- **Same machine?** The hub listens on `127.0.0.1:8000` (AGWPE) and `:8001` (KISS).
  If Direwolf runs on the same machine, give Direwolf other ports (for example
  `KISSPORT 8011`) and use that port in `"tnc"`.
- **If Direwolf goes away,** the hub keeps running and reconnects by itself,
  retrying after 2, 4, 8, 16, then every 30 seconds.

</details>

<details>
<summary><b>iGate</b> (receive only, for any TNC)</summary>

- **iGate, receive only, for any TNC:** add
  `"igate": {"login": "N9ABC-10", "passcode": "~/.config/ranch-radio/aprs-is-passcode"}`
  to the `"packet"` block (`"server"` is optional, default `noam.aprs2.net`).
  The hub itself sends what it hears to APRS-IS, so this works with a UV-PRO
  over Bluetooth or a serial or network TNC, not only with Direwolf. It skips
  packets with TCPIP, TCPXX, NOGATE or RFONLY in the path and queries, sends
  each packet once however many digipeaters repeat it, marks each line
  `qAO` (a receive-only iGate, per aprs-is.net), never gates our own calls'
  frames (outer or inner), and never sends anything from APRS-IS on the
  air. `"observe": true` (the default when messaging is on) also reads
  APRS-IS for our own calls (`filter b/<call>* g/<call>*`); what comes back
  is stored as `is` and shown "via internet", and is never acked or sent.
  `api/status` shows it under `"igate"`. A
  host runs one iGate: the hub's, or Direwolf's (below), not both.
  `"beacon_min": 30` (10 to 120) adds the iGate's own position beacon, to
  APRS-IS only, never RF, with the receive-only iGate symbol `R&`; it needs
  `"position"` in the `"packet"` block. `"comment"` sets its text.

</details>

<details>
<summary><b>Fill-in digipeater</b></summary>

- **Fill-in digipeater, for any TNC but Direwolf:** add
  `"digi": {"call": "N9ABC-1"}` to the `"packet"` block (with `"tx": true`).
  It repeats only WIDE1-1 as the first hop (`WIDE1-1,WIDE2-1` becomes
  `N9ABC-1*,WIDE2-1`) and packets addressed to its call; never WIDE2-n or the
  old RELAY/WIDE/TRACE. It is *viscous*: a WIDE1-1 packet waits
  `"viscous_s"` (default 5) seconds, and if a wide digipeater repeats it in
  that time, it isn't sent, so a site inside wide coverage only fills the
  gaps. Each packet goes at most once per 30 s, through the transmit gate with
  its own `"max_per_min"` (default 6). `api/status` shows it under `"digi"`.
  With Direwolf as the modem, use Direwolf's own `DIGIPEAT` instead.

</details>

<details>
<summary><b>APRS messaging</b></summary>

- **APRS messaging:** add `"aprs": {"messaging": "send"}` to the `"packet"`
  block (with `"tx": true`). The packet page's Messages tab gets threads and
  a compose box, enabled once **TX ARMED** is switched on in that browser.
  Messages go with a message number and retries at 0, 30, 90, 210, 450 and
  930 s, one per slot (a slot missed during a pause is skipped, never caught
  up), until acked or 1,410 s pass. `send` acks nothing it hears and puts no
  reply-ack on its messages; `"messaging": "full"` also acks messages to
  `"owned_calls"` (default: `mycall`) heard live on RF, and needs
  `"firmware_acks": false`, set only once you know the radio's own firmware
  doesn't ack them too (send it a numbered message in `send` mode and watch
  its transmit light). Messages and acks pause while a KISS client, a
  monitoring AGWPE client, a Winlink link, a listen window or an off-channel
  hold is in the way, and the page says why. Acks have their own share of
  the transmit gate's count and airtime, so app traffic can't starve them.
  Each conversation can be managed from the page: **Cancel** a message still
  retrying, **Resend** one that failed, **Delete** a message or the whole
  conversation, **Archive** it until a new message arrives, mark it read or
  unread, and **Export** it as text. Read marks live in the hub, so every
  browser shows the same unread badge. Heard messages between other stations
  are kept 30 days; yours stay until you delete them.

</details>

<details>
<summary><b>The round-trip probe and the iGate watch</b></summary>

- **The round-trip probe:** `"aprs": {"probe": {"target": "WXBOT", "text":
  "CWOP"}}` puts a **Probe** button on the Messages tab. One press sends one
  message and reports five legs separately: sent, digipeated copy heard,
  reached APRS-IS through someone else's iGate, the target's ack back over
  RF, and acked, each with its evidence. A leg the hub couldn't observe (the
  radio off its channel, the observer down) reads *unknown*, never a pass.
  One probe at a time, and not again until the last one's deadline passes.
- **The iGate watch** (on unless `--igate-watch-min 0`): a receive-only
  station gets internet messages only through other stations' transmitting
  iGates. Each finished day is judged from every RF copy each iGate sent
  onto the air: fewer than two iGates with 3 packets each is *low*, a day
  with under 200 frames heard is *unknown*. A desktop notification goes out
  only on a drop and on the recovery; `api/status` shows the last day under
  `"aprs" "igate_watch"`.

</details>

### Direwolf on a USB sound card cable (AIOC), and an iGate

A VHF/UHF radio with no built-in TNC can do packet through a sound card
cable, such as an [AIOC](https://github.com/skuep/AIOC), a Digirig, or a CM108
dongle, with Direwolf as the modem. Ranch Radio runs both Direwolf and the
packet hub, on macOS or Linux:

<details>
<summary><b>The host file block and each setting</b></summary>

```json
"packet": {"url": "http://127.0.0.1:7310", "agwpe": "127.0.0.1:8000",
           "tnc": "direwolf", "mycall": "N9ABC", "allow_calls": ["N9ABC"], "tx": false,
           "direwolf": {"usb": "1209:7388", "audio": "AIOC Audio", "ptt": "off"}}
```

- **`usb`** is the cable's USB ID, VID:PID; an AIOC is `1209:7388`.
  Direwolf waits until the cable is plugged in. If the cable drops off USB,
  Direwolf restarts and waits for it again, because it can't recover a sound
  card that went away.
- **`audio`** is the cable's sound card as Direwolf names it. An AIOC is
  `AIOC Audio` on a Mac. Direwolf's log lists every name it sees.
- **Direwolf has no network ports.** The hub talks to it through a
  pseudo-terminal (`/tmp/kisstnc`). Direwolf's KISS and AGWPE ports would
  listen on every interface with no authentication, which would let anyone
  transmit past the hub's transmit gate.
- **Transmit needs both switches.** `"ptt": "serial"` lets Direwolf key the
  radio through the cable's serial port: DTR on, RTS off, which is the AIOC's
  default. `"tx": true` lets the hub send. Both are off by default.
- **`txdelay`** (ms) is how long Direwolf keys the radio before the data. The
  default is 300. A radio that's slow to start transmitting needs more: a
  BTECH UV-50X2 on an AIOC needed 600 before a digipeater would decode it.
- **iGate, receive only:** add
  `"igate": {"login": "N9ABC-10", "passcode": "~/.config/ranch-radio/aprs-is-passcode"}`
  to the `direwolf` block, and put your APRS-IS passcode in that file.
  Received packets go to APRS-IS. Nothing from APRS-IS is ever sent on the
  air.
- **On a Mac, allow the microphone.** macOS asks whether the service may use
  the microphone the first time Direwolf opens the cable's sound card. Answer
  Allow, or Direwolf hears silence.

[`examples/hosts/mac-aioc.json`](examples/hosts/mac-aioc.json) is a whole
host file. `ranch-radio doctor` checks that Direwolf is installed.

</details>

## Logbook sync

`logsync` takes over the uploads GridTracker does: every QSO JTDX logs goes
to Wavelog, QRZ and LoTW, and LoTW receipts and confirmations (and QRZ's)
come back. The station runs it from the host file's `logsync` block.
The Roster, Map and Grids tabs build on it, and its status is on the Logbook
tab.

<details>
<summary><b>The host file block</b></summary>

```json
"logsync": {"udp": {"group": "224.0.0.1", "port": 2237}, "forward": ["192.168.1.77:2237"],
            "call": "N0CALL",
            "wavelog": {"url": "http://127.0.0.1:8086", "station_profile_id": 1,
                        "key_file": "~/.config/ranch-radio/wavelog-key"},
            "qrz": {"key_file": "~/.config/ranch-radio/qrz-key"},
            "lotw": {"tqsl": "/Applications/TrustedQSL/tqsl.app/Contents/MacOS/tqsl",
                     "location": "Home", "login": "N0CALL",
                     "password_file": "~/.config/ranch-radio/lotw-password"}}
```

</details>

<details>
<summary><b>How it hears JTDX, records a QSO once, uploads, and keeps credentials</b></summary>

- **Hearing JTDX.** With `udp.group`, point JTDX's UDP server at the group
  (224.0.0.1:2237) and logsync joins it beside GridTracker; GridTracker's
  replies go straight to JTDX. With `"udp": {"bind": "127.0.0.1", "port":
  2237, "relay": "127.0.0.1:2238"}` logsync owns the port and relays to
  GridTracker on 2238, passing back only its Reply, Halt Tx and Free Text.
  `forward` feeds other listeners one way.
- **One QSO, once.** A QSO is recorded from JTDX's Logged ADIF (turn on
  ADIF sending for JTDX's UDP server, `EnableUDP1adifSending` in its
  settings), or from QSO Logged after 3 s without one; both name it the same way (calls, band,
  mode with FT4 filed as MFSK/FT4, time on to the second). A re-log with a
  changed report or grid is kept as a revision and sent only when you press
  **Send correction** on the Logbook tab.
- **Corrections.** QRZ gets the edited QSO as `INSERT` with `OPTION=REPLACE`
  (only ever for Send correction, and never once QRZ shows it confirmed),
  then it is fetched back by its LOGID.
  Wavelog's v1 key can't change a QSO it already has, so a correction there
  needs a Wavelog API v2 token (scopes `qso:read` and `qso:write`) in its own
  file, `"v2_key_file"` in the `wavelog` block: the QSO is found by call, band
  and minute and only its report and grid are PATCHed. Either one counts as
  sent only when the destination's answer shows the new report and grid;
  otherwise it is held as *not corrected*, said why, and Send correction is
  offered again. LoTW holds no report or grid, so it has nothing to correct.
- **Uploads.** Wavelog `api/qso`, QRZ `INSERT` (`REPLACE` only for a correction), LoTW one
  TQSL run per QSO (`-x -d -a compliant -l LOCATION -u`). A destination's
  duplicate counts as sent; a LoTW upload counts once LoTW lists it, and one
  missing after three hourly checks is held and reported. A send whose answer
  was lost is checked against the destination before any retry.
- **Credentials** are one-line files, mode 600, named in the block and read
  when used: never on a command line, in a log or on the page. The LoTW
  certificate must have no password: TQSL is never given `-p`, and a TQSL
  waiting on a dialog is killed after 60 s and LoTW held.

</details>

<details>
<summary><b>The first start and backfill</b></summary>

- **The first start** imports your Wavelog log with QRZ and LoTW *held*, then
  marks what LoTW and QRZ already have. `ranch-radio logsync backfill`
  writes a report (counts, every held QSO, near misses) and its hash;
  `ranch-radio logsync backfill --apply HASH` releases exactly that set.
  `ranch-radio logsync status` shows the ledger. `ranch-radio doctor` checks
  TQSL, the credential files and the UDP port.

</details>

<details>
<summary><b>What you still need</b> (<code>ranch-radio logsync needs</code>)</summary>

- **What you still need.** `ranch-radio logsync needs` prints DXCC entities and
  grids worked and confirmed (from the ledger; LoTW or QRZ confirmations),
  and with `--call CALL --grid GRID --band 20m --mode FT8` what that station
  would be: new DXCC, new on the band or in the mode, new grid, a grid new
  on the band or in the mode (FT8 and FT4 count apart), not yet confirmed, or a new call on the band and mode, and whether it uses LoTW.
  It keeps country-files.com's cty.csv (weekly) and ARRL's LoTW user list
  (daily) beside the ledger, and falls back to the cached copy when a fetch
  fails. The roster and map build on it.

</details>

<details>
<summary><b>The Roster tab</b></summary>

- **The Roster tab** (the `roster` add-on: `ranch-radio add roster`). Who JTDX
  is hearing now, coloured by what you still need — new DXCC, new on this
  band or in this mode, new grid (or a grid new on this band or in this
  mode), not yet confirmed, new call — with the
  entity, a LoTW marker, distance and bearing; stations calling you sit at
  the top. The table fits the room it has: as it narrows, the message as
  sent and its age are left out first, then the grid and DF, then the
  bearing; in a very narrow pane or on a phone the entity goes too, which
  leaves Call, To, Distance, dB and Need. Needed only keeps the stations you need for
  DXCC or grids and anyone calling you. Filters: CQ only; an optional alert (sound and a
  browser notification) at a chosen need level. **A callsign (or a row)
  opens its call card; the row's Reply button answers that station**: JTDX
  gets a Reply, exactly as if you had double-clicked the line in JTDX. Ranch
  Radio never enables transmit: whether JTDX starts calling is JTDX's own
  double-click setting. Reply is offered only for a decode on the current
  band and mode, under 60 s old, from a page that may operate (not
  read-only); the station checks again and a decode older than 60 s can't
  be answered. Needs the logbook sync in unicast relay mode (its intake hears
  JTDX and answers on the relay's path).

</details>

<details>
<summary><b>The Map tab</b></summary>

- **The Map tab** (the `map` add-on: `ranch-radio add map`). Who you hear,
  who hears you, and what the station is doing, on one map.
  - *You hear* (dots): every station JTDX decoded with a grid in the last
    hour, coloured by need, bigger when stronger, fainter when older.
  - *Hears you* (diamonds): the stations that reported your callsign to
    PSKReporter, each at its own locator with the SNR it gave you and when.
    They come from the Propagation add-on's poll, so give it your callsign
    (`"pskreporter": {"call": "N0CALL"}`); without it the map says so. This is
    PSKReporter's answer, asked every ten minutes: minutes old by nature.
  - *Two-way* (ringed dots): in both lists on one band. A station you can work.
  - A great-circle path to each: blue in, amber out, white both ways.
  - *On the air*, top left: each radio by its own server's word (keyed or not,
    frequency, mode) and JTDX by its Status (transmitting, listening, calling
    whom). While you transmit, rings leave your marker and a beam runs to the
    station JTDX is calling; a fresh decode pulses at its station and runs in
    along its path.
  - Click a station for its card (both directions, distance, bearing, what it
    is to you) and Answer, as on the Roster tab. The list on the right has
    them by name: two-way, hear you, you hear.
  - Also the grids you have worked (blue) and confirmed (green) on the band
    JTDX is on, one band or all; the gray line; POTA activators spotted on the
    band (api.pota.app, every minute while the tab is on; `"pota": false`
    turns them off). Each layer has its own switch.

  Needs the logbook sync.

</details>

<details>
<summary><b>The Grids tab</b></summary>

- **The Grids tab** (the `grids` add-on: `ranch-radio add grids`). The grid
  squares you still need, by operating mode and band: what GridTracker2's grid
  tracking shows, from your own logbook.
  - Pick a mode (All, FT8, FT4, SSB, CW, whatever the log holds), a band (All
    or one), and whether a square counts once worked or only once confirmed
    (LoTW or QRZ).
  - The 488 squares of the Lower 48 (ARRL's FFMA set) drawn where they lie:
    confirmed, worked, missing; your own square outlined.
  - A tally per mode: Lower-48 confirmed, worked and missing, and squares
    worked/confirmed anywhere. Click a row to pick that mode.
  - The missing squares listed nearest first, with any square a station JTDX
    is decoding right now at the top, ringed on the lattice and named.
  - An alert for those: off (the default), a chime, or a voice that spells
    the square ("Wanted grid D M 5 3, 20 metres FT8"), with a toast and a
    browser notification if allowed. It follows the mode and band you
    picked, sounds once per square, band and mode in half an hour, and never
    for what was already on the air when the page opened.
  - Show: World draws the 324 grid fields (IO, IN, JA...) with how many
    squares you have in each; click one for its 100 squares, named and marked
    like the Lower 48, with the missing ones listed. Missing squares on the
    air anywhere are ringed and listed. Alerts stay with the Lower 48.

  Read-only. Needs the logbook sync.

</details>

<details>
<summary><b>Map backgrounds</b></summary>

- **Map backgrounds.** Every map (the Map tab, Mesh, MeshCore, APRS) has a
  menu for its background; the choice is kept in the browser, one for the
  world map and one for the local maps.
  - *Earth*: NASA's Blue Marble, relief and sea floor. The Map tab's default;
    there the night side shows the Earth's city lights.
  - *Terrain*: OpenTopoMap, relief with contours, peaks and roads. The local
    maps' default.
  - *Topo (US)* and *Imagery (US)*: USGS The National Map, contours and aerial
    imagery of the United States.
  - *Streets* and *Dark*: OpenStreetMap, plain and inverted (the look the
    maps had before).

  The tiles are fetched by your browser straight from each provider; the
  server asks for none. Past a background's deepest zoom its deepest tiles are
  drawn larger. Without internet the maps draw on a plain background.

</details>

<details>
<summary><b>Settings on the Logbook tab</b></summary>

- **Settings on the Logbook tab.** Open *Settings* under the sync's strip to
  change the Wavelog address and station profile, TQSL's path and station
  location, the LoTW login and where each credential file lives. A change
  shows its host-file diff first; *Apply* writes the host file and
  station.json and restarts the sync (the radios carry on). The Wavelog key,
  QRZ key and LoTW password are write-only: type a new one and *Save*; the
  page only ever shows whether each is set, its length and when it changed.
  *Test* checks each destination live and read-only (the key, the profile,
  the login, the TQSL location).

</details>

### Wavelog CAT (`wavelog_cat`)

What WaveLogGate did beyond the uploads: the radio's frequency and mode reach
Wavelog's live QSO form, and a click on a DX-cluster or bandmap spot in
Wavelog tunes the radio. The station does it for each radio from the host
file's `wavelog_cat` block (url and key_file default to `logsync.wavelog`'s):

<details>
<summary><b>The block and its settings</b></summary>

```json
"wavelog_cat": {"radios": {"ic7300": "IC-7300"},
                "qsy": {"station_url": "https://192.168.1.21:7300",
                        "origins": ["https://192.168.1.21:8087"]}}
```

- `radios`: radio id to the name Wavelog shows (default: every radio, by name).
  Pick that radio in Wavelog's QSO form.
- `qsy.station_url`: this station as the browser opens it; Wavelog's page calls
  `<station_url>/wavelog/qsy/<radio>/<hz>/<mode>`. `qsy.origins`: Wavelog's
  address(es) as the browser opens them. A click from anywhere else, or with
  no Origin, is refused. Leave `qsy` out to send the frequency only;
  `"mode": false` moves the frequency and leaves the mode alone.
- Never keys the radio; refused while it transmits or a Winlink session has
  its lane. Not offered on a station with a token.

</details>

### Antenna switch (`antennas`)

For HF antennas on a mechanical coax switch the computer can't read. You say
which antenna each radio is on, from the **Ant** chip beside the focus radio's
band in the rig bar; the station keeps it, timestamps every flip, and stamps
each QSO JTDX logs with ADIF `MY_ANTENNA` (sent to Wavelog and QRZ with the
QSO; LoTW's signed record has no antenna field). The chip's panel shows which antenna a model recommends
for the radio's band, by compass sector, for DX and regional paths, and opens the **antenna
compass**: every antenna's modeled pattern on a compass rose, by band and elevation, and beside
it a distance chart: each antenna's projected first hop, and where it has actually been heard.

<details>
<summary><b>The block and what it does</b></summary>

```json
"antennas": {"list": [{"id": "efhw", "label": "80 m EFHW", "bands": ["80m", "40m", "30m", "20m", "17m", "15m", "12m", "10m"]},
                      {"id": "fan", "label": "40/20 m fan dipole", "bands": ["40m", "20m"]}],
             "radios": {"ic7300": ["efhw", "fan"]},
             "logsync_radio": "ic7300",
             "advice_file": "~/.config/ranch-radio/antenna-advice.json",
             "heard_file": "~/.config/ranch-radio/antenna-heard.json"}
```

- `list`: each antenna's `id`, its `label` (what lands in `MY_ANTENNA`;
  printable ASCII, up to 64 characters) and the ADIF `bands` it works.
- `radios`: which antennas each radio's switch reaches. `logsync_radio`: the
  radio JTDX logs from (not needed with one radio).
- `by_band` (optional): your usual antenna per band, e.g.
  `{"ic7300": {"20m": "fan", "*": "efhw"}}` (`*`: every other band that antenna
  lists). When that radio settles on another band (5 s), the station assumes the
  band's antenna, times the flip at the band change, and marks it **auto** on the
  chip and in the flip log (a fifth field). It is your rule, not a reading: the
  switch still can't be seen. An antenna you set by hand stands until the next
  band change; a restart changes nothing.
- `rigs` (optional): `{"x6200": "OpenX6X00"}`, the `MY_RIG` another radio's QSOs
  carry. Such a QSO gets that radio's antenna, or none when it has no switch
  here, never the `logsync_radio`'s.
- Until you set it, a radio's antenna is **unknown** and the chip says so;
  so does a state file that is missing, unreadable or names an antenna the
  switch no longer reaches. Nothing is guessed without a `by_band` rule.
- A QSO is stamped only when the antenna is known, was switched before the
  QSO started, and lists the QSO's band, or when only one of that switch's
  antennas lists the band (that one is stamped, and the chip stays as you set
  it); otherwise it logs without
  `MY_ANTENNA` and the station's log says why. QSOs typed on the QSO tab are
  not stamped (the tab doesn't say which radio they were on).
- State: `~/.local/state/radio-remote/antenna-state.json`; every flip (UTC,
  radio, from, to) in `antenna-flips.log` beside it, rotated past 10,000 lines.
- `advice_file`: JSON with, per band, 12 sectors of 30° for `dx` and
  `regional` paths, each with its `pick` and `margin_db`. The panel shows its
  `confidence_note` above the table and outlines the sectors where the other
  antenna is modeled better. Missing or unreadable: the panel says so.
  The margin is over the runner-up when more than two antennas are modeled.
- The compass (`/compass`, linked from the panel) draws the advice file's
  optional `patterns`: `step_deg`, `elevations_deg`, per band and antenna a
  list of dBi every `step_deg` from north at each elevation, `places` (`name`,
  `bearing_deg`, `km`) marked on the rim, and a `feed` note per antenna. Toggle
  antennas and up to four elevations; hover for every shown trace's gain at a
  bearing; Table lists the places. Pattern gain only: feed-line loss is noted,
  not subtracted. Its data is `GET /compass/data` (the station's token when it
  has one); the patterns never ride the page's WebSocket. A file without them,
  or with them misshapen, loses the compass, not the advice.
- Beside the rose, a **distance** chart on the same bearings (km outward, on a
  square-root scale). Projected: each elevation chip says where a ray at that
  angle first comes down (one hop off a 300 km F2 layer; 60° and up is local),
  and a dashed ring per antenna marks its first hop at its peak angle on the
  band. Measured, from the optional `heard_file`: dots per grid square where
  each antenna was **heard me** (spotted by others), **I heard** (decoded
  here) or **worked**, sized by count, with each antenna's count, squares and
  hours on air in the key and "thin" under 30. The file: `version` 1,
  `generated`, `since`, `note`, and per band and antenna `counts`,
  `squares`, `hours` and up to 600 `points` (`g` a 4-character grid, `b`
  bearing, `km`, `spotted`, `heard`, `worked`, best `snr`). The station only
  reads it (by mtime, like the advice file); something else writes it (the
  author's: spots and decodes credited by `antenna-flips.log`, QSOs by their
  `MY_ANTENNA`). Missing or misshapen: the rings stay, the page says why.
  An optional `trial` block in the same file adds **measured against the
  model**: a solid arc per 30° on the distance chart (one station in ten was
  farther), a table of each antenna's range beside its first hop, every
  antenna-against-antenna test beside what the model predicted, both charted
  by day, and a **Gain** pick, Model or Corrected (the model moved by those
  tests). The page says whether the correction predicts a new day better than
  the model alone. Per band: `range` (antenna → `spotted` / `heard`),
  `tests`, `history` and `correction`; `antennas.py` `_trial()` has the shape.
  A misshapen block loses only this part.
  The **Units** toggle (km / mi) is the station-wide pick, so every tab
  follows it; rings and first hops are rounded in the unit shown.
- Changing the antenna is operator-only; a read-only page sees it.

</details>

## JS8 (`js8`)

A JS8 engine runs beside each radio with a `js8_port`: jf8call, a headless,
JS8Call-compatible daemon by Jeff Francis (N0GQ), in Dan Kingshott's fork,
with Ranch Radio patches (`js8/patches/`). The station's JS8 tab is
the `js8call` module. TX is disarmed at every start.

<details>
<summary><b>Build it and add it</b></summary>

```sh
js8/build.sh                                      # -> js8/build/jf8call
install -m 755 js8/build/jf8call ~/.local/bin/jf8call
python3 js8_engine.py check --bin ~/.local/bin/jf8call
ranch-radio add js8 --set call=N0CALL --set grid=FN31 \
    --set audio_in="USB Audio CODEC" --set audio_out="USB Audio CODEC"   # Mac; Linux takes the radio's own
ranch-radio install
```

</details>

<details>
<summary><b>What the engine is held to</b></summary>

- **TX is disarmed at every start.** `js8_engine.py` puts these back in
  jf8call's `settings.json` each time, whatever a client set: TX off;
  auto-reply, heartbeat and heartbeat ACKs off; no frequency schedule, no
  automatic ATU; and no filter widening, so a rig shared with voice keeps
  its filter. PSK Reporter is off unless the block says `"pskreporter": true`.
- **It keys only through the radio's own rigctl port.** STOP TX, `--no-tx`,
  the transmit time limit and the keepalive (a client that goes quiet or
  dies is unkeyed) all apply to it, as they do to JTDX.
- **Its WebSocket is on loopback, and its web console is off.** jf8call has
  no login and checks no Origin, so only this host's station talks to it.
- **The station reads each engine, and only reads.** `js8_bridge.py` keeps
  the frames heard lately (300 per radio) and who sent them, pushes each
  frame to the station's pages, and shows an engine that reports TX,
  auto-reply or heartbeat on as unsafe. It sends the engine `status.get`
  and nothing else; a page may ask for state only.
- **Only the Ranch Radio build starts.** Upstream jf8call 0.7.1 transmits
  an ACK to any `MSG` addressed to one of its groups (`@ALLCALL` by
  default), and a "YES MSG ID" to stations it holds overheard messages for,
  with no auto-reply setting to stop it. `js8/patches` puts both behind
  auto-reply, turns TX off by default, and adds the filter switch.
  `js8_engine.py` refuses any build older than `+rr.4`.
- **Long messages arrive whole.** A multi-frame message ends when its sender
  goes quiet for 8 frame periods (or after 10 minutes), not 60 s after its
  first frame, and its frames follow a drifting rig to the nearest open
  message within 10 Hz. Before `+rr.4` anything past ~5 Normal frames, or past
  a 10 Hz bucket edge, was cut off.
- **SNR and times match what other stations see.** A patch to its modem
  reads Normal SNR as stock JS8Call 3.0.3 does (it read 6 dB low on air;
  Fast agreed), and each frame is stamped with the period it went on air,
  not when the decode finished. Turbo and Slow SNR are not yet compared on air.
- **jf8call reports a frame as sent even when its PTT was refused.** What
  went out on air is the radio's own state, as the radio page shows it.

</details>

## How it fits together

- `server.py` runs one radio: its page, audio, rigctl port and Winlink lane,
  on loopback behind the station. It never runs Pat or decides a session.
- `station.py` is the page (7300) on every host: the radios, Winlink (Pat,
  arming a radio's lane over its WebSocket for each session), Mesh, the
  packet tab, the add-ons and the Modules tab, and on Linux a shared rigctl
  port.
- `ranch_radio/` is the shipping layer. Each machine's radios, services and
  modules are declared in one host file, and `ranch-radio install` renders the
  launchd agents or systemd units from it. `examples/hosts/` has a Mac with
  one radio, a Mac running Direwolf on an AIOC cable, a two-radio Linux
  station, a Linux laptop and a radio-less packet hub on a network Direwolf
  TNC.
- `addons/` holds the switchable modules; `static/` is the page (no build step).

## Development

```sh
.venv/bin/python tests/<name>_test.py     # one suite
bash tests/run_all.sh --full               # everything (page tests need Chrome or Chromium)
```

Tests use simulated radios and stand-in service managers; none touches a real
radio.

The screenshots in this README come from a simulated radio with made-up data.
`python3 tools/readme_screenshots.py` takes them again into `docs/images/`.

## License

MIT. See [LICENSE](LICENSE).
