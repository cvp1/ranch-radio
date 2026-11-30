### Added

- **A bell in the station page's top bar, on every view.** It counts what needs you: unread Winlink mail, a new Mesh message, a radio that went offline while you watched, a radio not answering, STOP TX still latched, a Winlink listen window asking if you're there, and the page losing its link to the station (red and pulsing: what is on screen is not current). The count is in the browser tab's title too, and the bell rings once when something new arrives. Before, all of this was on the Shack only.
- **Notices are kept.** The bell's panel lists every notice the page has shown since it opened, with its time, so one that came and went can be read again. A dot on the bell says a warning was shown since you last looked.
- **Desktop alerts**, off until you switch them on in the bell's panel: something new raises a desktop notification while the page is not in front. They carry the page's own words (a count, a radio's name), never text from the air.

### Changed

- **A warning stays on screen nine seconds** (it was four, like any notice).
- **A count is not an alert.** The CW tab's signals decoding, JS8's stations heard and HaLow's clients joined were drawn as alert badges and summed into their menu's badge, and the Shack said "2 new on CW" for two signals decoding. They are small text beside the tab's name now. An add-on says how many things need the operator with `needs` in its `tab()`; MeshCore's unread messages do.
- Unread Winlink mail is checked on every view, once a minute (it was the Shack only).
