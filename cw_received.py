"""What the CW panel has received, kept per frequency: pure, no I/O.

The skimmer's channels come and go: one ends when its signal is quiet for a
while (the other station is sending), when we retune or transmit, and its
ids start over with every new skimmer. A station's text belongs to its
frequency, not to a channel, so each frequency gets one Thread: every over
heard there, oldest first, each with when it started. A new channel within
MATCH_HZ of a thread nobody else is feeding carries on that thread as a new
over; a thread stays (quiet) after its signal stops, until it is the oldest
of more than MAX_THREADS or cleared.

    r = Received(tidy=cw_heard.split_text)               # tidy: optional, for finished words
    up = r.add(ch_id, rf, hz, text, wpm, snr_db, now)   # -> the thread's update for the pages (over: its whole text)
    r.end(ch_id)                                         # that channel is gone
    r.forget_channels()                                  # a new skimmer: its ids start over
    r.snapshot()                                         # every thread, by frequency

rf is the radio frequency (None while the dial is unknown; then hz, the
audio pitch, is matched instead). tidy, if given, rewrites an over's
finished words (all but the one still arriving) each time text is added;
it must leave tidied text as it is (the add-on passes cw_heard.split_text:
contest code run together, CQTESTK7GM, split into its words). So an over's
text can change behind its end, and each update carries the whole over."""

MATCH_HZ = 60          # a new channel this close to a thread carries it on
MAX_THREADS = 30       # frequencies kept; the longest quiet goes first
MAX_OVERS = 40         # overs kept per frequency; the oldest go first
OVER_MAX = 2000        # characters kept per over (its newest)


class Thread:
    def __init__(self, tid, rf, hz, now):
        self.id, self.rf, self.hz = tid, rf, hz
        self.first = self.last = now
        self.wpm = self.snr_db = None
        self.ch = None                      # the live channel feeding it, if any
        self.overs = []                     # [{"at", "text"}], oldest first

    def text(self, tail=None):
        s = " ".join(o["text"].strip() for o in self.overs)
        return s if tail is None else s[-tail:]

    def view(self):
        return {"id": self.id, "rf": self.rf, "hz": self.hz, "first": round(self.first), "last": round(self.last),
                "wpm": self.wpm, "snr_db": self.snr_db, "ch": self.ch, "overs": [dict(o) for o in self.overs]}


class Received:
    def __init__(self, tidy=None):
        self.tidy = tidy
        self.threads = {}                   # id -> Thread
        self._by_ch = {}                    # live channel id -> thread id
        self._next = 1

    def _near(self, t, rf, hz):
        if rf is not None and t.rf is not None:
            return abs(t.rf - rf) <= MATCH_HZ
        return rf is None and t.rf is None and abs(t.hz - hz) <= MATCH_HZ

    def _thread_for(self, ch_id, rf, hz, now):
        tid = self._by_ch.get(ch_id)
        if tid in self.threads:
            return self.threads[tid], False
        free = [t for t in self.threads.values() if t.ch is None and self._near(t, rf, hz)]
        if free:
            t = min(free, key=lambda t: abs((t.rf if rf is not None else t.hz) - (rf if rf is not None else hz)))
        else:
            t = Thread(self._next, rf, hz, now)
            self._next += 1
            self.threads[t.id] = t
            if len(self.threads) > MAX_THREADS:
                quiet = [x for x in self.threads.values() if x.ch is None and x is not t]
                if quiet:
                    del self.threads[min(quiet, key=lambda x: x.last).id]
        t.ch = ch_id
        self._by_ch[ch_id] = t.id
        return t, True

    def add(self, ch_id, rf, hz, text, wpm=None, snr_db=None, now=0.0):
        """Text a channel decoded: onto its thread (a new over when the
        channel is new to it). Returns the update for the pages: the thread
        without its overs, plus `n` (how many overs it has) and the `text`
        added to the last one."""
        t, new_over = self._thread_for(ch_id, rf, hz, now)
        if new_over or not t.overs:
            t.overs.append({"at": round(now), "text": ""})
            del t.overs[:-MAX_OVERS]
            text = text.lstrip(" ")
        o = t.overs[-1]
        o["text"] = self._tidied((o["text"] + text)[-OVER_MAX:])
        if rf is not None:
            t.rf = rf if t.rf is None else round(t.rf + 0.3 * (rf - t.rf), 1)
        t.hz, t.last = hz, now
        if wpm:
            t.wpm = wpm
        if snr_db is not None:
            t.snr_db = snr_db
        up = t.view()
        del up["overs"]
        up.update(n=len(t.overs), at=o["at"], text=text, over=o["text"])
        return up

    def _tidied(self, s):
        """s with its finished words (up to the last space) through tidy."""
        i = s.rfind(" ")
        if self.tidy is None or i <= 0:
            return s
        return self.tidy(s[:i]) + s[i:]

    def end(self, ch_id):
        tid = self._by_ch.pop(ch_id, None)
        t = self.threads.get(tid)
        if t is not None and t.ch == ch_id:
            t.ch = None

    def forget_channels(self):
        for ch_id in list(self._by_ch):
            self.end(ch_id)

    def clear(self):
        self.threads, self._by_ch = {}, {}

    def live(self):
        """{thread id: its live channel id or None, ...} and when each was last heard."""
        return [{"id": t.id, "ch": t.ch, "last": round(t.last)} for t in self.threads.values()]

    def snapshot(self):
        return [t.view() for t in sorted(self.threads.values(), key=lambda t: (t.rf is None, t.rf or t.hz))]
